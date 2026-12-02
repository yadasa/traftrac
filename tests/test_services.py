import json
from datetime import UTC, datetime

import pytest

from traftrac.discovery import parse_probe
from traftrac.services import LocalSettings, ReportExports, due_slot
from traftrac.site_config import Camera, Door, SiteConfig
from traftrac.site_storage import SiteStore


def test_service_settings_validate_and_roundtrip_without_credentials(tmp_path):
    settings = LocalSettings(tmp_path)
    saved = settings.save_preset(
        {"name": "Sunday", "time": "09:00", "initial_inside": 2, "cameras": ["front"]}, {"front"}
    )
    assert LocalSettings(tmp_path).get()["presets"][0] == saved
    with pytest.raises(ValueError):
        settings.save_preset({"name": "Missing camera", "cameras": ["gone"]}, {"front"})
    with pytest.raises(ValueError):
        settings.update({"exports": {"enabled": True, "time": "25:00", "days": [6], "hours": 24}})
    assert not settings.get()["clips"]


def test_export_schedule_runs_once_for_a_local_date_and_time(tmp_path):
    settings = LocalSettings(tmp_path)
    now = datetime(2026, 12, 1, 23, 45, tzinfo=UTC).astimezone()
    settings.update(
        {"exports": {"enabled": True, "time": "00:00", "days": [now.weekday()], "hours": 24}}
    )
    slot = due_slot(settings.get(), now)
    assert slot
    settings.update({"last_export_slot": slot})
    assert due_slot(settings.get(), now) is None
    assert (
        due_slot(
            {
                **settings.get(),
                "exports": {
                    "enabled": False,
                    "time": "00:00",
                    "days": [now.weekday()],
                    "hours": 24,
                },
            },
            now,
        )
        is None
    )


def test_local_export_writes_report_bundle_and_manifest(tmp_path):
    settings = LocalSettings(tmp_path)
    store = SiteStore(tmp_path / "traftrac.db")
    sid = store.create(
        "Export test", 2, SiteConfig([Door("main", "Main")], [Camera("front", "Front", "main")])
    )
    store.finish(sid, 3)
    exports = ReportExports(tmp_path, store, settings)
    exports._export("a" * 32)
    rows = exports.list_runs()
    assert rows[0]["status"] == "complete"
    assert rows[0]["files"] == [{"name": "Export test", "file": f"{sid}.zip"}]
    assert exports.file("a" * 32, f"{sid}.zip").is_file()
    with pytest.raises(ValueError):
        exports.file("..", "manifest.json")


def test_onvif_discovery_uses_advertised_name_and_local_peer_address():
    payload = (
        b"<Envelope><ProbeMatches><ProbeMatch><Scopes>"
        b"onvif://www.onvif.org/name/Front%20door</Scopes><XAddrs>"
        b"http://192.168.1.50/onvif/device_service http://example.com/unrelated"
        b"</XAddrs></ProbeMatch></ProbeMatches></Envelope>"
    )
    result = parse_probe(payload, "192.168.1.50")
    assert result == [
        {
            "name": "Front door",
            "address": "192.168.1.50",
            "service": "http://192.168.1.50/onvif/device_service",
        }
    ]
    assert parse_probe(b"<broken", "192.168.1.50") == []
    assert "password" not in json.dumps(result)
