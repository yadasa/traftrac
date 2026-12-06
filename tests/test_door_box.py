import pytest

from traftrac.config import CountingConfig
from traftrac.counting import door_region
from traftrac.passage import PassageGate


def gate():
    config = CountingConfig(
        door_box=[0.4, 0.48, 0.6, 0.61],
        line_start=(0.4, 0.6),
        line_end=(0.6, 0.6),
        crossing_margin=0.015,
    )
    return PassageGate(config.line_start, config.line_end, config, scale=(720, 960))


def test_distant_simultaneous_crossings_and_endpoint_bypass():
    g = gate()
    events = []
    for j in range(12):
        after = j >= 6
        rows = [
            (1, (0.54 if after else 0.62, 0.596 if after else 0.604)),
            (2, (0.46, 0.604 if after else 0.596)),
            (3, (0.63, 0.596 if after else 0.604)),
            (4, (0.48, 0.6 + (-1) ** j * 0.001)),
        ]
        events.extend(g.update(rows, j / 10))
    assert events == [(1, "in"), (2, "out")]


def test_same_side_buffer_samples_preserve_crossing_and_return():
    g = gate()
    events = []
    for i, y in enumerate([0.61, 0.61, 0.59, 0.599, 0.599, 0.59, 0.61, 0.601, 0.601, 0.61]):
        events.extend(g.update([(1, (0.5, y))], i / 10))
    assert events == [(1, "in"), (1, "out")]


def test_partial_occlusion_and_immediate_reversal_dont_count():
    g = gate()
    events = []
    for j in range(24):
        height = 30 if 5 <= j < 10 else 60
        y = 0.59 if (height < 60 or j == 12 or j >= 18) else 0.61
        rows = [(1, (0.5, y))] if g.reliable(1, height, j / 10) else []
        events.extend(g.update(rows, j / 10))
        if j < 18:
            assert not events
    assert events == [(1, "in")]
    g.update([], 5)
    assert not g.heights and not g.visits


def test_threshold_must_be_inside_door():
    with pytest.raises(ValueError, match="inside"):
        CountingConfig(door_box=[0.4, 0.4, 0.6, 0.65])


def test_skewed_gate_round_trip_and_crossings():
    # Top and bottom both slope down from left to right.
    corners = [[0.4, 0.25], [0.6, 0.35], [0.6, 0.65], [0.4, 0.55]]
    cfg = CountingConfig(door_box=corners, line_start=(0.4, 0.5), line_end=(0.6, 0.6))
    assert CountingConfig(**cfg.to_dict()).door_box == corners
    assert door_region(corners) == pytest.approx((0.27, 0, 0.73, 0.91))
    gate = PassageGate(cfg.line_start, cfg.line_end, cfg)
    assert gate.margin == pytest.approx(0.30 * gate.dx * cfg.crossing_margin)
    events = []
    for i in range(12):
        y = 0.7 if i < 6 else 0.4
        events.extend(gate.update([(1, (0.5, y)), (2, (0.68, y))], i / 10))
    assert events == [(1, "in")]
    with pytest.raises(ValueError, match="inside"):
        CountingConfig(door_box=corners, line_start=(0.4, 0.63), line_end=(0.6, 0.65))
    with pytest.raises(ValueError):
        CountingConfig(
            door_box=[corners[i] for i in [0, 2, 1, 3]], line_start=(0.4, 0.5), line_end=(0.6, 0.6)
        )
