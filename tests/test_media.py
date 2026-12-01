import av
import cv2
import numpy as np
from fastapi.testclient import TestClient

from traftrac.server import create_app


def test_preview_keeps_frame_rate_and_frames_and_supports_native_seeking(tmp_path):
    source = tmp_path / "recording.avi"
    writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"MJPG"), 30, (1922, 64))
    for i in range(6):
        writer.write(np.full((64, 1922, 3), i * 30, dtype=np.uint8))
    writer.release()
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        response = client.post("/api/media/local", json={"path": str(source)})
        assert response.status_code == 200
        media = response.json()
        assert media["info"]["fps"] == 30
        preview = app.state.media.browser_video(media["id"])
        with av.open(str(preview)) as container:
            assert container.streams.video[0].width == 1920
            assert container.streams.video[0].average_rate == 30
            assert len(list(container.decode(video=0))) == 6
        result = client.get(media["url"], headers={"Range": "bytes=0-99"})
        assert result.status_code == 206
        assert result.headers["content-type"] == "video/mp4"
        assert result.headers["content-range"].startswith("bytes 0-99/")
        assert len(result.content) == 100
