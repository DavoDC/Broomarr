"""JOIN-1: two Sonarr series that share a title must never share a watched
set. Each joins to its own Tautulli history by id (tvdb/tmdb/imdb guid from
Tautulli metadata against Sonarr's ids), and where no id join can be
established both block with a reason that says so.
"""

import datetime

import pytest

import broomarr
import reclaim
from test_keep import LATER
from test_reclaim import CONFIG, NOW, LONG_AGO, episode, make_request

GUIDS = {10: ["imdb://tt001", "tvdb://111"], 20: ["tvdb://222"]}


def show(id, tvdb, title="Same Name"):
    return {"id": id, "title": title, "ended": True, "status": "ended",
            "tvdbId": tvdb, "tags": [],
            "statistics": {"sizeOnDisk": 1000, "episodeCount": 2,
                           "episodeFileCount": 2}}


def row(rating_key, ep, title="Same Name"):
    r = {"grandparent_title": title, "friendly_name": "Watcher",
         "watched_status": 1.0, "parent_media_index": 1, "media_index": ep,
         "stopped": LONG_AGO}
    if rating_key is not None:
        r["grandparent_rating_key"] = rating_key
    return r


def make_lib(series_list, rows, guids=GUIDS, metadata_error=False):
    def fetch(url, headers=None):
        if "cmd=get_metadata" in url:
            if metadata_error:
                raise OSError("metadata down")
            key = int(url.split("rating_key=")[1].split("&")[0])
            return {"response": {"data": {"guids": guids.get(key, [])}}}
        if "cmd=get_history" in url:
            return {"response": {"data": {"data": rows}}}
        if "/api/v3/episode?seriesId=" in url:
            return [episode(1, 1), episode(1, 2)]
        if url.startswith("http://sonarr/api/v3/series/"):
            sid = int(url.rsplit("/", 1)[1])
            return next((s for s in series_list if s["id"] == sid), None)
        if url.startswith("http://sonarr/api/v3/series"):
            return series_list
        raise ValueError("unexpected url: %s" % url)
    return broomarr.Library(CONFIG, fetch=fetch, now=NOW)


def users_of(lib, series_list, s):
    return lib.users_for(s, lib.watch_index(), series_list)


def test_duplicate_title_series_join_separately_never_merged():
    a, b = show(1, 111), show(2, 222)
    both = [a, b]
    rows = [row(10, 1), row(10, 2), row(20, 1)]
    lib = make_lib(both, rows)
    ua, ub = users_of(lib, both, a), users_of(lib, both, b)
    assert ua["Watcher"]["eps"] == {(1, 1), (1, 2)}
    assert ub["Watcher"]["eps"] == {(1, 1)}
    assert lib.verdict(a, ua)[0] is True
    safe, reasons = lib.verdict(b, ub)
    assert safe is False and any("never watched" in r for r in reasons)


def test_duplicate_title_without_an_id_join_blocks_both_with_a_reason():
    a, b = show(1, 111), show(2, 222)
    both = [a, b]
    lib = make_lib(both, [row(10, 1), row(10, 2), row(20, 1), row(20, 2)],
                   metadata_error=True)
    for s in both:
        safe, reasons = lib.verdict(s, users_of(lib, both, s))
        assert safe is False
        assert any("share" in r and "title" in r for r in reasons)


def test_duplicate_title_with_missing_rating_key_blocks():
    a, b = show(1, 111), show(2, 222)
    both = [a, b]
    lib = make_lib(both, [row(None, 1), row(None, 2)])
    for s in both:
        assert lib.verdict(s, users_of(lib, both, s))[0] is False


def test_duplicate_title_with_a_series_lacking_ids_blocks_it():
    a, b = show(1, None), show(2, 222)
    both = [a, b]
    lib = make_lib(both, [row(10, 1), row(10, 2), row(20, 1), row(20, 2)])
    assert lib.verdict(a, users_of(lib, both, a))[0] is False


def test_two_sonarr_entries_with_the_same_id_both_block():
    a, b = show(1, 111), show(2, 111)
    both = [a, b]
    lib = make_lib(both, [row(10, 1), row(10, 2)])
    for s in both:
        assert lib.verdict(s, users_of(lib, both, s))[0] is False


def test_a_title_that_is_not_duplicated_still_joins_by_title():
    a = show(1, 111)
    lib = make_lib([a], [row(10, 1), row(10, 2)], metadata_error=True)
    users = users_of(lib, [a], a)
    assert users["Watcher"]["eps"] == {(1, 1), (1, 2)}
    assert lib.verdict(a, users)[0] is True


def test_scan_never_lists_a_duplicate_title_show_as_safe_off_merged_history(
        capsys):
    a, b = show(1, 111), show(2, 222)
    lib = make_lib([a, b], [row(10, 1), row(10, 2)], metadata_error=True)
    broomarr.scan(lib)
    out = capsys.readouterr().out
    assert "0 show(s)" in out


def test_reclaim_reverification_does_not_merge_duplicate_titles(tmp_path):
    a, b = show(1, 111), show(2, 222)
    lib = make_lib([a, b], [row(10, 1), row(10, 2), row(20, 1)])
    lib = broomarr.Library(CONFIG, fetch=lib.fetch, now=LATER)
    q, h = str(tmp_path / "q.json"), str(tmp_path / "h.json")
    item = reclaim.Queue(q, h, now=NOW).flag(
        "tv", 2, "Same Name", 1000, {"scanned_at": LATER.timestamp(),
                                     "tvdb_id": 222})
    queue = reclaim.Queue(q, h, now=LATER)
    request = make_request()
    result = reclaim.execute(lib, None, queue, [item], CONFIG,
                             request=request)
    assert result == {"removed": []}
    assert request.calls == []
    assert "never watched" in queue.items[item]["reason"]
