"""Portable, printable reports with the underlying audit and coverage records."""

import html
import io
import json
import zipfile
from pathlib import Path
from string import Template


def bundle(store, session_id):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("report.html", store.report(session_id))
        for kind in ("events", "timeline", "adjustments", "coverage"):
            archive.writestr(f"{kind}.csv", store.csv(session_id, kind))
    return output.getvalue()


def render_report(data):
    def esc(value):
        return html.escape(str(value))

    doors = "".join(
        f"<tr><td>{esc(d['name'])}</td><td>{d['inflow']}</td><td>{d['outflow']}</td></tr>"
        for d in data["doors"]
    )
    adjustments = "".join(
        f"<tr><td>{a['seconds']:.1f}s</td><td>{a['delta']:+d}</td>"
        f"<td>{esc(a['reason'])}</td><td>{esc(a['created_at'])}</td></tr>"
        for a in data["adjustments"]
    )
    cameras = {c["id"]: c["name"] for c in data["configuration"]["cameras"]}
    coverage = "".join(
        f"<tr><td>{esc(cameras.get(c['camera_id'], c['camera_id']))}</td>"
        f"<td>{esc(c['kind'])}</td><td>{c['start']:.1f}s</td>"
        f"<td>{(c['end'] if c['end'] is not None else data['duration']):.1f}s</td></tr>"
        for c in data["coverage"]
    )
    buckets = "".join(
        f"<tr><td>{r['seconds'] // 60:.0f}–{(r['seconds'] + 300) // 60:.0f} min</td>"
        f"<td>{r['inflow']}</td><td>{r['outflow']}</td></tr>"
        for r in data["intervals"]
    )
    rows = data["timeline"]
    duration = max(1, data["duration"])
    lo, hi = min(0, *(r["inside"] for r in rows)), max(1, data["peak"])

    def x(seconds):
        return 45 + 910 * seconds / duration

    def y(inside):
        return 180 - 155 * (inside - lo) / (hi - lo)

    path = f"M{x(0)} {y(data['initial_inside'])}"
    for row in rows:
        path += f"H{x(row['seconds']):.2f}V{y(row['inside']):.2f}"
    path += f"H{x(duration):.2f}"
    ticks = "".join(
        f'<text x="{x(duration * i / 4)}" y="210" text-anchor="middle">'
        f"{duration * i / 240:.1f} min</text>"
        for i in range(5)
    )
    issues = []
    if data["negative"]:
        issues.append("The estimate fell below zero. Review the starting count and crossings.")
    if data["status"] == "interrupted":
        issues.append("The count was interrupted.")
    if data["status"] == "stopped":
        issues.append("Counting stopped before the recording ended.")
    if data["coverage"]:
        issues.append("Camera coverage or processing gaps were recorded; see the table below.")
    if not data["configuration"].get("coverage_version"):
        issues.append("Coverage was not recorded for this count.")
    alerts = "".join(f'<p class="notice">{esc(text)}</p>' for text in issues)
    plot = json.dumps([[r["seconds"], r["inside"]] for r in rows], allow_nan=False)
    template = (Path(__file__).parent / "web" / "report-template.html").read_text(encoding="utf-8")
    return Template(template).substitute(
        {
            "name": esc(data["name"]),
            "started_at": esc(data["started_at"]),
            "status": esc(data["status"]),
            "duration_minutes": format(data["duration"] / 60, ".1f"),
            "inside": data["inside"],
            "inflow": data["inflow"],
            "outflow": data["outflow"],
            "peak": data["peak"],
            "alerts": alerts,
            "hi": hi,
            "lo": lo,
            "path": path,
            "ticks": ticks,
            "doors": doors,
            "buckets": buckets,
            "initial_inside": data["initial_inside"],
            "adjustment": format(data["adjustment"], "+d"),
            "adjustments": adjustments or '<tr><td colspan="4">No corrections</td></tr>',
            "coverage": coverage
            or (
                '<tr><td colspan="4">No issues recorded</td></tr>'
                if data["configuration"].get("coverage_version")
                else '<tr><td colspan="4">Coverage not recorded</td></tr>'
            ),
            "plot": plot,
            "duration": duration,
        }
    )
