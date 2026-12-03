"""Optional short review clips, with bounded queues and a hard storage ceiling."""

from __future__ import annotations

import json
import queue
import re
import threading
from fractions import Fraction


def clip_catalogue(root, session_id):
    if not re.fullmatch(r"[a-f0-9]{32}", session_id):
        raise ValueError("Count not found.")
    clips = []
    for path in (root / "clips" / session_id).glob("*/metadata.json"):
        try:
            clips.append(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            continue
    return clips


class ClipArchive:
    def __init__(self, root, settings):
        self.root, self.settings = root, settings
        self.jobs = queue.Queue(maxsize=4)
        self.pending = {}
        self.enabled = False
        self.error = ""
        self.dropped = 0
        self.used = 0
        self.disk_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.worker = threading.Thread(target=self._write_loop, name="review-clips", daemon=True)
        self.worker.start()

    def begin(self):
        self.pending = {}
        self.enabled = self.settings.get()["clips"]
        self.error = ""
        if self.enabled:
            with self.disk_lock:
                self.used = sum(p.stat().st_size for p in (self.root / "clips").glob("**/*.mp4"))

    def add(self, session_id, event, timestamp, *, camera_ids=None):
        if not self.enabled:
            return
        if len(self.pending) >= 32:
            self.dropped += 1
            return
        self.pending[event["id"]] = {
            "session": session_id,
            "event": event,
            "camera_ids": tuple(
                dict.fromkeys(camera_ids if camera_ids is not None else event["cameras"])
            ),
            "timestamp": timestamp,
            "end": timestamp + 2,
        }

    def tick(self, now, readers, force=False):
        for identity, item in list(self.pending.items()):
            if not force and now < item["end"]:
                continue
            del self.pending[identity]
            item["frames"] = {
                camera: readers[camera].buffered(item["timestamp"] - 2, item["end"])
                if camera in readers
                else []
                for camera in item["camera_ids"]
            }
            try:
                self.jobs.put_nowait(item)
            except queue.Full:
                self.dropped += 1

    def finish(self, readers):
        self.tick(0, readers, force=True)
        self.enabled = False

    def close(self):
        self.stop_event.set()
        self.worker.join(timeout=5)

    def _write_loop(self):
        while not self.stop_event.is_set() or not self.jobs.empty():
            try:
                item = self.jobs.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                with self.disk_lock:
                    self._write(item)
            except Exception:
                self.error = "A review clip could not be saved. Counting is unaffected."
            finally:
                self.jobs.task_done()

    def _write(self, item):
        import av
        import cv2
        import numpy as np

        directory = self.root / "clips" / item["session"] / item["event"]["id"]
        directory.mkdir(parents=True, exist_ok=True)
        metadata = {
            "event_id": item["event"]["id"],
            "seconds": item["event"]["seconds"],
            "direction": item["event"]["direction"],
            "cameras": [],
        }
        limit = self.settings.get()["clip_limit_mb"] * 1024 * 1024
        for camera, frames in item["frames"].items():
            if len(frames) < 2 or self.used >= limit:
                metadata["cameras"].append({"id": camera, "status": "unavailable"})
                continue
            path = directory / f"{camera}.mp4"
            temporary = directory / f"{camera}.tmp.mp4"
            image = cv2.imdecode(np.frombuffer(frames[0][1], np.uint8), cv2.IMREAD_COLOR)
            height, width = image.shape[:2]
            width, height = width // 2 * 2, height // 2 * 2
            origin = frames[0][0]
            with av.open(str(temporary), "w") as output:
                stream = output.add_stream("libx264", rate=10)
                stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
                stream.options = {"preset": "ultrafast", "crf": "25", "threads": "1"}
                stream.time_base = Fraction(1, 1000)
                stream.codec_context.time_base = Fraction(1, 1000)
                timestamps = []
                for timestamp, jpeg in frames:
                    image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                    if image is None:
                        continue
                    image = cv2.resize(image, (width, height))
                    frame = av.VideoFrame.from_ndarray(image, format="bgr24")
                    frame.pts = round((timestamp - origin) * 1000)
                    timestamps.append(frame.pts / 1000)
                    frame.time_base = Fraction(1, 1000)
                    for packet in stream.encode(frame):
                        output.mux(packet)
                for packet in stream.encode():
                    output.mux(packet)
            size = temporary.stat().st_size
            if self.used + size > limit:
                temporary.unlink()
                metadata["cameras"].append({"id": camera, "status": "storage limit"})
                continue
            temporary.replace(path)
            self.used += size
            partial = origin > item["timestamp"] - 1.7 or frames[-1][0] < item["end"] - 0.3
            metadata["cameras"].append(
                {
                    "id": camera,
                    "status": "partial" if partial else "ready",
                    "file": path.name,
                    "start_offset": round(origin - item["timestamp"], 3),
                    "timestamps": timestamps,
                    "duration": round(frames[-1][0] - origin, 3),
                }
            )
        temporary = directory / "metadata.tmp"
        temporary.write_text(json.dumps(metadata), encoding="utf-8")
        temporary.replace(directory / "metadata.json")
