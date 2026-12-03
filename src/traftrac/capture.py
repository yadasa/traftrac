"""Bounded local USB / RTSP / HTTP capture, with paced recording replay."""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from dataclasses import dataclass

import av
import cv2
import numpy as np

from traftrac.site_config import Camera


@dataclass
class CapturedFrame:
    sequence: int
    timestamp: float
    image: np.ndarray


class CameraReader:
    def __init__(self, camera: Camera, media, origin=None):
        self.camera, self.media = camera, media
        self.origin = origin or time.monotonic()
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.thread = None
        self.frame = None
        self.jpeg = None
        self.sequence = 0
        self.fps = 0.0
        self.capture_fps = 0.0
        self.arrivals = deque(maxlen=180)
        self.history = deque()
        self.history_bytes = 0
        self.status = "connecting"
        self.error = ""

    def start(self):
        self.thread = threading.Thread(
            target=self._run, name=f"camera-{self.camera.id}", daemon=True
        )
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=5)
        self.status = "stopped"
        self.error = ""
        with self.lock:
            self.frame = self.jpeg = None
            self.history.clear()
            self.history_bytes = 0

    def latest(self):
        with self.lock:
            return self.frame

    def preview(self):
        with self.lock:
            return self.sequence, self.jpeg

    def buffered(self, start, end):
        with self.lock:
            return [(t, jpeg) for t, jpeg in self.history if start <= t <= end]

    def frame_at(self, timestamp):
        with self.lock:
            if not self.history:
                return None
            frame = min(self.history, key=lambda item: abs(item[0] - timestamp))
            return frame if abs(frame[0] - timestamp) <= 0.35 else None

    def _publish(self, image, timestamp=None):
        if self.stop_event.is_set():
            return
        height, width = image.shape[:2]
        scale = min(1, 1280 / width, 720 / height)
        if scale < 1:
            image = cv2.resize(image, (round(width * scale), round(height * scale)))
        small = image
        if image.shape[1] > 960:
            small = cv2.resize(image, (960, round(image.shape[0] * 960 / image.shape[1])))
        ok, jpeg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 78])
        captured = (
            timestamp if timestamp is not None else time.monotonic()
        ) - self.camera.latency_ms / 1000
        with self.lock:
            arrival = time.monotonic()
            self.arrivals.append(arrival)
            while self.arrivals and arrival - self.arrivals[0] > 2:
                self.arrivals.popleft()
            self.capture_fps = (len(self.arrivals) - 1) / max(0.001, arrival - self.arrivals[0])
            self.sequence += 1
            self.frame = CapturedFrame(self.sequence, captured, image)
            self.jpeg = jpeg.tobytes() if ok else None
            if self.jpeg and (not self.history or captured - self.history[-1][0] >= 0.025):
                self.history.append((captured, self.jpeg))
                self.history_bytes += len(self.jpeg)
                while self.history and (
                    len(self.history) > 240
                    or self.history_bytes > 12 * 1024 * 1024
                    or captured - self.history[0][0] > 8
                ):
                    self.history_bytes -= len(self.history.popleft()[1])
        self.status, self.error = "online", ""

    def _usb(self):
        backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY
        device = self.camera.device
        if self.camera.device_path:
            from traftrac.discovery import usb_devices

            matches = [d for d in usb_devices() if d["path"] == self.camera.device_path]
            if not matches:
                raise OSError("Configured USB camera is not connected")
            device = matches[0]["index"]
        capture = cv2.VideoCapture(device, backend)
        try:
            if not capture.isOpened():
                raise OSError("Camera unavailable")
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            capture.set(cv2.CAP_PROP_FPS, 30)
            # DirectShow size/rate changes can silently restore YUY2 (10 fps
            # at 720p on USB 2 cameras). Select MJPEG after those changes.
            capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self.fps = capture.get(cv2.CAP_PROP_FPS) or 30
            while not self.stop_event.is_set():
                ok, image = capture.read()
                if not ok:
                    raise OSError("Camera disconnected")
                self._publish(image)
        finally:
            capture.release()

    def _video(self):
        recording = self.camera.kind == "recording"
        source = (
            str(self.media.browser_video(self.camera.media_id))
            if recording
            else self.camera.stream_url()
        )
        options = (
            {"rtsp_transport": "tcp", "fflags": "nobuffer", "flags": "low_delay"}
            if self.camera.url.startswith(("rtsp:", "rtsps:"))
            else {}
        )
        # Bound open/read timeouts so one offline camera cannot hold the service.
        with av.open(source, timeout=(3.0, 3.0), options=options) as container:
            stream = container.streams.video[0]
            self.fps = float(stream.average_rate or 30)
            first_pts = None
            for index, frame in enumerate(container.decode(video=0)):
                if self.stop_event.is_set():
                    return
                timestamp = None
                if recording:
                    pts = float(frame.time) if frame.time is not None else index / self.fps
                    if first_pts is None:
                        first_pts = pts
                    timestamp = self.origin + pts - first_pts
                    if self.stop_event.wait(max(0, timestamp - time.monotonic())):
                        return
                self._publish(frame.to_ndarray(format="bgr24"), timestamp)
        if recording:
            self.status = "ended"

    def _run(self):
        retry = 0.5
        while not self.stop_event.is_set():
            try:
                if self.camera.kind == "usb":
                    self._usb()
                else:
                    self._video()
                if self.camera.kind == "recording":
                    return
                raise OSError("Stream ended")
            except Exception:
                self.arrivals.clear()
                self.capture_fps = 0.0
                # libav errors may include credentials; expose only a generic state.
                self.status = "reconnecting"
                self.error = "Camera unavailable. Check the stream or close other camera apps."
                with self.lock:
                    self.frame = self.jpeg = None
                if self.camera.kind == "recording":
                    self.status = "error"
                    self.error = "Recording could not be opened."
                    return
                if self.stop_event.wait(retry):
                    return
                retry = min(10.0, retry * 2)
