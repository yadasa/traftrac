import numpy as np
import pytest

from traftrac.config import CountingConfig
from traftrac.fusion import DoorFusion, FloorMap, ViewFrame
from traftrac.site_config import Camera, Door

POINTS = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]
OTHER = [[0.25, 0.2], [0.8, 0.1], [0.95, 0.9], [0.05, 0.8]]


def system():
    cameras = [
        Camera("a", "Front", "door", floor_points=POINTS),
        Camera("b", "Side", "door", device=1, floor_points=OTHER),
    ]
    door = Door("door", "Main", mode="fused", width=3, depth=3)
    return DoorFusion(door, cameras, CountingConfig(lost_seconds=3), fps=10), cameras


def image_box(camera, x, y, identity):
    matrix = np.linalg.inv(FloorMap(camera.floor_points, 3, 3).matrix)
    p = matrix @ np.array([x * 3, y * 3, 1])
    p = p[:2] / p[2]
    return {"id": identity, "box": [p[0] - 0.04, p[1] - 0.15, p[0] + 0.04, p[1]], "confidence": 0.9}


def sequence(people=1, hide_front=False, followers=False):
    fusion, cameras = system()
    events = []
    for i in range(45):
        frames = []
        for camera in cameras:
            boxes = []
            for person in range(people):
                x = 0.4 if followers else 0.4 + person * 0.06
                y = 0.8 - (i - person * 5 if followers else i) * 0.014
                if hide_front and camera.id == "a" and 10 <= i < 32:
                    continue
                boxes.append(image_box(camera, x, y, person))
            frames.append(ViewFrame(camera.id, i, i / 10, boxes))
        events.extend(fusion.update(frames, i / 10))
    return fusion, events


def test_disagreeing_paired_view_is_flagged_and_excluded():
    f, (a, b) = system()
    for i in range(3):
        f.update([ViewFrame(c.id, i, i / 10, [image_box(c, 0.4, 0.53, 3)]) for c in (a, b)], i / 10)
    f.update(
        [
            ViewFrame("a", 4, 0.4, [image_box(a, 0.4, 0.5, 3)]),
            ViewFrame("b", 4, 0.4, [image_box(b, 0.8, 0.5, 3)]),
        ],
        0.4,
    )
    assert f.issues == {"b": "alignment"}
    assert f.last_rows[0]["cameras"] == ["a"]
    f.update([ViewFrame("a", 5, 0.5, [])], 0.5)
    assert f.issues == {"b": "timing"}


def test_backing_away_and_going_around_end_do_not_count():
    from traftrac.passage import PassageGate

    g = PassageGate((0.2, 0.5), (0.8, 0.5), CountingConfig())
    points = [(0.5, 0.6), (0.5, 0.49), (0.5, 0.6), (0.9, 0.55), (0.5, 0.4), (0.5, 0.4)]
    for i, p in enumerate(points):
        assert not g.update([(1, p)], i / 10)


def test_opposing_tracks_and_brief_view_id_change():
    f, cameras = system()
    events = []
    for i in range(25):
        frames = []
        for c in cameras:
            boxes = [
                image_box(c, 0.4, 0.75 - i * 0.02, 3 if c.id == "a" and i > 12 else 1),
                image_box(c, 0.6, 0.25 + i * 0.02, 2),
            ]
            frames.append(ViewFrame(c.id, i, i / 10, boxes))
        events.extend(f.update(frames, i / 10))
    assert sorted(e["direction"] for e in events) == ["in", "out"]


def test_floor_projection_maps_corresponding_corners():
    mapping = FloorMap(OTHER, 3, 4)
    assert np.allclose(mapping.project(OTHER[2]), [3, 4])


def test_skewed_door_projects_its_actual_corners_into_each_camera():
    _, cameras = system()
    points = [[0.05, 0.2], [0.95, 0.1], [0.95, 0.8], [0.05, 0.9]]
    door = Door("door", "Main", mode="fused", width=3, depth=3, door_box=points)
    fusion = DoorFusion(door, cameras, CountingConfig())
    for camera in cameras:
        matrix = FloorMap(camera.floor_points, 3, 3).matrix
        for target, projected in zip(points, fusion.lines[camera.id]["outline"]):
            x, y, z = matrix @ [*projected, 1]
            assert [x / z / 3, y / z / 3] == pytest.approx(target)


def test_overlapping_cameras_count_one_person_once():
    fusion, events = sequence()
    assert len(events) == 1
    assert events[0]["direction"] == "in"
    assert events[0]["cameras"] == ["a", "b"]
    assert fusion.next_id == 1


@pytest.mark.parametrize("followers", [False, True])
def test_close_people_remain_separate_in_both_views(followers):
    fusion, events = sequence(people=2, followers=followers)
    assert [e["direction"] for e in events] == ["in", "in"]
    assert len({e["track_id"] for e in events}) == 2
    assert fusion.next_id == 2


def test_second_view_covers_primary_occlusion():
    fusion, events = sequence(hide_front=True)
    assert len(events) == 1
    assert events[0]["cameras"] == ["b"]
    assert fusion.next_id == 1


def test_repeated_cached_frames_cannot_confirm_a_crossing():
    fusion, cameras = system()
    for i in range(4):
        frames = [
            ViewFrame(c.id, i, i * 0.1, [image_box(c, 0.4, 0.7 - i * 0.05, 0)]) for c in cameras
        ]
        assert fusion.update(frames, i * 0.1) == []
    frames = [ViewFrame(c.id, 4, 0.4, [image_box(c, 0.4, 0.45, 0)]) for c in cameras]
    assert fusion.update(frames, 0.4) == []
    assert fusion.update(frames, 0.41) == []
    frames = [ViewFrame(c.id, 5, 0.5, [image_box(c, 0.4, 0.4, 0)]) for c in cameras]
    assert len(fusion.update(frames, 0.5)) == 1


def test_predictions_alone_never_count():
    fusion, cameras = system()
    for i in range(10):
        frames = [
            ViewFrame(c.id, i, i * 0.1, [image_box(c, 0.4, 0.8 - i * 0.02, 0)]) for c in cameras
        ]
        assert fusion.update(frames, i * 0.1) == []
    for i in range(10, 25):
        assert fusion.update([], i * 0.1) == []


def test_stale_second_view_is_excluded_and_backwards_time_rejected():
    fusion, cameras = system()
    frames = [
        ViewFrame(c.id, 0, 0 if c.id == "a" else -1, [image_box(c, 0.4, 0.7, 0)]) for c in cameras
    ]
    fusion.update(frames, 0)
    assert fusion.last_rows[0]["cameras"] == ["a"]
    with pytest.raises(ValueError):
        fusion.update([], -1)


def test_configured_delay_aligns_history_without_queuing_images():
    from traftrac.fusion import align_views

    histories = {
        "fast": [ViewFrame("fast", i, i / 10, []) for i in range(11)],
        "slow": [ViewFrame("slow", i, i / 10, []) for i in range(7)],
    }
    reference, views = align_views(histories, 1.0, {"fast": 0, "slow": 400}, 0.2)
    assert reference == pytest.approx(0.6)
    assert len(views) == 2
    assert all(v.timestamp == pytest.approx(0.6) for v in views)
    assert all(v.sequence == 6 for v in views)
