"""Stopping a run by hand. The front end writes the run's process ID into data/stop-run; the run looks for its own ID at every
safe point and stops there, never between a click on Submit and its result. A file left behind can't stop another run."""
from __future__ import annotations

import os

from . import config


def _path():
    return config.DATA_DIR / "stop-run"


def ask_to_stop(pid: int) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _path().write_text(str(pid), encoding="utf-8")


def stop_requested() -> bool:
    try:
        return _path().read_text(encoding="utf-8").strip() == str(os.getpid())
    except OSError:
        return False


def clear() -> None:
    _path().unlink(missing_ok=True)
