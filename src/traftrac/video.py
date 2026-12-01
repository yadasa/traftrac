from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: float
    frames: int
    use_frame_clock: bool = False

    @property
    def duration(self) -> float:
        return self.frames / self.fps


def inspect_video(path: Path) -> VideoInfo:
    if not path.is_file():
        raise ValueError("Video file not found. Choose an existing recording.")
    stat = path.stat()
    return _inspect_video(str(path.resolve()), stat.st_size, stat.st_mtime_ns)


@lru_cache(maxsize=16)
def _inspect_video(filename: str, _size: int, _mtime: int) -> VideoInfo:
    path = Path(filename)
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError("Cannot open this video. Try an H.264 MP4 or MPEG file.")
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = capture.get(cv2.CAP_PROP_FPS)
        frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if width < 1 or height < 1 or not math.isfinite(fps) or fps <= 0:
            raise ValueError("Video has invalid dimensions or frame rate.")
        # Old MPEG program streams can advertise just 18 frames for a 1,645-frame clip.
        # Count these streams once; cache by path, size and modification time.
        if path.suffix.lower() in {".mpg", ".mpeg"} or frames <= 0:
            frames = 0
            while capture.grab():
                frames += 1
        return VideoInfo(
            width, height, fps, max(0, frames), path.suffix.lower() in {".mpg", ".mpeg"}
        )
    finally:
        capture.release()


def preview_frame(path: Path, seconds: float = 0):
    capture = cv2.VideoCapture(str(path))
    try:
        if path.suffix.lower() in {".mpg", ".mpeg"}:
            # Seeking these legacy streams by their broken duration lands on the last frame.
            fps = capture.get(cv2.CAP_PROP_FPS)
            for _ in range(max(0, int(seconds * fps))):
                if not capture.grab():
                    raise ValueError("Preview time is beyond the readable video.")
        else:
            capture.set(cv2.CAP_PROP_POS_MSEC, seconds * 1000)
        ok, frame = capture.read()
        if not ok:
            raise ValueError("Could not read a preview frame at this time.")
        return frame
    finally:
        capture.release()


def frame_seconds(capture, frame_index: int, fps: float, previous: float) -> float:
    # Prefer decoder presentation timestamps for variable-frame-rate recordings.
    seconds = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
    if not math.isfinite(seconds) or (frame_index > 0 and seconds <= previous):
        seconds = frame_index / fps
    if frame_index > 0 and seconds <= previous:
        seconds = previous + 1 / fps
    return max(previous, seconds)
