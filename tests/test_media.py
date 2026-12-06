import json
from fractions import Fraction

import av
import cv2
import numpy as np
from fastapi.testclient import TestClient

from traftrac.media import transcode
from traftrac.server import create_app


def test_recording_doorway_survives_reupload_and_restart(tmp_path):
    root = tmp_path / "data"
    guide = dict(
        line_start=[0.2, 0.8], line_end=[0.7, 0.8], door_box=[0.1, 0.1, 0.8, 0.9], reverse=True
    )
    with TestClient(create_app(root)) as client:

        def upload(shade):
            path = tmp_path / "clip.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30, (64, 64))
            writer.write(np.full((64, 64, 3), shade, dtype=np.uint8))
            writer.release()
            return client.post(
                "/api/media/upload", files={"file": ("clip.avi", path.read_bytes())}
            ).json()

        url = "/api/media/" + upload(0)["id"]
        assert client.put(url + "/guide", json=guide).is_success
        assert upload(0)["guide"] == guide
        assert upload(255)["guide"] is None
        guide.update(door_box=None, reverse=False)
        assert client.put(url + "/guide", json=guide).is_success
        assert client.put(url + "/guide", json=guide | {"line_end": [2, 0]}).status_code == 400
    with TestClient(create_app(root)) as client:
        assert client.get(url).json()["guide"] == guide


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
        upload = client.post(
            "/api/media/upload?progress=true", files={"file": ("portrait.avi", source.read_bytes())}
        )
        rows = [json.loads(row) for row in upload.text.splitlines()]
        assert rows[0]["phase"] == "prepare"
        assert any(r.get("done", 0) > 0 for r in rows)
        info = rows[-1]["media"]
        assert client.get("/api/media/" + info["id"]).json() == info
        assert "path" not in info
        failed = client.post(
            "/api/media/local?progress=true", json={"path": str(tmp_path / "missing.mp4")}
        )
        assert "error" in json.loads(failed.text.splitlines()[-1])


def test_mpeg_preview_preserves_duration_when_decoder_clock_uses_90000_ticks(tmp_path):
    source, preview = tmp_path / "research.mpg", tmp_path / "preview.mp4"
    with av.open(str(source), "w", format="mpeg") as output:
        stream = output.add_stream("mpeg2video", rate=25)
        stream.width, stream.height, stream.pix_fmt = 384, 288, "yuv420p"
        for i in range(25):
            frame = av.VideoFrame.from_ndarray(np.zeros((288, 384, 3), dtype=np.uint8), "bgr24")
            frame.pts, frame.time_base = 90000 + i * 3600, Fraction(1, 90000)
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    with av.open(str(source)) as original:
        assert next(original.decode(video=0)).time_base == Fraction(1, 90000)
    transcode(source, preview)
    with av.open(str(preview)) as result:
        stream = result.streams.video[0]
        assert stream.average_rate == 25
        frames = list(result.decode(video=0))
        assert len(frames) == 25
        assert float(stream.duration * stream.time_base) == 1
        assert float(frames[-1].pts * frames[-1].time_base) == 0.96
