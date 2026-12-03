"""One fair inference worker; independent latest-frame capture for every camera."""

from __future__ import annotations

import queue
import threading
import time
import uuid
from collections import deque
from concurrent.futures import Future
from dataclasses import replace
from datetime import UTC, datetime

import numpy as np

from traftrac.analytics import flow_timeline
from traftrac.capture import CameraReader
from traftrac.counting import EntranceCounter, door_region
from traftrac.fusion import DoorFusion, ViewFrame, align_views
from traftrac.journal import SessionJournal
from traftrac.site_config import ConfigFile
from traftrac.site_storage import SiteStore, needs_check


class CameraManager:
    def __init__(self, root, media, detector_factory=None, reader_factory=CameraReader):
        self.root, self.media = root, media
        self.detector_factory, self.reader_factory = detector_factory, reader_factory
        self.config_file = ConfigFile(root)
        self.config = self.config_file.load()
        self.store = SiteStore(root / "traftrac.db")
        self.lock = threading.RLock()
        self.config_guard = threading.Lock()
        self.preparing = False
        self.commands = queue.Queue()
        self.stop_event = threading.Event()
        self.thread = None
        self.running = self.ready = False
        self.error = ""
        self.provider = ""
        self.readers = {}
        self.views = {}
        self.processed = {}
        self.last_inference = {}
        self.rates = {}
        self.counters = {}
        self.fusers = {}
        self.frames = {}
        self.history = {}
        self.count = None
        self.resume = None
        self.last_session = None
        self.clips = None
        self.journal = None
        self._reset_count_state()

    def _reset_count_state(self):
        if self.journal and self.journal.finished.is_set():
            self.journal = None
        self.views = {}
        self.counters, self.fusers, self.frames = {}, {}, {}
        self.history = {}
        self.processed, self.last_inference, self.rates = {}, {}, {}
        self.entered = self.exited = 0
        self.door_counts = {
            d.id: {"id": d.id, "name": d.name, "inflow": 0, "outflow": 0} for d in self.config.doors
        }
        self.events = []
        self.adjustments = []
        self.last_session = None
        self.meta = {}
        self.coverage = {}
        self.open_coverage = {}
        self.timeline = [{"seconds": 0, "inflow": 0, "outflow": 0, "inside": 0}]
        for door in self.config.doors:
            cameras = [c for c in self.config.cameras if c.enabled and c.door_id == door.id]
            if door.mode == "fused" and cameras and all(c.floor_points for c in cameras):
                self.fusers[door.id] = DoorFusion(
                    door, cameras, self.config.tracking, self.config.target_fps
                )

    def save_config(self, config):
        if not self.config_guard.acquire(blocking=False):
            raise ValueError("A camera change is in progress. Try again shortly.")
        try:
            return self._save_config(config)
        finally:
            self.config_guard.release()

    def _save_config(self, config):
        with self.lock:
            if self.preparing:
                raise ValueError("Wait for the count to start.")
            if self.count:
                raise ValueError("Stop the count before changing camera configuration.")
            if self.journal and not self.journal.finished.is_set():
                raise ValueError("Wait for the count to finish saving.")
            restart = self.running
        if restart:
            self.stop()
        with self.lock:
            # A blank password from the public form preserves an existing secret.
            old = {c.id: c for c in self.config.cameras}
            for camera in config.cameras:
                previous = old.get(camera.id)
                if (
                    previous
                    and camera.url == previous.url
                    and not camera.username
                    and not camera.password
                ):
                    camera.username, camera.password = previous.username, previous.password
            self.config_file.save(config)
            self.config = config
            self._reset_count_state()
        if restart:
            self.start()

    def start(self):
        with self.lock:
            if self.journal and not self.journal.finished.is_set():
                raise ValueError("Wait for the count to finish saving.")
            if self.running or (self.thread and self.thread.is_alive()):
                raise ValueError("Cameras are already running or stopping.")
            enabled = [c for c in self.config.cameras if c.enabled]
            if not enabled:
                raise ValueError("Add and enable a camera.")
            self.error = ""
            self.ready = False
            self.running = True
            self.stop_event.clear()
            self.commands = queue.Queue()
            self._reset_count_state()
            origin = time.monotonic()
            self.readers = {
                c.id: self.reader_factory(c, self.media, origin=origin) for c in enabled
            }
            self.views = {}
            for reader in self.readers.values():
                reader.start()
            self.thread = threading.Thread(target=self._run, name="traftrac-cameras", daemon=True)
            self.thread.start()

    def _command(self, name, *args):
        if not self.running or not self.ready:
            raise ValueError("Wait for cameras and model to finish connecting.")
        future = Future()
        self.commands.put((name, args, future))
        return future.result(timeout=15)

    def start_count(self, name="Count", initial=0, test=False, scheduled_at=None):
        if not self.config_guard.acquire(blocking=False):
            raise ValueError("A camera change is in progress. Try again shortly.")
        try:
            self.config.validate_counting()
            return self._command("start", name, initial, test, scheduled_at)
        finally:
            self.config_guard.release()

    def finish_count(self):
        recordings = all(c.kind == "recording" for c in self.config.cameras if c.enabled)
        return (
            self._command("finish", "stopped" if recordings else "complete")
            if self.count
            else self.last_session
        )

    def adjust(self, delta, reason, operation_id, headcount=None, session_id=None):
        return self._command("adjust", delta, reason, operation_id, headcount, session_id)

    def _adjust(self, delta, reason, operation_id, headcount=None, session_id=None):
        with self.lock:
            if not self.count:
                raise ValueError("Start a count before adding a correction.")
            seconds = max(0, time.monotonic() - self.count["started"])
            if headcount is not None:
                if session_id != self.count["id"]:
                    raise ValueError("This service changed. Reopen the correction.")
                if not any(a["id"] == operation_id for a in self.adjustments) and (
                    type(delta) is not int or self.timeline[-1]["inside"] + delta != headcount
                ):
                    raise ValueError("Count changed. Reopen the correction and check again.")
            row = self.store.adjust(
                self.count["id"], seconds, delta, reason, operation_id, headcount
            )
            if not any(a["id"] == row["id"] for a in self.adjustments):
                self.adjustments.append(row)
            self.timeline = flow_timeline(
                self.count["initial"], self.events, self.adjustments, seconds
            )
            return row

    def _coverage(self, now):
        if not self.count:
            return
        seconds = now - self.count["started"]
        for camera in self.config.cameras:
            if not camera.enabled:
                continue
            reader = self.readers[camera.id]
            view = self.views.get(camera.id, {})
            age = now - view.get("timestamp", self.count["started"]) - camera.latency_ms / 1000
            fuser = self.fusers.get(camera.door_id)
            kind = fuser.issues.get(camera.id, "") if fuser else ""
            if seconds < 2 and (camera.kind == "recording" or reader.status == "online"):
                continue
            if reader.status not in {"online", "ended"}:
                kind = "offline"
            elif reader.status != "ended" and age > 1.5:
                kind = "stale"
            elif reader.status == "online" and 0 < view.get("tracking_fps", 0) < 5:
                kind = "slow"
            previous = self.open_coverage.get(camera.id)
            if previous and previous[0] == kind:
                continue
            if previous:
                self.journal.coverage("coverage_end", previous[1], seconds)
                self.coverage[previous[1]]["end"] = seconds
                del self.open_coverage[camera.id]
            if kind:
                identity = uuid.uuid4().hex
                self.journal.coverage(
                    "coverage_start",
                    self.count["id"],
                    camera.id,
                    camera.door_id,
                    kind,
                    seconds,
                    identity,
                )
                self.coverage[identity] = dict(
                    id=identity,
                    door_id=camera.door_id,
                    camera_id=camera.id,
                    kind=kind,
                    start=seconds,
                    end=None,
                )
                self.open_coverage[camera.id] = (kind, identity)

    def stop(self):
        if self.count and self.ready:
            self.finish_count()
        self.stop_event.set()
        for reader in list(self.readers.values()):
            reader.stop_event.set()
        if self.thread:
            self.thread.join(timeout=7)
        if self.thread and self.thread.is_alive():
            raise ValueError("Cameras are stopping. Try again shortly.")
        if self.journal:
            self.journal.wait()

    def _start_count(self, name, initial, test=False, scheduled_at=None):
        self.preparing = True
        try:
            return self._create_count(name, initial, test, scheduled_at)
        finally:
            self.preparing = False

    def _create_count(self, name, initial, test=False, scheduled_at=None):
        with self.lock:
            if self.count:
                raise ValueError("A count is already running.")
            if self.journal and not self.journal.finished.is_set():
                raise ValueError("Wait for the previous count to finish saving.")
        if not any(r.latest() is not None for r in self.readers.values()):
            raise ValueError("No camera has connected.")
        # Recording tests restart together; cameras keep their live streams.
        recordings = [c for c in self.config.cameras if c.enabled and c.kind == "recording"]
        for camera in recordings:
            self.readers[camera.id].stop_event.set()
        for camera in recordings:
            self.readers[camera.id].stop()
        if self.clips:
            self.clips.begin()
        session_id = self.store.create(
            name,
            initial,
            self.config,
            test=test,
            scheduled_at=scheduled_at,
            review_clips=bool(self.clips and self.clips.enabled),
        )
        started = time.monotonic()
        for camera in recordings:
            reader = self.reader_factory(camera, self.media, origin=started)
            self.readers[camera.id] = reader
            reader.start()
        with self.lock:
            self._reset_count_state()
            self.journal = SessionJournal(self.store, session_id)
            self.count = {"id": session_id, "name": name, "initial": initial, "started": started}
            self.timeline[0]["inside"] = initial
            self.meta = {
                "started_at": datetime.now(UTC).isoformat(),
                "is_test": bool(test or recordings),
                "scheduled_at": scheduled_at,
            }
            return session_id

    def _finish(self, status="complete"):
        with self.lock:
            if not self.count:
                return self.last_session
            seconds = max(0, time.monotonic() - self.count["started"])
            session_id = self.count["id"]
            if self.clips:
                self.clips.finish(self.readers)
            for gap in self.coverage.values():
                if gap["end"] is None:
                    gap["end"] = seconds
            self.journal.finish(seconds, status)
            self.timeline.append(
                {
                    "seconds": seconds,
                    "inflow": self.entered,
                    "outflow": self.exited,
                    "inside": self.timeline[-1]["inside"],
                    "adjustment": sum(a["delta"] for a in self.adjustments),
                }
            )
            self.last_session = session_id
            self.count = None
            return session_id

    def _process(self, camera, packet, detector):
        image = packet.image
        height, width = image.shape[:2]
        counter = self.counters.get(camera.id)
        if counter is None:
            settings = replace(
                self.config.tracking,
                line_start=camera.line_start,
                door_box=camera.door_box,
                line_end=camera.line_end,
                reverse=camera.reverse,
                initial_inside=0,
            )
            counter = EntranceCounter(settings, width, height, self.config.target_fps)
            counter.visible_bottom = camera.crop[3] if camera.crop else 1.0
            self.counters[camera.id] = counter
        elif counter.height != height or self.views[camera.id]["width"] != width:
            raise ValueError("Camera resolution changed. Restart cameras.")
        before = time.monotonic()
        region = camera.crop
        if not region and camera.door_box and camera.door_id not in self.fusers:
            region = door_region(camera.door_box)
        if region:
            x1, y1, x2, y2 = (np.asarray(region) * [width, height, width, height]).astype(int)
            counter.visible_bottom = y2 / height
            detections = detector.detect(image[y1:y2, x1:x2])
            detections.xyxy += np.array([x1, y1, x1, y1])
        else:
            detections = detector.detect(image)
        tracked, local_events = counter.update(detections, packet.sequence, packet.timestamp, image)
        scale = [width, height, width, height]
        boxes = [
            {
                "id": int(identity),
                "clipped": bool(box[3] / height >= counter.visible_bottom - 0.003),
                "box": (box / scale).round(5).tolist(),
                "confidence": round(float(confidence), 3),
            }
            for identity, box, confidence in zip(
                tracked.tracker_id, tracked.xyxy, tracked.confidence
            )
        ]
        now = time.monotonic()
        rate = self.rates.setdefault(camera.id, deque())
        rate.append(now)
        while rate and now - rate[0] > 2:
            rate.popleft()
        fps = (len(rate) - 1) / max(0.001, rate[-1] - rate[0]) if len(rate) > 1 else 0
        self.frames[camera.id] = ViewFrame(camera.id, packet.sequence, packet.timestamp, boxes)
        self.history.setdefault(camera.id, deque(maxlen=256)).append(self.frames[camera.id])
        with self.lock:
            self.views[camera.id] = {
                "sequence": packet.sequence,
                "timestamp": packet.timestamp,
                "boxes": boxes,
                "tracking_fps": round(fps, 1),
                "inference_ms": round((now - before) * 1000, 1),
                "width": width,
                "height": height,
            }
            count = self.count
        if count and packet.timestamp < count["started"]:
            return
        door = next(d for d in self.config.doors if d.id == camera.door_id)
        seconds = max(0, packet.timestamp - count["started"]) if count else 0
        events = []
        if door.mode == "fused":
            cameras = [c for c in self.config.cameras if c.enabled and c.door_id == door.id]
            reference, views = align_views(
                {c.id: self.history.get(c.id, []) for c in cameras},
                now,
                {c.id: c.latency_ms for c in cameras},
                door.max_skew,
            )
            if count and reference < count["started"]:
                return
            seconds = max(0, reference - count["started"]) if count else 0
            with self.lock:
                events = self.fusers[door.id].update(views, reference)
        else:
            primary = door.primary_camera or next(
                c.id for c in self.config.cameras if c.enabled and c.door_id == door.id
            )
            if camera.id == primary:
                events = [
                    {
                        "track_id": event.track_id,
                        "direction": event.direction,
                        "cameras": [camera.id],
                    }
                    for event in local_events
                ]
        if not count:
            return
        batch = [
            {**event, "id": uuid.uuid4().hex, "door_id": door.id, "seconds": seconds}
            for event in events
        ]
        with self.lock:
            for event in batch:
                incoming = event["direction"] == "in"
                self.entered += incoming
                self.exited += not incoming
                self.door_counts[door.id]["inflow" if incoming else "outflow"] += 1
                self.events.append(event)
            if batch:
                self.events.sort(key=lambda event: (event["seconds"], event["id"]))
                self.timeline = flow_timeline(count["initial"], self.events, self.adjustments)
        if batch or now - self._last_commit > 0.5:
            self.journal.submit(batch, max(0, now - count["started"]))
            self._last_commit = now
        if self.clips:
            for event in batch:
                self.clips.add(
                    count["id"],
                    event,
                    count["started"] + event["seconds"],
                    camera_ids=[
                        c.id for c in self.config.cameras if c.enabled and c.door_id == door.id
                    ],
                )

    def recover(self):
        self.resume = self.store.recoverable(self.config)
        if self.resume:
            self.start()

    def _restore(self, data):
        with self.lock:
            sid = data["id"]
            seconds = max(
                data["duration"],
                (datetime.now(UTC) - datetime.fromisoformat(data["started_at"])).total_seconds(),
            )
            for gap in data["coverage"]:
                if gap["end"] is None:
                    self.store.coverage_end(gap["id"], seconds)
                    gap["end"] = seconds
                self.coverage[gap["id"]] = gap
            for c in self.config.cameras:
                if c.enabled:
                    key = self.store.coverage_start(
                        sid, c.id, c.door_id, "restart", data["duration"]
                    )
                    self.coverage[key] = dict(
                        id=key,
                        camera_id=c.id,
                        door_id=c.door_id,
                        kind="restart",
                        start=data["duration"],
                        end=None,
                    )
                    self.open_coverage[c.id] = ("restart", key)
            if self.clips:
                self.clips.begin()
            self.events = data["events"]
            self.adjustments = data["adjustments"]
            self.timeline = data["timeline"]
            self.door_counts = {d["id"]: d for d in data["doors"]}
            self.entered, self.exited = data["inflow"], data["outflow"]
            self.journal = SessionJournal(self.store, sid)
            self.meta = {k: data[k] for k in ("started_at", "scheduled_at", "is_test")}
            self.count = dict(
                id=sid,
                name=data["name"],
                initial=data["initial_inside"],
                started=time.monotonic() - seconds,
            )
            self.resume = None

    def _run(self):
        try:
            from traftrac.detector import prepare_detector

            detector = (
                self.detector_factory(
                    self.config.tracking, self.root / "models", self.config.device
                )
                if self.detector_factory
                else prepare_detector(
                    self.config.tracking, self.root / "models", self.config.device
                )
            )
            if hasattr(detector, "warmup"):
                detector.warmup()
            self.provider = getattr(detector, "provider", "CPUExecutionProvider")
            if self.resume:
                self._restore(self.resume)
            self.ready = True
            cameras = [c for c in self.config.cameras if c.enabled]
            cursor = 0
            self._last_commit = 0
            last_health = 0
            while not self.stop_event.is_set():
                if self.journal and self.journal.error:
                    raise ValueError(self.journal.error)
                while not self.commands.empty():
                    name, args, future = self.commands.get_nowait()
                    try:
                        result = {
                            "start": self._start_count,
                            "finish": self._finish,
                            "adjust": self._adjust,
                        }[name](*args)
                        future.set_result(result)
                    except Exception as exc:
                        future.set_exception(exc)
                worked = False
                for offset in range(len(cameras)):
                    index = (cursor + offset) % len(cameras)
                    camera = cameras[index]
                    packet = self.readers[camera.id].latest()
                    now = time.monotonic()
                    if packet is None or packet.sequence <= self.processed.get(camera.id, -1):
                        continue
                    if now - self.last_inference.get(camera.id, 0) < 1 / self.config.target_fps:
                        continue
                    self._process(camera, packet, detector)
                    self.processed[camera.id] = packet.sequence
                    self.last_inference[camera.id] = now
                    cursor = (index + 1) % len(cameras)
                    worked = True
                    break
                if (
                    self.count
                    and all(c.kind == "recording" for c in cameras)
                    and all(
                        self.readers[c.id].status == "ended"
                        and self.processed.get(c.id, -1) == self.readers[c.id].sequence
                        for c in cameras
                    )
                ):
                    self._finish()
                now = time.monotonic()
                if self.clips:
                    self.clips.tick(now, self.readers)
                if now - last_health > 0.5:
                    with self.lock:
                        self._coverage(now)
                    last_health = now
                if not worked:
                    self.stop_event.wait(0.005)
        except Exception:
            self.error = (
                self.journal.error
                if self.journal and self.journal.error
                else "Camera processing failed. Stop cameras and check their configuration."
            )
            self._finish("interrupted")
        finally:
            self._finish("interrupted")
            for reader in self.readers.values():
                reader.stop_event.set()
            for reader in self.readers.values():
                reader.stop()
            self.ready = self.running = False
            while not self.commands.empty():
                _, _, future = self.commands.get_nowait()
                future.set_exception(ValueError("Camera service stopped."))

    def snapshot(self):
        now = time.monotonic()
        with self.lock:
            count = dict(self.count) if self.count else None
            views = []
            for camera in self.config.cameras:
                reader = self.readers.get(camera.id)
                view = dict(self.views.get(camera.id, {}))
                fuser = self.fusers.get(camera.door_id)
                if fuser:
                    view["gate"] = fuser.lines.get(camera.id)
                    view["issue"] = fuser.issues.get(camera.id)
                    aliases = {alias: t.id for t in fuser.tracks.values() for alias in t.aliases}
                    view["boxes"] = [
                        {**b, "global_id": aliases.get((camera.id, b["id"]))}
                        for b in view.get("boxes", [])
                    ]
                age = now - view.get("timestamp", now) - camera.latency_ms / 1000
                if not reader or reader.status != "online" or age > 0.7:
                    view["boxes"] = []
                views.append(
                    {
                        "id": camera.id,
                        "name": camera.name,
                        "door_id": camera.door_id,
                        "status": reader.status if reader else "stopped",
                        "error": reader.error if reader else "",
                        "source_fps": reader.fps if reader else 0,
                        "capture_fps": getattr(reader, "capture_fps", 0) if reader else 0,
                        "age_ms": round(max(0, age) * 1000),
                        **view,
                    }
                )
            seconds = now - count["started"] if count else self.timeline[-1]["seconds"]
            inside = (
                (count["initial"] if count else self.timeline[0]["inside"])
                + self.entered
                - self.exited
                + sum(a["delta"] for a in self.adjustments)
            )
            return {
                "server_time": now,
                **self.meta,
                "coverage": [dict(g) for g in self.coverage.values()],
                "needs_check": needs_check(self.coverage.values(), self.adjustments),
                "running": self.running,
                "ready": self.ready,
                "error": self.error,
                "saving": bool(not count and self.journal and not self.journal.finished.is_set()),
                "preparing": self.preparing,
                "configuring": self.config_guard.locked() and not self.count,
                "pending_events": self.journal.pending_events if self.journal else 0,
                "storage_delay_ms": round((now - self.journal.pending_since) * 1000)
                if self.journal and self.journal.pending_since
                else 0,
                "storage_error": self.journal.error if self.journal else "",
                "provider": self.provider,
                "counting": bool(count),
                "name": count["name"] if count else None,
                "initial_inside": count["initial"] if count else self.timeline[0]["inside"],
                "adjustment": sum(a["delta"] for a in self.adjustments),
                "adjustments": list(self.adjustments),
                "review_clips": bool(self.clips and self.clips.enabled),
                "clip_error": self.clips.error if self.clips else "",
                "session_id": count["id"] if count else self.last_session,
                "seconds": max(0, seconds),
                "inside": inside,
                "inflow": self.entered,
                "outflow": self.exited,
                "peak": max(r["inside"] for r in self.timeline),
                "doors": list(self.door_counts.values()),
                "cameras": views,
                "events": self.events[-100:],
                "timeline": list(self.timeline),
                "floor_tracks": {
                    key: f.last_rows
                    if now - f.last_time
                    <= 0.7
                    + max(
                        (c.latency_ms / 1000 for c in self.config.cameras if c.door_id == key),
                        default=0,
                    )
                    else []
                    for key, f in self.fusers.items()
                },
                "floor_observations": {
                    key: f.last_observations
                    if now - f.last_time
                    <= 0.7
                    + max(
                        (c.latency_ms / 1000 for c in self.config.cameras if c.door_id == key),
                        default=0,
                    )
                    else []
                    for key, f in self.fusers.items()
                },
                "alignment_spread": {key: f.spread for key, f in self.fusers.items()},
            }
