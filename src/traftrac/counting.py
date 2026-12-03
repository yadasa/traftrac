from __future__ import annotations

from dataclasses import dataclass

import supervision as sv
from trackers import BoTSORTTracker, ByteTrackTracker
from trackers.reid.config import ReIDConfig

from traftrac.appearance import TorsoColorEncoder
from traftrac.config import CountingConfig
from traftrac.continuity import TrackContinuity
from traftrac.passage import PassageGate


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
        self.height = height
        self.visible_bottom = 1.0
        self.continuity = (
            TrackContinuity(max(5, config.lost_seconds)) if config.appearance else None
        )
        self.width = width
        options = dict(
            frame_rate=fps,
            lost_track_buffer=max(1, round(config.lost_seconds * 30)),
            track_activation_threshold=config.activation_threshold,
            high_conf_det_threshold=config.activation_threshold,
            minimum_consecutive_frames=2,
        )
        self.tracker = (
            BoTSORTTracker(
                **options,
                enable_cmc=False,
                reid_model=TorsoColorEncoder() if config.appearance else None,
                reid_config=ReIDConfig(
                    fusion="adaptive", proximity_threshold=0.85, appearance_threshold=0.25
                )
                if config.appearance
                else None,
            )
            if config.tracker == "botsort"
            else ByteTrackTracker(**options)
        )
        self.gate = PassageGate(
            config.line_start, config.line_end, config, config.reverse, (width, height)
        )

    def update(
        self, detections: sv.Detections, frame: int, seconds: float, image=None
    ) -> tuple[sv.Detections, list[Crossing]]:
        kwargs = {"frame": image} if self.config.appearance else {}
        tracked = self.tracker.update(detections, timestamp=seconds, **kwargs)
        tracked = tracked[tracked.tracker_id >= 0]
        if self.continuity is not None and image is not None:
            tracked = self.continuity.update(tracked, image, seconds)
        # A clipped box has no measured foot. Keep its ID for a short return.
        seen = tracked[tracked.xyxy[:, 3] < self.height * (self.visible_bottom - 0.003)]
        feet = seen.get_anchors_coordinates(sv.Position.BOTTOM_CENTER) / [self.width, self.height]
        events = [
            Crossing(frame, seconds, int(i), d)
            for i, d in self.gate.update(zip(seen.tracker_id, feet), seconds)
        ]
        return tracked, events
