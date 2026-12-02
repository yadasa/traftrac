import json
import time
import uuid

import av
import cv2
import numpy as np

from traftrac.clips import ClipArchive, clip_catalogue
from traftrac.services import LocalSettings


def test_optional_review_clips_keep_source_timing_and_respect_storage_limit(tmp_path):
    settings = LocalSettings(tmp_path)
    settings.update({"clips": True, "clip_limit_mb": 64})
    archive = ClipArchive(tmp_path, settings)
    sid, event_id = uuid.uuid4().hex, uuid.uuid4().hex
    frames = []
    for index in range(41):
        ok, image = cv2.imencode(".jpg", np.full((64, 96, 3), index * 5, np.uint8))
        assert ok
        frames.append((8 + index * 0.1, image.tobytes()))

    class Reader:
        def buffered(self, start, end):
            return [(t, jpeg) for t, jpeg in frames if start <= t <= end]

    try:
        archive.begin()
        archive.add(
            sid,
            {"id": event_id, "seconds": 3, "direction": "in", "cameras": ["front"]},
            10,
            camera_ids=["front", "side", "offline"],
        )
        archive.tick(12.1, {"front": Reader(), "side": Reader(), "other_door": Reader()})
        end = time.monotonic() + 30
        while time.monotonic() < end and not clip_catalogue(tmp_path, sid):
            time.sleep(0.02)
        sources = {c["id"]: c for c in clip_catalogue(tmp_path, sid)[0]["cameras"]}
        assert set(sources) == {"front", "side", "offline"}
        assert sources["side"]["status"] == "ready"
        assert sources["offline"]["status"] == "unavailable"
        assert (tmp_path / "clips" / sid / event_id / "side.mp4").is_file()
        metadata = sources["front"]
        assert metadata["status"] == "ready"
        path = tmp_path / "clips" / sid / event_id / "front.mp4"
        with av.open(str(path)) as source:
            decoded = list(source.decode(video=0))
            assert len(decoded) == 41
            assert abs(float(decoded[-1].time) - 4) < 0.05
        assert metadata["start_offset"] == -2
        archive.used = 64 * 1024 * 1024
        second = uuid.uuid4().hex
        archive.add(sid, {"id": second, "seconds": 3, "direction": "out", "cameras": ["front"]}, 10)
        archive.tick(12.1, {"front": Reader()})
        end = time.monotonic() + 10
        while time.monotonic() < end and len(clip_catalogue(tmp_path, sid)) < 2:
            time.sleep(0.02)
        saved = json.loads((tmp_path / "clips" / sid / second / "metadata.json").read_text())
        assert saved["cameras"][0]["status"] == "unavailable"
        assert not (tmp_path / "clips" / sid / second / "front.mp4").exists()
    finally:
        archive.close()
