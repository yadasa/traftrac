import json

from fastapi.testclient import TestClient

from traftrac.server import create_app


def test_camera_configuration_and_reports_remain_local_and_redacted(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/cameras").status_code == 200
        payload = {
            "doors": [{"id": "main", "name": "Main"}],
            "cameras": [
                {
                    "id": "one",
                    "name": "Front",
                    "door_id": "main",
                    "kind": "network",
                    "url": "rtsp://viewer:private@192.168.1.50/stream",
                }
            ],
        }
        result = client.put("/api/site/config", json=payload)
        assert result.status_code == 200
        assert "private" not in result.text
        saved = client.get("/api/site/config").json()
        assert saved["cameras"][0]["has_credentials"]
        # Saving other settings does not erase a camera's password.
        assert client.put("/api/site/config", json=saved).status_code == 200
        assert (
            json.loads((tmp_path / "camera-config.json").read_text())["cameras"][0]["password"]
            == "private"
        )
        blocked = client.put(
            "/api/site/config", json=payload, headers={"Origin": "https://outside.example"}
        )
        assert blocked.status_code == 403
        assert client.get("/api/site/cameras/missing/frame").status_code == 404
        assert (
            client.post(
                "/api/site/count/start", json={"name": "Test", "initial_inside": 0}
            ).status_code
            == 409
        )
        assert client.get("/api/site/sessions/missing/report").status_code == 404
