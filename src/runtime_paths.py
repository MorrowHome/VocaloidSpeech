"""Read-only packaged assets and portable, app-local writable data."""

from pathlib import Path
import sys


def resource_root():
    return Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]


def app_root():
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else resource_root()


def default_runtime():
    return app_root() / "runtime" if getattr(sys, "frozen", False) else resource_root() / "outputs/portable-resource-stage"
