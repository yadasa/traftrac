"""Local service presets and a bounded export worker; no external delivery."""

from __future__ import annotations

import copy
import json
import re
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

DEFAULTS = {
    "presets": [],
    "clips": False,
    "clip_limit_mb": 1024,
    "exports": {"enabled": False, "time": "14:00", "days": [6], "hours": 24},
    "last_export_slot": "",
}


def valid_time(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("Choose a valid time.")


class LocalSettings:
    def __init__(self, root):
        self.path = root / "service-settings.json"
        self.lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULTS)
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))

    def get(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def update(self, values):
        with self.lock:
            draft = {**self.data, **values}
            schedule = draft["exports"]
            valid_time(schedule.get("time"))
            if not isinstance(schedule.get("enabled"), bool):
                raise ValueError("Invalid export setting.")
            if (
                not isinstance(schedule.get("days"), list)
                or not schedule["days"]
                or any(type(d) is not int or not 0 <= d <= 6 for d in schedule["days"])
            ):
                raise ValueError("Choose at least one day.")
            if type(schedule.get("hours")) is not int or not 1 <= schedule["hours"] <= 168:
                raise ValueError("Choose a report period of 1–168 hours.")
            if (
                not isinstance(draft["clips"], bool)
                or type(draft["clip_limit_mb"]) is not int
                or not 64 <= draft["clip_limit_mb"] <= 50000
            ):
                raise ValueError("Choose a clip limit of 64–50000 MB.")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(self.path)
            self.data = draft
            return self.get()

    def save_preset(self, payload, camera_ids):
        name = payload.get("name", "")
        if not isinstance(name, str):
            raise ValueError("Enter a service name.")
        name = name.strip()
        if not name or len(name) > 100:
            raise ValueError("Enter a service name of 1–100 characters.")
        baseline = payload.get("initial_inside", 0)
        selected = payload.get("cameras", [])
        if type(baseline) is not int or not 0 <= baseline <= 100000:
            raise ValueError("Enter a whole-number starting count.")
        if not isinstance(selected, list) or not selected or not set(selected).issubset(camera_ids):
            raise ValueError("Choose connected camera configurations for this service.")
        valid_time(payload.get("time", "09:00"))
        identity = payload.get("id") or uuid.uuid4().hex
        if not re.fullmatch(r"[a-f0-9]{32}", identity):
            raise ValueError("Invalid service identifier.")
        preset = {
            "id": identity,
            "name": name,
            "initial_inside": baseline,
            "cameras": list(dict.fromkeys(selected)),
            "time": payload.get("time", "09:00"),
        }
        with self.lock:
            presets = [p for p in self.data["presets"] if p["id"] != identity]
            if len(presets) >= 50:
                raise ValueError("The service preset limit is 50.")
            self.update({"presets": [*presets, preset]})
        return preset


def due_slot(settings, now):
    local = now.astimezone()
    schedule = settings["exports"]
    slot = f"{local.date().isoformat()}:{schedule['time']}"
    if (
        schedule["enabled"]
        and local.weekday() in schedule["days"]
        and local.strftime("%H:%M") >= schedule["time"]
        and settings.get("last_export_slot") != slot
    ):
        return slot
    return None


class ReportExports:
    def __init__(self, root, store, settings):
        self.root, self.store, self.settings = root, store, settings
        self.stop_event = threading.Event()
        self.worker = None
        self.lock = threading.Lock()
        self.error = ""

    def start(self):
        self.worker = threading.Thread(target=self._watch, name="report-schedule", daemon=True)
        self.worker.start()

    def stop(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join(timeout=5)

    def _watch(self):
        while not self.stop_event.is_set():
            data = self.settings.get()
            slot = due_slot(data, datetime.now(UTC))
            if slot and self.lock.acquire(blocking=False):
                try:
                    self.settings.update({"last_export_slot": slot})
                    self._export(uuid.uuid4().hex)
                except OSError:
                    self.error = "Report export failed. Check local storage."
                finally:
                    self.lock.release()
            self.stop_event.wait(15)

    def run_now(self):
        if not self.lock.acquire(blocking=False):
            raise ValueError("An export is already running.")
        identity = uuid.uuid4().hex

        def run():
            try:
                self._export(identity)
            except OSError:
                self.error = "Report export failed. Check local storage."
            finally:
                self.lock.release()

        threading.Thread(target=run, name="report-export", daemon=True).start()
        return identity

    def _export(self, identity):
        from traftrac.history import catalogue
        from traftrac.site_report import bundle

        directory = self.root / "exports" / identity
        directory.mkdir(parents=True, exist_ok=True)
        manifest = {
            "id": identity,
            "started_at": datetime.now(UTC).isoformat(),
            "status": "running",
            "files": [],
        }

        def write():
            temporary = directory / "manifest.tmp"
            temporary.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            temporary.replace(directory / "manifest.json")

        write()
        try:
            cutoff = datetime.now(UTC) - timedelta(hours=self.settings.get()["exports"]["hours"])
            for row in catalogue(self.root, self.store, kind="site"):
                if row.get("is_test"):
                    continue
                if self.stop_event.is_set():
                    manifest["status"] = "interrupted"
                    break
                if (
                    row["status"] == "counting"
                    or datetime.fromisoformat(row["started_at"]) < cutoff
                ):
                    continue
                filename = f"{row['id']}.zip"
                temporary = directory / f"{filename}.tmp"
                temporary.write_bytes(bundle(self.store, row["id"]))
                temporary.replace(directory / filename)
                manifest["files"].append({"name": row["name"], "file": filename})
            else:
                manifest["status"] = "complete"
        except Exception:
            manifest["status"], manifest["error"] = (
                "failed",
                "Report export failed. Check local storage.",
            )
        manifest["finished_at"] = datetime.now(UTC).isoformat()
        write()

    def list_runs(self):
        rows = []
        for path in (self.root / "exports").glob("*/manifest.json"):
            try:
                rows.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        if self.error:
            rows.append(
                {
                    "id": "",
                    "started_at": datetime.now(UTC).isoformat(),
                    "status": "failed",
                    "error": self.error,
                    "files": [],
                }
            )
        return sorted(rows, key=lambda r: r["started_at"], reverse=True)[:100]

    def file(self, identity, filename):
        if not re.fullmatch(r"[a-f0-9]{32}", identity) or not re.fullmatch(
            r"(?:[a-f0-9]{32}\.zip|manifest\.json)", filename
        ):
            raise ValueError("Export not found.")
        path = self.root / "exports" / identity / filename
        if not path.is_file():
            raise ValueError("Export not found.")
        return Path(path)
