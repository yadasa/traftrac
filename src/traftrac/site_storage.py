"""Shared occupancy sessions, with per-door events and camera provenance."""

from __future__ import annotations

import csv
import html
import io
import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path


class SiteStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS site_sessions (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, initial_inside INTEGER NOT NULL,
                    started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
                    duration REAL NOT NULL DEFAULT 0, config_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS site_events (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES site_sessions(id),
                    door_id TEXT NOT NULL, track_id INTEGER NOT NULL, seconds REAL NOT NULL,
                    direction TEXT NOT NULL CHECK(direction IN ('in','out')),
                    cameras_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS site_events_by_session
                    ON site_events(session_id,seconds);
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            yield db
            db.commit()

    def create(self, name, initial, config):
        if not isinstance(initial, int) or initial < 0:
            raise ValueError("Starting count must be a whole number of zero or more.")
        session_id = uuid.uuid4().hex
        snapshot = config.public()
        for camera in snapshot["cameras"]:
            camera.pop("url", None)
        with self.db() as db:
            db.execute(
                "INSERT INTO site_sessions (id,name,initial_inside,started_at,status,config_json) "
                "VALUES (?,?,?,?,?,?)",
                (
                    session_id,
                    str(name)[:150] or "Count",
                    initial,
                    datetime.now(UTC).isoformat(),
                    "counting",
                    json.dumps(snapshot),
                ),
            )
        return session_id

    def append(self, session_id, events, duration):
        with self.db() as db:
            for event in events:
                db.execute(
                    "INSERT OR IGNORE INTO site_events VALUES (?,?,?,?,?,?,?)",
                    (
                        event["id"],
                        session_id,
                        event["door_id"],
                        event["track_id"],
                        event["seconds"],
                        event["direction"],
                        json.dumps(event["cameras"]),
                    ),
                )
            db.execute(
                "UPDATE site_sessions SET duration=MAX(duration,?) WHERE id=?",
                (duration, session_id),
            )

    def finish(self, session_id, duration, status="complete"):
        with self.db() as db:
            db.execute(
                "UPDATE site_sessions SET status=?,duration=MAX(duration,?),finished_at=? "
                "WHERE id=?",
                (status, duration, datetime.now(UTC).isoformat(), session_id),
            )

    def get(self, session_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM site_sessions WHERE id=?", (session_id,)).fetchone()
            if row is None:
                raise ValueError("Count not found.")
            session = dict(row)
            events = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM site_events WHERE session_id=? ORDER BY seconds,id",
                    (session_id,),
                )
            ]
        config = json.loads(session.pop("config_json"))
        doors = {
            d["id"]: {"id": d["id"], "name": d["name"], "inflow": 0, "outflow": 0}
            for d in config["doors"]
        }
        entered = exited = 0
        timeline = [{"seconds": 0, "inflow": 0, "outflow": 0, "inside": session["initial_inside"]}]
        for event in events:
            event["cameras"] = json.loads(event.pop("cameras_json"))
            direction = "inflow" if event["direction"] == "in" else "outflow"
            doors[event["door_id"]][direction] += 1
            entered += event["direction"] == "in"
            exited += event["direction"] == "out"
            timeline.append(
                {
                    "seconds": event["seconds"],
                    "inflow": entered,
                    "outflow": exited,
                    "inside": session["initial_inside"] + entered - exited,
                }
            )
        if session["duration"] > timeline[-1]["seconds"]:
            timeline.append({**timeline[-1], "seconds": session["duration"]})
        return {
            **session,
            "inflow": entered,
            "outflow": exited,
            "inside": session["initial_inside"] + entered - exited,
            "peak": max(t["inside"] for t in timeline),
            "negative": any(t["inside"] < 0 for t in timeline),
            "doors": list(doors.values()),
            "events": events,
            "timeline": timeline,
            "configuration": config,
        }

    def sessions(self):
        with self.db() as db:
            ids = [
                r[0] for r in db.execute("SELECT id FROM site_sessions ORDER BY started_at DESC")
            ]
        return [
            {
                k: v
                for k, v in self.get(i).items()
                if k not in {"events", "timeline", "configuration"}
            }
            for i in ids
        ]

    def csv(self, session_id):
        data = self.get(session_id)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["seconds", "door", "direction", "track_id", "camera_views"])
        names = {d["id"]: d["name"] for d in data["doors"]}
        for event in data["events"]:
            writer.writerow(
                [
                    round(event["seconds"], 3),
                    names[event["door_id"]],
                    event["direction"],
                    event["track_id"],
                    "|".join(event["cameras"]),
                ]
            )
        return output.getvalue()

    def report(self, session_id):
        data = self.get(session_id)
        name = html.escape(data["name"])
        doors = "".join(
            f"<tr><td>{html.escape(d['name'])}</td><td>{d['inflow']}</td><td>{d['outflow']}</td></tr>"
            for d in data["doors"]
        )
        max_y = max(1, data["peak"])
        min_y = min(0, *(r["inside"] for r in data["timeline"]))

        def x(t):
            return 20 + 960 * t / max(1, data["duration"])

        def y(count):
            return 180 - 160 * (count - min_y) / (max_y - min_y)

        path = f"M {x(0)} {y(data['initial_inside'])}"
        for row in data["timeline"]:
            path += f" H {x(row['seconds']):.1f} V {y(row['inside']):.1f}"
        path += f" H {x(data['duration']):.1f}"
        alert = (
            "<p>Estimate fell below zero. Review the baseline and crossings.</p>"
            if data["negative"]
            else ""
        )
        return f'''<!doctype html><html lang="en"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>{name} · Traftrac</title>
        <style>
        body{{font:16px Arial;color:#17221b;background:#f3f0e5;max-width:1100px;
        margin:40px auto;padding:24px}}h1{{font-weight:500}}
        .metrics{{display:flex;gap:36px;padding:24px;background:#fcfbf6;border-radius:14px}}
        strong{{font-size:36px;display:block;color:#176740}}
        table{{width:100%;border-collapse:collapse}}
        th,td{{text-align:left;padding:12px;border-bottom:1px solid #17221b22}}
        svg{{width:100%;background:#fcfbf6;margin:24px 0}}small{{color:#526156}}
        </style>
        <h1>{name}</h1><p>{html.escape(data["started_at"])} ·
        {html.escape(data["status"])} · {data["duration"]:.1f} seconds</p>
        <div class="metrics">
        <div>Inside (estimate)<strong>{data["inside"]}</strong></div>
        <div>In<strong>{data["inflow"]}</strong></div>
        <div>Out<strong>{data["outflow"]}</strong></div>
        <div>Peak<strong>{data["peak"]}</strong></div></div>{alert}
        <svg viewBox="0 0 1000 200" role="img" aria-label="Occupancy over time">
        <path d="{path}" fill="none" stroke="#176740" stroke-width="3"/></svg>
        <table><thead><tr><th>Door</th><th>In</th><th>Out</th></tr></thead>
        <tbody>{doors}</tbody></table>
        <p><small>Starting count: {data["initial_inside"]}.
        Occupancy = starting count + in − out.
        Track IDs are temporary; return visits are counted.</small></p></html>'''
