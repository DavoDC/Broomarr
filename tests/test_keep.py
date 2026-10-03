"""SAFE-1: an item tagged keep in Sonarr or Radarr is never flagged, offered
or deleted. Covers verdict() (both libraries, both passes), flag time, and
the reclaim live re-verification. Also pins that the existing interlocks
still hold with the keep check in place.
"""

import datetime

import pytest

import broomarr
import reclaim
from test_reclaim import (CONFIG, NOW, LONG_AGO, episode, history_row,
                          movie_history_row, make_request)

TAGS = [{"id": 1, "label": "keep"}, {"id": 2, "label": "parents"},
        {"id": 3, "label": "Keep-Me"}]
LATER = NOW + datetime.timedelta(days=8)


def tv(tags, id=1):
    return {"id": id, "title": "A Show", "ended": True, "status": "ended",
            "tags": tags,
            "statistics": {"sizeOnDisk": 1000, "episodeCount": 1,
                           "episodeFileCount": 1}}


def film(tags, id=1):
    return {"id": id, "title": "A Film", "year": 2020, "status": "released",
            "hasFile": True, "sizeOnDisk": 1000, "tags": tags}


def make_fetch(series=None, movies=None, tags=TAGS, tag_error=False,
               removed=None):
    series, movies = series or [], movies or []
    removed = removed if removed is not None else set()

    def fetch(url, headers=None):
        if url.endswith("/api/v3/tag"):
            if tag_error:
                raise OSError("tag endpoint down")
            return tags
        if url.startswith("http://sonarr/api/v3/episode?seriesId="):
            return [episode(1, 1)]
        if url.startswith("http://sonarr/api/v3/series/"):
            sid = int(url.rsplit("/", 1)[1])
            if sid in removed:
                return None
            return next((s for s in series if s["id"] == sid), None)
        if url.startswith("http://sonarr/api/v3/series"):
            return series
        if url.startswith("http://radarr/api/v3/movie/"):
            mid = int(url.split("?")[0].rsplit("/", 1)[1])
            if mid in removed:
                return None
            return next((m for m in movies if m["id"] == mid), None)
        if url.startswith("http://radarr/api/v3/movie"):
            return movies
        if "media_type=episode" in url:
            return {"response": {"data": {"data": [history_row()]}}}
        if "media_type=movie" in url:
            return {"response": {"data": {"data": [movie_history_row()]}}}
        raise ValueError("unexpected url: %s" % url)
    return fetch


def libs(series=None, movies=None, cfg=CONFIG, now=NOW, **kw):
    fetch = make_fetch(series, movies, **kw)
    return (broomarr.Library(cfg, fetch=fetch, now=now),
            broomarr.MovieLibrary(cfg, fetch=fetch, now=now))


def users_tv():
    return {"Watcher": {"eps": {(1, 1)}, "last": LONG_AGO}}


def users_movie():
    return {"Watcher": {"watched": True, "last": LONG_AGO}}


def test_untagged_and_other_tagged_items_are_still_safe():
    lib, mlib = libs([tv([2])], [film([2])])
    assert lib.verdict(tv([2]), users_tv())[0] is True
    assert lib.verdict(tv([]), users_tv())[0] is True
    assert mlib.verdict(film([2]), users_movie())[0] is True


@pytest.mark.parametrize("deep", [True, False])
def test_keep_tagged_series_is_blocked_by_verdict(deep):
    lib, _ = libs([tv([1])])
    safe, reasons = lib.verdict(tv([1]), users_tv(), deep=deep)
    assert safe is False
    assert any("keep" in r for r in reasons)


def test_keep_tagged_movie_is_blocked_by_verdict():
    _, mlib = libs(movies=[film([1])])
    safe, reasons = mlib.verdict(film([1]), users_movie())
    assert safe is False
    assert any("keep" in r for r in reasons)


def test_keep_tag_match_is_case_insensitive_and_configurable():
    cfg = dict(CONFIG, keep_tags=["KEEP-me"])
    lib, _ = libs([tv([3]), tv([1])], cfg=cfg)
    assert lib.verdict(tv([3]), users_tv())[0] is False
    assert lib.verdict(tv([1]), users_tv())[0] is True


def test_malformed_keep_tags_config_falls_back_to_keep():
    for bad in ("keep", [], [""], [5], None):
        lib, _ = libs([tv([1])], cfg=dict(CONFIG, keep_tags=bad))
        assert lib.verdict(tv([1]), users_tv())[0] is False


def test_unreadable_tag_list_blocks_a_tagged_item():
    lib, mlib = libs([tv([2])], [film([2])], tag_error=True)
    assert lib.verdict(tv([2]), users_tv())[0] is False
    assert mlib.verdict(film([2]), users_movie())[0] is False


def test_unknown_tag_id_blocks():
    lib, mlib = libs([tv([99])], [film([99])])
    assert lib.verdict(tv([99]), users_tv())[0] is False
    assert mlib.verdict(film([99]), users_movie())[0] is False


def test_malformed_tags_field_blocks():
    lib, _ = libs([tv("keep")])
    assert lib.verdict(tv("keep"), users_tv())[0] is False


def test_movie_keep_is_read_from_the_live_radarr_list_not_a_stale_copy():
    _, mlib = libs(movies=[film([1])])
    assert mlib.verdict(film([]), users_movie())[0] is False


def test_flag_time_refuses_keep_tagged_series_and_movie():
    lib, mlib = libs([tv([1])], [film([1])])
    with pytest.raises(reclaim.ReclaimError, match="keep"):
        reclaim.refuse_if_keep(lib, mlib, "tv", 1, "A Show")
    with pytest.raises(reclaim.ReclaimError, match="keep"):
        reclaim.refuse_if_keep(lib, mlib, "movie", 1, "A Film")


def test_flag_time_allows_untagged_and_fails_closed_when_unreadable():
    lib, mlib = libs([tv([])], [film([])])
    reclaim.refuse_if_keep(lib, mlib, "tv", 1, "A Show")
    reclaim.refuse_if_keep(lib, mlib, "movie", 1, "A Film")
    lib, mlib = libs([tv([2])], [film([2])], tag_error=True)
    with pytest.raises(reclaim.ReclaimError):
        reclaim.refuse_if_keep(lib, mlib, "tv", 1, "A Show")
    lib, mlib = libs([], [])  # record vanished
    with pytest.raises(reclaim.ReclaimError):
        reclaim.refuse_if_keep(lib, mlib, "tv", 1, "A Show")


def test_gui_flag_refuses_keep_item_and_writes_nothing(tmp_path, monkeypatch):
    from gui import config as gui_config, data
    monkeypatch.setattr(gui_config, "QUEUE_PATH", str(tmp_path / "q.json"))
    monkeypatch.setattr(gui_config, "HISTORY_PATH", str(tmp_path / "h.json"))
    lib, mlib = libs([tv([1])], [film([1])])
    store = data.Data(cfg=CONFIG, lib=lib, movie_lib=mlib)
    with pytest.raises(reclaim.ReclaimError, match="keep"):
        store.flag("tv", {"id": 1, "title": "A Show", "size_gb": 1.0})
    with pytest.raises(reclaim.ReclaimError, match="keep"):
        store.flag("movie", {"id": 1, "title": "A Film",
                             "size_bytes": 1000})
    assert store.queue().items == {}


def _due_queue(tmp_path, kind, title, hold_back=False):
    q, h = str(tmp_path / "q.json"), str(tmp_path / "h.json")
    flagged = reclaim.Queue(q, h, now=NOW)
    item = flagged.flag(kind, 1, title, 1000,
                        {"scanned_at": LATER.timestamp()})
    return reclaim.Queue(q, h, now=NOW if hold_back else LATER), item


@pytest.mark.parametrize("kind", ["tv", "movie"])
def test_reclaim_reverification_refuses_an_item_tagged_keep_after_flagging(
        tmp_path, kind):
    queue, item = _due_queue(tmp_path, kind, "X")
    lib, mlib = libs([tv([1])], [film([1])], now=LATER)
    request = make_request()
    result = reclaim.execute(lib, mlib, queue, [item], CONFIG,
                             request=request)
    assert result == {"removed": []}
    assert request.calls == []
    assert queue.items[item]["state"] == "PENDING"
    assert "keep" in queue.items[item]["reason"]


def test_reverify_itself_names_keep():
    lib, mlib = libs([tv([1])], [film([1])])
    rec = {"kind": "tv", "service_id": 1, "title": "A Show", "evidence": {}}
    safe, reasons = reclaim._reverify(lib, mlib, rec)
    assert safe is False and any("keep" in r for r in reasons)


def test_existing_interlocks_still_hold_with_the_keep_check(tmp_path):
    lib, mlib = libs([tv([])], [film([])], now=LATER)

    # interlock 1: stale scan still aborts
    q, h = str(tmp_path / "a.json"), str(tmp_path / "ah.json")
    stale = reclaim.Queue(q, h, now=NOW).flag(
        "tv", 1, "A Show", 1000, {"scanned_at": 1.0})
    with pytest.raises(reclaim.ReclaimError, match="stale"):
        reclaim.execute(lib, mlib, reclaim.Queue(q, h, now=LATER), [stale],
                        CONFIG, request=make_request())

    # interlock 2: unelapsed hold still aborts
    (tmp_path / "b").mkdir()
    queue, young = _due_queue(tmp_path / "b", "tv", "A Show", hold_back=True)
    with pytest.raises(reclaim.ReclaimError, match="hold"):
        reclaim.execute(lib, mlib, queue, [young], CONFIG,
                        request=make_request())

    # happy path for an untagged item: one delete, canary verified gone
    (tmp_path / "c").mkdir()
    queue, item = _due_queue(tmp_path / "c", "tv", "A Show")
    removed = set()
    fetch = make_fetch([tv([])], removed=removed)
    lib2 = broomarr.Library(CONFIG, fetch=fetch, now=LATER)
    request = make_request(removed)
    result = reclaim.execute(lib2, mlib, queue, [item], CONFIG,
                             request=request)
    assert result["removed"] == [item]
    assert len(request.calls) == 1 and request.calls[0][1] == "DELETE"


@pytest.mark.parametrize("size_bytes", [1_234_567_891, 987_654_321_987])
def test_gui_flag_stores_exact_bytes_for_tv_like_movies(
        tmp_path, monkeypatch, size_bytes):
    """SIZE-1: the stored size is item['size_bytes'] on both sides, so the
    max_bytes interlock sums the same number for TV and movies."""
    from gui import config as gui_config, data
    monkeypatch.setattr(gui_config, "QUEUE_PATH", str(tmp_path / "q.json"))
    monkeypatch.setattr(gui_config, "HISTORY_PATH", str(tmp_path / "h.json"))
    lib, mlib = libs([tv([])], [film([])])
    store = data.Data(cfg=CONFIG, lib=lib, movie_lib=mlib)
    tv_id = store.flag("tv", {"id": 1, "title": "A Show",
                              "size_gb": 0.5,  # deliberately lossy
                              "size_bytes": size_bytes})
    assert store.queue().items[tv_id]["size_bytes"] == size_bytes


def test_gui_flag_on_an_old_scan_without_size_bytes_never_undercounts(
        tmp_path, monkeypatch):
    """A cached scan from before size_bytes existed falls back to the GB
    figure rounded UP, so the cap is never checked against less than real."""
    from gui import config as gui_config, data
    monkeypatch.setattr(gui_config, "QUEUE_PATH", str(tmp_path / "q.json"))
    monkeypatch.setattr(gui_config, "HISTORY_PATH", str(tmp_path / "h.json"))
    lib, mlib = libs([tv([])], [film([])])
    store = data.Data(cfg=CONFIG, lib=lib, movie_lib=mlib)
    item_id = store.flag("tv", {"id": 1, "title": "A Show",
                                "size_gb": 1.234567891})
    assert store.queue().items[item_id]["size_bytes"] >= 1_234_567_891
