import json
import threading
import time

import numpy as np
import pytest
import supervision as sv

from traftrac.camera_runtime import CameraManager
from traftrac.capture import CapturedFrame
from traftrac.site_config import Camera, ConfigFile, Door, SiteConfig
from traftrac.site_storage import SiteStore


def test_credentials_are_redacted_and_configuration_roundtrips(tmp_path):
    camera = Camera(
        "cam",
        "Front",
        "main",
        kind="network",
        url="rtsp://viewer:secret%40value@192.168.1.50:554/stream",
    )
    assert camera.url == "rtsp://192.168.1.50:554/stream"
    assert camera.password == "secret@value"
    assert "secret" not in json.dumps(camera.public())
    assert "viewer:secret%40value@" in camera.stream_url()
    config = SiteConfig([Door("main", "Main")], [camera])
    file = ConfigFile(tmp_path)
    file.save(config)
    assert file.load().cameras[0].password == "secret@value"


def test_invalid_calibration_and_unmapped_combined_views_are_rejected():
    with pytest.raises(ValueError):
        Camera("cam", "Front", "main", floor_points=[[0, 0], [1, 1], [0, 1], [1, 0]])
    with pytest.raises(ValueError):
        Camera("cam", "Front", "main", kind="network", url="file:///private.mp4")
    config = SiteConfig([Door("main", "Main", mode="fused")], [Camera("cam", "Front", "main")])
    with pytest.raises(ValueError, match="four floor corners"):
        config.validate_counting()


def test_shared_baseline_is_applied_once_and_door_events_are_not_deduplicated(tmp_path):
    config = SiteConfig([Door("main", "Main"), Door("side", "Side")], [])
    store = SiteStore(tmp_path / "data.db")
    session = store.create("<Service>", 3, config)
    events = [
        {
            "id": "one",
            "door_id": "main",
            "track_id": 0,
            "seconds": 1,
            "direction": "in",
            "cameras": ["a"],
        },
        {
            "id": "two",
            "door_id": "side",
            "track_id": 0,
            "seconds": 1,
            "direction": "in",
            "cameras": ["b"],
        },
    ]
    store.append(session, events, 2)
    store.append(session, events, 2)
    store.finish(session, 3)
    saved = store.get(session)
    assert saved["inside"] == 5
    assert saved["inflow"] == 2
    assert saved["timeline"][-1]["seconds"] == 3
    assert "&lt;Service&gt;" in store.report(session)
    assert "Main" in store.csv(session)


class FakeReader:
    def __init__(self, camera, media, origin=None):
        self.camera = camera
        self.origin = origin
        self.stop_event = threading.Event()
        self.frame = None
        self.sequence = 0
        self.status = "connecting"
        self.error = ""
        self.fps = 25

    def start(self):
        def run():
            for i in range(70):
                if self.stop_event.is_set():
                    return
                image = np.full((100, 100, 3), max(0, i - 20), dtype=np.uint8)
                self.sequence = i + 1
                self.frame = CapturedFrame(i + 1, time.monotonic(), image)
                self.status = "online"
                if self.stop_event.wait(0.04):
                    return
            self.status = "ended"

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def latest(self):
        return self.frame

    def preview(self):
        return self.sequence, None

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=2)
        self.status = "stopped"


class FakeDetector:
    provider = "CPUExecutionProvider"

    def detect(self, frame):
        step = int(frame[0, 0, 0])
        y = 85 - step * 1.3
        return sv.Detections(
            xyxy=np.array([[35, y - 25, 55, y]], float),
            confidence=np.array([0.9]),
            class_id=np.array([0]),
        )


def wait_for(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Condition timed out")


def test_recordings_wait_for_session_storage_before_starting(tmp_path):
    from traftrac.media import MediaLibrary

    manager = CameraManager(tmp_path, MediaLibrary(tmp_path), lambda *_: FakeDetector(), FakeReader)
    config = SiteConfig(
        [Door("main", "Main")], [Camera("a", "Front", "main", kind="recording", media_id="a" * 32)]
    )
    manager.save_config(config)
    entered, release = threading.Event(), threading.Event()
    original = manager.store.create

    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    manager.store.create = delayed
    result = []
    starter = None
    try:
        manager.start()
        wait_for(lambda: manager.ready and manager.readers["a"].latest())
        starter = threading.Thread(target=lambda: result.append(manager.start_count("Test", 0)))
        starter.start()
        assert entered.wait(3)
        assert manager.snapshot()["preparing"]
        assert manager.readers["a"].stop_event.is_set()
        with pytest.raises(ValueError, match="in progress"):
            manager.save_config(config)
        started = time.monotonic()
        release.set()
        starter.join(timeout=5)
        assert result
        assert manager.readers["a"].origin >= started
    finally:
        release.set()
        if starter:
            starter.join(timeout=5)
        manager.stop()


@pytest.mark.parametrize("overlapping", [True, False])
def test_runtime_combines_views_or_sums_doors_with_one_baseline(tmp_path, overlapping):
    from traftrac.config import CountingConfig
    from traftrac.media import MediaLibrary

    manager = CameraManager(tmp_path, MediaLibrary(tmp_path), lambda *_: FakeDetector(), FakeReader)
    points = [[0, 0], [1, 0], [1, 1], [0, 1]]
    doors = [Door("main", "Main", mode="fused" if overlapping else "primary")]
    if not overlapping:
        doors.append(Door("side", "Side"))
    cameras = [
        Camera("a", "Front", "main", kind="recording", media_id="a" * 32, floor_points=points),
        Camera(
            "b",
            "Side",
            "main" if overlapping else "side",
            kind="recording",
            media_id="b" * 32,
            floor_points=points,
        ),
    ]
    config = SiteConfig(doors, cameras, CountingConfig(lost_seconds=3), target_fps=30)
    manager.save_config(config)
    try:
        manager.start()
        wait_for(lambda: manager.ready and all(r.latest() for r in manager.readers.values()))
        session = manager.start_count("Test", 3)
        wait_for(lambda: not manager.count, timeout=10)
        wait_for(lambda: not manager.snapshot()["saving"], timeout=60)
        saved = manager.store.get(session)
        assert saved["inflow"] == (1 if overlapping else 2)
        assert saved["inside"] == (4 if overlapping else 5)
        assert saved["status"] == "complete"
        assert manager.snapshot()["error"] == ""
    finally:
        manager.stop()
