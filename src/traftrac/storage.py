from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from traftrac.config import CountingConfig

if TYPE_CHECKING:
    from traftrac.counting import Crossing


class Store:
    """Each analysis has its own session. Reprocessing never adds to an earlier run."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, source_name TEXT NOT NULL,
                source_sha256 TEXT, config_json TEXT NOT NULL, initial_inside INTEGER NOT NULL,
                recorded_at TEXT, created_at TEXT NOT NULL,
                duration_seconds REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'processing', error TEXT
            );
            CREATE TABLE IF NOT EXISTS crossings (
                id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
                frame INTEGER NOT NULL, seconds REAL NOT NULL, track_id INTEGER NOT NULL,
                direction TEXT NOT NULL CHECK(direction IN ('in','out')),
                UNIQUE(session_id, frame, track_id, direction)
            );
            CREATE INDEX IF NOT EXISTS crossings_by_session ON crossings(session_id, seconds);
        """)

    def create(
        self,
        name: str,
        source_name: str,
        config: CountingConfig,
        source_sha256: str | None = None,
        recorded_at: str | None = None,
    ) -> str:
        session_id = uuid.uuid4().hex
        with self.connection:
            self.connection.execute(
                """INSERT INTO sessions
                (id,name,source_name,source_sha256,config_json,initial_inside,recorded_at,created_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (
                    session_id,
                    name,
                    source_name,
                    source_sha256,
                    json.dumps(config.to_dict()),
                    config.initial_inside,
                    recorded_at,
                    datetime.now(UTC).isoformat(),
                ),
            )
        return session_id

    def append(self, session_id: str, events: list[Crossing], elapsed: float):
        # Events and progress commit together, preserving counts if processing is interrupted.
        with self.connection:
            self.connection.executemany(
                """INSERT INTO crossings(session_id,frame,seconds,track_id,direction)
                VALUES (:session_id,:frame,:seconds,:track_id,:direction)""",
                [{"session_id": session_id, **asdict(event)} for event in events],
            )
            self.connection.execute(
                "UPDATE sessions SET duration_seconds=? WHERE id=?", (elapsed, session_id)
            )

    def finish(self, session_id: str, duration: float, status: str, error: str | None = None):
        with self.connection:
            self.connection.execute(
                "UPDATE sessions SET duration_seconds=?,status=?,error=? WHERE id=?",
                (duration, status, error, session_id),
            )

    def sessions(self) -> list[dict]:
        return [
            dict(row)
            for row in self.connection.execute("SELECT * FROM sessions ORDER BY created_at DESC")
        ]

    def session(self, session_id: str) -> dict:
        row = self.connection.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            raise ValueError("Session not found.")
        return dict(row)

    def events(self, session_id: str) -> list[dict]:
        return [
            dict(row)
            for row in self.connection.execute(
                "SELECT frame,seconds,track_id,direction FROM crossings "
                "WHERE session_id=? ORDER BY seconds,id",
                (session_id,),
            )
        ]

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
