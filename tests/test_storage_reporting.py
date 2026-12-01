import json

from traftrac.cli import recording_start
from traftrac.config import CountingConfig
from traftrac.counting import Crossing
from traftrac.reporting import export_session, summary, timeline_rows
from traftrac.storage import Store


def test_saved_sessions_are_isolated_and_survive_reopening(tmp_path):
    database = tmp_path / "counts.db"
    with Store(database) as store:
        first = store.create("Service", "video.mp4", CountingConfig(initial_inside=3))
        second = store.create("Service", "video.mp4", CountingConfig())
        store.append(first, [Crossing(25, 1.0, 1, "out"), Crossing(50, 2.0, 2, "in")], 2.0)
        store.finish(first, 10, "complete")
    with Store(database) as store:
        assert summary(store.session(first), store.events(first))["estimated_inside"] == 3
        assert not store.events(second)
        assert len(store.sessions()) == 2
        folder = export_session(store, first, tmp_path)
    assert json.loads((folder / "summary.json").read_text())["inflow"] == 1
    assert (folder / "events.csv").read_text().count("\n") == 3
    assert "plotly" in (folder / "report.html").read_text(encoding="utf-8")


def test_negative_occupancy_is_visible_and_simultaneous_crossings_are_grouped(tmp_path):
    with Store(tmp_path / "counts.db") as store:
        sid = store.create("Test", "video.mp4", CountingConfig())
        store.append(
            sid,
            [Crossing(1, 0.1, 1, "out"), Crossing(2, 0.2, 2, "in"), Crossing(2, 0.2, 3, "out")],
            0.2,
        )
        rows = timeline_rows(store.session(sid), store.events(sid))
        assert [r["estimated_inside"] for r in rows] == [0, -1, -1]
        assert summary(store.session(sid), store.events(sid))["negative_occupancy_detected"]


def test_recording_time_is_separate_from_processing_time(tmp_path):
    start = recording_start("2026-12-01T09:00:00-06:00")
    with Store(tmp_path / "counts.db") as store:
        sid = store.create("Test", "video.mp4", CountingConfig(), recorded_at=start)
        store.append(sid, [Crossing(250, 10, 1, "in")], 10)
        rows = timeline_rows(store.session(sid), store.events(sid))
    assert rows[-1]["recorded_time"] == "2026-12-01T09:00:10-06:00"
