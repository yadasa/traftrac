import numpy as np
import pytest
import supervision as sv

from traftrac.config import CountingConfig
from traftrac.counting import EntranceCounter


def detection(foot_y, x=50, confidence=0.9):
    if foot_y is None:
        return sv.Detections.empty()
    return sv.Detections(
        xyxy=np.array([[x - 8, foot_y - 25, x + 8, foot_y]], dtype=float),
        confidence=np.array([confidence]),
        class_id=np.array([0]),
    )


def run_positions(positions, *, reverse=False, x=50):
    config = CountingConfig(line_start=(0.25, 0.5), line_end=(0.75, 0.5), reverse=reverse)
    counter = EntranceCounter(config, 100, 100, 25)
    events = []
    for i, y in enumerate(positions):
        _, crossings = counter.update(detection(y, x=x), i, i / 25)
        events.extend(crossings)
    return events


def test_shallow_departure_then_jump_to_background_is_not_a_return():
    from traftrac.passage import PassageGate

    g = PassageGate((0, 0.5), (1, 0.5), CountingConfig(crossing_margin=0.025))
    positions = [0.40, 0.51, 0.533, 0.532, 0.463, 0.462, 0.46, 0.46, 0.46]
    events = [e for i, y in enumerate(positions) for e in g.update([(12, (0.7, y))], i * 0.08)]
    assert events == [(12, "out")]


def test_same_person_can_enter_leave_and_reenter():
    path = [
        70,
        69,
        66,
        62,
        58,
        54,
        48,
        44,
        40,
        38,
        40,
        44,
        48,
        54,
        58,
        62,
        65,
        68,
        65,
        61,
        57,
        53,
        47,
        43,
        39,
        35,
    ]
    events = run_positions(path)
    assert [e.direction for e in events] == ["in", "out", "in"]
    assert len({e.track_id for e in events}) == 1


def test_reverse_swaps_directions():
    path = [70, 69, 66, 62, 58, 54, 48, 44, 40]
    assert [e.direction for e in run_positions(path, reverse=True)] == ["out"]


def test_crossing_outside_doorway_is_ignored():
    assert not run_positions([70, 66, 62, 58, 54, 48, 44, 40], x=10)


def test_single_frame_jitter_does_not_count():
    assert not run_positions([54, 54, 54, 49, 54, 54, 49, 54, 54])


def test_small_jitter_can_last_several_frames_without_creating_crossings():
    assert not run_positions([55, 55, 55] + [49.5] * 8 + [55] * 4)


def test_person_paused_on_line_keeps_state_until_crossing_is_complete():
    events = run_positions([70, 66, 62, 58, 54] + [50] * 40 + [46, 44, 42, 40])
    assert [e.direction for e in events] == ["in"]


def test_short_occlusion_across_line_keeps_crossing_state():
    events = run_positions([70, 69, 66, 62, 58, 54, None, 47, 44, 40, 36])
    assert [e.direction for e in events] == ["in"]


def test_two_people_in_opposite_directions():
    counter = EntranceCounter(CountingConfig(), 100, 100, 25)
    events = []
    for i in range(20):
        detections = sv.Detections.merge([detection(80 - i * 2, x=30), detection(40 + i * 2, x=70)])
        _, batch = counter.update(detections, i, i / 25)
        events.extend(batch)
    assert sorted(e.direction for e in events) == ["in", "out"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"line_start": (0.5, 0.5), "line_end": (0.5, 0.5)},
        {"initial_inside": -1},
        {"crossing_threshold": 0},
        {"activation_threshold": 0.05},
        {"line_start": (float("nan"), 0.5)},
    ],
)
def test_bad_configuration_is_rejected(kwargs):
    with pytest.raises(ValueError):
        CountingConfig(**kwargs)
