"""Portable, printable reports with the underlying audit and coverage records."""

import html
import io
import json
import zipfile
from datetime import datetime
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

    origin = datetime.fromisoformat(data["started_at"]).timestamp()

    def clock(t):
        return datetime.fromtimestamp(origin + t).strftime("%H:%M:%S")

    doors = "".join(
        f"<tr><td>{esc(d['name'])}</td><td>{d['inflow']}</td><td>{d['outflow']}</td></tr>"
        for d in data["doors"]
    )
    adjustments = "".join(
        f"<tr><td>{clock(a['seconds'])}</td><td>{a['delta']:+d}</td>"
        f"<td>{a['headcount'] if a.get('headcount') is not None else '—'}</td>"
        f"<td>{esc(a['reason'])}</td><td>{esc(a['created_at'])}</td></tr>"
        for a in data["adjustments"]
    )
    cameras = {c["id"]: c["name"] for c in data["configuration"]["cameras"]}
    coverage = "".join(
        f"<tr><td>{esc(cameras.get(c['camera_id'], c['camera_id']))}</td>"
        f"<td>{esc(c['kind'])}</td><td>{clock(c['start'])}</td>"
        f"<td>{clock(c['end'] if c['end'] is not None else data['duration'])}</td></tr>"
        for c in data["coverage"]
    )
    buckets = "".join(
        f"<tr><td>{clock(r['seconds'])}–{clock(min(data['duration'], r['seconds'] + 300))}</td>"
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
        f"{clock(duration * i / 4)}</text>"
        for i in range(5)
    )
    peak = next(r["seconds"] for r in rows if r["inside"] == data["peak"])
    busiest = max(data["intervals"], key=lambda r: r["inflow"] + r["outflow"], default=None)
    busy = "No crossings"
    if busiest and data["events"]:
        at = busiest["seconds"]
        busy = (
            f"Busiest interval {clock(at)}–{clock(min(at + 300, duration))} · "
            f"{busiest['inflow']} in · {busiest['outflow']} out"
        )
    marks = []
    for gap in data["coverage"]:
        start = x(gap["start"])
        end = x(gap["end"] if gap["end"] is not None else duration)
        marks.append(
            f'<rect x="{start:.2f}" y="25" width="{max(2, end - start):.2f}" '
            f'height="155" fill="#99433144"><title>{esc(gap["kind"])}</title></rect>'
        )
    for adj in data["adjustments"]:
        marks.append(
            f'<path d="M{x(adj["seconds"]):.2f} 25v155" stroke="#823e2e" '
            f'stroke-dasharray="5 3"><title>{esc(adj["reason"])}</title></path>'
        )
    if data["configuration"].get("review_clips"):
        for event in data["events"]:
            marks.append(
                f'<a href="/review?session={esc(data["id"])}&amp;event={esc(event["id"])}">'
                f'<circle cx="{x(event["seconds"]):.2f}" cy="14" r="6" fill="#22533d"/>'
                f"<title>{clock(event['seconds'])} {esc(event['direction'])}</title></a>"
            )
    issues = []
    if data["negative"]:
        issues.append("The estimate fell below zero. Review the starting count and crossings.")
    if data["status"] == "interrupted":
        issues.append("The count was interrupted.")
    if data["status"] == "stopped":
        issues.append("Counting stopped before the recording ended.")
    if data["coverage"]:
        issues.append(
            "Headcount unchecked after a coverage gap."
            if data["needs_check"]
            else "Headcount checked after the last gap."
        )
    if not data["configuration"].get("coverage_version"):
        issues.append("Coverage was not recorded for this count.")
    alerts = "".join(f'<p class="notice">{esc(text)}</p>' for text in issues)
    plot = json.dumps([[r["seconds"], r["inside"]] for r in rows], allow_nan=False)
    template = (Path(__file__).parent / "web" / "report-template.html").read_text(encoding="utf-8")
    return Template(template).substitute(
        {
            "name": ("Test · " if data["is_test"] else "") + esc(data["name"]),
            "marks": "".join(marks),
            "origin": origin,
            "peak_time": clock(peak),
            "busy": busy,
            "gaps": len(data["coverage"]),
            "checks": len(data["adjustments"]),
            "started_at": datetime.fromtimestamp(origin)
            .astimezone()
            .strftime("%a %b %d, %Y · %H:%M %Z"),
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
            "adjustments": adjustments or '<tr><td colspan="5">No corrections</td></tr>',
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
