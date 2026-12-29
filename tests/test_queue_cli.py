"""CLI path for the queue: flag, list, cancel. Fixtures and temp files
only - never the real config or state. The CLI can never execute a removal."""
import ast
import json
import os

import pytest

import broomarr
import queue_cli
import reclaim
from test_reclaim import (CONFIG, NOW, build_fetch, make_libs, movie_row,
                          series_row)

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "src")


def scan_with(tv_safe=(), tv_blocked=(), movies_safe=(), movies_blocked=()):
    def item(row, safe):
        return {"id": row["id"], "title": row["title"], "safe": safe,
                "size_bytes": 1000, "size_gb": 1e-6,
                "reasons": [] if safe else ["watcher has not finished"]}
    return {"scanned_at": NOW.timestamp(),
            "tv": {"safe": [item(r, True) for r in tv_safe],
                   "blocked": [item(r, False) for r in tv_blocked]},
            "movies": {"safe": [item(r, True) for r in movies_safe],
                       "blocked": [item(r, False) for r in movies_blocked]}}


def env(tmp_path, series=(), movies=()):
    lib, movie_lib = make_libs(NOW, series_list=list(series),
                               movies_list=list(movies))
    queue = reclaim.Queue(str(tmp_path / "q.json"), str(tmp_path / "h.json"),
                          now=NOW)
    return lib, movie_lib, queue


def test_flag_tv_queues_it_and_says_to_press_remove(tmp_path):
    s = series_row(1, "Alpha")
    lib, mlib, queue = env(tmp_path, series=[s])
    msg = queue_cli.flag_by_title(lib, mlib, queue, scan_with(tv_safe=[s]),
                                  "tv", "alpha")
    rec = queue.items["1"]
    assert rec["state"] == "PENDING" and rec["kind"] == "tv"
    assert rec["evidence"]["scanned_at"] == NOW.timestamp()
    assert "Alpha" in msg and "Remove" in msg


def test_flag_movie(tmp_path):
    m = movie_row(5, "Film One")
    lib, mlib, queue = env(tmp_path, movies=[m])
    queue_cli.flag_by_title(lib, mlib, queue, scan_with(movies_safe=[m]),
                            "movie", "Film One")
    assert queue.items["1"]["kind"] == "movie"


def test_blocked_item_is_refused_with_reasons(tmp_path):
    s = series_row(1, "Alpha")
    lib, mlib, queue = env(tmp_path, series=[s])
    with pytest.raises(reclaim.ReclaimError) as exc:
        queue_cli.flag_by_title(lib, mlib, queue, scan_with(tv_blocked=[s]),
                                "tv", "Alpha")
    assert "blocked" in str(exc.value) and "watcher" in str(exc.value)
    assert queue.items == {}


def test_unknown_title_and_missing_scan_refused(tmp_path):
    lib, mlib, queue = env(tmp_path)
    with pytest.raises(reclaim.ReclaimError):
        queue_cli.flag_by_title(lib, mlib, queue, scan_with(), "tv", "Nope")
    with pytest.raises(reclaim.ReclaimError):
        queue_cli.flag_by_title(lib, mlib, queue, None, "tv", "Nope")


def test_ambiguous_title_refused(tmp_path):
    a, b = series_row(1, "Star One"), series_row(2, "Star Two")
    lib, mlib, queue = env(tmp_path, series=[a, b])
    with pytest.raises(reclaim.ReclaimError) as exc:
        queue_cli.flag_by_title(lib, mlib, queue, scan_with(tv_safe=[a, b]),
                                "tv", "star")
    assert "Star One" in str(exc.value) and queue.items == {}


def test_keep_tag_refuses_through_the_same_guard(tmp_path):
    s = dict(series_row(1, "Alpha"), tags=[1])
    lib, mlib, queue = env(tmp_path, series=[s])
    lib.keep_reason = lambda obj: "carries keep tag"
    with pytest.raises(reclaim.ReclaimError):
        queue_cli.flag_by_title(lib, mlib, queue, scan_with(tv_safe=[s]),
                                "tv", "Alpha")
    assert queue.items == {}


def test_vanished_record_refused(tmp_path):
    s = series_row(1, "Alpha")
    lib, mlib, queue = env(tmp_path, series=[])
    with pytest.raises(reclaim.ReclaimError):
        queue_cli.flag_by_title(lib, mlib, queue, scan_with(tv_safe=[s]),
                                "tv", "Alpha")


def test_queue_listing_shows_state_title_and_history(tmp_path):
    s = series_row(1, "Alpha")
    lib, mlib, queue = env(tmp_path, series=[s])
    queue_cli.flag_by_title(lib, mlib, queue, scan_with(tv_safe=[s]), "tv",
                            "Alpha")
    (tmp_path / "h.json").write_text(json.dumps([
        {"item_id": "9", "title": "Gone Show", "removed_at": NOW.timestamp(),
         "state": "REMOVED"}]), encoding="utf-8")
    text = "\n".join(queue_cli.format_queue(queue))
    assert "PENDING" in text and "Alpha" in text
    assert "due" not in text and "hold" not in text.lower()
    assert "History" in text and "Gone Show" in text


def test_empty_queue_listing(tmp_path):
    _, _, queue = env(tmp_path)
    assert "empty" in "\n".join(queue_cli.format_queue(queue)).lower()


def test_cancel_by_id_and_by_title(tmp_path):
    a, b = series_row(1, "Alpha"), series_row(2, "Beta")
    lib, mlib, queue = env(tmp_path, series=[a, b])
    scan = scan_with(tv_safe=[a, b])
    queue_cli.flag_by_title(lib, mlib, queue, scan, "tv", "Alpha")
    queue_cli.flag_by_title(lib, mlib, queue, scan, "tv", "Beta")
    queue_cli.cancel_item(queue, "1")
    queue_cli.cancel_item(queue, "beta")
    assert queue.items["1"]["state"] == "CANCELLED"
    assert queue.items["2"]["state"] == "CANCELLED"


def test_cancel_refuses_non_pending_and_unknown(tmp_path):
    a = series_row(1, "Alpha")
    lib, mlib, queue = env(tmp_path, series=[a])
    queue_cli.flag_by_title(lib, mlib, queue, scan_with(tv_safe=[a]), "tv",
                            "Alpha")
    queue_cli.cancel_item(queue, "1")
    with pytest.raises(reclaim.ReclaimError):
        queue_cli.cancel_item(queue, "1")
    with pytest.raises(reclaim.ReclaimError):
        queue_cli.cancel_item(queue, "zzz")


def test_cli_has_no_path_to_execute():
    with open(os.path.join(SRC, "queue_cli.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    banned = ("execute", "mark_removed", "http_request",
              "return_to_pending")
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            assert node.attr not in banned
        if isinstance(node, ast.Name):
            assert node.id not in banned
        if isinstance(node, ast.ImportFrom):
            assert not any(a.name in banned for a in node.names)
    assert not hasattr(queue_cli, "execute")


def test_main_flag_queue_cancel_with_temp_state(tmp_path, capsys,
                                                monkeypatch):
    s = series_row(1, "Alpha")
    lib, mlib, _ = env(tmp_path, series=[s])
    state = tmp_path / "state"
    state.mkdir()
    (state / "last-scan.json").write_text(
        json.dumps(scan_with(tv_safe=[s])), encoding="utf-8")
    monkeypatch.setattr(queue_cli, "build_libs", lambda: (CONFIG, lib, mlib))
    assert queue_cli.main(["--flag", "Alpha"], state_dir=str(state)) == 0
    assert queue_cli.main(["--queue"], state_dir=str(state)) == 0
    assert "Alpha" in capsys.readouterr().out
    assert queue_cli.main(["--cancel", "Alpha"], state_dir=str(state)) == 0
    assert queue_cli.main(["--flag", "Nope"], state_dir=str(state)) == 1
    assert queue_cli.main([], state_dir=str(state)) == 1


def test_check_reports_radarr_not_configured(capsys):
    lib = broomarr.Library(CONFIG, fetch=build_fetch(), now=NOW)
    broomarr.check(lib, None)
    assert "Radarr not configured, movies skipped" in capsys.readouterr().out


def test_check_checks_radarr_when_configured(capsys):
    lib, mlib = make_libs(NOW, movies_list=[movie_row()])
    broomarr.check(lib, mlib)
    out = capsys.readouterr().out
    assert "Radarr responded" in out and "not configured" not in out


@pytest.mark.parametrize("kind,external", [
    ("tv", "tvdbId"), ("movie", "tmdbId")])
def test_flag_refuses_a_protected_title(tmp_path, kind, external):
    import protect

    row = (series_row(1, "Alpha") if kind == "tv"
           else movie_row(1, "Alpha"))
    row = dict(row, **{external: 77})
    lib, mlib, queue = env(tmp_path, **{
        "series" if kind == "tv" else "movies": [row]})
    path = str(tmp_path / "p.json")
    for client in (lib, mlib):
        client.cfg = dict(client.cfg, protected_file=path)
    scan = scan_with(**{"tv_safe" if kind == "tv" else "movies_safe": [row]})
    # Protected under an older service id: only the live record links them.
    protect.add(path, kind, 500, "Alpha", **{
        "tvdb_id" if kind == "tv" else "tmdb_id": 77})
    with pytest.raises(reclaim.ReclaimError, match="protected"):
        queue_cli.flag_by_title(lib, mlib, queue, scan, kind, "Alpha")
    assert queue.items == {}
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("not json")
    with pytest.raises(reclaim.ReclaimError, match="protected list"):
        queue_cli.flag_by_title(lib, mlib, queue, scan, kind, "Alpha")
    assert queue.items == {}
