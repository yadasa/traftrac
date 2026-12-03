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
            x, y, right, bottom = self.door_box
            if not (
                0 <= x < right <= 1 and 0 <= y < bottom <= 1 and min(right - x, bottom - y) >= 0.02
            ):
                raise ValueError("Invalid door box.")
            if not all(
                x - 1e-8 <= px <= right + 1e-8 and y - 1e-8 <= py <= bottom + 1e-8
                for px, py in (self.line_start, self.line_end)
            ):
                raise ValueError("Place the threshold inside the door box.")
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
