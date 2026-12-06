"""Repair brief tracker fragmentation without merging simultaneous observations."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from traftrac.appearance import TorsoColorEncoder


@dataclass
class SeenTrack:
    box: np.ndarray
    feature: np.ndarray
    time: float
    velocity: np.ndarray
    full_height: float = 0
    partial_since: float | None = None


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
        # Vertical colour bands distinguish people whose pooled shirt and
        # trouser colours are similar. Use coarse distributions, not faces.
        bands = []
        for left, top, right, bottom in detections.xyxy:
            w = right - left
            crop = image[
                max(0, int(top)) : int(bottom), max(0, int(left + 0.26 * w)) : int(right - 0.26 * w)
            ]
            band = np.zeros((3, 8))
            if crop.size:
                small = cv2.resize(crop, (16, 48))
                value = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) // 32
                for j, strip in enumerate((value[:9], value[9:23], value[23:38])):
                    band[j] = np.sqrt(np.bincount(strip.ravel(), minlength=8) / strip.size)
            bands.append(band.ravel())
        features = np.hstack((features * np.sqrt(0.55), np.array(bands) * np.sqrt(0.15)))
        assigned = {}
        ids = list(self.tracks)

        # Compare *all* detections, even those carrying an existing raw ID.
        # Top centres move less than box centres when legs disappear.
        def anchors(b):
            return np.stack(((b[..., 0] + b[..., 2]) / 2, b[..., 1]), axis=-1)

        if ids:
            tracks = [self.tracks[i] for i in ids]
            old = np.array([t.box for t in tracks])
            age = np.array([now - t.time for t in tracks])[:, None]
            prediction = anchors(old) + np.array([t.velocity for t in tracks]) * np.minimum(
                age, 0.45
            )
            size = np.maximum(old[:, 2:] - old[:, :2], 0.01)
            new_size = np.maximum(boxes[:, 2:] - boxes[:, :2], 0.01)
            scale = np.maximum(size * [1, 0.45], 0.025)
            residual = np.linalg.norm(
                (prediction[:, None] - anchors(boxes)) / scale[:, None], axis=-1
            )
            shape = np.abs(np.log(new_size / size[:, None])).sum(axis=-1)
            similarity = np.array([t.feature for t in tracks]) @ features.T
            alias = np.array([self.aliases.get(int(raw), -1) for raw in detections.tracker_id])
            same = np.array(ids)[:, None] == alias
            cost = (
                0.42 * residual
                + 0.18 * shape
                + 1.7 * (1 - similarity)
                + 0.12 * np.minimum(age, 2)
                - 0.09 * same
            )
            plausible = (
                (residual < 1.15) & (shape < 1.45) & (similarity > np.where(age > 0.6, 0.83, 0.48))
            )
            # When a partial silhouette becomes full again, compare against
            # the appearance *before* occlusion, even if the raw ID survives.
            recovering = np.array(
                [t.partial_since is not None and now - t.partial_since < 0.6 for t in tracks]
            )[:, None]
            plausible &= ~(
                recovering & (new_size[:, 1] > 1.4 * size[:, None, 1]) & (similarity < 0.89)
            )
            cost[~plausible] = 1e6
            # Dummy assignments let an occluded person wait instead of forcing
            # a bad match just to use every detection.
            padded = np.vstack((cost, np.full((len(boxes), len(boxes)), 0.79)))
            for i, j in zip(*linear_sum_assignment(padded)):
                if i < len(ids):
                    if (
                        age[i, 0] > 0.6
                        and np.min(np.delete(cost[:, j], i), initial=1e6) < cost[i, j] + 0.04
                    ):
                        continue
                    assigned[j] = ids[i]
        # Drop stale aliases when a stable track changes raw ID.
        used = set(assigned.values())
        self.aliases = {raw: stable for raw, stable in self.aliases.items() if stable not in used}
        for index, raw in enumerate(detections.tracker_id):
            if index not in assigned:
                assigned[index] = self.next_id
                self.next_id += 1
            stable = assigned[index]
            old = self.tracks.get(stable)
            feature = features[index]
            partial_since = None
            full_height = boxes[index, 3] - boxes[index, 1]
            if old is not None:
                if full_height < 0.62 * old.full_height and (
                    old.partial_since is None or now - old.partial_since < 0.75
                ):
                    partial_since = old.partial_since if old.partial_since is not None else now
                    full_height = old.full_height
                weight = (
                    0.02
                    if partial_since is not None
                    else 0.05
                    if feature @ old.feature < 0.80
                    else 0.2
                )
                feature = (1 - weight) * old.feature + weight * feature
                feature /= max(1e-8, np.linalg.norm(feature))
            speed = np.zeros(2)
            if old is not None and 0 < now - old.time < 0.8:
                delta = anchors(boxes[index]) - anchors(old.box)
                speed = 0.4 * old.velocity + 0.6 * np.clip(delta / (now - old.time), -1, 1)
            self.tracks[stable] = SeenTrack(
                boxes[index], feature, now, speed, full_height, partial_since
            )
            self.aliases[int(raw)] = stable
        detections.tracker_id = np.array([assigned[i] for i in range(len(boxes))], dtype=int)
        return detections
