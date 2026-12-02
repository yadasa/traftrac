"""Calibrated, anonymous ground-plane association for overlapping views.

Every cluster contains at most one observation from a given camera. Matching is
one-to-one, so two adjacent people are never collapsed by a temporal debounce.
Only new observed positions reach the crossing gate; predictions never count.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np
import supervision as sv
from scipy.optimize import linear_sum_assignment

from traftrac.config import CountingConfig
from traftrac.site_config import Camera, Door


class FloorMap:
    def __init__(self, points, width=1.0, depth=1.0):
        destination = np.array([[0, 0], [width, 0], [width, depth], [0, depth]], np.float32)
        self.matrix = cv2.getPerspectiveTransform(np.asarray(points, np.float32), destination)
        if not np.isfinite(self.matrix).all() or abs(np.linalg.det(self.matrix)) < 1e-10:
            raise ValueError("Floor calibration is degenerate.")

    def project(self, point):
        p = self.matrix @ np.array([*point, 1.0])
        if abs(p[2]) < 1e-8:
            return None
        result = p[:2] / p[2]
        return result if np.isfinite(result).all() else None


@dataclass
class ViewFrame:
    camera_id: str
    sequence: int
    timestamp: float
    boxes: list[dict]


def align_views(histories, now, delays, max_skew):
    """Hold back geometry, not images, to match views with different delays."""
    reference = now - max(delays.values(), default=0) / 1000
    result = []
    for history in histories.values():
        candidates = [frame for frame in history if frame.timestamp <= reference + 0.01]
        if candidates:
            frame = max(candidates, key=lambda f: f.timestamp)
            if reference - frame.timestamp <= max_skew:
                result.append(frame)
    return reference, result


@dataclass
class Observation:
    camera: str
    local_id: int
    sequence: int
    point: np.ndarray
    confidence: float


@dataclass
class Cluster:
    observations: list[Observation]

    @property
    def point(self):
        weights = [max(0.1, o.confidence) for o in self.observations]
        return np.average([o.point for o in self.observations], weights=weights, axis=0)


@dataclass
class WorldTrack:
    id: int
    point: np.ndarray
    velocity: np.ndarray
    time: float
    aliases: set = field(default_factory=set)
    tokens: dict = field(default_factory=dict)


class PointGate:
    def __init__(self, start, end, config: CountingConfig, reverse=False, fps=30):
        self.reverse = reverse
        self.margin = config.crossing_margin * 1000
        self.line = sv.LineZone(
            start=sv.Point(start[0] * 1000, start[1] * 1000),
            end=sv.Point(end[0] * 1000, end[1] * 1000),
            triggering_anchors=[
                sv.Position.TOP_LEFT,
                sv.Position.TOP_RIGHT,
                sv.Position.BOTTOM_LEFT,
                sv.Position.BOTTOM_RIGHT,
            ],
            minimum_crossing_threshold=config.crossing_threshold,
            max_absent_frames=max(60, math.ceil(config.lost_seconds * fps * 16)),
        )

    def update(self, rows):
        if rows:
            points = np.array([r[1] for r in rows]) * 1000
            boxes = np.column_stack((points - self.margin, points + self.margin))
            detections = sv.Detections(xyxy=boxes, tracker_id=np.array([r[0] for r in rows]))
        else:
            detections = sv.Detections.empty()
        entered, exited = self.line.trigger(detections)
        if self.reverse:
            entered, exited = exited, entered
        return [
            (rows[i][0], direction)
            for direction, mask in (("in", entered), ("out", exited))
            for i in np.flatnonzero(mask)
        ]


class DoorFusion:
    def __init__(self, door: Door, cameras: list[Camera], config: CountingConfig, fps=15):
        self.door, self.config = door, config
        self.maps = {c.id: FloorMap(c.floor_points, door.width, door.depth) for c in cameras}
        self.gate = PointGate(door.line_start, door.line_end, config, door.reverse, fps)
        self.tracks: dict[int, WorldTrack] = {}
        self.next_id = 0
        self.last_time = -math.inf
        self.last_rows = []
        self.last_observations = []
        self.spread = None

    def clusters(self, frames, now):
        clusters = []
        aliases = {alias: t.id for t in self.tracks.values() for alias in t.aliases}
        for frame in sorted(frames, key=lambda f: f.camera_id):
            if not -0.05 <= now - frame.timestamp <= self.door.max_skew:
                continue
            mapping = self.maps.get(frame.camera_id)
            if mapping is None:
                continue
            observed = []
            for box in frame.boxes:
                x1, _, x2, y2 = box["box"]
                # An image edge is not a measured foot point. Another view can
                # still contribute when this view has a truncated person.
                if y2 >= 0.997:
                    continue
                point = mapping.project(((x1 + x2) / 2, y2))
                if point is None or not (
                    -0.1 <= point[0] <= self.door.width + 0.1
                    and -0.1 <= point[1] <= self.door.depth + 0.1
                ):
                    continue
                observed.append(
                    Observation(
                        frame.camera_id,
                        box["id"],
                        frame.sequence,
                        point,
                        box.get("confidence", 1.0),
                    )
                )
            if not clusters:
                clusters.extend(Cluster([o]) for o in observed)
                continue
            if not observed:
                continue
            cost = np.full((len(clusters), len(observed)), 1e6)
            for i, cluster in enumerate(clusters):
                known = {aliases.get((o.camera, o.local_id)) for o in cluster.observations} - {None}
                for j, observation in enumerate(observed):
                    other = aliases.get((observation.camera, observation.local_id))
                    if known and other is not None and other not in known:
                        continue
                    distance = max(
                        np.linalg.norm(o.point - observation.point) for o in cluster.observations
                    )
                    if distance <= self.door.merge_distance:
                        cost[i, j] = distance - (0.15 if other in known else 0)
            used = set()
            for i, j in zip(*linear_sum_assignment(cost)):
                if cost[i, j] < 1e5:
                    clusters[i].observations.append(observed[j])
                    used.add(j)
            clusters.extend(Cluster([o]) for j, o in enumerate(observed) if j not in used)
        return clusters

    def update(self, frames: list[ViewFrame], now: float):
        if now < self.last_time:
            raise ValueError("Camera timestamps moved backwards.")
        self.last_time = now
        self.tracks = {
            i: t for i, t in self.tracks.items() if now - t.time <= self.config.lost_seconds
        }
        clusters = self.clusters(frames, now)
        tracks = list(self.tracks.values())
        cost = np.full((len(tracks), len(clusters)), 1e6)
        for i, track in enumerate(tracks):
            dt = max(0, now - track.time)
            predicted = track.point + track.velocity * min(dt, 0.5)
            for j, cluster in enumerate(clusters):
                distance = np.linalg.norm(predicted - cluster.point)
                if distance <= min(1.5, self.door.merge_distance * 1.5 + dt * 1.5):
                    same = any(
                        (o.camera, o.local_id) in track.aliases for o in cluster.observations
                    )
                    cost[i, j] = distance - (0.2 if same else 0)
        assigned = {}
        if len(tracks) and clusters:
            for i, j in zip(*linear_sum_assignment(cost)):
                if cost[i, j] < 1e5:
                    assigned[j] = tracks[i]
        rows, sources = [], {}
        self.last_observations = []
        deviations = []
        for j, cluster in enumerate(clusters):
            point = cluster.point
            track = assigned.get(j)
            if track is None:
                track = WorldTrack(self.next_id, point, np.zeros(2), now)
                self.tracks[track.id] = track
                self.next_id += 1
            for observation in cluster.observations:
                self.last_observations.append(
                    {
                        "id": track.id,
                        "camera": observation.camera,
                        "point": (observation.point / [self.door.width, self.door.depth]).tolist(),
                    }
                )
            if len(cluster.observations) > 1:
                deviations.extend(
                    float(np.linalg.norm(o.point - point)) for o in cluster.observations
                )
            fresh = any(o.sequence > track.tokens.get(o.camera, -1) for o in cluster.observations)
            if not fresh:
                continue
            dt = now - track.time
            if dt > 0:
                speed = (point - track.point) / dt
                norm = np.linalg.norm(speed)
                if norm > 3:
                    speed *= 3 / norm
                track.velocity = 0.7 * track.velocity + 0.3 * speed
            track.point, track.time = point, now
            for o in cluster.observations:
                track.aliases.add((o.camera, o.local_id))
                track.tokens[o.camera] = max(o.sequence, track.tokens.get(o.camera, -1))
            normalized = point / [self.door.width, self.door.depth]
            rows.append((track.id, normalized))
            sources[track.id] = sorted({o.camera for o in cluster.observations})
        self.last_rows = [{"id": i, "point": p.tolist(), "cameras": sources[i]} for i, p in rows]
        self.spread = round(float(np.median(deviations)), 3) if deviations else None
        return [
            {"track_id": i, "direction": direction, "cameras": sources[i]}
            for i, direction in self.gate.update(rows)
        ]
