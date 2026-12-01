from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import av
import cv2
import numpy as np

from traftrac.config import CountingConfig
from traftrac.counting import EntranceCounter
from traftrac.detector import file_sha256, prepare_detector
from traftrac.storage import Store
from traftrac.video import frame_seconds, inspect_video


def draw_gate(frame, config: CountingConfig):
    height, width = frame.shape[:2]
    a = tuple(round(v * s) for v, s in zip(config.line_start, (width, height)))
    b = tuple(round(v * s) for v, s in zip(config.line_end, (width, height)))
    color = (168, 184, 34)
    cv2.line(frame, a, b, color, 2, cv2.LINE_AA)
    for point, label in ((a, "A"), (b, "B")):
        cv2.circle(frame, point, 5, color, -1)
        cv2.putText(frame, label, (point[0] + 7, point[1] - 7), 0, 0.5, color, 1)
    mid = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = max(1, (dx * dx + dy * dy) ** 0.5)
    sign = -1 if config.reverse else 1
    # Supervision calls the negative-cross-product side 'in'.
    tip = (round(mid[0] + sign * dy / length * 40), round(mid[1] - sign * dx / length * 40))
    cv2.arrowedLine(frame, mid, tip, color, 2, tipLength=0.25)
    cv2.putText(frame, "IN", (tip[0] + 6, tip[1]), 0, 0.5, color, 1)
    return frame


def annotate(frame, tracked, config, entered, exited):
    image = draw_gate(frame.copy(), config)
    for box, track_id in zip(tracked.xyxy, tracked.tracker_id):
        x1, y1, x2, y2 = map(int, box)
        cv2.rectangle(image, (x1, y1), (x2, y2), (230, 200, 90), 1)
        cv2.putText(image, f"#{track_id}", (x1, max(15, y1 - 5)), 0, 0.5, (230, 200, 90), 1)
        cv2.circle(image, ((x1 + x2) // 2, y2), 3, (230, 200, 90), -1)
    cv2.rectangle(image, (0, 0), (min(image.shape[1], 690), 37), (24, 30, 39), -1)
    occupancy = config.initial_inside + entered - exited
    cv2.putText(
        image,
        f"IN {entered}   OUT {exited}   EST. INSIDE {occupancy}",
        (10, 25),
        0,
        0.6,
        (240, 244, 248),
        1,
        cv2.LINE_AA,
    )
    return image


class ReviewWriter:
    """Optional H.264 review video, sampled to keep output compact and browser-playable."""

    def __init__(self, path: Path, width: int, height: int, fps: float):
        self.container = av.open(str(path), "w")
        self.stream = self.container.add_stream("libx264", rate=max(1, round(fps)))
        self.stream.width = width // 2 * 2
        self.stream.height = height // 2 * 2
        self.stream.pix_fmt = "yuv420p"
        self.stream.options = {"crf": "25", "preset": "veryfast"}

    def write(self, image: np.ndarray):
        frame = av.VideoFrame.from_ndarray(image, format="bgr24")
        frame = frame.reformat(width=self.stream.width, height=self.stream.height)
        for packet in self.stream.encode(frame):
            self.container.mux(packet)

    def close(self):
        try:
            for packet in self.stream.encode():
                self.container.mux(packet)
        finally:
            self.container.close()


def process_video(
    source: Path,
    config: CountingConfig,
    store: Store,
    output_root: Path,
    name: str,
    *,
    recorded_at: str | None = None,
    save_review: bool = False,
    progress: Callable | None = None,
    detector=None,
    max_seconds: float | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> str:
    info = inspect_video(source)
    if max_seconds is not None and max_seconds <= 0:
        raise ValueError("Maximum duration must be positive.")
    # Prepare before creating a session, so a failed model download doesn't make an empty run.
    detector = detector or prepare_detector(config, output_root / "models")
    counter = EntranceCounter(config, info.width, info.height, info.fps)
    session_id = store.create(name, source.name, config, file_sha256(source), recorded_at)
    session_folder = output_root / "sessions" / session_id
    session_folder.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(str(source))
    writer = None
    entered = exited = 0
    frame_index = 0
    seconds = 0.0
    status = "complete"
    last_update = time.monotonic() - 1
    last_commit = time.monotonic() - 1
    try:
        if save_review:
            writer = ReviewWriter(session_folder / "review.mp4", info.width, info.height, info.fps)
        while True:
            if should_stop and should_stop():
                status = "stopped"
                break
            ok, frame = capture.read()
            if not ok:
                # A decoder failure in the middle must not be presented as a complete recording.
                if info.frames and frame_index < info.frames - 2:
                    raise ValueError(f"Video stopped decoding early at frame {frame_index}.")
                if frame_index == 0:
                    raise ValueError("The recording contains no readable frames.")
                break
            current = (
                frame_index / info.fps
                if info.use_frame_clock
                else frame_seconds(capture, frame_index, info.fps, seconds)
            )
            if max_seconds is not None and current >= max_seconds:
                status = "limited"
                break
            seconds = current
            tracked, events = counter.update(detector.detect(frame), frame_index, seconds, frame)
            entered += sum(event.direction == "in" for event in events)
            exited += sum(event.direction == "out" for event in events)
            if events or time.monotonic() - last_commit >= 0.5:
                store.append(session_id, events, seconds)
                last_commit = time.monotonic()
            if writer is not None or (progress and time.monotonic() - last_update >= 0.5):
                annotated = annotate(frame, tracked, config, entered, exited)
                if writer is not None:
                    writer.write(annotated)
                if progress and time.monotonic() - last_update >= 0.5:
                    progress(frame_index, seconds, info, annotated, entered, exited)
                    last_update = time.monotonic()
            frame_index += 1
        duration = seconds + 1 / info.fps
        if status == "limited":
            duration = min(duration, max_seconds)
        if writer is not None:
            completed_writer, writer = writer, None
            completed_writer.close()
        store.finish(session_id, duration, status)
    except BaseException as exc:
        store.finish(session_id, seconds, "interrupted", str(exc) or type(exc).__name__)
        raise
    finally:
        capture.release()
        if writer is not None:
            writer.close()
    return session_id
