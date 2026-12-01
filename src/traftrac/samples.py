from __future__ import annotations

from pathlib import Path

from traftrac.detector import download_file

SAMPLE_SOURCE = "https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA1/"
SAMPLES = {
    "EnterExitCrossingPaths1front": "Two people cross paths at the store entrance",
    "TwoEnterShop1front": "A couple enters a store, then leaves together",
    "OneLeaveShopReenter1front": "A person leaves, then returns through the entrance",
    "TwoEnterShop3front": "Two couples enter a store, then one couple leaves",
}
SAMPLE_SHA256 = {
    "TwoEnterShop1front": "42e167669e422f462e9b3954c133d719607d398715701141381ba0987f067b9f",
    "EnterExitCrossingPaths1front": (
        "4ad6b51f756cf5c05df6017137bdb11a31bc320dd53de75aaa06a9dccf8ea7c9"
    ),
    "OneLeaveShopReenter1front": "8bc287e61b9cb9b614bb4c2e812a2db3f9d85caeb9074fbed5d9447ee916af5d",
    "TwoEnterShop3front": "096de48274f5843aea22d85ca335f478bf50cc0fc2584144206899c257db6daa",
}
# The front views share one fixed camera. IN points upward into the shop.
SAMPLE_LINE = ((0.55, 0.50), (0.83, 0.50))


def fetch_sample(name: str, directory: Path) -> Path:
    if name not in SAMPLES:
        raise ValueError("Unknown test clip.")
    url = f"https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA2/{name}/{name}.mpg"
    return download_file(url, directory / f"{name}.mpg", SAMPLE_SHA256[name])


MODERN_SAMPLES = {
    "two-couples": {
        "name": "Four arrive, two leave",
        "description": "Two couples enter, then one couple leaves · 43 seconds · 25 fps",
        "source": SAMPLE_SOURCE,
        "credit": "CAVIAR project / IST 2001 37540",
        "license": "CC BY-SA",
        "line": [list(SAMPLE_LINE[0]), list(SAMPLE_LINE[1])],
        "initial_inside": 0,
        "note": "Original 384 × 288 research footage. Full frame rate; low resolution.",
        "model": "yolox_s",
    },
    "station-group": {
        "name": "Groups at the station",
        "description": "Several groups entering a station · original 4K video · 30 fps",
        "source": "https://www.pexels.com/video/a-group-of-people-walking-into-a-building-27831075/",
        "credit": "Loveleen Cherub / Pexels",
        "license": "Pexels License",
        "url": "https://videos.pexels.com/video-files/27831075/12237145_3840_2160_30fps.mp4",
        "sha256": "2bbc41dac7e61ebd636f03917c438bb066a7e7fdcac9eff1569db3f0697be596",
        "line": [[0.29, 0.79], [0.57, 0.79]],
        "initial_inside": 0,
        "note": "A moving camera and stairs make this a harder tracking test. Mostly arrivals.",
    },
    "couple-doorway": {
        "name": "A couple arrives and leaves",
        "description": (
            "Two people entering and leaving a shop · low-resolution regression clip · 25 fps"
        ),
        "source": SAMPLE_SOURCE,
        "credit": "CAVIAR project / IST 2001 37540",
        "license": "CC BY-SA",
        "line": [list(SAMPLE_LINE[0]), list(SAMPLE_LINE[1])],
        "initial_inside": 0,
    },
}


def modern_samples():
    return [
        {"key": key, **{k: v for k, v in data.items() if k not in {"url", "sha256"}}}
        for key, data in MODERN_SAMPLES.items()
    ]


def fetch_modern_sample(key: str, directory: Path):
    if key not in MODERN_SAMPLES:
        raise ValueError("Recording not found.")
    data = MODERN_SAMPLES[key]
    if key == "two-couples":
        return fetch_sample("TwoEnterShop3front", directory), data
    if key == "couple-doorway":
        return fetch_sample("TwoEnterShop1front", directory), data
    return download_file(data["url"], directory / f"{key}.mp4", data["sha256"]), data
