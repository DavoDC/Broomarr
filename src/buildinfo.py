"""Which build is running: repo name, short sha and commit date.

Standard library only. Shared by the CLI start-up line and the GUI footer so
the two can never disagree. Falls back to "unknown" outside a git checkout
or when git is not installed; it never raises.
"""
import os
import subprocess

REPO_NAME = "Broomarr"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def describe(repo_root=None):
    root = repo_root or REPO_ROOT
    sha = date = "unknown"
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%h %cs"], cwd=root,
            capture_output=True, text=True, timeout=5)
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
