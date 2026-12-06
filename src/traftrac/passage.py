"""Count completed, observed passages through a finite doorway."""

import math
from dataclasses import dataclass
from statistics import median

from traftrac.config import door_corners


@dataclass
class Visit:
    side: int
    observed: float
    confirmations: int = 0
    armed: bool = True
    settled: int = 0


@dataclass
class Approach:
    observed: float
    along: float
    offset: float
    side: int = 0
    candidate: int = 0
    since: float = 0
    confirmations: int = 0
    crossed: bool = False


class PassageGate:
    def __init__(self, start, end, config, reverse=False, scale=(1, 1)):
        self.x, self.y = start
        self.sx, self.sy = scale
        dx, dy = (end[0] - self.x) * self.sx, (end[1] - self.y) * self.sy
        self.length = math.hypot(dx, dy)
        self.dx, self.dy = dx / self.length, dy / self.length
        self.sign = -1 if reverse else 1
        self.margin = config.crossing_margin * self.sy
        if config.door_box:
            offsets = [
                self.dy * x * self.sx - self.dx * y * self.sy
                for x, y in door_corners(config.door_box)
            ]
            depth = max(offsets) - min(offsets)
            self.margin = config.crossing_margin * depth
        self.threshold = config.crossing_threshold
        self.timeout = config.lost_seconds
        self.visits = {}
        self.box_mode = bool(config.door_box)
        self.heights = {}

    def reliable(self, identity, height, now):
        if not self.box_mode:
            return True
        # A passing vehicle can shorten the box while the head barely moves.
        # Abrupt extensions can be the feet of a person walking in front.
        recent = [p for p in self.heights.get(identity, []) if now - p[0] < 0.75]
        if recent:
            reference = median(h for t, h in recent[-12:])
            if not 0.78 * reference <= height <= 1.19 * reference:
                return False
        self.heights[identity] = recent[-11:] + [(now, height)]
        return True

    def approach(self, identity, along, offset, now):
        # Establish direction even when people approach from beyond an endpoint.
        # Only the intersection of the observed path with the finite gate counts.
        v = self.visits.setdefault(identity, Approach(now, along, offset))
        if now - v.observed > 0.4:
            v.candidate = 0
        if v.side and v.offset * v.side >= 0 and offset * v.side < 0:
            at = v.along + (along - v.along) * v.offset / (v.offset - offset)
            v.crossed = 0 <= at <= self.length
        v.along, v.offset, v.observed = along, offset, now
        side = 1 if offset > self.margin else -1 if offset < -self.margin else 0
        if not side and v.candidate * offset > 0:
            # A foot inside the buffer supplies no vote, but doesn't undo
            # evidence on that same side. Returning across zero still resets.
            return None
        if not side or side == v.side:
            if side:
                v.crossed = False
            v.candidate = 0
            return None
        if v.candidate != side:
            v.candidate, v.since, v.confirmations = side, now, 0
        v.confirmations += 1
        # Two clear initial observations can establish the approach side;
        # completed crossings (including returns) still need the full dwell.
        dwell = 0.08 if not v.side and abs(offset) >= 2 * self.margin else 0.22
        if v.confirmations < self.threshold or now - v.since < dwell:
            return None
        event = ("in" if side > 0 else "out") if v.side and v.crossed else None
        v.side, v.candidate, v.crossed = side, 0, False
        return event

    def update(self, rows, now):
        if self.box_mode:
            self.heights = {i: h for i, h in self.heights.items() if now - h[-1][0] < 2}
        self.visits = {k: v for k, v in self.visits.items() if now - v.observed <= self.timeout}
        events = []
        for identity, (x, y) in rows:
            x, y = (x - self.x) * self.sx, (y - self.y) * self.sy
            if self.box_mode:
                direction = self.approach(
                    identity,
                    x * self.dx + y * self.dy,
                    (x * self.dy - y * self.dx) * self.sign,
                    now,
                )
                if direction:
                    events.append((identity, direction))
                continue
            if not 0 <= x * self.dx + y * self.dy <= self.length:
                self.visits.pop(identity, None)
                continue
            offset = (x * self.dy - y * self.dx) * self.sign
            side = 1 if offset > self.margin else -1 if offset < -self.margin else 0
            visit = self.visits.get(identity)
            if visit is None:
                if side:
                    self.visits[identity] = Visit(side, now)
                continue
            visit.observed = now
            if not visit.armed:
                # A departing person may uncover a stationary background detection
                # that inherits the same ID. Require clearance or sustained presence
                # on the new side before accepting a return trip.
                visit.settled = visit.settled + 1 if visit.side == side else 0
                visit.armed = visit.side == side and (
                    abs(offset) > 2 * self.margin or visit.settled >= self.threshold
                )
                continue
            if side == 0 or visit.side == side:
                visit.confirmations = 0
                continue
            visit.confirmations += 1
            if visit.confirmations >= self.threshold:
                visit.armed = abs(offset) > 2 * self.margin
                visit.settled = 0
                visit.side = side
                visit.confirmations = 0
                events.append((identity, "in" if side == 1 else "out"))
        return events
