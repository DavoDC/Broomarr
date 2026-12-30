"""What the popup ticked at scan time must still be true at the press.

Each test starts with a library that is safe, warms the clients the way a
Scan does, changes ONE fact in Sonarr/Radarr/Tautulli, then presses Remove.
The press must send no DELETE.
"""
import json
import re

import pytest

import reclaim
from test_reclaim import (NOW, episode, history_row, make_evidence,
                          make_libs, make_queue, make_request,
                          movie_history_row, movie_row, series_row)


def tv_world():
    return {"series": [series_row()],
            "episodes": [episode(1, 1), episode(1, 2)],
            "history": [history_row(ep=1), history_row(ep=2)]}


def press_tv(tmp_path, change):
    world = tv_world()
    by_id = {1: world["episodes"]}
    gone = set()
    lib, movie_lib = make_libs(NOW, world["series"], by_id, world["history"],
                               removed_ids=gone)
    index = lib.watch_index()
    users = lib.users_for(world["series"][0], index, world["series"])
    assert lib.verdict(world["series"][0], users) == (True, [])
    change(world)
    queue = make_queue(tmp_path, NOW)
    item = queue.flag("tv", 1, "A Show", 1000, make_evidence())
    request = make_request(gone)
    result = reclaim.execute(lib, movie_lib, queue, [item], lib.cfg,
                             request=request)
    return result, request.calls, queue.items[item]["reason"]


def _series(**fields):
    return lambda w: w["series"][0].update(fields)


def _drop_ended(world):
    del world["series"][0]["ended"]


@pytest.mark.parametrize("change,says", [
    (_series(ended=False, status="continuing"), "still airing"),
    (_series(ended=None), "still airing"),
    (_series(ended="false"), "still airing"),
    (_drop_ended, "still airing"),
    (lambda w: w["episodes"].append(episode(2, 1, has_file=False,
                                            aired=False)),
     "not yet aired"),
    (lambda w: w["episodes"].append({"seasonNumber": 1, "episodeNumber": 3,
                                     "hasFile": False}),
     "not yet aired"),
    (lambda w: w["episodes"].append(episode(1, 3, has_file=False)),
     "never downloaded"),
    (lambda w: w["episodes"].append(episode(1, 3)), "never watched"),
    (lambda w: w["episodes"].append({"episodeNumber": 3, "hasFile": True}),
     "season number"),
    (lambda w: w["episodes"].clear(), "no episodes"),
    (lambda w: w["history"].pop(), "never watched"),
    (lambda w: w["history"].clear(), "no watch history"),
], ids=["renewed", "ended-null", "ended-text", "ended-absent",
        "new-season-announced", "undated-episode", "aired-not-on-disk",
        "new-episode-unwatched", "season-unreadable", "episode-list-empty",
        "one-watch-gone", "history-gone"])
def test_tv_fact_changed_since_the_scan_stops_the_delete(tmp_path, change,
                                                         says):
    result, calls, reason = press_tv(tmp_path, change)
    assert result == {"removed": []}
    assert calls == []
    assert says in reason


def test_tv_unchanged_is_deleted(tmp_path):
    result, calls, _ = press_tv(tmp_path, lambda w: None)
    assert result["removed"] and len(calls) == 1


def press_movie(tmp_path, change):
    world = {"movies": [movie_row()], "history": [movie_history_row()]}
    gone = set()
    lib, movie_lib = make_libs(NOW, movies_list=world["movies"],
                               movie_history_rows=world["history"],
                               removed_ids=gone)
    fetch = movie_lib.fetch

    def copying(url, headers=None):
        # A real Radarr answers with new objects each time, so a list read
        # earlier does not change when Radarr does.
        answer = fetch(url, headers)
        if isinstance(answer, list):
            return [dict(m) for m in answer]
        if answer is None or not url.startswith("http://radarr"):
            return answer
        return dict(answer)

    movie_lib.fetch = copying
    movie_lib.movies()  # the list the last Scan left cached
    change(world)
    queue = make_queue(tmp_path, NOW)
    item = queue.flag("movie", 1, "A Film", 1000, make_evidence())
    request = make_request(gone)
    result = reclaim.execute(lib, movie_lib, queue, [item], lib.cfg,
                             request=request)
    return result, request.calls, queue.items[item]["reason"]


def _movie(**fields):
    return lambda w: w["movies"][0].update(fields)


@pytest.mark.parametrize("change,says", [
    (_movie(hasFile=False), "no file"),
    (_movie(status="announced"), "not yet released"),
    (lambda w: w["movies"].append(movie_row(id=2)), "share"),
    (lambda w: w["history"].clear(), "no watch history"),
], ids=["file-gone", "unreleased", "twin-added", "history-gone"])
def test_movie_fact_changed_since_the_scan_stops_the_delete(tmp_path, change,
                                                            says):
    result, calls, reason = press_movie(tmp_path, change)
    assert result == {"removed": []}
    assert calls == []
    assert says in reason


def test_movie_unchanged_is_deleted(tmp_path):
    result, calls, _ = press_movie(tmp_path, lambda w: None)
    assert result["removed"] and len(calls) == 1


# One Sonarr series, but Tautulli history under its title also holds another
# show (a remake, or one since removed from Sonarr).
AIRED_2020 = 1577836800  # 2020-01-01, when episode() says they aired


def keyed_row(ep, key, **fields):
    return dict(history_row(ep=ep, **fields), grandparent_rating_key=key)


def judge_tv(rows, guids, **series_fields):
    """Verdict for a series whose two episodes are on disk. `guids` maps a
    rating key to what Tautulli metadata lists; a missing key is unreadable."""
    series = dict(series_row(), tvdbId=100, **series_fields)
    lib, _ = make_libs(NOW, [series], {1: [episode(1, 1), episode(1, 2)]},
                       rows)
    fetch = lib.fetch

    def with_metadata(url, headers=None):
        if "cmd=get_metadata" not in url:
            return fetch(url, headers)
        key = int(url.split("rating_key=")[1].split("&")[0])
        return {"response": {"result": "success",
                             "data": {"guids": guids[key]}}}

    lib.fetch = with_metadata
    users = lib.users_for(series, lib.watch_index(), [series])
    return lib.verdict(series, users)


@pytest.mark.parametrize("rows,guids,safe", [
    ([keyed_row(1, 7), keyed_row(2, 7)], {7: ["tvdb://100"]}, True),
    ([keyed_row(1, 7), keyed_row(2, 7)], {7: ["tvdb://999"]}, False),
    ([keyed_row(1, 7), keyed_row(2, 8)],
     {7: ["tvdb://100"], 8: ["tvdb://999"]}, False),
    ([keyed_row(1, 7), keyed_row(2, 7)], {}, True),
    ([keyed_row(1, 7), keyed_row(2, 7)], {7: ["imdb://tt5"]}, True),
    ([keyed_row(1, 7), keyed_row(2, 7, stopped=AIRED_2020 - 40 * 86400)],
     {}, False),
    ([keyed_row(1, 7), keyed_row(2, 7, stopped=AIRED_2020 - 3600)], {}, True),
], ids=["same-show", "other-show", "one-episode-from-other-show",
        "metadata-unreadable", "no-shared-id-kind", "watched-before-it-aired",
        "within-a-day-of-air"])
def test_only_this_shows_watches_count(rows, guids, safe):
    got, reasons = judge_tv(rows, guids)
    assert got is safe, reasons


def test_no_metadata_lookup_for_a_show_that_cannot_be_safe():
    """A show that has not ended is blocked whatever its history says, so the
    scan does not spend a Tautulli call telling its watches apart."""
    series = dict(series_row(), tvdbId=100, ended=False, status="continuing")
    lib, _ = make_libs(NOW, [series], {1: [episode(1, 1)]},
                       [keyed_row(1, 7)])
    fetch, asked = lib.fetch, []

    def recording(url, headers=None):
        asked.append(url)
        return fetch(url, headers)

    lib.fetch = recording
    lib.users_for(series, lib.watch_index(), [series])
    assert not [url for url in asked if "cmd=get_metadata" in url]


def test_a_removal_record_says_which_build_deleted_it(tmp_path):
    """Without it, nobody can tell afterwards which rules a delete ran."""
    world = tv_world()
    gone = set()
    lib, movie_lib = make_libs(NOW, world["series"], {1: world["episodes"]},
                               world["history"], removed_ids=gone)
    queue = make_queue(tmp_path, NOW)
    item = queue.flag("tv", 1, "A Show", 1000, make_evidence())
    reclaim.execute(lib, movie_lib, queue, [item], lib.cfg,
                    request=make_request(gone))
    with open(queue.history_path, encoding="utf-8") as fh:
        record = json.load(fh)[0]
    assert re.fullmatch(r"[0-9a-f]{7,}(\+dirty)?", record["build"])
