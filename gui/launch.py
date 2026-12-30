"""Windowless launcher for the GUI: `python -m gui.launch --launch` starts the
server detached and returns once it answers, so scripts/run-gui.bat can exit
at once and no console stays open.

Why not `start "" pythonw` in the bat: that child inherits the caller's
stdout and stderr pipes, so anything waiting for them to close (a CI step,
an agent's shell tool) blocks until the server exits even though cmd.exe
returned. Here the child gets DEVNULL for stdin, a log file for stdout and
stderr, close_fds and detached process flags, so it holds nothing of the
caller's.

Modes (one per call; the bat runs --launch under pythonw):
  --preflight  check python, nicegui, config (live mode) and the port; print
               every problem as [FAILED] and exit 1
  --launch     preflight, then replace a Broomarr already on the port, start
               the server detached, wait until it answers, open the browser;
               a failure is a message box (--no-dialog skips it) plus a line
               in data/logs/launch-failures.log
  --stop       stop the Broomarr on the port (console, prints the result)
  --check      one line about the Broomarr on the port: url, pid, boot id, sha,
               demo or live; exit 0 when it is running, 1 when not (read only)

Flags: --demo [--demo-scenario NAME] [--port N] (demo only), --no-browser,
--no-watch (hot reload is on by default), --no-pause (accepted, ignored).
Logs go to data/logs/ (gitignored). Standard library plus gui.data; imports
no NiceGUI and holds no safety logic.
"""
import argparse
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

from gui import config, data, guard
from gui import demo as demo_mod

import build

DETACHED_PROCESS = 0x00000008
READY_TIMEOUT_SECONDS = 40
BIND_ATTEMPTS = 3  # a just-stopped server can hold the port for a moment
BIND_RETRY_SECONDS = 2
_BIND_MARKERS = ("10048", "address already in use", "errno 98", "errno 10048")


def _read_log(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _bind_failed(log_text):
    low = log_text.lower()
    return any(m in low for m in _BIND_MARKERS)


class LaunchError(Exception):
    pass


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="python -m gui.launch")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preflight", action="store_true")
    mode.add_argument("--launch", action="store_true")
    mode.add_argument("--stop", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--demo-scenario", choices=demo_mod.SCENARIOS,
                        default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-watch", action="store_true")
    parser.add_argument("--no-pause", action="store_true")
    parser.add_argument("--no-dialog", action="store_true")
    args = parser.parse_args(argv)
    if args.port is not None and not args.demo:
        parser.error("--port is only valid together with --demo")
    if args.demo_scenario is not None and not args.demo:
        parser.error("--demo-scenario is only valid together with --demo")
    return args


def default_config_path():
    return os.path.join(config.REPO_ROOT, "config", "config.json")


def load_cfg(config_path):
    """Config as a dict, or {} when it is absent or unusable (preflight
    reports that; the port then falls back to the default)."""
    import broomarr
    try:
        return broomarr.load_config(config_path)
    except (SystemExit, ValueError, OSError):
        return {}


def resolve_port(args, cfg):
    if args.demo:
        port = args.port or demo_mod.free_port()
        if port in (config.gui_port(cfg), config.DEFAULT_GUI_PORT):
            raise LaunchError(
                "demo mode refuses port %d: it is the live GUI port. "
                "Use --port with a different one." % port)
        return port
    return config.gui_port(cfg)


def browse_url(port, host="localhost"):
    """The address a person sees or opens. Binding and probes use the IP."""
    return "http://%s:%d/" % (host, port)


def host_for(args, cfg):
    if args.demo:
        return "127.0.0.1"
    try:
        return guard.bind_host(config.gui_host(cfg),
                               cfg.get("gui_allow_non_loopback"))
    except SystemExit as exc:
        raise LaunchError(str(exc))


def pythonw_for(python_exe):
    """pythonw.exe beside python_exe, else python_exe (non-Windows)."""
    folder, name = os.path.split(python_exe)
    candidate = os.path.join(folder, "pythonw.exe")
    if name.lower().startswith("python") and os.path.exists(candidate):
        return candidate
    return python_exe


def child_argv(pythonw, args, port):
    argv = [pythonw, "-m", "gui.main"]
    if args.demo:
        argv += ["--demo", "--port", str(port)]
        if args.demo_scenario:
            argv += ["--demo-scenario", args.demo_scenario]
    return argv


def child_env(args, base):
    env = dict(base)
    if args.no_watch:
        env.pop("BROOMARR_WATCH", None)
    else:
        env["BROOMARR_WATCH"] = "1"
    return env


def log_path(port):
    return os.path.join(config.REPO_ROOT, "data", "logs",
                        "gui_%d.log" % port)


def _flags():
    if os.name != "nt":
        return 0
    return (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            | DETACHED_PROCESS)


def spawn(argv, cwd=None, env=None, log_path=None, popen=subprocess.Popen):
    """Start the server detached. stdout and stderr go to the log file (a
    file, never a pipe), stdin to DEVNULL."""
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    log = open(log_path, "wb")
    try:
        return popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                     stdout=log, stderr=subprocess.STDOUT, close_fds=True,
                     creationflags=_flags())
    finally:
        log.close()  # the child holds its own duplicate handle


# -- the port -----------------------------------------------------------------
def _connect(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


def _http_get(port):
    url = "http://127.0.0.1:%d/status.json" % port
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except OSError:
        return 0, ""


def port_state(port, connect=_connect, http_get=_http_get):
    """'free', 'ours' (answers like this GUI) or 'other'."""
    if not connect(port):
        return "free"
    status_code, body = http_get(port)
    try:
        payload = json.loads(body)
    except ValueError:
        return "other"
    if not isinstance(payload, dict):
        return "other"
    if status_code == 200 and "tabs" in payload:
        return "ours"
    if status_code == 401 and payload.get("error") == "login required":
        return "ours"
    return "other"


def _get_json(port, path):
    url = "http://127.0.0.1:%d%s" % (port, path)
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return {}


def check_instance(port, state=port_state, pids=None, get_json=_get_json):
    """What is on `port`, as data: {running, url, pid, boot_id, sha, demo}.
    Read only. `running` is true only for a Broomarr that answers; a login
    wall still counts as running but reports no sha or boot id."""
    pids = pids or listening_pids
    found = state(port)
    info = {"running": found == "ours", "port": port, "state": found,
            "url": browse_url(port), "pid": None,
            "boot_id": None, "sha": None, "demo": None}
    if found == "free":
        return info
    listening = pids(port)
    info["pid"] = listening[0] if listening else None
    if found == "ours":
        build = get_json(port, "/api/build")
        status = get_json(port, "/status.json")
        info["boot_id"] = build.get("boot_id")
        info["sha"] = status.get("build_sha")
        info["demo"] = status.get("demo")
    return info


def format_check(info):
    if info["state"] == "free":
        return "[NOT RUNNING] nothing is listening on port %d" % info["port"]
    if info["state"] == "other":
        return "[OTHER] port %d is held by another program (pid %s)" % (
            info["port"], info["pid"])
    return "[RUNNING] %s pid=%s boot_id=%s sha=%s mode=%s" % (
        info["url"], info["pid"], info["boot_id"], info["sha"],
        "demo" if info["demo"] else "live")


def parse_netstat_pids(text, port):
    """PIDs listening on `port` in `netstat -ano -p TCP` output."""
    pids = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "TCP" and parts[3] == "LISTENING":
            if parts[1].rsplit(":", 1)[-1] == str(port):
                pids.append(int(parts[4]))
    return pids


def listening_pids(port):
    try:
        if os.name == "nt":
            out = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"], capture_output=True,
                text=True, timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW).stdout
            return parse_netstat_pids(out, port)
        # POSIX only: there is no console window to flash.
        out = subprocess.run(  # window-ok
            ["lsof", "-t", "-i", "tcp:%d" % port, "-sTCP:LISTEN"],
            capture_output=True, text=True, timeout=15).stdout
        return [int(p) for p in out.split()]
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def kill_pid(pid):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                       capture_output=True, timeout=15,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        os.kill(pid, signal.SIGTERM)


def stop_instance(port, state=port_state, pids=listening_pids, kill=kill_pid,
                  sleep=time.sleep):
    """Stop the Broomarr on `port`, never anything else: 'stopped',
    'not running', or 'refused' when another program holds the port."""
    current = state(port)
    if current == "free":
        return "not running"
    if current != "ours":
        return "refused"
    for pid in pids(port):
        kill(pid)
    for _ in range(40):
        if state(port) == "free":
            return "stopped"
        sleep(0.25)
    return "refused"


def wait_ready(proc, port, timeout, ready=None, sleep=time.sleep,
               clock=time.monotonic):
    """(True, "") once the new server answers; (False, reason) when it
    exited or never answered within `timeout` seconds."""
    ready = ready or (lambda p: port_state(p) == "ours")
    start = clock()
    while True:
        if proc.poll() is not None:
            return False, ("the GUI process exited before it answered; "
                           "see data/logs/gui_%d.log" % port)
        if ready(port):
            return True, ""
        if clock() - start >= timeout:
            return False, ("the GUI did not answer on port %d within %.0f s; "
                           "see data/logs/gui_%d.log"
                           % (port, timeout, port))
        sleep(0.25)


# -- modes ----------------------------------------------------------------------
def have_module(name):
    return importlib.util.find_spec(name) is not None


def preflight(args, config_path=None, state=None):
    """Every reason a windowless start would fail silently, as strings."""
    problems = []
    state = state or port_state
    if sys.version_info < (3, 8):
        problems.append("Python 3.8 or newer is required.")
    if not have_module("nicegui"):
        problems.append("The nicegui package is missing. Run: "
                        "pip install -r gui/requirements.txt")
    config_path = config_path or default_config_path()
    if not args.demo:
        import broomarr
        try:
            broomarr.load_config(config_path)
        except SystemExit as exc:
            err = data.ConfigError.from_message(str(exc.code))
            problems.append("%s. %s %s" % (err.title, err.detail,
                                           " ".join(err.steps)))
        except (ValueError, OSError):
            problems.append("config/config.json is not valid JSON. Fix its "
                            "syntax or re-copy config/config.example.json.")
    try:
        port = resolve_port(args, load_cfg(config_path))
    except LaunchError as exc:
        problems.append(str(exc))
        return problems
    if state(port) == "other":
        problems.append("Port %d is in use by another program, not Broomarr. "
                        "Free it or choose another port." % port)
    return problems


def launch(args, config_path=None, pythonw=None, stop=stop_instance,
           spawn=spawn, wait=wait_ready, open_browser=webbrowser.open,
           out=sys.stdout, read_log=None, sleep=time.sleep):
    read_log = read_log or _read_log
    cfg = {} if args.demo else load_cfg(config_path or default_config_path())
    port = resolve_port(args, cfg)
    pythonw = pythonw or pythonw_for(sys.executable)
    result = stop(port)
    if result == "refused":
        out.write("[FAILED] Port %d is held by another program.\n" % port)
        return 1
    log = log_path(port)
    for attempt in range(1, BIND_ATTEMPTS + 1):
        proc = spawn(child_argv(pythonw, args, port), cwd=config.REPO_ROOT,
                     env=child_env(args, os.environ), log_path=log)
        ok, why = wait(proc, port, READY_TIMEOUT_SECONDS)
        if ok or attempt == BIND_ATTEMPTS or not _bind_failed(read_log(log)):
            break
        out.write("Port %d was still closing; retrying (%d of %d).\n"
                  % (port, attempt, BIND_ATTEMPTS - 1))
        sleep(BIND_RETRY_SECONDS)
    if not ok:
        out.write("[FAILED] %s\n" % why)
        return 1
    host = host_for(args, cfg)
    url = browse_url(port, "localhost" if host == "127.0.0.1" else host)
    out.write("[OK] Broomarr GUI running at %s (log: %s)\n" % (url, log))
    if not args.no_browser:
        open_browser(url)
    return 0


def _log_failure(text):
    """One line in data/logs/launch-failures.log; never raises."""
    try:
        folder = os.path.join(config.REPO_ROOT, "data", "logs")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "launch-failures.log"), "a",
                  encoding="utf-8") as fh:
            fh.write("%s %s FAILED: %s\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), build.STAMP, text))
    except OSError:
        pass


def _message_box(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "Broomarr GUI did not start",
                                         0x10)
    except Exception:  # no windll off Windows; the log line remains
        pass


class _Tee:
    """Collects launch output; pythonw has no stdout so print is optional."""

    def __init__(self):
        self.parts = []

    def write(self, text):
        self.parts.append(text)
        if sys.stdout is not None:
            sys.stdout.write(text)

    def text(self):
        return "".join(self.parts).strip()


def launch_windowless(args, config_path=None):
    """What the bat runs under pythonw: preflight, then launch. Any failure
    becomes a log line plus a message box (pythonw has no console)."""
    out = _Tee()
    try:
        problems = preflight(args, config_path or default_config_path())
        if problems:
            code, why = 1, "; ".join(problems)
        else:
            code = launch(args, config_path, out=out)
            why = out.text()
    except LaunchError as exc:
        code, why = 1, str(exc)
    if code != 0:
        _log_failure(why)
        if not args.no_dialog:
            _message_box(why)
    return code


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.stop:
        if args.demo and not args.port:
            print("[FAILED] a demo runs on a free port; pass --port N to "
                  "stop the one you started")
            return 1
        try:
            port = resolve_port(args, load_cfg(default_config_path()))
        except LaunchError as exc:
            print("[FAILED] %s" % exc)
            return 1
        result = stop_instance(port)
        print("[%s] port %d: %s" % ("OK" if result != "refused" else "FAILED",
                                    port, result))
        return 1 if result == "refused" else 0
    if args.check:
        if args.demo and not args.port:
            print("[FAILED] a demo runs on a free port; pass --port N")
            return 1
        try:
            port = resolve_port(args, load_cfg(default_config_path()))
        except LaunchError as exc:
            print("[FAILED] %s" % exc)
            return 1
        info = check_instance(port)
        print(format_check(info))
        return 0 if info["running"] else 1
    if args.launch:
        try:
            return launch_windowless(args)
        except LaunchError as exc:
            print("[FAILED] %s" % exc)
            return 1
    # --preflight, or no mode flag: check only, never start anything.
    problems = preflight(args, default_config_path())
    for problem in problems:
        print("[FAILED] %s" % problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
