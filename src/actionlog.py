"""Action log: one JSON line per state-changing event in data/logs/actions.log.

Each line holds exactly: time (local ISO 8601 with offset), action, outcome
(start, ok, refused or failed), actor (who did it), ip (the client address,
or None for a command-line run) and details (a small dict of what it was:
title, kind, service id, size, counts, duration or error text).

Never written: passwords, API keys, tokens, cookies or auth headers. A detail
whose key names one of those is written as "[redacted]", and an API key that
appears inside a text value (a query string, for example) is masked too.

The file rotates at 20 MB, keeping three backups (.1 newest to .3 oldest).
Folder: BROOMARR_ACTION_LOG_DIR when set (tests point it at a temp folder),
else set_directory() (the demo's temp state folder), else data/logs under
the repo. A write failure prints one line to stderr and never raises: a
logging error must never block the action it describes. Standard library
only, so src/ and gui/ can both use it.
"""
import datetime
import getpass
import json
import os
import re
import sys
import threading

FILE_NAME = "actions.log"
MAX_BYTES = 20 * 1024 * 1024
KEEP = 3

_SECRET_KEY = re.compile(
    r"password|passwd|token|secret|cookie|api_?key|authorization|header|"
    r"credential", re.IGNORECASE)
_SECRET_TEXT = re.compile(
    r"((?:api_?key|apikey|token|password|secret)=)[^&\s'\"]+", re.IGNORECASE)
_REDACTED = "[redacted]"
_lock = threading.Lock()
_directory = None


def set_directory(path):
    """Where the log goes when BROOMARR_ACTION_LOG_DIR is not set. The demo
    uses its temp state folder so fixture runs never reach data/logs."""
    global _directory
    _directory = path


def default_dir():
    override = os.environ.get("BROOMARR_ACTION_LOG_DIR")
    if override:
        return override
    if _directory:
        return _directory
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "data", "logs")


def os_user():
    """The operating-system user, for command-line runs and scripts."""
    try:
        return getpass.getuser() or "unknown"
    except Exception:
        return "unknown"


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _clean(value, key=None):
    if key is not None and _SECRET_KEY.search(str(key)):
        return _REDACTED
    if isinstance(value, dict):
        return {str(k): _clean(v, k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, str):
        return _SECRET_TEXT.sub(r"\1" + _REDACTED, value)
    return value


def _rotate(path):
    for n in range(KEEP, 0, -1):
        older = "%s.%d" % (path, n)
        if n == KEEP:
            if os.path.exists(older):
                os.remove(older)
            continue
        if os.path.exists(older):
            os.replace(older, "%s.%d" % (path, n + 1))
    if os.path.exists(path):
        os.replace(path, "%s.1" % path)


def _write(directory, line, max_bytes):
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, FILE_NAME)
    data = (line + "\n").encode("utf-8")
    with _lock:
        size = os.path.getsize(path) if os.path.exists(path) else 0
        if size and size + len(data) > max_bytes:
            _rotate(path)
        with open(path, "ab") as fh:
            fh.write(data)


def log(action, outcome, actor, ip=None, **details):
    """Append one event. Never raises: a failed write is reported on stderr
    and the caller carries on."""
    try:
        row = {"time": now_iso(), "action": action, "outcome": outcome,
               "actor": actor or "unknown", "ip": ip,
               "details": _clean(details)}
        line = json.dumps(row, ensure_ascii=True, default=str)
        _write(default_dir(), line, MAX_BYTES)
    except Exception as exc:
        try:
            sys.stderr.write("action log write failed: %s\n" % exc)
        except Exception:
            pass
