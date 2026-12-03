import struct

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_counting import detection

from traftrac.live import decode_packet
from traftrac.server import create_app


class FakeDetector:
    provider = "CPUExecutionProvider"

    def __init__(self):
        self.index = 0

    def detect(self, frame):
        result = detection(85 - self.index * 2)
        self.index += 1
        return result


def jpeg_packet(seconds, index, width=100, height=100):
    ok, jpeg = cv2.imencode(".jpg", np.zeros((height, width, 3), dtype=np.uint8))
    assert ok
    return struct.pack("<dI", seconds, index) + jpeg.tobytes()


def test_camera_frames_count_and_save_without_a_video_file(tmp_path):
    app = create_app(tmp_path, detector_factory=lambda *_: FakeDetector())
    with TestClient(app) as client:
        with client.websocket_connect("/api/count") as socket:
            socket.send_json(
                {
                    "mode": "camera",
                    "width": 100,
                    "height": 100,
                    "fps": 10,
                    "name": "USB test",
                    "config": {"initial_inside": 2},
                }
            )
            assert socket.receive_json()["type"] == "loading"
            ready = socket.receive_json()
            assert ready["type"] == "ready"
            for i in range(25):
                socket.send_bytes(jpeg_packet(i / 10, i))
                frame = socket.receive_json()
                assert frame["type"] == "frame"
                assert all(0 <= value <= 1 for box in frame["boxes"] for value in box["box"])
            assert frame["inflow"] == 1
            assert frame["inside"] == 3
            socket.send_json({"type": "finish", "complete": True})
            assert socket.receive_json()["type"] == "finished"
        saved = client.get(f"/api/sessions/{ready['session_id']}").json()
        assert saved["summary"]["estimated_inside"] == 3
        assert saved["metadata"]["mode"] == "camera"
        assert len(saved["tracking"]) == 25
        assert (
            client.get(f"/api/sessions/{ready['session_id']}/export/timeline.csv").status_code
            == 200
        )


def test_backwards_playback_is_stopped_instead_of_double_counting(tmp_path):
    with TestClient(create_app(tmp_path, detector_factory=lambda *_: FakeDetector())) as client:
        with client.websocket_connect("/api/count") as socket:
            socket.send_json({"mode": "camera", "width": 100, "height": 100, "fps": 10})
            socket.receive_json()
            ready = socket.receive_json()
            socket.send_bytes(jpeg_packet(1, 1))
            socket.receive_json()
            socket.send_bytes(jpeg_packet(0.5, 2))
            assert socket.receive_json()["type"] == "error"
        saved = client.get(f"/api/sessions/{ready['session_id']}").json()
        assert saved["summary"]["status"] == "interrupted"


def test_original_frame_indices_survive_slow_playback_ticks(tmp_path):
    path = tmp_path / "short.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 25, (100, 100))
    for i in range(20):
        writer.write(np.full((100, 100, 3), i * 10, dtype=np.uint8))
    writer.release()
    app = create_app(tmp_path, detector_factory=lambda *_: FakeDetector())
    frames = []
    with TestClient(app) as client:
        media = client.post("/api/media/local", json={"path": str(path)}).json()
        with client.websocket_connect("/api/count") as ws:
            ws.send_json(
                dict(
                    mode="recording",
                    media_id=media["id"],
                    native_frames=True,
                    width=100,
                    height=100,
                    fps=20,
                )
            )
            assert ws.receive_json()["type"] == "loading"
            assert ws.receive_json()["type"] == "ready"
            for t in [0.02, 0.05, 0.6]:
                ws.send_json(dict(type="playhead", seconds=t))
                while (msg := ws.receive_json())["type"] != "caught_up":
                    frames.append(msg["frame"])
            ws.send_json(dict(type="finish", complete=True))
            while (msg := ws.receive_json())["type"] != "finished":
                frames.append(msg["frame"])
    assert frames == list(range(0, 20, 2))


def test_external_pages_cannot_start_local_jobs(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/media/local",
            json={"path": "private.mp4"},
            headers={"origin": "https://other.example"},
        )
        assert response.status_code == 403
        assert client.get("/").status_code == 200
        assert client.get("/static/app.js").status_code == 200


@pytest.mark.parametrize(
    "packet", [b"bad", jpeg_packet(float("nan"), 1), jpeg_packet(1, 1, width=200)]
)
def test_bad_or_resized_frames_are_rejected(packet):
    with pytest.raises(ValueError):
        decode_packet(packet, 100, 100)
