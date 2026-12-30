"""Concurrent removals and the queue/history writes - src/reclaim.py.

Two Queue objects over the same files (gui/data.Data hands out one per
call) and several threads writing at once must not lose each other's
records, must not collide on one shared temp file name, and a failed
bookkeeping save after a real delete must never skip the Seerr clear.
Everything runs on tmp_path with injected fetch and request; no service.
"""

import datetime
import json
import os
import threading
import time

import pytest

import reclaim
from test_reclaim import (CONFIG, NOW, _live_shaped_single_fetch,
                          make_evidence, make_request, series_row,
                          episode, history_row)
import broomarr


def _paths(tmp_path):
    return (str(tmp_path / "reclaim-queue.json"),
            str(tmp_path / "reclaim-history.json"))


def test_threads_on_separate_queues_keep_every_flag(tmp_path, monkeypatch):
    """Each thread opens its own Queue (as the GUI does per call) and flags
    items. The read-merge-write in _save() must not interleave: every flag
    must survive, with distinct ids. A short sleep inside every read widens
    the window so an unlocked save reliably loses records."""
    q_path, h_path = _paths(tmp_path)
    real_load = json.load

    def slow_load(fh, *args, **kwargs):
        data = real_load(fh, *args, **kwargs)
        time.sleep(0.003)
        return data

    monkeypatch.setattr(reclaim.json, "load", slow_load)
    start = threading.Barrier(6, timeout=10)
    errors = []

    def worker(n):
        try:
            start.wait()
            for k in range(4):
                queue = reclaim.Queue(q_path, h_path, now=NOW)
                queue.flag("tv", n * 100 + k, "Show %d-%d" % (n, k), 1,
                           make_evidence())
        except Exception as exc:  # surfaced below, never swallowed
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    monkeypatch.setattr(reclaim.json, "load", real_load)
    assert errors == []
    with open(q_path, encoding="utf-8") as fh:
        on_disk = json.load(fh)
    services = sorted(r["service_id"] for r in on_disk["items"].values())
    assert services == sorted(n * 100 + k for n in range(6) for k in range(4))
    ids = list(on_disk["items"])
    assert len(ids) == len(set(ids)) == 24


def test_threads_on_separate_queues_keep_every_history_row(tmp_path,
                                                           monkeypatch):
    """mark_removed() appends to the history file: concurrent appends from
    separate Queue objects must all land in the file."""
    q_path, h_path = _paths(tmp_path)
    seed = reclaim.Queue(q_path, h_path, now=NOW)
    ids = [seed.flag("tv", n, "Show %d" % n, 1, make_evidence())
           for n in range(12)]
    real_load = json.load

    def slow_load(fh, *args, **kwargs):
        data = real_load(fh, *args, **kwargs)
        time.sleep(0.003)
        return data

    monkeypatch.setattr(reclaim.json, "load", slow_load)
    start = threading.Barrier(4, timeout=10)
    errors = []

    def worker(batch):
        try:
            start.wait()
            for item_id in batch:
                reclaim.Queue(q_path, h_path, now=NOW).mark_removed(item_id)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(ids[i::4],))
               for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    monkeypatch.setattr(reclaim.json, "load", real_load)
    assert errors == []
    with open(h_path, encoding="utf-8") as fh:
        history = json.load(fh)
    assert sorted(row["item_id"] for row in history) == sorted(ids)


def test_atomic_write_retries_a_permission_error_from_os_replace(
        tmp_path, monkeypatch):
    """On Windows os.replace fails with PermissionError while another handle
    holds the target open. A couple of transient failures must be retried,
    and the write must still land."""
    target = str(tmp_path / "reclaim-queue.json")
    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "file is busy")
        return real_replace(src, dst)

    monkeypatch.setattr(reclaim.os, "replace", flaky_replace)
    reclaim._atomic_write_json(target, {"items": {}, "next_id": 7})

    assert calls["n"] == 3
    with open(target, encoding="utf-8") as fh:
        assert json.load(fh) == {"items": {}, "next_id": 7}


def test_each_atomic_write_uses_its_own_temp_name(tmp_path, monkeypatch):
    """Two writes to one target must not share the fixed name path + '.tmp'
    (two removals writing it at once is what produced the PermissionError).
    No temp file may be left behind afterwards."""
    target = str(tmp_path / "reclaim-queue.json")
    real_replace = os.replace
    sources = []

    def recording_replace(src, dst):
        sources.append(src)
        return real_replace(src, dst)

    monkeypatch.setattr(reclaim.os, "replace", recording_replace)
    reclaim._atomic_write_json(target, {"n": 1})
    reclaim._atomic_write_json(target, {"n": 2})

    assert len(sources) == 2
    assert sources[0] != sources[1]
    assert target + ".tmp" not in sources
    leftovers = [name for name in os.listdir(tmp_path)
                 if name.endswith(".tmp")]
    assert leftovers == []


def test_failed_queue_save_after_a_delete_still_clears_seerr(tmp_path,
                                                            monkeypatch):
    """The live bug: the delete succeeded, then mark_removed() raised
    PermissionError, which escaped execute() and skipped the Seerr clear.
    A failed bookkeeping save must be recorded and the run must carry on,
    so Seerr is still cleared for a title whose files are already gone."""
    series_list = [series_row(id=1, title="A Show", size_bytes=100)]
    episodes = {1: [episode(1, 1)]}
    history = [history_row(season=1, ep=1)]
    later = NOW + datetime.timedelta(days=8)
    removed_ids = set()
    fetch = _live_shaped_single_fetch(series_list, episodes, history,
                                      removed_ids)
    lib = broomarr.Library(CONFIG, fetch=fetch, now=later)
    movie_lib = broomarr.MovieLibrary(CONFIG, fetch=fetch, now=later)
    q_path, h_path = _paths(tmp_path)
    item_id = reclaim.Queue(q_path, h_path, now=NOW).flag(
        "tv", 1, "A Show", 100, make_evidence(scanned_at=later.timestamp()))
    queue = reclaim.Queue(q_path, h_path, now=later)
    request = make_request(removed_ids=removed_ids)

    def failing_mark_removed(self, item_id):
        raise PermissionError(13, "file is busy")

    seerr_calls = []

    def spy_clear_seerr(cfg, record, live, disk, fetch, request, status):
        seerr_calls.append(disk)
        return "cleared", None

    monkeypatch.setattr(reclaim.Queue, "mark_removed", failing_mark_removed)
    monkeypatch.setattr(reclaim, "_clear_seerr", spy_clear_seerr)

    result = reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                             request=request)

    assert len(request.calls) == 1, "the delete itself must have happened"
    assert seerr_calls, "a failed queue save must not skip the Seerr clear"
    assert result["removed"] == [item_id]
