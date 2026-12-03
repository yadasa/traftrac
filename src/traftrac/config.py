from __future__ import annotations

import ctypes
import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def data_directory() -> Path:
    if override := os.environ.get("TRAFTRAC_DATA_DIR"):
        return Path(override).expanduser()
    documents = Path.home() / "Documents"
    if os.name == "nt":
        buffer = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buffer) == 0:
            documents = Path(buffer.value)
    return documents / "Codex" / "traftrac"


def door_corners(box):
    """Accept legacy [left, top, right, bottom] and clockwise image corners."""
    if len(box) != 4:
        raise ValueError("Use four door corners.")
    if isinstance(box[0], (list, tuple)):
        return box
    x, y, r, b = box
    if not (x < r and y < b):
        raise ValueError("Invalid door box.")
    return [(x, y), (r, y), (r, b), (x, b)]


def validate_door(box, start, end):
    def side(a, b, p):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    points = door_corners(box)
    for p in points:
        if not isinstance(p, (list, tuple)) or len(p) != 2 or not all(0 <= v <= 1 for v in p):
            raise ValueError("Invalid door corner.")
    if any(max(axis) - min(axis) < 0.02 for axis in zip(*points)):
        raise ValueError("Place the corners farther apart.")
    for i, a in enumerate(points):
        b = points[(i + 1) % 4]
        if side(a, b, points[(i + 2) % 4]) <= 1e-5:
            raise ValueError("The door corners must form a convex clockwise outline.")
        if min(side(a, b, start), side(a, b, end)) < -1e-8:
            raise ValueError("Place the threshold inside the door box.")


@dataclass(frozen=True)
class CountingConfig:
    # Normalized image coordinates allow the same calibration at different resolutions.
    line_start: tuple[float, float] = (0.15, 0.6)
    line_end: tuple[float, float] = (0.85, 0.6)
    reverse: bool = False
    initial_inside: int = 0
    crossing_threshold: int = 2
    crossing_margin: float = 0.015
    activation_threshold: float = 0.35
    detection_threshold: float = 0.1
    lost_seconds: float = 1.0
    model: str = "yolox_s"
    tracker: str = "bytetrack"
    appearance: bool = False
    door_box: list | None = None

    def __post_init__(self):
        for point in (self.line_start, self.line_end):
            if len(point) != 2 or not all(math.isfinite(v) and 0 <= v <= 1 for v in point):
                raise ValueError("Line endpoints must be x/y fractions between 0 and 1.")
        if math.dist(self.line_start, self.line_end) < 0.02:
            raise ValueError("Place the two line endpoints farther apart.")
        if self.door_box is not None:
            validate_door(self.door_box, self.line_start, self.line_end)
        if self.initial_inside < 0:
            raise ValueError("Starting headcount cannot be negative.")
        if self.crossing_threshold < 1:
            raise ValueError("Crossing confirmation must be at least one observation.")
        if not math.isfinite(self.crossing_margin) or not 0 <= self.crossing_margin <= 0.1:
            raise ValueError(
                "Crossing buffer must be between 0 and 10% of the image height or doorway depth."
            )
        if not 0 < self.detection_threshold <= self.activation_threshold <= 1:
            raise ValueError("Use 0 < detection threshold <= activation threshold <= 1.")
        if not math.isfinite(self.lost_seconds) or self.lost_seconds <= 0:
            raise ValueError("Lost-track retention must be a positive number of seconds.")
        if self.model not in {"yolox_s", "yolox_tiny"}:
            raise ValueError("Choose yolox_s or yolox_tiny.")
        if self.tracker not in {"bytetrack", "botsort"}:
            raise ValueError("Choose ByteTrack or BoT-SORT.")
        if self.appearance and self.tracker != "botsort":
            raise ValueError("Appearance association requires BoT-SORT.")

    def to_dict(self) -> dict:
        return asdict(self)
