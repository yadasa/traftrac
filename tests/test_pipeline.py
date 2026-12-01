import cv2
import numpy as np
import pytest
from test_counting import detection

from traftrac.config import CountingConfig
from traftrac.pipeline import process_video
from traftrac.reporting import summary
from traftrac.storage import Store
from traftrac.video import inspect_video


class TestDetector:
    __test__ = False

    def __init__(self):
        self.index = 0

    def detect(self, frame):
        y = 85 - self.index * 2
        self.index += 1
        return detection(y)


def make_video(path):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 25, (100, 100))
    assert writer.isOpened()
    for _ in range(25):
        writer.write(np.zeros((100, 100, 3), dtype=np.uint8))
    writer.release()


def test_video_clock_tracker_storage_and_browser_review_work_together(tmp_path):
    source = tmp_path / "input.mp4"
    make_video(source)
    assert inspect_video(source).frames == 25
    with Store(tmp_path / "counts.db") as store:
        sid = process_video(
            source,
            CountingConfig(),
            store,
            tmp_path,
            "Test",
            detector=TestDetector(),
            save_review=True,
        )
        session = store.session(sid)
        events = store.events(sid)
        assert session["status"] == "complete"
        assert 0.95 <= session["duration_seconds"] <= 1.05
        assert summary(session, events)["inflow"] == 1
        assert 0.5 <= events[0]["seconds"] <= 0.75
    review = tmp_path / "sessions" / sid / "review.mp4"
    capture = cv2.VideoCapture(str(review))
    assert capture.read()[0]
    capture.release()


def test_partial_run_is_labeled_and_does_not_include_unprocessed_time(tmp_path):
    source = tmp_path / "input.mp4"
    make_video(source)
    with Store(tmp_path / "counts.db") as store:
        sid = process_video(
            source,
            CountingConfig(),
            store,
            tmp_path,
            "Short test",
            detector=TestDetector(),
            max_seconds=0.4,
        )
        session = store.session(sid)
        assert session["status"] == "limited"
        assert session["duration_seconds"] <= 0.4
        assert not store.events(sid)


def test_failed_analysis_preserves_already_committed_crossings(tmp_path):
    source = tmp_path / "input.mp4"
    make_video(source)

    class FailingDetector(TestDetector):
        def detect(self, frame):
            if self.index >= 22:
                raise RuntimeError("Test detector interruption")
            return super().detect(frame)

    with Store(tmp_path / "counts.db") as store:
        with pytest.raises(RuntimeError, match="Test detector interruption"):
            process_video(
                source,
                CountingConfig(),
                store,
                tmp_path,
                "Interrupted test",
                detector=FailingDetector(),
            )
        session = store.sessions()[0]
        assert session["status"] == "interrupted"
        assert summary(session, store.events(session["id"]))["inflow"] == 1
