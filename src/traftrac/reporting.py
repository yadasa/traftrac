from __future__ import annotations

import html
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from traftrac.storage import Store


def timeline_rows(session: dict, events: list[dict]) -> list[dict]:
    entered = exited = 0
    rows = [
        {"seconds": 0.0, "inflow": 0, "outflow": 0, "estimated_inside": session["initial_inside"]}
    ]
    grouped: dict[float, list[dict]] = {}
    for event in events:
        grouped.setdefault(event["seconds"], []).append(event)
    for seconds, batch in sorted(grouped.items()):
        entered += sum(event["direction"] == "in" for event in batch)
        exited += sum(event["direction"] == "out" for event in batch)
        rows.append(
            {
                "seconds": seconds,
                "inflow": entered,
                "outflow": exited,
                "estimated_inside": session["initial_inside"] + entered - exited,
            }
        )
    if session["duration_seconds"] > rows[-1]["seconds"]:
        rows.append({**rows[-1], "seconds": session["duration_seconds"]})
    if session["recorded_at"]:
        start = datetime.fromisoformat(session["recorded_at"])
        for row in rows:
            row["recorded_time"] = (start + timedelta(seconds=row["seconds"])).isoformat()
    return rows


def summary(session: dict, events: list[dict]) -> dict:
    timeline = timeline_rows(session, events)
    values = [row["estimated_inside"] for row in timeline]
    last = timeline[-1]
    return {
        "session_id": session["id"],
        "name": session["name"],
        "status": session["status"],
        "source_name": session["source_name"],
        "source_sha256": session["source_sha256"],
        "duration_seconds": session["duration_seconds"],
        "recorded_at": session["recorded_at"],
        "starting_inside": session["initial_inside"],
        "inflow": last["inflow"],
        "outflow": last["outflow"],
        "estimated_inside": last["estimated_inside"],
        "peak_inside": max(values),
        "negative_occupancy_detected": min(values) < 0,
        "configuration": json.loads(session["config_json"]),
    }


def timeline_figure(session: dict, events: list[dict], bucket_seconds: int = 60):
    rows = timeline_rows(session, events)
    frame = pd.DataFrame(rows)
    figure = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.12,
        subplot_titles=("Estimated people inside", "Crossings per interval"),
    )
    figure.add_trace(
        go.Scatter(
            x=frame.seconds,
            y=frame.estimated_inside,
            name="Estimated inside",
            mode="lines",
            line={"shape": "hv", "color": "#176740", "width": 3},
            fill="tozeroy",
            hovertemplate="%{x:.2f}s · %{y} people<extra></extra>",
        ),
        row=1,
        col=1,
    )
    if events:
        data = pd.DataFrame(events)
        data["bucket"] = (data.seconds // bucket_seconds).astype(int) * bucket_seconds
        for direction, label, color in (
            ("in", "Coming in", "#176740"),
            ("out", "Heading out", "#c89578"),
        ):
            counts = data[data.direction == direction].groupby("bucket").size()
            widths = np.minimum(bucket_seconds, session["duration_seconds"] - counts.index)
            figure.add_trace(
                go.Bar(
                    x=counts.index + widths / 2,
                    y=counts.values,
                    width=widths * 0.4,
                    name=label,
                    marker_color=color,
                    hovertemplate=label + ": %{y}<extra></extra>",
                ),
                row=2,
                col=1,
            )
    figure.update_layout(
        height=570,
        template="plotly_white",
        font={"color": "#17221b", "family": "Arial, sans-serif"},
        barmode="group",
        margin={"l": 20, "r": 20, "t": 50, "b": 20},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend={"orientation": "h", "y": 1.12},
    )
    figure.update_yaxes(title_text="People", rangemode="tozero", row=1, col=1)
    figure.update_yaxes(title_text="Crossings", rangemode="tozero", row=2, col=1)
    figure.update_xaxes(title_text="Seconds from recording start", row=2, col=1)
    figure.update_xaxes(range=[0, max(0.1, session["duration_seconds"])])
    return figure


def export_session(store: Store, session_id: str, output_root: Path) -> Path:
    session = store.session(session_id)
    events = store.events(session_id)
    stats = summary(session, events)
    directory = output_root / "sessions" / session_id
    directory.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(events, columns=["frame", "seconds", "track_id", "direction"]).to_csv(
        directory / "events.csv", index=False
    )
    pd.DataFrame(timeline_rows(session, events)).to_csv(directory / "timeline.csv", index=False)
    (directory / "summary.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    chart = timeline_figure(session, events).to_html(full_html=False, include_plotlyjs=True)
    name = html.escape(session["name"])
    alert = (
        "<p class='alert'>Negative estimates occurred. Check the starting headcount, "
        "direction, and missed crossings.</p>"
        if stats["negative_occupancy_detected"]
        else ""
    )
    document = f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{name} · Traftrac</title>
    <style>body{{background:#f3f0e5;color:#17221b;font:16px system-ui;margin:3% auto;
    max-width:1100px;
    padding:24px}}h1{{font-weight:650}}.cards{{display:flex;gap:24px;flex-wrap:wrap}}
    .card{{background:#fcfbf6;padding:20px;min-width:130px;border-radius:12px}}
    b{{display:block;font-size:32px;color:#176740}}.alert{{color:#8b4d30}}</style>
    <h1>{name}</h1><p>{html.escape(session["source_name"])} · {stats["duration_seconds"]:.1f}s
    · Status: {html.escape(session["status"])}</p><div class="cards">
    <div class="card">Coming in<b>{stats["inflow"]}</b></div>
    <div class="card">Heading out<b>{stats["outflow"]}</b></div>
    <div class="card">Estimated inside<b>{stats["estimated_inside"]}</b></div>
    <div class="card">Peak inside<b>{stats["peak_inside"]}</b></div></div>{alert}{chart}
    <p>Starting headcount: {session["initial_inside"]}. Occupancy = starting headcount + inflow −
    outflow. These are estimates of entrance crossings, including return visits.</p>
    <p>Timeline times refer to the recording, not the speed at which it was processed.</p></html>"""
    (directory / "report.html").write_text(document, encoding="utf-8")
    return directory
