"""Which build is running: repo name, short sha and commit date.

Standard library only. Shared by the CLI start-up line and the GUI footer so
the two can never disagree. Falls back to "unknown" outside a git checkout
or when git is not installed; it never raises.
"""
import os
import subprocess
import time
from datetime import datetime

REPO_NAME = "Broomarr"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


CACHE_SECONDS = 30
# CREATE_NO_WINDOW: under pythonw every git spawn otherwise opens a console.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_cache = {}


def clear_cache():
    _cache.clear()


def describe(repo_root=None):
    """Cached per root for CACHE_SECONDS: /status.json calls this on every
    2 s browser poll, so git must not run per request."""
    root = repo_root or REPO_ROOT
    hit = _cache.get(root)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return dict(hit[1])
    info = _describe(root)
    _cache[root] = (time.monotonic(), info)
    return dict(info)


def _describe(root):
    sha = date = committed = "unknown"
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%h %cs %cI"], cwd=root,
            capture_output=True, text=True, timeout=5,
            creationflags=_NO_WINDOW)
        parts = out.stdout.split()
        if out.returncode == 0 and len(parts) >= 2:
            sha, date = parts[0], parts[1]
            if len(parts) >= 3:
                committed = parts[2]
    except (OSError, subprocess.SubprocessError):
        pass
    dirty = False
    if sha != "unknown":
        try:
            out = subprocess.run(
                ["git", "status", "--porcelain", "--untracked-files=no"],
                cwd=root, capture_output=True, text=True, timeout=5,
                creationflags=_NO_WINDOW)
            dirty = out.returncode == 0 and bool(out.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
    return {"repo": REPO_NAME, "sha": sha, "date": date,
            "committed_at": committed, "dirty": dirty}


def format_line(info, demo=False):
    if info["sha"] == "unknown":
        line = "%s unknown" % info["repo"]
    else:
        line = "%s %s %s" % (info["repo"], info["sha"], info["date"])
    return line + (" DEMO" if demo else "")


def local_commit(iso):
    """Strict ISO commit time (with offset) in the machine's local zone; None if unparseable."""
    try:
        return datetime.fromisoformat(iso).astimezone()
    except (ValueError, TypeError, OverflowError):
        return None


def clock_12h(moment):
    """'7:54pm' style: 12 hour, no leading zero, lowercase suffix. Built by hand, not %-I (Windows)."""
    hour = moment.hour % 12 or 12
    return "%d:%02d%s" % (hour, moment.minute, "am" if moment.hour < 12 else "pm")


def footer_stamp(info, now=None, demo=False):
    """The GUI footer stamp: '<sha> 7:54pm', with the commit day first
    ('28/12/2026 7:54pm') only when the commit is not from today. Never the
    app name. DEMO is kept; 'build unknown' when git could not say."""
    suffix = " DEMO" if demo else ""
    moment = None
    if info.get("sha") != "unknown":
        moment = local_commit(info.get("committed_at", "unknown"))
    if moment is None:
        return "build unknown" + suffix
    now = now or datetime.now().astimezone()
    day = "" if moment.date() == now.date() else moment.strftime("%d/%m/%Y") + " "
    sha = info["sha"] + ("+dirty" if info.get("dirty") else "")
    return "%s %s%s%s" % (sha, day, clock_12h(moment), suffix)
