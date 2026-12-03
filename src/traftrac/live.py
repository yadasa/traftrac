"""The same counting engine for browser video and USB-camera frames.

Capture/display never waits for inference. The browser sends one frame at a time,
using video presentation time for files and a monotonic clock for cameras.
"""

from __future__ import annotations

import math
import struct
import time
from pathlib import Path

import cv2
import numpy as np

from traftrac.config import CountingConfig
from traftrac.counting import EntranceCounter, door_region
from traftrac.storage import Store

HEADER = struct.Struct("<dI")
MAX_FRAME_BYTES = 2_000_000


def decode_packet(packet: bytes, width: int, height: int):
    if not HEADER.size < len(packet) <= MAX_FRAME_BYTES:
        raise ValueError("The video frame could not be read.")
    seconds, frame_index = HEADER.unpack_from(packet)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("The video clock is invalid.")
    frame = cv2.imdecode(
        np.frombuffer(packet, dtype=np.uint8, offset=HEADER.size), cv2.IMREAD_COLOR
    )
    if frame is None or frame.shape[:2] != (height, width):
        raise ValueError("The camera frame size changed. Start a new count.")
    return seconds, frame_index, frame


class LiveCount:
    def __init__(
        self,
        config: CountingConfig,
        detector,
        store: Store,
        name: str,
        width: int,
        height: int,
        fps: float,
        source_name: str,
    ):
        if not 64 <= width <= 1280 or not 64 <= height <= 1280:
            raise ValueError("Choose a camera resolution between 64 and 1280 pixels.")
        if not math.isfinite(fps) or not 1 <= fps <= 60:
            raise ValueError("Choose a tracking rate between 1 and 60 fps.")
        self.config, self.detector, self.store = config, detector, store
        self.width, self.height = width, height
        self.counter = EntranceCounter(config, width, height, fps)
        self.session_id = store.create(name[:150] or "At the doors", source_name[:200], config)
        self.entered = self.exited = 0
        self.last_seconds = -1.0
        self.last_frame = -1
        self.last_commit = 0.0
        self.rate = 0.0
        self.finished = False

    def process(self, seconds: float, frame_index: int, frame):
        if seconds <= self.last_seconds or frame_index <= self.last_frame:
            raise ValueError("Playback moved backwards. Finish this count and start a new one.")
        before = time.perf_counter()
        if self.config.door_box:
            h, w = frame.shape[:2]
            x, y, r, b = (np.array(door_region(self.config.door_box)) * [w, h, w, h]).astype(int)
            detections = self.detector.detect(frame[y:b, x:r])
            detections.xyxy = (detections.xyxy + [x, y, x, y]) * (
                [self.width / w, self.height / h] * 2
            )
            self.counter.visible_bottom = b / h
            if (w, h) != (self.width, self.height):
                frame = cv2.resize(frame, (self.width, self.height))
        else:
            detections = self.detector.detect(frame)
        tracked, events = self.counter.update(detections, frame_index, seconds, frame)
        elapsed = time.perf_counter() - before
        self.rate = 1 / max(0.001, elapsed)
        self.entered += sum(e.direction == "in" for e in events)
        self.exited += sum(e.direction == "out" for e in events)
        self.last_seconds, self.last_frame = seconds, frame_index
        if events or time.monotonic() - self.last_commit > 0.5:
            self.store.append(self.session_id, events, seconds)
            self.last_commit = time.monotonic()
        scale = np.array([self.width, self.height, self.width, self.height])
        boxes = [
            {"id": int(track_id), "box": (box / scale).round(5).tolist()}
            for track_id, box in zip(tracked.tracker_id, tracked.xyxy)
        ]
        return {
            "type": "frame",
            "seconds": seconds,
            "frame": frame_index,
            "boxes": boxes,
            "inflow": self.entered,
            "outflow": self.exited,
            "inside": self.config.initial_inside + self.entered - self.exited,
            "inference_ms": round(elapsed * 1000, 1),
            "events": [{"seconds": e.seconds, "direction": e.direction} for e in events],
        }

    def finish(self, status: str = "complete", error: str | None = None):
        if not self.finished:
            self.store.finish(self.session_id, max(0, self.last_seconds), status, error)
            self.finished = True


def session_folder(root: Path, session_id: str) -> Path:
    directory = root / "sessions" / session_id
    directory.mkdir(parents=True, exist_ok=True)
    return directory
