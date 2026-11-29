"""Paths and mode shared by the web app and the frozen Windows service."""
import os
import sys
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
VERSION = "0.6.0"


def desktop():
    return os.environ.get("RURALDOC_DESKTOP") == "1"


def clinic():
    return desktop() and os.environ.get("RURALDOC_PROFILE") == "clinic"


def data_home():
    return Path(os.environ["RURALDOC_DATA_DIR"])
