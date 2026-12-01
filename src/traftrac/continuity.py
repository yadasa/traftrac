"""Repair brief tracker fragmentation without merging simultaneous observations."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from traftrac.appearance import TorsoColorEncoder


@dataclass
class SeenTrack:
    box: np.ndarray
    feature: np.ndarray
    time: float


class TrackContinuity:
    def __init__(self, seconds=5.0):
        self.retention = seconds
        self.encoder = TorsoColorEncoder()
        self.tracks: dict[int, SeenTrack] = {}
        self.aliases = {}
        self.next_id = 0

    def update(self, detections, image, now):
        self.tracks = {i: t for i, t in self.tracks.items() if now - t.time <= self.retention}
        self.aliases = {
            raw: stable for raw, stable in self.aliases.items() if stable in self.tracks
        }
        if not len(detections):
            return detections
        height, width = image.shape[:2]
        boxes = detections.xyxy / [width, height, width, height]
        features = self.encoder.extract_embeddings(detections, image)
        assigned, used, unknown = {}, set(), []
        # Existing raw tracks keep priority. Two raw tracks can never receive
        # the same output ID, even if an old alias reappears after a repair.
        for index, raw in enumerate(detections.tracker_id):
            stable = self.aliases.get(int(raw))
            if stable is not None and stable not in used:
                assigned[index] = stable
                used.add(stable)
            else:
                unknown.append(index)
        lost = [(i, t) for i, t in self.tracks.items() if i not in used]
        cost = np.full((len(lost), len(unknown)), 1e6)
        for i, (_, track) in enumerate(lost):
            for j, index in enumerate(unknown):
                box = boxes[index]
                intersection = np.maximum(
                    0, np.minimum(track.box[2:], box[2:]) - np.maximum(track.box[:2], box[:2])
                ).prod()
                union = (
                    np.prod(track.box[2:] - track.box[:2])
                    + np.prod(box[2:] - box[:2])
                    - intersection
                )
                iou = intersection / max(union, 1e-8)
                distance = np.linalg.norm((track.box[:2] + track.box[2:] - box[:2] - box[2:]) / 2)
                similarity = float(track.feature @ features[index])
                if iou > 0.05 and distance < 0.22 and similarity > 0.82:
                    cost[i, j] = distance + (1 - iou) * 0.1 + (1 - similarity) * 0.3
        if len(lost) and unknown:
            for i, j in zip(*linear_sum_assignment(cost)):
                if cost[i, j] < 1e5:
                    assigned[unknown[j]] = lost[i][0]
        for index, raw in enumerate(detections.tracker_id):
            if index not in assigned:
                assigned[index] = self.next_id
                self.next_id += 1
            stable = assigned[index]
            old = self.tracks.get(stable)
            feature = features[index]
            if old is not None:
                feature = 0.8 * old.feature + 0.2 * feature
                feature /= max(1e-8, np.linalg.norm(feature))
            self.tracks[stable] = SeenTrack(boxes[index], feature, now)
            self.aliases[int(raw)] = stable
        detections.tracker_id = np.array([assigned[i] for i in range(len(boxes))], dtype=int)
        return detections
