import cv2
import numpy as np
import supervision as sv

from traftrac.config import CountingConfig
from traftrac.continuity import TrackContinuity
from traftrac.counting import EntranceCounter


def test_swapped_raw_ids_do_not_override_distinct_overlapping_tracks():
    repair = TrackContinuity()
    image = np.zeros((200, 200, 3), dtype=np.uint8)
    image[:, :100] = (0, 0, 210)
    image[:, 100:] = (230, 230, 230)

    def observe(raw, t):
        people = sv.Detections(
            xyxy=np.array([[30, 20, 115, 190], [85, 20, 170, 190]], dtype=float),
            tracker_id=np.array(raw),
        )
        return repair.update(people, image, t).tracker_id.tolist()

    assert observe([1, 2], 0) == observe([2, 1], 0.1)


def test_two_body_tracks_survive_occlusion_without_exchanging_ids():
    config = CountingConfig(tracker="botsort", appearance=True, lost_seconds=3)
    counter = EntranceCounter(config, 200, 200, 15)
    seen = []
    for i in range(75):
        frame = np.zeros((200, 200, 3), dtype=np.uint8)
        rows = [[20, 50, 80, 180], [110, 50, 170, 180]]
        if 20 <= i < 42:
            rows = rows[1:]  # first person hidden for 1.5 seconds
        for x1, y1, x2, y2 in rows:
            cv2.rectangle(
                frame, (x1, y1), (x2, y2), (0, 0, 220) if x1 < 100 else (230, 230, 230), -1
            )
        detections = sv.Detections(
            xyxy=np.array(rows, dtype=float),
            confidence=np.full(len(rows), 0.9),
            class_id=np.zeros(len(rows), int),
        )
        tracked, _ = counter.update(detections, i, i / 15, frame)
        if i in (10, 50, 74):
            seen.append(
                {
                    int(box[0]): int(identity)
                    for box, identity in zip(tracked.xyxy, tracked.tracker_id)
                }
            )
    assert seen[0] == seen[1] == seen[2]
    assert len(set(seen[0].values())) == 2


def test_fragmented_raw_ids_reconnect_but_two_simultaneous_people_stay_separate():
    repair = TrackContinuity()
    frame = np.zeros((200, 200, 3), dtype=np.uint8)
    cv2.rectangle(frame, (20, 30), (90, 190), (0, 0, 220), -1)

    def detection(raw, seconds, boxes=None):
        boxes = boxes or [[20, 30, 90, 190]]
        ds = sv.Detections(
            xyxy=np.asarray(boxes, float),
            tracker_id=np.asarray(raw),
            confidence=np.full(len(raw), 0.9),
            class_id=np.zeros(len(raw), int),
        )
        return repair.update(ds, frame, seconds)

    assert detection([11], 0).tracker_id.tolist() == [0]
    assert detection([13], 0.8).tracker_id.tolist() == [0]
    assert detection([14], 4.9).tracker_id.tolist() == [0]
    both = detection([11, 14], 5.0, [[20, 30, 90, 190], [80, 30, 150, 190]])
    assert len(set(both.tracker_id)) == 2
