import time

from fastapi.testclient import TestClient

from traftrac.server import create_app


def test_discovery_presets_and_local_export_controls(tmp_path, monkeypatch):
    from traftrac import discovery

    monkeypatch.setattr(
        discovery, "usb_devices", lambda: [{"index": 0, "name": "Test USB", "path": "device-path"}]
    )
    monkeypatch.setattr(
        discovery,
        "network_devices",
        lambda: [
            {
                "name": "Test network",
                "address": "192.168.1.50",
                "service": "http://192.168.1.50/onvif/device_service",
            }
        ],
    )
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/api/devices/usb").json()[0]["name"] == "Test USB"
        assert client.post("/api/devices/network").json()[0]["name"] == "Test network"
        assert (
            client.put(
                "/api/site/config",
                json={
                    "doors": [{"id": "main", "name": "Main"}],
                    "cameras": [
                        {
                            "id": "front",
                            "name": "Front",
                            "door_id": "main",
                            "device_path": "device-path",
                        }
                    ],
                },
            ).status_code
            == 200
        )
        result = client.post(
            "/api/services/presets",
            json={"name": "Sunday", "time": "09:00", "initial_inside": 2, "cameras": ["front"]},
        )
        assert result.status_code == 200
        assert client.get("/api/services").json()["presets"][0]["name"] == "Sunday"
        assert client.get("/api/site/cameras/front/frame?at=NaN").status_code == 400
        assert client.get("/api/site/cameras/front/frame?at=1").status_code == 409
        assert client.get("/api/site/clips/not-an-id/invalid/front.mp4").status_code == 404
        started = client.post("/api/report-exports/run").json()["id"]
        end = time.monotonic() + 30
        while time.monotonic() < end:
            rows = client.get("/api/report-exports").json()
            if rows and rows[0]["status"] == "complete":
                break
            time.sleep(0.02)
        assert rows[0]["id"] == started
        assert client.get(f"/api/report-exports/{started}/manifest.json").status_code == 200
