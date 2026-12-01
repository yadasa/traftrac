from __future__ import annotations

from pathlib import Path

from traftrac.detector import download_file

SAMPLE_SOURCE = "https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA1/"
SAMPLES = {
    "EnterExitCrossingPaths1front": "Two people cross paths at the store entrance",
    "TwoEnterShop1front": "A couple enters a store, then leaves together",
    "OneLeaveShopReenter1front": "A person leaves, then returns through the entrance",
}
SAMPLE_SHA256 = {
    "TwoEnterShop1front": "42e167669e422f462e9b3954c133d719607d398715701141381ba0987f067b9f",
    "EnterExitCrossingPaths1front": (
        "4ad6b51f756cf5c05df6017137bdb11a31bc320dd53de75aaa06a9dccf8ea7c9"
    ),
    "OneLeaveShopReenter1front": "8bc287e61b9cb9b614bb4c2e812a2db3f9d85caeb9074fbed5d9447ee916af5d",
}
# The front views share one fixed camera. IN points upward into the shop.
SAMPLE_LINE = ((0.55, 0.50), (0.83, 0.50))


def fetch_sample(name: str, directory: Path) -> Path:
    if name not in SAMPLES:
        raise ValueError("Unknown test clip.")
    url = f"https://homepages.inf.ed.ac.uk/rbf/CAVIARDATA2/{name}/{name}.mpg"
    return download_file(url, directory / f"{name}.mpg", SAMPLE_SHA256[name])
