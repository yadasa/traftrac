"""Reproducible timelines and interval summaries from the event ledger."""

from __future__ import annotations

import math
from datetime import datetime, timedelta


def flow_timeline(initial, events, adjustments=(), duration=0):
    entered = exited = changed = 0
    rows = [{"seconds": 0, "inflow": 0, "outflow": 0, "adjustment": 0, "inside": initial}]
    ledger = [(e["seconds"], e["id"], "crossing", e) for e in events]
    ledger += [(a["seconds"], a["id"], "adjustment", a) for a in adjustments]
    for seconds, _, kind, item in sorted(ledger):
        if kind == "crossing":
            entered += item["direction"] == "in"
            exited += item["direction"] == "out"
        else:
            changed += item["delta"]
        rows.append(
            {
                "seconds": seconds,
                "inflow": entered,
                "outflow": exited,
                "adjustment": changed,
                "inside": initial + entered - exited + changed,
            }
        )
    if duration > rows[-1]["seconds"]:
        rows.append({**rows[-1], "seconds": duration})
    return rows


def intervals(events, duration, bucket=300):
    if not isinstance(bucket, int) or not 10 <= bucket <= 86400:
        raise ValueError("Choose an interval between 10 seconds and one day.")
    count = max(1, math.ceil(duration / bucket))
    if count > 10000:
        raise ValueError("Choose a longer interval for this count.")
    rows = [{"seconds": i * bucket, "inflow": 0, "outflow": 0} for i in range(count)]
    for event in events:
        index = min(count - 1, max(0, int(event["seconds"] // bucket)))
        rows[index]["inflow" if event["direction"] == "in" else "outflow"] += 1
    return rows


def wall_time(start, seconds):
    return (datetime.fromisoformat(start) + timedelta(seconds=seconds)).isoformat()


def csv_cell(value):
    # Prevent spreadsheet formulas in user-supplied names and reasons.
    return (
        "'" + value
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
        else value
    )
