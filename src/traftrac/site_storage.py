"""Shared occupancy sessions, with per-door events and camera provenance."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from traftrac.analytics import csv_cell, flow_timeline, intervals, wall_time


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
                CREATE TABLE IF NOT EXISTS site_adjustments (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES site_sessions(id),
                    seconds REAL NOT NULL, delta INTEGER NOT NULL, reason TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS site_coverage (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES site_sessions(id),
                    camera_id TEXT NOT NULL, door_id TEXT NOT NULL, kind TEXT NOT NULL,
                    start REAL NOT NULL, end REAL
                );
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            yield db
            db.commit()

    def create(self, name, initial, config, review_clips=False):
        if not isinstance(initial, int) or initial < 0:
            raise ValueError("Starting count must be a whole number of zero or more.")
        session_id = uuid.uuid4().hex
        snapshot = config.public()
        snapshot["coverage_version"] = 1
        snapshot["review_clips"] = review_clips
        for camera in snapshot["cameras"]:
            camera.pop("url", None)
            camera.pop("device_path", None)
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
            db.execute(
                "UPDATE site_coverage SET end=? WHERE session_id=? AND end IS NULL",
                (duration, session_id),
            )

    def adjust(self, session_id, seconds, delta, reason, operation_id):
        import math

        if (
            isinstance(delta, bool)
            or not isinstance(delta, int)
            or delta == 0
            or abs(delta) > 100000
        ):
            raise ValueError("Enter a non-zero whole-number change.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 300:
            raise ValueError("Enter a reason of 1–300 characters.")
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("Invalid correction time.")
        try:
            uuid.UUID(operation_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid correction identifier.") from exc
        with self.db() as db:
            row = db.execute(
                "SELECT * FROM site_adjustments WHERE id=?", (operation_id,)
            ).fetchone()
            if row:
                if (
                    row["session_id"] != session_id
                    or row["delta"] != delta
                    or row["reason"] != reason.strip()
                ):
                    raise ValueError("Correction identifier already used.")
                return dict(row)
            if (
                db.execute("SELECT 1 FROM site_sessions WHERE id=?", (session_id,)).fetchone()
                is None
            ):
                raise ValueError("Count not found.")
            db.execute(
                "INSERT INTO site_adjustments VALUES (?,?,?,?,?,?)",
                (
                    operation_id,
                    session_id,
                    seconds,
                    delta,
                    reason.strip(),
                    datetime.now(UTC).isoformat(),
                ),
            )
            return dict(
                db.execute("SELECT * FROM site_adjustments WHERE id=?", (operation_id,)).fetchone()
            )

    def coverage_start(self, session_id, camera_id, door_id, kind, seconds, identity=None):
        identity = identity or uuid.uuid4().hex
        with self.db() as db:
            db.execute(
                "INSERT INTO site_coverage VALUES (?,?,?,?,?,?,NULL)",
                (identity, session_id, camera_id, door_id, kind, max(0, seconds)),
            )
        return identity

    def coverage_end(self, identity, seconds):
        with self.db() as db:
            db.execute(
                "UPDATE site_coverage SET end=MAX(start,?) WHERE id=? AND end IS NULL",
                (seconds, identity),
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
            adjustments = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM site_adjustments WHERE session_id=? ORDER BY seconds,id",
                    (session_id,),
                )
            ]
            coverage = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM site_coverage WHERE session_id=? ORDER BY start,id",
                    (session_id,),
                )
            ]
        config = json.loads(session.pop("config_json"))
        doors = {
            d["id"]: {"id": d["id"], "name": d["name"], "inflow": 0, "outflow": 0}
            for d in config["doors"]
        }
        entered = exited = 0
        for event in events:
            event["cameras"] = json.loads(event.pop("cameras_json"))
            direction = "inflow" if event["direction"] == "in" else "outflow"
            doors[event["door_id"]][direction] += 1
            entered += event["direction"] == "in"
            exited += event["direction"] == "out"
        timeline = flow_timeline(
            session["initial_inside"], events, adjustments, session["duration"]
        )
        return {
            **session,
            "inflow": entered,
            "outflow": exited,
            "inside": timeline[-1]["inside"],
            "adjustment": sum(a["delta"] for a in adjustments),
            "adjustments": adjustments,
            "coverage": coverage,
            "intervals": intervals(events, session["duration"]),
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
                if k
                not in {
                    "events",
                    "timeline",
                    "configuration",
                    "adjustments",
                    "coverage",
                    "intervals",
                }
            }
            for i in ids
        ]

    def csv(self, session_id, kind="events"):
        data = self.get(session_id)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        if kind == "timeline":
            writer.writerow(["seconds", "time", "inflow", "outflow", "adjustment", "inside"])
            for row in data["timeline"]:
                writer.writerow(
                    [
                        round(row["seconds"], 3),
                        wall_time(data["started_at"], row["seconds"]),
                        row["inflow"],
                        row["outflow"],
                        row["adjustment"],
                        row["inside"],
                    ]
                )
            return output.getvalue()
        if kind in {"coverage", "adjustments"}:
            fields = (
                ["camera_id", "door_id", "kind", "start", "end"]
                if kind == "coverage"
                else ["seconds", "delta", "reason", "created_at", "id"]
            )
            writer.writerow(fields)
            for row in data[kind]:
                writer.writerow([csv_cell(row.get(k, "")) for k in fields])
            return output.getvalue()
        if kind != "events":
            raise ValueError("Unknown export.")
        writer.writerow(["seconds", "time", "door", "direction", "track_id", "camera_views"])
        names = {d["id"]: d["name"] for d in data["doors"]}
        for event in data["events"]:
            writer.writerow(
                [
                    round(event["seconds"], 3),
                    wall_time(data["started_at"], event["seconds"]),
                    csv_cell(names[event["door_id"]]),
                    event["direction"],
                    event["track_id"],
                    "|".join(event["cameras"]),
                ]
            )
        return output.getvalue()

    def report(self, session_id):
        data = self.get(session_id)
        from traftrac.site_report import render_report

        return render_report(data)
