"""Dev hot reload for the GUI: watches gui/ and src/ .py files and restarts
the whole process in place (os.execv) so an edit takes effect without anyone
closing anything. The open page notices the restart through the boot_id in
/api/build and reloads itself (see reload_snippet).

Two ways a restart triggers:

  - Explicit: touch TRIGGER_PATH and the next poll restarts at once.
  - Passive: once the watched files have been quiet for DEBOUNCE_SECONDS.

A passive change also waits until it is committed, so a half-built feature
never reaches the running app; the trigger file skips that wait.

Either way every watched .py file must compile first; a syntax error only
logs a warning and keeps the old working process. A green syntax check does
not prove the new code survives at runtime, so verify /status.json after a
risky edit. Enabled only when BROOMARR_WATCH=1 (scripts/run-gui.bat sets it
unless --no-watch). Standard library only, no safety logic, and it knows
nothing about sockets.
"""
import hashlib
import json
import logging
import os
import subprocess
import sys
import threading
import time

log = logging.getLogger(__name__)

POLL_SECONDS = 1.0
POLL_INTERVAL_MS = 2000  # the page poll; gui/status.py reports it as poll_interval
DEBOUNCE_SECONDS = 1.5

GUI_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(GUI_DIR)
WATCH_DIRS = [GUI_DIR, os.path.join(PROJECT_ROOT, "src")]

# Touch this file to reload immediately (consumed on read). data/ is
# gitignored runtime state.
TRIGGER_PATH = os.path.join(PROJECT_ROOT, "data", "reload.trigger")

WATCH_ENV_VAR = "BROOMARR_WATCH"


def watch_enabled():
    return os.environ.get(WATCH_ENV_VAR) == "1"


def _py_files(watch_dirs):
    for watch_dir in watch_dirs:
        for root, dirs, files in os.walk(watch_dir):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                if name.endswith(".py"):
                    yield os.path.join(root, name)


def snapshot(watch_dirs):
    """{path: mtime} for every .py file under the watched dirs."""
    snap = {}
    for path in _py_files(watch_dirs):
        try:
            snap[path] = os.path.getmtime(path)
        except OSError:
            pass
    return snap


def compute_build_id(watch_dirs=None, start_marker=None):
    """Process start marker plus a short hash of the watched files' mtimes:
    changes on every restart and on every edit."""
    if start_marker is None:
        start_marker = "%d-%d" % (os.getpid(), time.time_ns())
    snap = snapshot(watch_dirs or WATCH_DIRS)
    digest = hashlib.sha1(
        repr(sorted(snap.items())).encode("utf-8")).hexdigest()[:8]
    return "%s-%s" % (start_marker, digest)


def check_syntax(watch_dirs):
    """Compile-check every watched .py in memory: (True, None) or
    (False, "path: error")."""
    for path in _py_files(watch_dirs):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                compile(fh.read(), path, "exec")
        except SyntaxError as exc:
            return False, "%s: %s" % (path, exc)
        except OSError:
            pass
    return True, None


_PRE_EXEC_HOOKS = []


def add_pre_exec_hook(hook):
    """Run `hook()` just before a restart replaces the process (the tray
    removes its icon here, since execv skips atexit)."""
    _PRE_EXEC_HOOKS.append(hook)


def _restart():
    for hook in list(_PRE_EXEC_HOOKS):
        try:
            hook()
        except Exception:  # noqa: BLE001 - a hook must never block a restart
            log.warning("pre-exec hook failed", exc_info=True)
    os.environ["BROOMARR_HOT_RELOAD_RESTART"] = "1"
    # orig_argv keeps `-m gui.main`; sys.argv[0] would be a bare file path.
    args = list(getattr(sys, "orig_argv", None)
                or [sys.executable] + sys.argv)[1:]
    try:
        os.execv(sys.executable, [sys.executable] + args)
    except OSError:
        # Seen on Windows as ENOMEM; start the replacement ourselves.
        log.warning("execv failed, starting a new process", exc_info=True)
        subprocess.Popen([sys.executable] + args,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        os._exit(0)


def uncommitted(watch_dirs):
    """True while git reports changes under the watched dirs. False when git
    cannot say (not installed, not a checkout), so the reload still happens."""
    for watch_dir in watch_dirs:
        try:
            result = subprocess.run(
                ["git", "status", "--porcelain", "--", "."], cwd=watch_dir,
                capture_output=True, text=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0 and result.stdout.strip():
            return True
    return False


def safe_poll(watcher):
    """One tick that cannot kill the watcher thread; a failed restart is
    tried again on the next tick."""
    try:
        return watcher.poll()
    except Exception:  # noqa: BLE001 - a dead watcher fails silently
        log.warning("hot reload failed, will retry", exc_info=True)
        return False


class Watcher:
    """poll() is one tick: True when it restarted (or would have, with an
    injected `restart`)."""

    def __init__(self, watch_dirs=None, trigger_path=None,
                 debounce_seconds=DEBOUNCE_SECONDS, restart=_restart,
                 busy=uncommitted):
        self.watch_dirs = list(watch_dirs or WATCH_DIRS)
        self.trigger_path = trigger_path or TRIGGER_PATH
        self.debounce = debounce_seconds
        self.restart = restart
        self.busy = busy
        self.baseline = snapshot(self.watch_dirs)
        self.previous = self.baseline
        self.stable_since = None

    def poll(self):
        if os.path.exists(self.trigger_path):
            try:
                os.remove(self.trigger_path)
            except OSError:
                pass
            ok, error = check_syntax(self.watch_dirs)
            if not ok:
                log.warning("Reload triggered but not restarting, "
                            "syntax error: %s", error)
                return False
            log.info("Reload triggered explicitly, restarting")
            self.restart()
            return True

        current = snapshot(self.watch_dirs)
        if current == self.baseline:
            self.stable_since = None
            self.previous = current
            return False
        if current != self.previous:
            self.stable_since = time.time()
            self.previous = current
            return False
        if (self.stable_since is None
                or time.time() - self.stable_since < self.debounce):
            return False
        if self.busy(self.watch_dirs):
            return False  # asked again next tick, until it is committed
        ok, error = check_syntax(self.watch_dirs)
        if not ok:
            log.warning("Change detected but not restarting, "
                        "syntax error: %s", error)
            # Wait for the next edit rather than re-checking every tick.
            self.baseline = current
            return False
        log.info("Code change detected, restarting")
        self.restart()
        return True


def start_watcher(poll_interval=POLL_SECONDS):
    """Run a Watcher in a daemon thread."""
    os.makedirs(os.path.dirname(TRIGGER_PATH), exist_ok=True)
    watcher = Watcher()

    def loop():
        while True:
            time.sleep(poll_interval)
            safe_poll(watcher)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    log.info("Hot-reload watcher started for %s", watcher.watch_dirs)
    return thread


def _js_string(value):
    return json.dumps(value).replace("</", "<\\/")


def reload_snippet(build_id):
    """Page script: poll /api/build and reload when its boot_id differs from
    the one this page was served with (a restart or an edit). Failures while
    the server restarts are ignored."""
    return (
        "<script>(function(){var mine=%s;"
        "setInterval(function(){fetch('/api/build',{cache:'no-store'})"
        ".then(function(r){return r.ok?r.json():null})"
        ".then(function(s){if(window.__debug)window.__debug.last_poll=Date.now();"
        "if(s&&s.boot_id&&s.boot_id!==mine)"
        "location.reload();}).catch(function(){});},%d);})();</script>"
        % (_js_string(build_id), POLL_INTERVAL_MS))
