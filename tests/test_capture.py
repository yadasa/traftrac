import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import av
import cv2
import numpy as np

from traftrac.capture import CameraReader
from traftrac.media import MediaLibrary
from traftrac.site_config import Camera


def wait_for(predicate, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Capture timed out")


def test_http_mjpeg_reconnects_and_replaces_old_frames(tmp_path):
    ok, jpeg = cv2.imencode(".jpg", np.zeros((64, 64, 3), dtype=np.uint8))
    assert ok
    connections = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            connections.append(time.monotonic())
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                for _ in range(30):
                    self.wfile.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(jpeg)).encode()
                        + b"\r\n\r\n"
                        + jpeg.tobytes()
                        + b"\r\n"
                    )
                    self.wfile.flush()
                    time.sleep(0.015)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    camera = Camera(
        "test",
        "HTTP camera",
        "main",
        kind="network",
        url=f"http://127.0.0.1:{server.server_port}/stream",
    )
    reader = CameraReader(camera, MediaLibrary(tmp_path))
    try:
        reader.start()
        wait_for(lambda: len(connections) >= 2 and reader.sequence >= 35)
        wait_for(lambda: reader.latest() is not None)
        packet = reader.latest()
        assert packet.image.shape == (64, 64, 3)
        assert reader.preview()[1].startswith(b"\xff\xd8")
        assert reader.frame_at(packet.timestamp) is not None
        assert reader.buffered(packet.timestamp - 0.5, packet.timestamp)
        assert packet.sequence > 1  # no queue of old frames is exposed
    finally:
        reader.stop()
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
    assert not reader.thread.is_alive()


def test_recordings_are_paced_and_retain_presentation_time(tmp_path):
    source = tmp_path / "test.mp4"
    with av.open(str(source), "w") as out:
        stream = out.add_stream("libx264", rate=10)
        stream.width = 64
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        for i in range(20):
            frame = av.VideoFrame.from_ndarray(
                np.full((64, 64, 3), i, dtype=np.uint8), format="bgr24"
            )
            frame.pts = i
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    media = MediaLibrary(tmp_path / "data")
    data = media.register(source)
    camera = Camera("test", "Recording", "main", kind="recording", media_id=data["id"])
    started = time.monotonic()
    reader = CameraReader(camera, media, origin=started)
    try:
        reader.start()
        wait_for(lambda: reader.status == "ended")
        assert time.monotonic() - started >= 1.7
        assert reader.sequence == 20
        assert abs(reader.latest().timestamp - started - 1.9) < 0.01
    finally:
        reader.stop()
