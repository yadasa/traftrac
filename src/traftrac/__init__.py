"""Entrance crossings and estimated occupancy; local processing, temporary track IDs."""

import os

from traftrac.config import data_directory

os.environ.setdefault("MPLCONFIGDIR", str(data_directory() / "cache" / "matplotlib"))

__version__ = "0.1.0"
