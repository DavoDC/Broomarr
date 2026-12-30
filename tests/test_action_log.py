"""The action log: one JSON line per state-changing event in
data/logs/actions.log (src/actionlog.py), with who did it.

Each action type has its own test. Fixtures only: the log folder is a temp
dir (conftest sets BROOMARR_ACTION_LOG_DIR; these tests point it at tmp_path),
removals use reclaim's fake request, and the GUI store runs on demo fixtures.
No live service, no real config, no real password is ever involved.
"""
import datetime
import getpass
import json
import os

import pytest

import actionlog
import queue_cli
import reclaim
from test_reclaim import (CONFIG, NOW, make_evidence, make_libs, make_queue,
                          make_request, series_row, episode, history_row)

FAKE_PASSWORD = "FAKEPASS-7f3a91c2"
FAKE_API_KEY = "FAKEKEY-5b2d8e41"
FAKE_COOKIE = "FAKECOOKIE-0c9e6d77"


@pytest.fixture
def log_dir(tmp_path, monkeypatch):
    folder = tmp_path / "logs"
    monkeypatch.setenv("BROOMARR_ACTION_LOG_DIR", str(folder))
    return folder


def _forget(folder):
    path = os.path.join(str(folder), actionlog.FILE_NAME)
    if os.path.exists(path):
        os.remove(path)


def _lines(folder):
    path = os.path.join(str(folder), actionlog.FILE_NAME)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _series_queue(tmp_path, *items):
    """A queue with one PENDING TV item per (id, title, size_bytes)."""
    series = [series_row(id=i, title=t, size_bytes=s) for i, t, s in items]
    episodes = {i: [episode(1, 1)] for i, _t, _s in items}
    history = [history_row(show=t, season=1, ep=1) for _i, t, _s in items]
    removed = set()
    lib, movie_lib = make_libs(NOW, series_list=series,
                               episodes_by_id=episodes, history_rows=history,
                               removed_ids=removed)
    queue = make_queue(tmp_path, NOW)
    ids = [queue.flag("tv", i, t, s, make_evidence(scanned_at=NOW.timestamp()))
           for i, t, s in items]
    return lib, movie_lib, queue, ids, removed


# ---- the module itself ----------------------------------------------------

def test_entry_has_time_action_outcome_actor_ip_and_details(log_dir):
    actionlog.log("protect", "ok", "alice", ip="10.0.0.5", title="A Show",
                  kind="tv", service_id=7)
    (row,) = _lines(log_dir)
    assert set(row) == {"time", "action", "outcome", "actor", "ip", "details"}
    assert row["action"] == "protect"
    assert row["outcome"] == "ok"
    assert row["actor"] == "alice"
    assert row["ip"] == "10.0.0.5"
    assert row["details"] == {"title": "A Show", "kind": "tv", "service_id": 7}
    stamp = datetime.datetime.fromisoformat(row["time"])
    assert stamp.tzinfo is not None, "time must carry a UTC offset"


def test_default_folder_is_repo_data_logs_when_env_unset(monkeypatch):
    monkeypatch.delenv("BROOMARR_ACTION_LOG_DIR", raising=False)
    folder = actionlog.default_dir()
    assert folder.replace("\\", "/").endswith("/data/logs")


def test_rotates_at_the_limit_keeping_three_backups(log_dir, monkeypatch):
    monkeypatch.setattr(actionlog, "MAX_BYTES", 400)
    for n in range(60):
        actionlog.log("remove", "ok", "alice", ip="10.0.0.5", n=n,
                      pad="x" * 60)
    names = sorted(os.listdir(str(log_dir)))
    assert names == ["actions.log", "actions.log.1", "actions.log.2",
                     "actions.log.3"]
    assert os.path.getsize(log_dir / "actions.log") <= 400


def test_write_failure_prints_to_stderr_and_never_raises(tmp_path, monkeypatch,
                                                         capsys):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("this file blocks makedirs", encoding="utf-8")
    monkeypatch.setenv("BROOMARR_ACTION_LOG_DIR", str(blocker))
    actionlog.log("scan", "start", "alice")  # must not raise
    assert "action log" in capsys.readouterr().err


def test_no_secret_reaches_the_log(log_dir):
    actionlog.log("login", "failed", "alice", ip="10.0.0.5",
                  password=FAKE_PASSWORD, api_key=FAKE_API_KEY,
                  auth_cookie=FAKE_COOKIE, title="A Show")
    text = open(os.path.join(str(log_dir), "actions.log"),
                encoding="utf-8").read()
    for secret in (FAKE_PASSWORD, FAKE_API_KEY, FAKE_COOKIE):
        assert secret not in text
    row = _lines(log_dir)[0]
    assert row["details"]["password"] == "[redacted]"
    assert row["details"]["title"] == "A Show"


def test_failing_log_write_does_not_block_the_removal(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("BROOMARR_ACTION_LOG_DIR", str(blocker))
    lib, movie_lib, queue, ids, removed = _series_queue(tmp_path,
                                                        (1, "A Show", 100))
    request = make_request(removed_ids=removed)
    result = reclaim.execute(lib, movie_lib, queue, ids, CONFIG,
                             request=request, actor="alice", ip="10.0.0.5")
    assert result["removed"] == ids
    assert queue.items[ids[0]]["state"] == "REMOVED"


# ---- one test per action type ---------------------------------------------

def test_single_remove_logs_a_line_before_and_after_the_delete(
        log_dir, tmp_path):
    lib, movie_lib, queue, ids, removed = _series_queue(tmp_path,
                                                        (1, "A Show", 100))
    reclaim.execute(lib, movie_lib, queue, ids, CONFIG,
                    request=make_request(removed_ids=removed),
                    actor="alice", ip="10.0.0.5")
    rows = [r for r in _lines(log_dir) if r["action"] == "remove"]
    assert [r["outcome"] for r in rows] == ["start", "ok"]
    before, after = rows
    for row in rows:
        assert row["actor"] == "alice"
        assert row["ip"] == "10.0.0.5"
        assert row["details"]["title"] == "A Show"
        assert row["details"]["kind"] == "tv"
        assert row["details"]["service_id"] == 1
        assert row["details"]["size_bytes"] == 100
    assert "error" not in after["details"]


def test_batch_remove_logs_one_pair_per_item_smallest_first(log_dir,
                                                            tmp_path):
    lib, movie_lib, queue, ids, removed = _series_queue(
        tmp_path, (1, "Big", 300), (2, "Small", 100))
    reclaim.execute(lib, movie_lib, queue, ids, CONFIG,
                    request=make_request(removed_ids=removed),
                    actor="alice", ip="10.0.0.5")
    rows = [r for r in _lines(log_dir) if r["action"] == "remove"]
    assert [(r["details"]["title"], r["outcome"]) for r in rows] == [
        ("Small", "start"), ("Small", "ok"), ("Big", "start"), ("Big", "ok")]


def test_a_failed_delete_logs_a_failed_line_with_the_error(log_dir, tmp_path):
    lib, movie_lib, queue, ids, removed = _series_queue(tmp_path,
                                                        (1, "A Show", 100))
    with pytest.raises(reclaim.ReclaimError):
        reclaim.execute(lib, movie_lib, queue, ids, CONFIG,
                        request=make_request(removed_ids=removed,
                                             fail_at_call=1),
                        actor="alice", ip="10.0.0.5")
    failed = [r for r in _lines(log_dir) if r["outcome"] == "failed"]
    assert len(failed) == 1
    assert failed[0]["action"] == "remove"
    assert "simulated delete failure" in failed[0]["details"]["error"]


def test_an_aborted_run_is_logged_refused_with_its_reason(log_dir):
    from gui import data
    data.log_run_end("remove", "alice", "10.0.0.5", "tv", 2,
                     reclaim.ReclaimError("refusing this run: cap exceeded"))
    (row,) = _lines(log_dir)
    assert row["action"] == "remove"
    assert row["outcome"] == "refused"
    assert row["actor"] == "alice"
    assert "cap exceeded" in row["details"]["reason"]


def test_cli_flag_and_cancel_log_the_os_user(log_dir, tmp_path, monkeypatch,
                                             capsys):
    import test_queue_cli as cli_tests
    series = series_row(1, "Alpha")
    lib, mlib, _ = cli_tests.env(tmp_path, series=[series])
    state = tmp_path / "state"
    state.mkdir()
    (state / "last-scan.json").write_text(
        json.dumps(cli_tests.scan_with(tv_safe=[series])), encoding="utf-8")
    monkeypatch.setattr(getpass, "getuser", lambda: "sam")
    monkeypatch.setattr(queue_cli, "build_libs", lambda: (CONFIG, lib, mlib))
    assert queue_cli.main(["--flag", "Alpha"], state_dir=str(state)) == 0
    assert queue_cli.main(["--cancel", "Alpha"], state_dir=str(state)) == 0
    rows = [r for r in _lines(log_dir) if r["action"] in ("flag", "cancel")]
    assert [(r["action"], r["outcome"], r["actor"]) for r in rows] == [
        ("flag", "ok", "sam"), ("cancel", "ok", "sam")]
    assert rows[0]["details"]["title"] == "Alpha"


def test_scan_logs_start_and_ok_with_counts_and_duration(log_dir):
    from gui import demo
    store, _services = demo.build(scenario=None)
    _forget(log_dir)  # demo.build runs its own unattributed scan
    store.run_scan(by="alice", ip="10.0.0.5")
    rows = [r for r in _lines(log_dir) if r["action"] == "scan"]
    assert [r["outcome"] for r in rows] == ["start", "ok"]
    done = rows[1]["details"]
    assert done["tv_safe"] >= 0 and done["tv_blocked"] >= 0
    assert done["duration_s"] >= 0
    assert rows[1]["actor"] == "alice"


def test_scan_failure_logs_failed_with_the_error(log_dir, monkeypatch):
    from gui import demo
    store, _services = demo.build(scenario=None)

    def boom(*_a, **_k):
        raise RuntimeError("sonarr went away")
    monkeypatch.setattr(store, "_run_scan", boom)
    with pytest.raises(RuntimeError):
        store.run_scan(by="alice", ip="10.0.0.5")
    failed = [r for r in _lines(log_dir) if r["action"] == "scan"][-1]
    assert failed["outcome"] == "failed"
    assert "sonarr went away" in failed["details"]["error"]


def test_health_check_logs_that_a_person_asked_for_it(log_dir):
    from gui import demo
    store, _services = demo.build(scenario=None)
    store.check_health(by="alice", ip="10.0.0.5")
    rows = [r for r in _lines(log_dir) if r["action"] == "health"]
    assert [r["outcome"] for r in rows] == ["start", "ok"]
    assert rows[0]["actor"] == "alice"
    assert "results" in rows[1]["details"]


def test_protect_and_unprotect_log_title_kind_and_ids(log_dir):
    from gui import demo
    store, _services = demo.build(scenario=None)
    store.run_scan()
    scan = store.load_cached_scan()
    item = scan["tv"]["safe"][0]
    store.protect_item("tv", item, by="alice", ip="10.0.0.5")
    store.unprotect_item("tv", item["id"], by="alice", ip="10.0.0.5")
    rows = [r for r in _lines(log_dir)
            if r["action"] in ("protect", "unprotect")]
    assert [(r["action"], r["outcome"]) for r in rows] == [
        ("protect", "ok"), ("unprotect", "ok")]
    for row in rows:
        assert row["actor"] == "alice"
        assert row["details"]["title"] == item["title"]
        assert row["details"]["kind"] == "tv"
        assert row["details"]["service_id"] == item["id"]


def test_login_ok_failed_and_logout_are_logged(log_dir):
    from gui import auth
    auth.log_login("alice", True, "10.0.0.5")
    auth.log_login("alice", False, "10.0.0.5")
    auth.log_logout("alice", "10.0.0.5")
    rows = [(r["action"], r["outcome"], r["actor"], r["ip"])
            for r in _lines(log_dir)]
    assert rows == [("login", "ok", "alice", "10.0.0.5"),
                    ("login", "failed", "alice", "10.0.0.5"),
                    ("logout", "ok", "alice", "10.0.0.5")]


def test_refused_non_admin_and_busy_lock_attempts_are_logged(log_dir):
    from gui import data
    data.log_refusal("remove", "viewer1", "10.0.0.5",
                     reason="this account does not have permission to do that",
                     title="A Show")
    data.log_refusal("protect", "alice", "10.0.0.5",
                     reason="busy", title="A Show")
    rows = _lines(log_dir)
    assert [(r["action"], r["outcome"], r["actor"]) for r in rows] == [
        ("remove", "refused", "viewer1"), ("protect", "refused", "alice")]
    assert rows[1]["details"]["reason"] == "busy"


def test_app_start_and_stop_carry_the_build_stamp(log_dir):
    import build
    from gui import main as gui_main
    gui_main.log_app("start")
    gui_main.log_app("stop")
    rows = [r for r in _lines(log_dir) if r["action"] == "app"]
    assert [r["outcome"] for r in rows] == ["start", "stop"]
    assert rows[0]["details"]["build"] == build.STAMP


def test_set_gui_password_logs_the_run_but_never_the_password(
        log_dir, monkeypatch, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "set_gui_password", os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "scripts", "set-gui-password.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    answers = iter([FAKE_PASSWORD, FAKE_PASSWORD])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(answers))
    monkeypatch.setattr(getpass, "getuser", lambda: "sam")
    monkeypatch.setattr("sys.argv", ["set-gui-password.py"])
    assert module.main() == 0
    text = open(os.path.join(str(log_dir), "actions.log"),
                encoding="utf-8").read()
    assert FAKE_PASSWORD not in text
    (row,) = _lines(log_dir)
    assert (row["action"], row["outcome"], row["actor"]) == (
        "set-gui-password", "ok", "sam")


def test_set_link_host_and_set_local_name_are_logged(log_dir, tmp_path,
                                                     monkeypatch):
    import importlib.util
    import broomarr
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps({
        "sonarr_url": "http://sonarr:8989", "sonarr_api_key": "x",
        "tautulli_url": "http://tautulli:8181", "tautulli_api_key": "x",
        "watcher": "Watcher"}),
        encoding="utf-8")
    monkeypatch.setattr(broomarr, "CONFIG", str(cfg_path))
    monkeypatch.setattr(getpass, "getuser", lambda: "sam")

    def load(name):
        spec = importlib.util.spec_from_file_location(
            name, os.path.join(root, "scripts", name + ".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    load("set_link_host").main(["links.example"])
    load("set_local_name").main(["Sam"])
    rows = [(r["action"], r["outcome"], r["actor"]) for r in _lines(log_dir)]
    assert rows == [("set_link_host", "ok", "sam"),
                    ("set_local_name", "ok", "sam")]
