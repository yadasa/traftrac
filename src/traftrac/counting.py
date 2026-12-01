from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import supervision as sv
from trackers import ByteTrackTracker

from traftrac.config import CountingConfig


@dataclass(frozen=True)
class Crossing:
    frame: int
    seconds: float
    track_id: int
    direction: str

    @property
    def delta(self) -> int:
        return 1 if self.direction == "in" else -1


class EntranceCounter:
    """One fresh tracker/line per run, including when a recording is reprocessed."""

    def __init__(self, config: CountingConfig, width: int, height: int, fps: float):
        self.config = config
        self.margin = config.crossing_margin * height
        self.tracker = ByteTrackTracker(
            frame_rate=fps,
            lost_track_buffer=max(1, round(config.lost_seconds * 30)),
            track_activation_threshold=config.activation_threshold,
            high_conf_det_threshold=config.activation_threshold,
            minimum_consecutive_frames=2,
        )
        self.line = sv.LineZone(
            start=sv.Point(config.line_start[0] * width, config.line_start[1] * height),
            end=sv.Point(config.line_end[0] * width, config.line_end[1] * height),
            triggering_anchors=[
                sv.Position.TOP_LEFT,
                sv.Position.TOP_RIGHT,
                sv.Position.BOTTOM_LEFT,
                sv.Position.BOTTOM_RIGHT,
            ],
            minimum_crossing_threshold=config.crossing_threshold,
            max_absent_frames=max(2, math.ceil(config.lost_seconds * fps) + 1),
        )

    def update(
        self, detections: sv.Detections, frame: int, seconds: float
    ) -> tuple[sv.Detections, list[Crossing]]:
        tracked = self.tracker.update(detections, timestamp=seconds)
        tracked = tracked[tracked.tracker_id >= 0]
        # Count a small square around the foot point. LineZone skips a square that
        # straddles the line while retaining its track state, even during a long pause.
        # This adds spatial hysteresis without aging a visible, near-line person out.
        feet = tracked.get_anchors_coordinates(sv.Position.BOTTOM_CENTER)
        boxes = np.column_stack((feet - self.margin, feet + self.margin))
        probes = sv.Detections(
            xyxy=boxes,
            confidence=tracked.confidence,
            class_id=tracked.class_id,
            tracker_id=tracked.tracker_id,
        )
        crossed_in, crossed_out = self.line.trigger(probes)
        if self.config.reverse:
            crossed_in, crossed_out = crossed_out, crossed_in
        events = []
        for direction, mask in (("in", crossed_in), ("out", crossed_out)):
            for index in np.flatnonzero(mask):
                events.append(Crossing(frame, seconds, int(tracked.tracker_id[index]), direction))
        return tracked, events
