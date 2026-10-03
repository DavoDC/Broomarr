"""Which build is running: repo name, short sha and commit date.

Standard library only. Shared by the CLI start-up line and the GUI footer so
the two can never disagree. Falls back to "unknown" outside a git checkout
or when git is not installed; it never raises.
"""
import os
import subprocess
import time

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
    sha = date = "unknown"
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%h %cs"], cwd=root,
            capture_output=True, text=True, timeout=5,
            creationflags=_NO_WINDOW)
        parts = out.stdout.split()
        if out.returncode == 0 and len(parts) == 2:
            sha, date = parts
    except (OSError, subprocess.SubprocessError):
        pass
    return {"repo": REPO_NAME, "sha": sha, "date": date}


def format_line(info, demo=False):
    if info["sha"] == "unknown":
        line = "%s unknown" % info["repo"]
    else:
        line = "%s %s %s" % (info["repo"], info["sha"], info["date"])
    return line + (" DEMO" if demo else "")
