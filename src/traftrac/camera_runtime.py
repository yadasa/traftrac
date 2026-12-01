"""One fair inference worker; independent latest-frame capture for every camera."""

from __future__ import annotations

import queue
import threading
import time
import uuid
from collections import deque
from concurrent.futures import Future
from dataclasses import replace

import numpy as np

from traftrac.capture import CameraReader
from traftrac.counting import EntranceCounter
from traftrac.fusion import DoorFusion, ViewFrame, align_views
from traftrac.site_config import ConfigFile
from traftrac.site_storage import SiteStore


class CameraManager:
    def __init__(self, root, media, detector_factory=None, reader_factory=CameraReader):
        self.root, self.media = root, media
        self.detector_factory, self.reader_factory = detector_factory, reader_factory
        self.config_file = ConfigFile(root)
        self.config = self.config_file.load()
        self.store = SiteStore(root / "traftrac.db")
        self.lock = threading.RLock()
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
        self.last_session = None
        self._reset_count_state()

    def _reset_count_state(self):
        self.views = {}
        self.counters, self.fusers, self.frames = {}, {}, {}
        self.history = {}
        self.processed, self.last_inference, self.rates = {}, {}, {}
        self.entered = self.exited = 0
        self.door_counts = {
            d.id: {"id": d.id, "name": d.name, "inflow": 0, "outflow": 0} for d in self.config.doors
        }
        self.events = []
        self.timeline = [{"seconds": 0, "inflow": 0, "outflow": 0, "inside": 0}]
        for door in self.config.doors:
            cameras = [c for c in self.config.cameras if c.enabled and c.door_id == door.id]
            if door.mode == "fused" and cameras and all(c.floor_points for c in cameras):
                self.fusers[door.id] = DoorFusion(
                    door, cameras, self.config.tracking, self.config.target_fps
                )

    def save_config(self, config):
        with self.lock:
            if self.count:
                raise ValueError("Stop the count before changing camera configuration.")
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

    def start_count(self, name="Count", initial=0):
        self.config.validate_counting()
        return self._command("start", name, initial)

    def finish_count(self):
        return self._command("finish") if self.count else self.last_session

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

    def _start_count(self, name, initial):
        with self.lock:
            if self.count:
                raise ValueError("A count is already running.")
        if not any(r.latest() is not None for r in self.readers.values()):
            raise ValueError("No camera has connected.")
        # Recording tests restart together; cameras keep their live streams.
        recordings = [c for c in self.config.cameras if c.enabled and c.kind == "recording"]
        for camera in recordings:
            self.readers[camera.id].stop_event.set()
        for camera in recordings:
            self.readers[camera.id].stop()
        started = time.monotonic()
        for camera in recordings:
            reader = self.reader_factory(camera, self.media, origin=started)
            self.readers[camera.id] = reader
            reader.start()
        with self.lock:
            self._reset_count_state()
            session_id = self.store.create(name, initial, self.config)
            self.count = {"id": session_id, "name": name, "initial": initial, "started": started}
            self.timeline[0]["inside"] = initial
            return session_id

    def _finish(self, status="complete"):
        with self.lock:
            if not self.count:
                return self.last_session
            seconds = max(0, time.monotonic() - self.count["started"])
            session_id = self.count["id"]
            self.store.finish(session_id, seconds, status)
            self.timeline.append(
                {
                    "seconds": seconds,
                    "inflow": self.entered,
                    "outflow": self.exited,
                    "inside": self.count["initial"] + self.entered - self.exited,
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
                line_end=camera.line_end,
                reverse=camera.reverse,
                initial_inside=0,
            )
            counter = EntranceCounter(settings, width, height, self.config.target_fps)
            self.counters[camera.id] = counter
        elif counter.height != height or self.views[camera.id]["width"] != width:
            raise ValueError("Camera resolution changed. Restart cameras.")
        before = time.monotonic()
        if camera.crop:
            x1, y1, x2, y2 = (np.asarray(camera.crop) * [width, height, width, height]).astype(int)
            detections = detector.detect(image[y1:y2, x1:x2])
            detections.xyxy += np.array([x1, y1, x1, y1])
        else:
            detections = detector.detect(image)
        tracked, local_events = counter.update(detections, packet.sequence, packet.timestamp, image)
        scale = [width, height, width, height]
        boxes = [
            {
                "id": int(identity),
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
        if count is None or packet.timestamp < count["started"]:
            return
        door = next(d for d in self.config.doors if d.id == camera.door_id)
        seconds = max(0, packet.timestamp - count["started"])
        events = []
        if door.mode == "fused":
            cameras = [c for c in self.config.cameras if c.enabled and c.door_id == door.id]
            reference, views = align_views(
                {c.id: self.history.get(c.id, []) for c in cameras},
                now,
                {c.id: c.latency_ms for c in cameras},
                door.max_skew,
            )
            if reference < count["started"]:
                return
            seconds = max(0, reference - count["started"])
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
                entered = exited = 0
                self.timeline = [
                    {"seconds": 0, "inflow": 0, "outflow": 0, "inside": count["initial"]}
                ]
                for event in self.events:
                    entered += event["direction"] == "in"
                    exited += event["direction"] == "out"
                    self.timeline.append(
                        {
                            "seconds": event["seconds"],
                            "inflow": entered,
                            "outflow": exited,
                            "inside": count["initial"] + entered - exited,
                        }
                    )
        if batch or now - self._last_commit > 0.5:
            self.store.append(count["id"], batch, max(0, now - count["started"]))
            self._last_commit = now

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
            self.ready = True
            cameras = [c for c in self.config.cameras if c.enabled]
            cursor = 0
            self._last_commit = 0
            while not self.stop_event.is_set():
                while not self.commands.empty():
                    name, args, future = self.commands.get_nowait()
                    try:
                        result = self._start_count(*args) if name == "start" else self._finish()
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
                if not worked:
                    self.stop_event.wait(0.005)
        except Exception:
            self.error = "Camera processing failed. Stop cameras and check their configuration."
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
                    aliases = {alias: t.id for t in fuser.tracks.values() for alias in t.aliases}
                    view["boxes"] = [
                        {**b, "global_id": aliases.get((camera.id, b["id"]))}
                        for b in view.get("boxes", [])
                    ]
                age = now - view.get("timestamp", now)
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
            )
            return {
                "server_time": now,
                "running": self.running,
                "ready": self.ready,
                "error": self.error,
                "provider": self.provider,
                "counting": bool(count),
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
            }
