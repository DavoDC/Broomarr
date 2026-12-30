"""Which code is running: the git sha, read once when the process starts.

Read at import, not when a record is written, because the files on disk can
change under a running process.
"""
import os
import subprocess

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _git(*args):
    return subprocess.run(
        ("git", "-C", _ROOT) + args, capture_output=True, text=True,
        timeout=10, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.strip()


def read_stamp():
    """'<sha>', '<sha>+dirty', or 'unknown'. Never raises: a missing git must
    not stop the app."""
    try:
        sha = _git("rev-parse", "--short", "HEAD")
        dirty = _git("status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return sha + ("+dirty" if dirty else "")


STAMP = read_stamp()
