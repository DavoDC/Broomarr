"""Perf log: one JSON line per timed action in data/logs/perf.jsonl.

Each line holds exactly: time (ISO 8601 with offset), sha (running build), action (a fixed name
such as tab-build, render-rows, popup-build or scan), ms (elapsed, one
decimal) and items (how many rows the action covered). Titles, names and
paths are never written.

The file rotates past 1 MB: the full file moves to perf.jsonl.1 (one backup,
replaced each time), so the logs never grow past about 2 MB. Every failure is
swallowed: a logging error must never break a page build, and nothing is
printed. Standard library only.
"""
import contextlib
import datetime
import json
import os
import threading
import time

import build

FILE_NAME = "perf.jsonl"
MAX_BYTES = 1000000
_lock = threading.Lock()
_directory = None


def set_directory(path):
    """Where the log goes when BROOMARR_PERF_LOG_DIR is not set. The demo
    points it at its temp state folder before its first timed action."""
    global _directory
    _directory = path


def default_dir():
    """BROOMARR_PERF_LOG_DIR when set (tests and subprocess servers), else
    the set_directory() folder (the demo's temp state folder), else
    data/logs under the repo."""
    override = os.environ.get("BROOMARR_PERF_LOG_DIR")
    if override:
        return override
    if _directory:
        return _directory
    from gui import config
    return os.path.join(config.REPO_ROOT, "data", "logs")


def record(action, ms, items=0, directory=None):
    """Append one line. Returns None and never raises."""
    try:
        folder = directory or default_dir()
        line = json.dumps({
            "time": datetime.datetime.now().astimezone().isoformat(
                timespec="seconds"),
            "sha": build.STAMP,
            "action": str(action),
            "ms": round(float(ms), 1),
            "items": int(items),
        }) + "\n"
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, FILE_NAME)
        with _lock:
            if os.path.exists(path) and os.path.getsize(path) > MAX_BYTES:
                os.replace(path, path + ".1")
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        return None
    return None


@contextlib.contextmanager
def timed(action, items=0, directory=None):
    """Time the block and record it. An error in the block still gets its
    line and then propagates unchanged."""
    start = time.perf_counter()
    try:
        yield
    finally:
        record(action, (time.perf_counter() - start) * 1000.0, items,
               directory=directory)
