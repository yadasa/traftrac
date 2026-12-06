from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from dataclasses import asdict
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import av

from traftrac.video import inspect_video


@lru_cache(maxsize=256)
def recording_digest(path, size, modified, inode):
    # Uploads get new IDs and paths. Match identical footage even after renaming.
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class MediaLibrary:
    def __init__(self, root: Path):
        self.root = root
        self.directory = root / "media"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.prepare_lock = threading.Lock()

    def register(
        self,
        source: Path,
        label: str | None = None,
        attribution: dict | None = None,
        *,
        progress=None,
    ):
        source = source.resolve()
        # The app accepts local files, but remote URLs never become server fetch targets.
        info = inspect_video(source)
        media_id = uuid.uuid4().hex
        data = {
            "id": media_id,
            "path": str(source),
            "name": label or source.name,
            "info": asdict(info),
            "attribution": attribution or {},
        }
        (self.directory / f"{media_id}.json").write_text(json.dumps(data), encoding="utf-8")
        try:
            self.browser_video(media_id, progress)
        except Exception:
            (self.directory / f"{media_id}.json").unlink(missing_ok=True)
            raise
        return self.public(data)

    def guide_path(self, data):
        source = Path(data["path"])
        stat = source.stat()
        key = recording_digest(source, stat.st_size, stat.st_mtime_ns, stat.st_ino)
        return self.root / "doorways" / f"{key}.json"

    def save_guide(self, media_id, guide):
        target = self.guide_path(self.get(media_id))
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(guide, allow_nan=False), encoding="utf-8")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def public(self, data):
        path = self.guide_path(data)
        return {k: v for k, v in data.items() if k != "path"} | {
            "guide": json.loads(path.read_text(encoding="utf-8")) if path.exists() else None,
            "url": f"/api/media/{data['id']}/video",
        }

    def get(self, media_id: str):
        if len(media_id) != 32 or any(c not in "0123456789abcdef" for c in media_id):
            raise ValueError("Recording not found.")
        path = self.directory / f"{media_id}.json"
        if not path.exists():
            raise ValueError("Recording not found.")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not Path(data["path"]).is_file():
            raise ValueError("This recording has moved or was removed.")
        return data

    def browser_video(self, media_id: str, progress=None):
        data = self.get(media_id)
        source = Path(data["path"])
        if source.suffix.lower() in {".mp4", ".m4v", ".webm"}:
            # H.264 MP4 sources play directly at their original frame rate.
            with av.open(str(source)) as container:
                codec = container.streams.video[0].codec_context.name
            if (
                codec in {"h264", "vp8", "vp9", "av1"}
                and max(data["info"]["width"], data["info"]["height"]) <= 1920
            ):
                return source
        target = self.directory / f"{media_id}-preview-v2.mp4"
        with self.prepare_lock:
            if not target.exists():
                transcode(source, target, progress)
        return target


def transcode(source: Path, target: Path, progress=None):
    """Keep all original frames; change the codec, never invent a higher source FPS."""
    temporary = target.with_name(f"{target.stem}.{uuid.uuid4().hex}.mp4")
    try:
        with av.open(str(source)) as incoming, av.open(str(temporary), "w") as output:
            original = incoming.streams.video[0]
            rate = original.average_rate or Fraction(25, 1)
            stream = output.add_stream("libx264", rate=rate)
            scale = min(1, 1920 / max(original.width, original.height))
            stream.width = int(original.width * scale) // 2 * 2
            stream.height = int(original.height * scale) // 2 * 2
            stream.pix_fmt = "yuv420p"
            stream.options = {"crf": "22", "preset": "veryfast"}
            total = original.frames if source.suffix.lower() not in {".mpg", ".mpeg"} else 0
            if progress:
                progress(0, total)
            for index, frame in enumerate(incoming.decode(video=0)):
                frame = frame.reformat(width=stream.width, height=stream.height)
                # MPEG decoders use 1/90000 ticks; retaining that base with
                # generated encoder PTS collapses the whole recording to time 0.
                frame.pts = index
                frame.time_base = Fraction(1, 1) / rate
                for packet in stream.encode(frame):
                    output.mux(packet)
                if progress:
                    progress(index + 1, total)
            for packet in stream.encode():
                output.mux(packet)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
