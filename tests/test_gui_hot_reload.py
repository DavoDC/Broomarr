"""GUI-5: the parts of hot reload that need no browser."""
import os
import time

import pytest

from gui import hot_reload


def _tree(tmp_path):
    gui = tmp_path / "gui"
    src = tmp_path / "src"
    gui.mkdir()
    src.mkdir()
    (gui / "a.py").write_text("x = 1\n")
    (src / "b.py").write_text("y = 2\n")
    return [str(gui), str(src)]


def _bump(path, seconds=5):
    t = os.path.getmtime(path) + seconds
    os.utime(path, (t, t))


def test_snapshot_covers_every_watched_dir_and_skips_pycache(tmp_path):
    dirs = _tree(tmp_path)
    cache = tmp_path / "gui" / "__pycache__"
    cache.mkdir()
    (cache / "junk.py").write_text("z = 3\n")
    snap = hot_reload.snapshot(dirs)
    names = sorted(os.path.basename(p) for p in snap)
    assert names == ["a.py", "b.py"]


def test_syntax_check_passes_and_names_the_bad_file(tmp_path):
    dirs = _tree(tmp_path)
    assert hot_reload.check_syntax(dirs) == (True, None)
    (tmp_path / "gui" / "a.py").write_text("def broken(:\n")
    ok, error = hot_reload.check_syntax(dirs)
    assert not ok and "a.py" in error


def test_build_id_changes_with_an_edit_and_with_a_restart(tmp_path):
    dirs = _tree(tmp_path)
    first = hot_reload.compute_build_id(dirs, start_marker="m1")
    assert hot_reload.compute_build_id(dirs, start_marker="m1") == first
    _bump(str(tmp_path / "src" / "b.py"))
    assert hot_reload.compute_build_id(dirs, start_marker="m1") != first
    assert hot_reload.compute_build_id(dirs, start_marker="m2") != first


class Recorder:
    def __init__(self):
        self.restarts = 0

    def __call__(self):
        self.restarts += 1


def _watcher(dirs, tmp_path, rec, debounce=0.0):
    return hot_reload.Watcher(dirs, trigger_path=str(tmp_path / "t"),
                              debounce_seconds=debounce, restart=rec)


def test_no_change_no_restart(tmp_path):
    rec = Recorder()
    w = _watcher(_tree(tmp_path), tmp_path, rec)
    for _ in range(3):
        assert w.poll() is False
    assert rec.restarts == 0


def test_change_restarts_after_it_settles(tmp_path):
    dirs = _tree(tmp_path)
    rec = Recorder()
    w = _watcher(dirs, tmp_path, rec)
    _bump(str(tmp_path / "gui" / "a.py"))
    assert w.poll() is False  # first sight of the change: still settling
    assert w.poll() is True
    assert rec.restarts == 1


def test_syntax_error_keeps_the_old_process(tmp_path):
    dirs = _tree(tmp_path)
    rec = Recorder()
    w = _watcher(dirs, tmp_path, rec)
    (tmp_path / "gui" / "a.py").write_text("def broken(:\n")
    _bump(str(tmp_path / "gui" / "a.py"))
    w.poll()
    assert w.poll() is False
    assert rec.restarts == 0


def test_fixing_the_syntax_error_then_restarts(tmp_path):
    dirs = _tree(tmp_path)
    rec = Recorder()
    w = _watcher(dirs, tmp_path, rec)
    path = tmp_path / "gui" / "a.py"
    path.write_text("def broken(:\n")
    _bump(str(path))
    w.poll()
    w.poll()
    path.write_text("x = 2\n")
    _bump(str(path), 10)
    w.poll()
    assert w.poll() is True
    assert rec.restarts == 1


def test_trigger_file_restarts_at_once_and_is_consumed(tmp_path):
    rec = Recorder()
    w = _watcher(_tree(tmp_path), tmp_path, rec, debounce=3600)
    (tmp_path / "t").write_text("")
    assert w.poll() is True
    assert not (tmp_path / "t").exists()
    assert rec.restarts == 1


def test_a_failed_exec_falls_back_to_a_new_process(monkeypatch):
    """Windows execv can raise OSError; the old process must still hand over."""
    calls = []

    def no_exec(*args):
        raise OSError(12, "Not enough space")

    monkeypatch.setattr(hot_reload.os, "execv", no_exec)
    monkeypatch.setattr(hot_reload.subprocess, "Popen",
                        lambda args, **kw: calls.append("spawn"))
    monkeypatch.setattr(hot_reload.os, "_exit", lambda code: calls.append("exit"))
    monkeypatch.setenv("BROOMARR_HOT_RELOAD_RESTART", "")
    hot_reload._restart()
    assert calls == ["spawn", "exit"]


def test_a_failed_restart_is_retried_not_fatal(tmp_path):
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError(12, "Not enough space")

    w = _watcher(_tree(tmp_path), tmp_path, flaky)
    _bump(str(tmp_path / "gui" / "a.py"))
    w.poll()
    assert hot_reload.safe_poll(w) is False
    assert hot_reload.safe_poll(w) is True
    assert len(attempts) == 2


def test_enabled_only_by_env(monkeypatch):
    monkeypatch.delenv(hot_reload.WATCH_ENV_VAR, raising=False)
    assert not hot_reload.watch_enabled()
    monkeypatch.setenv(hot_reload.WATCH_ENV_VAR, "1")
    assert hot_reload.watch_enabled()


def test_status_payload_carries_the_build_id():
    pytest.importorskip("nicegui")
    from gui import status

    class Store:
        def load_cached_scan(self):
            return {}

        def queue(self):
            class Q:
                items = {}
            return Q()

        def history(self):
            return []

        def scan_age_days(self):
            return None
    payload = status.build_status(Store(), ["history"], build_id="id-1")
    assert payload["build_id"] == "id-1"


def test_reload_snippet_polls_api_build_for_the_embedded_id():
    js = hot_reload.reload_snippet("id-1")
    assert "/api/build" in js and "boot_id" in js and "id-1" in js
    assert "location.reload" in js
