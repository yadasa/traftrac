"""Door/camera configuration. Credentials are never returned by the API."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import cv2
import numpy as np

from traftrac.config import CountingConfig


def identifier(value: str):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", value):
        raise ValueError("IDs may contain letters, numbers, hyphens, and underscores.")


@dataclass
class Door:
    id: str
    name: str
    mode: str = "primary"
    primary_camera: str = ""
    width: float = 3.0
    depth: float = 3.0
    line_start: tuple = (0.1, 0.5)
    line_end: tuple = (0.9, 0.5)
    reverse: bool = False
    merge_distance: float = 0.45
    max_skew: float = 0.2
    door_box: list | None = None

    def __post_init__(self):
        identifier(self.id)
        if not self.name.strip() or len(self.name) > 100:
            raise ValueError("Enter a door name of 1–100 characters.")
        if self.mode not in {"primary", "fused"}:
            raise ValueError("Choose one view or combined views.")
        if not all(math.isfinite(x) and 0.2 <= x <= 50 for x in (self.width, self.depth)):
            raise ValueError("Floor dimensions must be between 0.2 and 50 metres.")
        if not 0.05 <= self.merge_distance <= 2 or not 0.02 <= self.max_skew <= 1:
            raise ValueError("Invalid matching distance or synchronization window.")
        CountingConfig(line_start=self.line_start, line_end=self.line_end, door_box=self.door_box)


@dataclass
class Camera:
    id: str
    name: str
    door_id: str
    kind: str = "usb"
    device: int = 0
    device_path: str = ""
    url: str = ""
    username: str = ""
    password: str = ""
    media_id: str = ""
    enabled: bool = True
    floor_points: list | None = None
    latency_ms: float = 0
    line_start: tuple = (0.15, 0.6)
    line_end: tuple = (0.85, 0.6)
    reverse: bool = False
    crop: list | None = None
    door_box: list | None = None

    def __post_init__(self):
        identifier(self.id)
        if not self.name.strip() or len(self.name) > 100:
            raise ValueError("Enter a camera name of 1–100 characters.")
        if self.kind not in {"usb", "network", "recording"}:
            raise ValueError("Choose USB, network, or recording.")
        if not isinstance(self.device, int) or not 0 <= self.device <= 16:
            raise ValueError("USB device index must be between 0 and 16.")
        if not isinstance(self.device_path, str) or len(self.device_path) > 4096:
            raise ValueError("Invalid USB device path.")
        if self.kind == "network":
            parsed = urlsplit(self.url)
            if parsed.scheme not in {"rtsp", "rtsps", "http", "https"} or not parsed.hostname:
                raise ValueError("Enter an RTSP or HTTP video stream URL.")
            if parsed.fragment:
                raise ValueError("Stream URLs cannot contain fragments.")
            if parsed.username is not None:
                self.username = unquote(parsed.username)
                self.password = unquote(parsed.password or "")
            host = parsed.hostname
            if ":" in host:
                host = f"[{host}]"
            try:
                host += f":{parsed.port}" if parsed.port else ""
            except ValueError as exc:
                raise ValueError("Invalid camera port.") from exc
            self.url = urlunsplit((parsed.scheme, host, parsed.path, parsed.query, ""))
        if self.kind == "recording" and not re.fullmatch(r"[a-f0-9]{32}", self.media_id):
            raise ValueError("Select a recording first.")
        if not math.isfinite(self.latency_ms) or not 0 <= self.latency_ms <= 5000:
            raise ValueError("Camera delay must be between 0 and 5000 ms.")
        CountingConfig(line_start=self.line_start, line_end=self.line_end, door_box=self.door_box)
        if self.floor_points is not None:
            points = np.asarray(self.floor_points, dtype=np.float32)
            if points.shape != (4, 2) or not np.isfinite(points).all():
                raise ValueError("Select four matching floor corners.")
            if (points < 0).any() or (points > 1).any():
                raise ValueError("Floor points must lie in the image.")
            if not cv2.isContourConvex(points) or abs(cv2.contourArea(points)) < 0.002:
                raise ValueError("Floor corners must form a non-crossing quadrilateral.")
        if self.crop is not None:
            if len(self.crop) != 4 or not all(math.isfinite(v) and 0 <= v <= 1 for v in self.crop):
                raise ValueError("Invalid detection area.")
            x1, y1, x2, y2 = self.crop
            if x2 - x1 < 0.05 or y2 - y1 < 0.05:
                raise ValueError("Detection area is too small.")

    def stream_url(self):
        parsed = urlsplit(self.url)
        auth = ""
        if self.username:
            auth = quote(self.username, safe="") + ":" + quote(self.password, safe="") + "@"
        return urlunsplit((parsed.scheme, auth + parsed.netloc, parsed.path, parsed.query, ""))

    def public(self):
        return {k: v for k, v in asdict(self).items() if k not in {"username", "password"}} | {
            "has_credentials": bool(self.username or self.password)
        }


@dataclass
class SiteConfig:
    doors: list[Door] = field(default_factory=list)
    cameras: list[Camera] = field(default_factory=list)
    tracking: CountingConfig = field(
        default_factory=lambda: CountingConfig(
            model="yolox_s",
            tracker="botsort",
            appearance=True,
            lost_seconds=3,
            crossing_margin=0.025,
        )
    )
    target_fps: float = 15.0
    device: str = "auto"

    @classmethod
    def from_dict(cls, data):
        config = cls(
            doors=[Door(**d) for d in data.get("doors", [])],
            cameras=[
                Camera(**{k: v for k, v in c.items() if k != "has_credentials"})
                for c in data.get("cameras", [])
            ],
            tracking=CountingConfig(
                **data.get(
                    "tracking",
                    {
                        "model": "yolox_s",
                        "tracker": "botsort",
                        "appearance": True,
                        "lost_seconds": 3,
                        "crossing_margin": 0.025,
                    },
                )
            ),
            target_fps=float(data.get("target_fps", 15)),
            device=data.get("device", "auto"),
        )
        if len(config.doors) > 16 or len(config.cameras) > 16:
            raise ValueError("This prototype supports up to 16 doors and cameras.")
        if not math.isfinite(config.target_fps) or not 1 <= config.target_fps <= 30:
            raise ValueError("Tracking rate must be 1–30 fps.")
        if config.device not in {"auto", "cpu"}:
            raise ValueError("Choose automatic acceleration or CPU.")
        for group in (config.doors, config.cameras):
            if len({x.id for x in group}) != len(group):
                raise ValueError("IDs must be unique.")
        doors = {d.id for d in config.doors}
        for camera in config.cameras:
            if camera.door_id not in doors:
                raise ValueError("Each camera needs a door.")
        usb = [c.device for c in config.cameras if c.enabled and c.kind == "usb"]
        if len(set(usb)) != len(usb):
            raise ValueError("A USB device can only be opened once.")
        return config

    def validate_counting(self):
        enabled = [c for c in self.cameras if c.enabled]
        if not enabled:
            raise ValueError("Add and enable a camera.")
        for door in self.doors:
            views = [c for c in enabled if c.door_id == door.id]
            if not views:
                raise ValueError(f"{door.name}: no enabled camera.")
            if door.mode == "fused" and any(c.floor_points is None for c in views):
                raise ValueError(f"{door.name}: map the same four floor corners in every view.")
            if (
                door.mode == "primary"
                and door.primary_camera
                and not any(c.id == door.primary_camera for c in views)
            ):
                raise ValueError(f"{door.name}: select an enabled counting camera.")

    def public(self):
        return {
            "doors": [asdict(d) for d in self.doors],
            "cameras": [c.public() for c in self.cameras],
            "tracking": self.tracking.to_dict(),
            "target_fps": self.target_fps,
            "device": self.device,
        }


class ConfigFile:
    def __init__(self, root: Path):
        self.path = root / "camera-config.json"

    def load(self):
        return (
            SiteConfig.from_dict(json.loads(self.path.read_text(encoding="utf-8")))
            if self.path.exists()
            else SiteConfig()
        )

    def save(self, config: SiteConfig):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(config), indent=2), encoding="utf-8")
        temporary.replace(self.path)
