"""Download small CAVIAR doorway recordings from their original academic host.

The videos remain separately licensed CC BY-SA material; they are not committed.
See docs/TEST_FOOTAGE.md for attribution and limitations.
"""

from pathlib import Path

from traftrac.config import data_directory
from traftrac.detector import file_sha256
from traftrac.samples import SAMPLES, fetch_sample


def main():
    directory = data_directory() / "samples"
    for name in SAMPLES:
        path = fetch_sample(name, directory)
        print(f"{Path(path)}\n  SHA-256: {file_sha256(path)}")


if __name__ == "__main__":
    main()
