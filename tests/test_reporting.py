import csv
import io
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient

from traftrac.config import CountingConfig
from traftrac.counting import Crossing
from traftrac.server import create_app
from traftrac.site_config import Camera, Door, SiteConfig
from traftrac.site_report import bundle
from traftrac.site_storage import SiteStore
from traftrac.storage import Store


def populated(root):
    store = SiteStore(root / "traftrac.db")
    config = SiteConfig([Door("main", "=Main")], [Camera("front", "Front", "main")])
    sid = store.create("Sunday", 0, config)
    store.append(
        sid,
        [
            {
                "id": "one",
                "door_id": "main",
                "seconds": 1,
                "direction": "in",
                "track_id": 0,
                "cameras": ["front"],
            },
            {
                "id": "two",
                "door_id": "main",
                "seconds": 4,
                "direction": "out",
                "track_id": 0,
                "cameras": ["front"],
            },
        ],
        5,
    )
    return store, sid


def test_corrections_are_idempotent_and_keep_raw_totals_and_timing(tmp_path):
    store, sid = populated(tmp_path)
    operation = str(uuid.uuid4())
    first = store.adjust(sid, 2, 2, "Headcount <verified>", operation)
    assert store.adjust(sid, 3, 2, "Headcount <verified>", operation) == first
    with pytest.raises(ValueError, match="already used"):
        store.adjust(sid, 3, 3, "Different", operation)
    data = store.get(sid)
    assert (data["inflow"], data["outflow"], data["inside"], data["peak"]) == (1, 1, 2, 3)
    assert [r["inside"] for r in data["timeline"]] == [0, 1, 3, 2, 2]
    assert len(data["adjustments"]) == 1
    assert "Headcount &lt;verified&gt;" in store.report(sid)
    with pytest.raises(ValueError):
        store.adjust(sid, 3, 0, "Invalid", str(uuid.uuid4()))


def test_coverage_closes_on_finish_and_all_exports_share_the_ledger(tmp_path):
    store, sid = populated(tmp_path)
    gap = store.coverage_start(sid, "front", "main", "offline", 1.5)
    store.coverage_end(gap, 3)
    store.coverage_start(sid, "front", "main", "slow", 4)
    store.finish(sid, 6)
    assert [g["end"] for g in store.get(sid)["coverage"]] == [3, 6]
    cells = list(csv.reader(io.StringIO(store.csv(sid))))
    assert cells[1][2] == "'=Main"
    assert "T" in cells[1][1]
    with zipfile.ZipFile(io.BytesIO(bundle(store, sid))) as archive:
        assert set(archive.namelist()) == {
            "report.html",
            "events.csv",
            "timeline.csv",
            "adjustments.csv",
            "coverage.csv",
        }
        assert b"offline" in archive.read("coverage.csv")


def test_unified_history_filters_and_comparisons_preserve_both_session_types(tmp_path):
    store, sid = populated(tmp_path)
    with Store(tmp_path / "traftrac.db") as legacy:
        old = legacy.create("Wednesday", "clip.mp4", CountingConfig())
        legacy.append(old, [Crossing(1, 1, 0, "in")], 5)
        legacy.finish(old, 5, "complete")
    with TestClient(create_app(tmp_path)) as client:
        rows = client.get("/api/history").json()
        assert {r["kind"] for r in rows} == {"site", "video"}
        assert len(client.get("/api/history?q=Sunday&door=main").json()) == 1
        assert client.get("/api/history?start=invalid").status_code == 400
        compared = client.get(f"/api/reports/compare?ids=site:{sid},video:{old}").json()
        assert [r["inflow"] for r in compared] == [1, 1]
        assert client.get(f"/api/site/sessions/{sid}/bundle.zip").status_code == 200
        assert client.get(f"/api/site/sessions/{sid}/export/timeline.csv").status_code == 200
        assert (
            client.post(
                "/api/site/count/adjust",
                json={"delta": 1, "reason": "Check", "id": str(uuid.uuid4())},
            ).status_code
            == 409
        )
