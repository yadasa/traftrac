import uuid

import pytest

from traftrac.camera_runtime import CameraManager
from traftrac.site_config import Camera, Door, SiteConfig


def test_restore_committed_events_and_require_new_headcount(tmp_path):
    m = CameraManager(tmp_path, None)
    m.config = SiteConfig([Door("d", "Door")], [Camera("c", "USB", "d")])
    s = m.store.create("Sunday", 8, m.config)
    m.store.append(
        s, [dict(id="one", seconds=0, direction="in", track_id=1, door_id="d", cameras=["c"])], 0
    )
    m._restore(m.store.recoverable(m.config))
    try:
        assert m.snapshot()["inside"] == 9
        assert m.snapshot()["needs_check"]
        with pytest.raises(ValueError, match="Count changed"):
            m._adjust(1, "Check", str(uuid.uuid4()), 9, s)
        key = next(iter(m.coverage))
        m.store.coverage_end(key, 0)
        m.coverage[key]["end"] = 0
        m._adjust(0, "Verified", str(uuid.uuid4()), 9, s)
        assert not m.snapshot()["needs_check"]
        assert not m.store.get(s)["needs_check"]
    finally:
        m._finish()
        m.journal.wait()
    assert not m.store.recoverable(m.config)
    test = m.store.create("Setup", 0, m.config, test=True)
    assert not m.store.recoverable(m.config)
    assert m.store.get(test)["status"] == "interrupted"
