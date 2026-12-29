"""GUI-4: the windowless launcher logic, tested without starting a server."""
import io
import json
import os
import subprocess

import pytest

from gui import config, launch

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# -- argv / args -------------------------------------------------------------
def test_child_argv_live_has_no_demo_flags():
    args = launch.parse_args([])
    assert launch.child_argv("pw", args, 8472) == ["pw", "-m", "gui.main"]


def test_child_argv_demo_carries_port_and_scenario():
    args = launch.parse_args(["--demo", "--demo-scenario", "watcher-mismatch",
                              "--port", "8474"])
    assert launch.child_argv("pw", args, 8474) == [
        "pw", "-m", "gui.main", "--demo", "--port", "8474",
        "--demo-scenario", "watcher-mismatch"]


def test_port_flag_needs_demo():
    with pytest.raises(SystemExit):
        launch.parse_args(["--port", "9000"])


def test_demo_port_defaults_and_refuses_the_live_port():
    args = launch.parse_args(["--demo"])
    assert launch.resolve_port(args, {}) not in (0, 8472)
    assert launch.demo_mod.DEMO_PORT == 0
    live = launch.parse_args(["--demo", "--port", "8472"])
    with pytest.raises(launch.LaunchError):
        launch.resolve_port(live, {})


def test_live_port_comes_from_config():
    assert launch.resolve_port(launch.parse_args([]), {"gui_port": 9100}) \
        == 9100
    assert launch.resolve_port(launch.parse_args([]), {}) == 8472


def test_env_enables_watch_unless_no_watch():
    on = launch.child_env(launch.parse_args([]), {"A": "1"})
    assert on["BROOMARR_WATCH"] == "1" and on["A"] == "1"
    off = launch.child_env(launch.parse_args(["--no-watch"]), {})
    assert off.get("BROOMARR_WATCH") != "1"


# -- spawn --------------------------------------------------------------------
def test_spawn_detaches_from_every_caller_handle(tmp_path):
    seen = {}

    def popen(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return "proc"

    log = tmp_path / "gui.log"
    assert launch.spawn(["pw"], cwd="c", env={}, log_path=str(log),
                        popen=popen) == "proc"
    kw = seen["kw"]
    assert kw["stdin"] == subprocess.DEVNULL
    assert kw["close_fds"] is True
    assert kw["stdout"] is not subprocess.PIPE
    assert kw["stdout"] is not None and kw["stderr"] is not None
    assert log.exists()
    if os.name == "nt":
        flags = kw["creationflags"]
        assert flags & subprocess.CREATE_NO_WINDOW
        assert flags & subprocess.CREATE_NEW_PROCESS_GROUP
        assert flags & launch.DETACHED_PROCESS


def test_log_path_is_under_the_gitignored_data_folder():
    path = launch.log_path(8473)
    rel = os.path.relpath(path, REPO).replace("\\", "/")
    assert rel.startswith("data/logs/")
    ignored = open(os.path.join(REPO, ".gitignore")).read()
    assert "data/" in ignored


# -- port state / kill ----------------------------------------------------------
NETSTAT = """
  Proto  Local Address          Foreign Address        State           PID
  TCP    127.0.0.1:8473         0.0.0.0:0              LISTENING       4242
  TCP    127.0.0.1:84730        0.0.0.0:0              LISTENING       999
  TCP    127.0.0.1:8473         127.0.0.1:50000        ESTABLISHED     4242
  TCP    0.0.0.0:80             0.0.0.0:0              LISTENING       4
"""


def test_parse_netstat_finds_only_the_listener_on_that_port():
    assert launch.parse_netstat_pids(NETSTAT, 8473) == [4242]
    assert launch.parse_netstat_pids(NETSTAT, 8474) == []


def test_port_state_free_ours_other():
    assert launch.port_state(1, connect=lambda p: False) == "free"
    ours = json.dumps({"tabs": [], "counts": {}})
    assert launch.port_state(1, connect=lambda p: True,
                             http_get=lambda p: (200, ours)) == "ours"
    login = json.dumps({"error": "login required"})
    assert launch.port_state(1, connect=lambda p: True,
                             http_get=lambda p: (401, login)) == "ours"
    assert launch.port_state(1, connect=lambda p: True,
                             http_get=lambda p: (200, "<html>")) == "other"
    assert launch.port_state(1, connect=lambda p: True,
                             http_get=lambda p: (404, "")) == "other"


def test_stop_kills_ours_and_leaves_strangers_alone():
    killed = []
    states = iter(["ours", "free"])
    out = launch.stop_instance(
        8473, state=lambda p: next(states), pids=lambda p: [4242],
        kill=killed.append, sleep=lambda s: None)
    assert killed == [4242] and out == "stopped"

    killed.clear()
    out = launch.stop_instance(8473, state=lambda p: "other",
                               pids=lambda p: [7], kill=killed.append,
                               sleep=lambda s: None)
    assert killed == [] and out == "refused"

    out = launch.stop_instance(8473, state=lambda p: "free",
                               pids=lambda p: [], kill=killed.append,
                               sleep=lambda s: None)
    assert out == "not running"


# -- wait_ready -------------------------------------------------------------------
class Proc:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def test_wait_ready_succeeds_when_the_server_answers():
    answers = iter([False, False, True])
    ok, why = launch.wait_ready(Proc(), 1, 10, ready=lambda p: next(answers),
                                sleep=lambda s: None)
    assert ok and why == ""


def test_wait_ready_reports_an_early_exit():
    ok, why = launch.wait_ready(Proc(1), 1, 10, ready=lambda p: False,
                                sleep=lambda s: None)
    assert not ok and "exited" in why and "data/logs" in why


def test_wait_ready_times_out():
    clock = iter(range(0, 100, 5))
    ok, why = launch.wait_ready(Proc(), 1, 10, ready=lambda p: False,
                                sleep=lambda s: None,
                                clock=lambda: next(clock))
    assert not ok and "did not answer" in why


# -- preflight ----------------------------------------------------------------------
def _write_cfg(tmp_path, body):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(body))
    return str(path)


def test_preflight_live_fails_on_missing_config_naming_the_file(tmp_path):
    args = launch.parse_args([])
    problems = launch.preflight(args, config_path=str(tmp_path / "nope.json"),
                                state=lambda p: "free")
    assert any("config/config.json not found" in p for p in problems)
    assert any("config.example.json" in p for p in problems)


def test_preflight_live_passes_with_a_good_config(tmp_path):
    path = _write_cfg(tmp_path, {
        "sonarr_url": "http://s", "sonarr_api_key": "k",
        "tautulli_url": "http://t", "tautulli_api_key": "k", "watcher": "w"})
    problems = launch.preflight(launch.parse_args([]), config_path=path,
                                state=lambda p: "free")
    assert problems == []


def test_preflight_demo_needs_no_config(tmp_path):
    problems = launch.preflight(
        launch.parse_args(["--demo"]),
        config_path=str(tmp_path / "nope.json"), state=lambda p: "free")
    assert problems == []


def test_preflight_fails_when_a_stranger_holds_the_port():
    problems = launch.preflight(launch.parse_args(["--demo"]),
                                config_path="x", state=lambda p: "other")
    assert any("not Broomarr" in p or "another program" in p
               for p in problems)


def test_preflight_ok_when_our_own_instance_holds_the_port():
    assert launch.preflight(launch.parse_args(["--demo"]), config_path="x",
                            state=lambda p: "ours") == []


def test_preflight_fails_without_nicegui(monkeypatch):
    monkeypatch.setattr(launch, "have_module", lambda name: False)
    problems = launch.preflight(launch.parse_args(["--demo"]),
                                config_path="x", state=lambda p: "free")
    assert any("nicegui" in p.lower() and "pip install" in p for p in problems)


# -- launch orchestration -------------------------------------------------------------
def test_launch_replaces_spawns_waits_and_opens_the_browser(tmp_path):
    calls = []
    args = launch.parse_args(["--demo", "--port", "8474"])
    code = launch.launch(
        args, config_path="x", pythonw="pw",
        stop=lambda port: calls.append(("stop", port)) or "stopped",
        spawn=lambda argv, **kw: calls.append(("spawn", argv)) or Proc(),
        wait=lambda proc, port, timeout: (True, ""),
        open_browser=lambda url: calls.append(("open", url)),
        out=io.StringIO())
    assert code == 0
    assert [c[0] for c in calls] == ["stop", "spawn", "open"]
    assert calls[2][1] == "http://localhost:8474/"


def test_launch_no_browser_skips_opening():
    calls = []
    code = launch.launch(
        launch.parse_args(["--demo", "--port", "8474", "--no-browser"]),
        config_path="x", pythonw="pw", stop=lambda p: "not running",
        spawn=lambda argv, **kw: Proc(),
        wait=lambda proc, port, timeout: (True, ""),
        open_browser=calls.append, out=io.StringIO())
    assert code == 0 and calls == []


def test_launch_failure_prints_the_reason_and_returns_nonzero():
    out = io.StringIO()
    code = launch.launch(
        launch.parse_args(["--demo", "--port", "8474"]), config_path="x",
        pythonw="pw", stop=lambda p: "not running",
        spawn=lambda argv, **kw: Proc(),
        wait=lambda proc, port, timeout: (False, "it died"),
        open_browser=lambda u: None, out=out)
    assert code != 0 and "it died" in out.getvalue()


def test_main_preflight_prints_failures_and_exits_nonzero(tmp_path, capsys,
                                                        monkeypatch):
    monkeypatch.setattr(launch, "default_config_path",
                        lambda: str(tmp_path / "nope.json"))
    monkeypatch.setattr(launch, "port_state", lambda p, **k: "free")
    assert launch.main(["--preflight"]) != 0
    assert "[FAILED]" in capsys.readouterr().out


# -- the bat stays thin ------------------------------------------------------------------
def _bat():
    with open(os.path.join(REPO, "scripts", "run-gui.bat")) as fh:
        return fh.read()


def test_bat_follows_the_windowless_contract():
    text = "\n".join(l for l in _bat().splitlines()
                     if not l.lstrip().startswith(("::", "rem", "REM")))
    lowered = text.lower()
    assert "pythonw -m gui.launch --launch" in text and "/wait" in lowered
    assert "gui.launch --preflight" not in text
    assert "%*" in text
    assert "pause" not in lowered.replace("--no-pause", "")
    assert "cmd /k" not in lowered


def test_launch_failure_logs_and_shows_a_dialog(monkeypatch, tmp_path):
    logged, boxes = [], []
    monkeypatch.setattr(launch, "_log_failure", logged.append)
    monkeypatch.setattr(launch, "_message_box", boxes.append)
    monkeypatch.setattr(launch, "preflight", lambda a, p=None: ["no nicegui"])
    args = launch.parse_args(["--launch"])
    assert launch.launch_windowless(args) == 1
    assert logged == ["no nicegui"] and boxes == ["no nicegui"]


def test_launch_failure_no_dialog_still_logs(monkeypatch):
    logged, boxes = [], []
    monkeypatch.setattr(launch, "_log_failure", logged.append)
    monkeypatch.setattr(launch, "_message_box", boxes.append)
    monkeypatch.setattr(launch, "preflight", lambda a, p=None: ["boom"])
    args = launch.parse_args(["--launch", "--no-dialog"])
    assert launch.launch_windowless(args) == 1
    assert logged == ["boom"] and boxes == []


def test_bat_is_short():
    lines = [l for l in _bat().splitlines()
             if l.strip() and not l.lstrip().lower().startswith(("rem", "::"))]
    assert len(lines) <= 30


def test_config_module_still_exposes_the_default_port():
    assert config.DEFAULT_GUI_PORT == 8472


def test_check_reports_url_pid_boot_id_and_sha():
    payloads = {"/api/build": {"line": "x", "boot_id": "b-1"},
                "/status.json": {"build_sha": "abc1234", "demo": True,
                                 "tabs": []}}
    info = launch.check_instance(
        9001, state=lambda p: "ours", pids=lambda p: [4242],
        get_json=lambda p, path: payloads[path])
    assert info["running"] and info["pid"] == 4242
    line = launch.format_check(info)
    assert "http://localhost:9001/" in line and "pid=4242" in line
    assert "boot_id=b-1" in line and "sha=abc1234" in line and "demo" in line


def test_check_distinguishes_free_and_foreign_ports():
    free = launch.check_instance(9001, state=lambda p: "free",
                                 pids=lambda p: [])
    assert not free["running"] and "NOT RUNNING" in launch.format_check(free)
    other = launch.check_instance(9001, state=lambda p: "other",
                                  pids=lambda p: [7])
    assert not other["running"] and "OTHER" in launch.format_check(other)
    assert launch.parse_args(["--check"]).check is True


# -- bind retry (WS-006) -------------------------------------------------------
def _retry_launch(waits, log_text, spawns, sleeps):
    results = iter(waits)
    return launch.launch(
        launch.parse_args(["--demo", "--port", "8474", "--no-browser"]),
        config_path="x", pythonw="pw", stop=lambda p: "not running",
        spawn=lambda argv, **kw: spawns.append(1) or Proc(),
        wait=lambda proc, port, timeout: next(results),
        open_browser=lambda u: None, out=io.StringIO(),
        read_log=lambda path: log_text, sleep=sleeps.append)


def test_bind_failure_is_retried_then_succeeds():
    spawns, sleeps = [], []
    code = _retry_launch([(False, "died"), (True, "")],
                         "OSError: [WinError 10048] address already in use",
                         spawns, sleeps)
    assert code == 0 and len(spawns) == 2 and len(sleeps) == 1


def test_bind_retry_gives_up_after_the_limit():
    spawns, sleeps = [], []
    code = _retry_launch([(False, "died")] * 10, "address already in use",
                         spawns, sleeps)
    assert code != 0 and len(spawns) == launch.BIND_ATTEMPTS


def test_other_failures_are_not_retried():
    spawns, sleeps = [], []
    code = _retry_launch([(False, "died")] * 10, "ImportError: nicegui",
                         spawns, sleeps)
    assert code != 0 and len(spawns) == 1 and sleeps == []
