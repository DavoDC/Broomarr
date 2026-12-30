"""The running app restarts itself only once an edit is committed, so a half-built change never
reaches it."""
import os
import subprocess

import pytest

from gui import hot_reload


def _watcher(tmp_path, busy):
    source = tmp_path / "page.py"
    source.write_text("x = 1\n", encoding="utf-8")
    restarts = []
    watcher = hot_reload.Watcher(
        watch_dirs=[str(tmp_path)], trigger_path=str(tmp_path / "trigger"),
        debounce_seconds=0, restart=lambda: restarts.append(1), busy=busy)
    source.write_text("x = 2\n", encoding="utf-8")
    os.utime(source, (1, 1))
    return watcher, restarts


def test_an_uncommitted_edit_waits_and_restarts_once_committed(tmp_path):
    dirty = [True]
    watcher, restarts = _watcher(tmp_path, lambda dirs: dirty[0])
    watcher.poll()
    watcher.poll()
    assert restarts == []
    dirty[0] = False
    watcher.poll()
    assert restarts == [1]


def test_touching_the_trigger_still_restarts_an_uncommitted_edit(tmp_path):
    watcher, restarts = _watcher(tmp_path, lambda dirs: True)
    (tmp_path / "trigger").write_text("", encoding="utf-8")
    watcher.poll()
    assert restarts == [1]


def test_uncommitted_reads_git(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       cwd=str(tmp_path), check=True, capture_output=True)

    git("init")
    (tmp_path / "page.py").write_text("x = 1\n", encoding="utf-8")
    assert hot_reload.uncommitted([str(tmp_path)]) is True
    git("add", "page.py")
    git("commit", "-m", "one")
    assert hot_reload.uncommitted([str(tmp_path)]) is False


def test_outside_a_repository_nothing_is_held_back(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert hot_reload.uncommitted([str(tmp_path)]) is False
