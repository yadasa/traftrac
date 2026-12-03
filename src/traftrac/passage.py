"""Count completed, observed passages through a finite doorway."""

import math
from dataclasses import dataclass


@dataclass
class Visit:
    side: int
    observed: float
    confirmations: int = 0
    armed: bool = True
    settled: int = 0


class PassageGate:
    def __init__(self, start, end, config, reverse=False, scale=(1, 1)):
        self.x, self.y = start
        self.sx, self.sy = scale
        dx, dy = (end[0] - self.x) * self.sx, (end[1] - self.y) * self.sy
        self.length = math.hypot(dx, dy)
        self.dx, self.dy = dx / self.length, dy / self.length
        self.sign = -1 if reverse else 1
        self.margin = config.crossing_margin * self.sy
        self.threshold = config.crossing_threshold
        self.timeout = config.lost_seconds
        self.visits = {}

    def update(self, rows, now):
        self.visits = {k: v for k, v in self.visits.items() if now - v.observed <= self.timeout}
        events = []
        for identity, (x, y) in rows:
            x, y = (x - self.x) * self.sx, (y - self.y) * self.sy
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
