"""Paths and constants shared across the GUI. No safety logic here - only
where things live on disk.
"""
import os
import sys

GUI_ROOT = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(GUI_ROOT)
SRC_DIR = os.path.join(REPO_ROOT, "src")

if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

STATE_DIR = os.path.join(REPO_ROOT, "state")
LAST_SCAN_PATH = os.path.join(STATE_DIR, "last-scan.json")
# Last Services results, so a restart paints them at once. Runtime data (gitignored).
HEALTH_PATH = os.path.join(REPO_ROOT, "data", "health.json")
QUEUE_PATH = os.path.join(STATE_DIR, "reclaim-queue.json")
HISTORY_PATH = os.path.join(STATE_DIR, "reclaim-history.json")

# Defaults for the two config.json keys below - a bare-loopback listener
# on the same port the GUI has always used, so an existing install with
# no config changes keeps working unchanged. 0.0.0.0 must never be one of
# these values, in config or here: that would publish the app to the
# whole home LAN, a strictly larger audience than the tailnet reverse
# proxy this is meant for.
DEFAULT_GUI_HOST = "127.0.0.1"
DEFAULT_GUI_PORT = 8472


def gui_host(cfg):
    return cfg.get("gui_host") or DEFAULT_GUI_HOST


def gui_port(cfg):
    return cfg.get("gui_port") or DEFAULT_GUI_PORT


def set_state_dir(path):
    """Repoint every state file at `path` (demo mode and tests use a temp
    dir so live state is never read or written). Returns the previous
    directory so a caller can restore it.
    """
    global STATE_DIR, LAST_SCAN_PATH, QUEUE_PATH, HISTORY_PATH, HEALTH_PATH
    previous = STATE_DIR
    STATE_DIR = path
    # The live health file is in data/; any other state dir keeps its own.
    HEALTH_PATH = os.path.join(
        os.path.join(REPO_ROOT, "data")
        if path == os.path.join(REPO_ROOT, "state") else path, "health.json")
    LAST_SCAN_PATH = os.path.join(path, "last-scan.json")
    QUEUE_PATH = os.path.join(path, "reclaim-queue.json")
    HISTORY_PATH = os.path.join(path, "reclaim-history.json")
    return previous
