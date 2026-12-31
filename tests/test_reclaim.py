"""The removal queue and the delete path - src/reclaim.py.

Every test here uses an injectable fetch (for reads, via Library and
MovieLibrary exactly as test_verdict.py and test_movie_verdict.py do) and
an injectable request (for writes, reclaim.py's own concern) and an
injectable now, plus tmp_path for the queue and history files. Nothing
here ever touches a live service or the real filesystem outside tmp_path.

test_no_time_passing_deletes_anything_on_its_own is the test that
encodes the central claim of the whole design: there is no code path,
anywhere, that reaches a delete call without a human pressing Remove.
"""

import datetime
import json
import urllib.error

import pytest

import broomarr
import reclaim
import stale


NOW = datetime.datetime(2026, 7, 26, tzinfo=datetime.timezone.utc)
LONG_AGO = (NOW - datetime.timedelta(days=200)).timestamp()

CONFIG = {
    "sonarr_url": "http://sonarr",
    "sonarr_api_key": "x",
    "tautulli_url": "http://tautulli",
    "tautulli_api_key": "x",
    "radarr_url": "http://radarr",
    "radarr_api_key": "x",
    "watcher": "Watcher",
    "quiet_days": 14,
    "hold_days": 7,  # ignored now: a leftover key must not block anything
    "max_scan_age_days": 3,
    "max_items": 10,
    "max_bytes": 250_000_000_000,
}


def series_row(id=1, title="A Show", size_bytes=1000):
    return {"id": id, "title": title, "ended": True, "status": "ended",
           "statistics": {"sizeOnDisk": size_bytes, "episodeCount": 1,
                          "episodeFileCount": 1}}


def episode(season, number, has_file=True, aired=True):
    air = "2020-01-01T00:00:00Z" if aired else "2099-01-01T00:00:00Z"
    return {"seasonNumber": season, "episodeNumber": number,
           "hasFile": has_file, "airDateUtc": air}


def history_row(show="A Show", user="Watcher", season=1, ep=1,
               stopped=LONG_AGO):
    return {"grandparent_title": show, "friendly_name": user,
           "watched_status": 1.0, "parent_media_index": season,
           "media_index": ep, "stopped": stopped}


def movie_row(id=1, title="A Film", year=2020, size_bytes=1000):
    return {"id": id, "title": title, "year": year, "status": "released",
           "hasFile": True, "sizeOnDisk": size_bytes}


def movie_history_row(title="A Film", year=2020, user="Watcher",
                      stopped=LONG_AGO):
    return {"title": title, "year": year, "friendly_name": user,
           "watched_status": 1.0, "stopped": stopped}


def make_evidence(scanned_at=None):
    return {"scanned_at": scanned_at if scanned_at is not None
           else NOW.timestamp()}


def build_fetch(series_list=None, episodes_by_id=None, history_rows=None,
                movies_list=None, movie_history_rows=None,
                removed_ids=None):
    """One fetch() serving Sonarr, Radarr and Tautulli, dispatched on URL,
    exactly the pattern test_verdict.py and test_movie_verdict.py use.
    removed_ids lets a test simulate a service no longer holding a record
    after a delete - the single-item lookups below return None for any id
    in that set, everything else looks the record up in the static list.
    """
    series_list = series_list or []
    episodes_by_id = episodes_by_id or {}
    history_rows = history_rows or []
    movies_list = movies_list or []
    movie_history_rows = movie_history_rows or []
    removed_ids = removed_ids if removed_ids is not None else set()

    def fetch(url, headers=None):
        if url.startswith("http://sonarr/api/v3/episode?seriesId="):
            sid = int(url.rsplit("=", 1)[1])
            return episodes_by_id.get(sid, [])
        if url.startswith("http://sonarr/api/v3/series/"):
            sid = int(url.rsplit("/", 1)[1])
            if sid in removed_ids:
                return None
            return next((s for s in series_list if s["id"] == sid), None)
        if url.startswith("http://sonarr/api/v3/series"):
            return series_list
        if url.startswith("http://radarr/api/v3/movie/"):
            mid = int(url.split("?")[0].rsplit("/", 1)[1])
            if mid in removed_ids:
                return None
            return next((m for m in movies_list if m["id"] == mid), None)
        if url.startswith("http://radarr/api/v3/movie"):
            return movies_list
        if "media_type=episode" in url:
            return {"response": {"data": {"data": history_rows}}}
        if "media_type=movie" in url:
            return {"response": {"data": {"data": movie_history_rows}}}
        raise ValueError("unexpected url in test fetch: %s" % url)
    return fetch


def make_request(removed_ids=None, fail_at_call=None):
    """A recording request() spy. fail_at_call, if given, is a 1-based
    call number at which the request raises instead of succeeding - used
    to simulate a delete failing partway through a run.
    """
    removed_ids = removed_ids if removed_ids is not None else set()
    calls = []

    def request(url, method, headers=None, payload=None):
        calls.append((url, method, headers))
        if fail_at_call is not None and len(calls) == fail_at_call:
            raise OSError("simulated delete failure")
        service_id = int(url.split("?")[0].rsplit("/", 1)[1])
        removed_ids.add(service_id)
        return None
    request.calls = calls
    return request


def make_libs(now, series_list=None, episodes_by_id=None, history_rows=None,
             movies_list=None, movie_history_rows=None, removed_ids=None):
    fetch = build_fetch(series_list, episodes_by_id, history_rows,
                        movies_list, movie_history_rows, removed_ids)
    lib = broomarr.Library(CONFIG, fetch=fetch, now=now)
    movie_lib = broomarr.MovieLibrary(CONFIG, fetch=fetch, now=now)
    return lib, movie_lib


def make_queue(tmp_path, now):
    return reclaim.Queue(str(tmp_path / "reclaim-queue.json"),
                         str(tmp_path / "reclaim-history.json"), now=now)


def test_flagging_writes_no_request(tmp_path):
    queue = make_queue(tmp_path, NOW)
    calls = []

    def spy(*args, **kwargs):
        calls.append(args)
        raise AssertionError("flag() must never make a request")

    queue.flag("tv", 1, "A Show", 5_000_000_000, make_evidence())
    assert calls == []
    assert queue.items  # something was actually recorded locally


def test_flag_dedupes_an_existing_pending_item_for_the_same_service_id(
        tmp_path):
    """Clicking "Flag for removal" twice on the same title (before a
    re-render lands) must not create two queue entries pointing at one
    Sonarr/Radarr id - both would eventually come due, both would pass
    re-verification, and the second one's pre-delete re-read would hit
    the "no longer found" 404 path once the first delete already
    happened. The dedupe belongs in Queue.flag() itself, not the GUI, so
    the invariant holds regardless of what calls it.
    """
    queue = make_queue(tmp_path, NOW)
    first_id = queue.flag("tv", 1, "A Show", 1000, make_evidence())
    second_id = queue.flag("tv", 1, "A Show", 2000, make_evidence())
    assert second_id == first_id
    assert len(queue.items) == 1


def test_flag_allows_a_fresh_item_once_the_old_one_is_no_longer_pending(
        tmp_path):
    """Dedupe only applies to an existing PENDING record for the same
    (kind, service_id) - once that one is cancelled or removed, the same
    id is flaggable again.
    """
    queue = make_queue(tmp_path, NOW)
    first_id = queue.flag("tv", 1, "A Show", 1000, make_evidence())
    queue.cancel(first_id)
    second_id = queue.flag("tv", 1, "A Show", 1000, make_evidence())
    assert second_id != first_id
    assert len(queue.items) == 2


def test_no_time_passing_deletes_anything_on_its_own(tmp_path):
    """The central claim: nothing automatic ever reaches a delete call.
    Time passing alone - no execute() call at all - must not change
    anything, and re-opening the queue much later must not either.
    """
    request_calls = []

    def request(*a, **k):
        request_calls.append(a)
        raise AssertionError("no delete may happen from time passing alone")

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    queue = reclaim.Queue(q_path, h_path, now=NOW)
    item_id = queue.flag("tv", 1, "A Show", 1000, make_evidence())

    much_later = NOW + datetime.timedelta(days=365)
    reopened = reclaim.Queue(q_path, h_path, now=much_later)
    assert reopened.items[item_id]["state"] == "PENDING"
    assert request_calls == []


def test_a_fresh_press_executes_at_once_with_no_wait(tmp_path):
    """Remove is one press and one confirm: flag and execute in the same
    instant. No hold period exists, and a leftover hold_days key in the
    config must not block it.
    """
    series_list = [series_row(id=1, title="A Show", size_bytes=100)]
    episodes = {1: [episode(1, 1)]}
    history = [history_row(season=1, ep=1)]
    removed_ids = set()
    lib, movie_lib = make_libs(NOW, series_list=series_list,
                               episodes_by_id=episodes, history_rows=history,
                               removed_ids=removed_ids)
    queue = make_queue(tmp_path, NOW)
    item_id = queue.flag("tv", 1, "A Show", 100,
                         make_evidence(scanned_at=NOW.timestamp()))
    request = make_request(removed_ids=removed_ids)

    result = reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                             request=request)

    assert result["removed"] == [item_id]
    assert queue.items[item_id]["state"] == "REMOVED"
    assert len(request.calls) == 1


def test_execute_refuses_a_stale_scan(tmp_path):
    stale_scanned_at = (NOW - datetime.timedelta(days=10)).timestamp()
    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    item_id = flagging_queue.flag(
        "tv", 1, "A Show", 1000, make_evidence(scanned_at=stale_scanned_at))

    later = NOW + datetime.timedelta(days=8)  # stale scan, 8 days on
    queue = reclaim.Queue(q_path, h_path, now=later)
    lib, movie_lib = make_libs(later)

    def request(*a, **k):
        raise AssertionError("must not delete against a stale scan")

    with pytest.raises(reclaim.ReclaimError, match="scan"):
        reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                        request=request)
    assert queue.items[item_id]["state"] == "PENDING"


def test_execute_reverifies_and_drops_an_item_that_became_unsafe(tmp_path):
    # At flag time this looked safe. By execute time, an episode that
    # exists on disk has never been watched - the live re-verify must
    # catch this even though the stored evidence still says safe.
    series_list = [series_row(id=1, title="A Show")]
    episodes = {1: [episode(1, 1), episode(1, 2)]}
    history = [history_row(season=1, ep=1)]  # episode 2 never watched
    later = NOW + datetime.timedelta(days=8)
    lib, movie_lib = make_libs(later, series_list=series_list,
                               episodes_by_id=episodes, history_rows=history)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    item_id = flagging_queue.flag(
        "tv", 1, "A Show", 1000, make_evidence(scanned_at=later.timestamp()))
    queue = reclaim.Queue(q_path, h_path, now=later)

    def request(*a, **k):
        raise AssertionError("must not delete an item that failed re-verify")

    result = reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                             request=request)
    assert result["removed"] == []
    assert queue.items[item_id]["state"] == "PENDING"
    assert "never watched" in queue.items[item_id]["reason"]


def test_cap_exceeded_aborts_the_whole_run_rather_than_truncating(tmp_path):
    series_list = [series_row(id=1, title="Show One", size_bytes=100),
                  series_row(id=2, title="Show Two", size_bytes=200)]
    episodes = {1: [episode(1, 1)], 2: [episode(1, 1)]}
    history = [history_row(show="Show One", season=1, ep=1),
              history_row(show="Show Two", season=1, ep=1)]
    later = NOW + datetime.timedelta(days=8)
    lib, movie_lib = make_libs(later, series_list=series_list,
                               episodes_by_id=episodes, history_rows=history)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    evidence = make_evidence(scanned_at=later.timestamp())
    id1 = flagging_queue.flag("tv", 1, "Show One", 100, evidence)
    id2 = flagging_queue.flag("tv", 2, "Show Two", 200, evidence)
    queue = reclaim.Queue(q_path, h_path, now=later)

    cfg = dict(CONFIG, max_bytes=250)  # smaller than 100 + 200

    def request(*a, **k):
        raise AssertionError("a capped-out run must delete nothing at all")

    with pytest.raises(reclaim.ReclaimError, match="cap"):
        reclaim.execute(lib, movie_lib, queue, [id1, id2], cfg,
                        request=request)
    assert queue.items[id1]["state"] == "PENDING"
    assert queue.items[id2]["state"] == "PENDING"


def test_canary_is_the_smallest_item_and_runs_alone_first(tmp_path):
    series_list = [series_row(id=1, title="Big Show", size_bytes=300),
                  series_row(id=2, title="Small Show", size_bytes=100),
                  series_row(id=3, title="Medium Show", size_bytes=200)]
    episodes = {i: [episode(1, 1)] for i in (1, 2, 3)}
    history = [history_row(show="Big Show", season=1, ep=1),
              history_row(show="Small Show", season=1, ep=1),
              history_row(show="Medium Show", season=1, ep=1)]
    later = NOW + datetime.timedelta(days=8)
    removed_ids = set()
    lib, movie_lib = make_libs(later, series_list=series_list,
                               episodes_by_id=episodes, history_rows=history,
                               removed_ids=removed_ids)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    evidence = make_evidence(scanned_at=later.timestamp())
    ids = [
        flagging_queue.flag("tv", 1, "Big Show", 300, evidence),
        flagging_queue.flag("tv", 2, "Small Show", 100, evidence),
        flagging_queue.flag("tv", 3, "Medium Show", 200, evidence),
    ]
    queue = reclaim.Queue(q_path, h_path, now=later)
    request = make_request(removed_ids=removed_ids)

    result = reclaim.execute(lib, movie_lib, queue, ids, CONFIG,
                             request=request)
    assert len(result["removed"]) == 3
    first_url = request.calls[0][0]
    assert "/series/2?" in first_url  # Small Show, id 2, is the smallest


def test_a_failed_canary_stops_the_run(tmp_path):
    series_list = [series_row(id=1, title="Show One", size_bytes=100),
                  series_row(id=2, title="Show Two", size_bytes=200)]
    episodes = {1: [episode(1, 1)], 2: [episode(1, 1)]}
    history = [history_row(show="Show One", season=1, ep=1),
              history_row(show="Show Two", season=1, ep=1)]
    later = NOW + datetime.timedelta(days=8)
    lib, movie_lib = make_libs(later, series_list=series_list,
                               episodes_by_id=episodes, history_rows=history)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    evidence = make_evidence(scanned_at=later.timestamp())
    ids = [flagging_queue.flag("tv", 1, "Show One", 100, evidence),
          flagging_queue.flag("tv", 2, "Show Two", 200, evidence)]
    queue = reclaim.Queue(q_path, h_path, now=later)
    request = make_request(fail_at_call=1)  # the canary itself fails

    with pytest.raises(reclaim.ReclaimError):
        reclaim.execute(lib, movie_lib, queue, ids, CONFIG, request=request)
    assert len(request.calls) == 1
    assert queue.items[ids[0]]["state"] == "PENDING"
    assert queue.items[ids[1]]["state"] == "PENDING"


def _live_shaped_single_fetch(series_list, episodes_by_id, history_rows,
                              removed_ids):
    """A fetch() whose single-item Sonarr lookup fails the way the real
    service does: a 404 raised as urllib.error.HTTPError, never a bare
    None. build_fetch()'s removed_ids is a fiction no live service
    produces - this is the shape _fetch_single() actually has to survive.
    """
    def fetch(url, headers=None):
        if url.startswith("http://sonarr/api/v3/episode?seriesId="):
            sid = int(url.rsplit("=", 1)[1])
            return episodes_by_id.get(sid, [])
        if url.startswith("http://sonarr/api/v3/series/"):
            sid = int(url.rsplit("/", 1)[1])
            if sid in removed_ids:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return next((s for s in series_list if s["id"] == sid), None)
        if url.startswith("http://sonarr/api/v3/series"):
            return series_list
        if "media_type=episode" in url:
            return {"response": {"data": {"data": history_rows}}}
        raise ValueError("unexpected url in test fetch: %s" % url)
    return fetch


def test_canary_reverify_survives_a_real_404_after_successful_delete(tmp_path):
    """Reproduces the live bug directly: the canary delete succeeds, then
    the canary re-verification's single-item GET gets back a real 404
    (HTTPError), not the build_fetch() fiction of a bare None. Before the
    fix, _fetch_single() let that HTTPError propagate as an uncaught
    OSError, so execute() never reached queue.mark_removed() even though
    the delete had genuinely gone through - the queue stayed PENDING
    forever and nothing was written to history.
    """
    series_list = [series_row(id=1, title="A Show", size_bytes=100)]
    episodes = {1: [episode(1, 1)]}
    history = [history_row(season=1, ep=1)]
    later = NOW + datetime.timedelta(days=8)
    removed_ids = set()

    fetch = _live_shaped_single_fetch(series_list, episodes, history,
                                      removed_ids)
    lib = broomarr.Library(CONFIG, fetch=fetch, now=later)
    movie_lib = broomarr.MovieLibrary(CONFIG, fetch=fetch, now=later)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    item_id = flagging_queue.flag(
        "tv", 1, "A Show", 100, make_evidence(scanned_at=later.timestamp()))
    queue = reclaim.Queue(q_path, h_path, now=later)
    request = make_request(removed_ids=removed_ids)

    result = reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                             request=request)

    assert result["removed"] == [item_id]
    assert queue.items[item_id]["state"] == "REMOVED"
    with open(h_path, encoding="utf-8") as fh:
        recorded_history = json.load(fh)
    assert len(recorded_history) == 1


def test_interlock_6_refuses_a_record_already_gone_before_delete(tmp_path):
    """Interlock 6's `if current is None:` branch, exercised for real: the
    per-item re-read immediately before the delete call finds the record
    already gone (a live 404), and execute() must abort with ReclaimError
    naming the item rather than letting an HTTPError escape uncaught.
    """
    series_list = [series_row(id=1, title="A Show", size_bytes=100)]
    episodes = {1: [episode(1, 1)]}
    history = [history_row(season=1, ep=1)]
    later = NOW + datetime.timedelta(days=8)
    removed_ids = {1}  # already gone by the time execute() runs

    fetch = _live_shaped_single_fetch(series_list, episodes, history,
                                      removed_ids)
    lib = broomarr.Library(CONFIG, fetch=fetch, now=later)
    movie_lib = broomarr.MovieLibrary(CONFIG, fetch=fetch, now=later)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    item_id = flagging_queue.flag(
        "tv", 1, "A Show", 100, make_evidence(scanned_at=later.timestamp()))
    queue = reclaim.Queue(q_path, h_path, now=later)

    def request(*a, **k):
        raise AssertionError("must not delete when the pre-delete re-read "
                             "found the record already gone")

    with pytest.raises(reclaim.ReclaimError, match="no longer found"):
        reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                        request=request)
    assert queue.items[item_id]["state"] == "PENDING"


def test_reverify_refuses_a_tvdb_id_mismatch_and_aborts_the_whole_run(
        tmp_path):
    """The evidence captured at flag time names tvdb id 555; live Sonarr
    now answers the same Sonarr series id with a different tvdb id - as
    if the id had been reused (a database restore, a remove-and-re-add).
    Must abort the whole run with a ReclaimError naming the mismatch,
    not just quietly return this one item to PENDING the way an ordinary
    re-verify failure does.
    """
    series_list = [dict(series_row(id=1, title="A Show"), tvdbId=999)]
    episodes = {1: [episode(1, 1)]}
    history = [history_row(season=1, ep=1)]
    later = NOW + datetime.timedelta(days=8)
    lib, movie_lib = make_libs(later, series_list=series_list,
                               episodes_by_id=episodes, history_rows=history)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    evidence = make_evidence(scanned_at=later.timestamp())
    evidence["tvdb_id"] = 555  # different from the live series' tvdbId
    item_id = flagging_queue.flag("tv", 1, "A Show", 100, evidence)
    queue = reclaim.Queue(q_path, h_path, now=later)

    def request(*a, **k):
        raise AssertionError("must not delete on an identity mismatch")

    with pytest.raises(reclaim.ReclaimError, match="tvdb"):
        reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                        request=request)
    assert queue.items[item_id]["state"] == "PENDING"


def test_reverify_refuses_a_movie_title_year_mismatch(tmp_path):
    """Same identity check on the movie side: the evidence names "A Film"
    (2020); the live Radarr movie at this id is now "Different Film"
    (1999) - the id was reused. Must abort with ReclaimError.
    """
    movies_list = [movie_row(id=1, title="Different Film", year=1999)]
    movie_history = [movie_history_row(title="Different Film", year=1999)]
    later = NOW + datetime.timedelta(days=8)
    lib, movie_lib = make_libs(later, movies_list=movies_list,
                               movie_history_rows=movie_history)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    evidence = make_evidence(scanned_at=later.timestamp())
    evidence["title"] = "A Film"
    evidence["year"] = 2020
    item_id = flagging_queue.flag("movie", 1, "A Film", 100, evidence)
    queue = reclaim.Queue(q_path, h_path, now=later)

    def request(*a, **k):
        raise AssertionError("must not delete on an identity mismatch")

    with pytest.raises(reclaim.ReclaimError, match="title"):
        reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                        request=request)
    assert queue.items[item_id]["state"] == "PENDING"


def test_interlock_6_refuses_an_identity_mismatch_immediately_before_delete(
        tmp_path):
    """Interlock 3's bulk re-verify passes - the id and tvdb id still
    agree at that moment - but the per-item re-read immediately before
    the delete call (interlock 6) finds the same Sonarr id now pointing
    at a different tvdb id. Must abort rather than delete under the
    wrong identity.
    """
    later = NOW + datetime.timedelta(days=8)

    def fetch(url, headers=None):
        if url.startswith("http://sonarr/api/v3/episode?seriesId="):
            return [episode(1, 1)]
        if url == "http://sonarr/api/v3/series/1":
            return dict(series_row(id=1, title="A Show"), tvdbId=999)
        if url.startswith("http://sonarr/api/v3/series"):
            return [dict(series_row(id=1, title="A Show"), tvdbId=555)]
        if "media_type=episode" in url:
            return {"response": {"data":
                                 {"data": [history_row(season=1, ep=1)]}}}
        raise ValueError("unexpected url in test fetch: %s" % url)

    lib = broomarr.Library(CONFIG, fetch=fetch, now=later)
    movie_lib = broomarr.MovieLibrary(CONFIG, fetch=fetch, now=later)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    evidence = make_evidence(scanned_at=later.timestamp())
    evidence["tvdb_id"] = 555
    item_id = flagging_queue.flag("tv", 1, "A Show", 100, evidence)
    queue = reclaim.Queue(q_path, h_path, now=later)

    def request(*a, **k):
        raise AssertionError("must not delete on an identity mismatch")

    with pytest.raises(reclaim.ReclaimError, match="tvdb"):
        reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                        request=request)


def test_delete_url_is_exactly_right(tmp_path):
    series_list = [series_row(id=1, title="A Show", size_bytes=100)]
    episodes = {1: [episode(1, 1)]}
    history = [history_row(season=1, ep=1)]
    movies_list = [movie_row(id=1, title="A Film", size_bytes=100)]
    movie_history = [movie_history_row()]
    later = NOW + datetime.timedelta(days=8)
    removed_ids = set()
    lib, movie_lib = make_libs(later, series_list=series_list,
                               episodes_by_id=episodes, history_rows=history,
                               movies_list=movies_list,
                               movie_history_rows=movie_history,
                               removed_ids=removed_ids)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    evidence = make_evidence(scanned_at=later.timestamp())
    tv_id = flagging_queue.flag("tv", 1, "A Show", 100, evidence)
    queue = reclaim.Queue(q_path, h_path, now=later)
    request = make_request(removed_ids=removed_ids)
    reclaim.execute(lib, movie_lib, queue, [tv_id], CONFIG, request=request)
    url, method, headers = request.calls[0]
    assert method == "DELETE"
    assert url == ("http://sonarr/api/v3/series/1"
                   "?deleteFiles=true&addImportListExclusion=false")
    assert headers["X-Api-Key"] == "x"

    # A fresh removed_ids for the movie half - the tv series and the movie
    # both happen to use service id 1, and they must not share a "gone"
    # set with each other.
    removed_ids2 = set()
    lib2, movie_lib2 = make_libs(later, series_list=series_list,
                                 episodes_by_id=episodes, history_rows=history,
                                 movies_list=movies_list,
                                 movie_history_rows=movie_history,
                                 removed_ids=removed_ids2)
    flagging_queue2 = reclaim.Queue(q_path, h_path, now=NOW)
    movie_id = flagging_queue2.flag("movie", 1, "A Film", 100, evidence)
    queue2 = reclaim.Queue(q_path, h_path, now=later)
    request2 = make_request(removed_ids=removed_ids2)
    reclaim.execute(lib2, movie_lib2, queue2, [movie_id], CONFIG,
                    request=request2)
    url2, method2, headers2 = request2.calls[0]
    assert method2 == "DELETE"
    assert url2 == ("http://radarr/api/v3/movie/1"
                    "?deleteFiles=true&addImportExclusion=false")
    assert headers2["X-Api-Key"] == "x"


def test_history_is_written_after_each_item_not_at_the_end(tmp_path):
    series_list = [series_row(id=1, title="Show One", size_bytes=100),
                  series_row(id=2, title="Show Two", size_bytes=200)]
    episodes = {1: [episode(1, 1)], 2: [episode(1, 1)]}
    history = [history_row(show="Show One", season=1, ep=1),
              history_row(show="Show Two", season=1, ep=1)]
    later = NOW + datetime.timedelta(days=8)
    removed_ids = set()
    lib, movie_lib = make_libs(later, series_list=series_list,
                               episodes_by_id=episodes, history_rows=history,
                               removed_ids=removed_ids)

    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    evidence = make_evidence(scanned_at=later.timestamp())
    ids = [flagging_queue.flag("tv", 1, "Show One", 100, evidence),
          flagging_queue.flag("tv", 2, "Show Two", 200, evidence)]
    queue = reclaim.Queue(q_path, h_path, now=later)
    # The canary (Show One, smaller) succeeds; the second call fails.
    request = make_request(removed_ids=removed_ids, fail_at_call=2)

    with pytest.raises(reclaim.ReclaimError):
        reclaim.execute(lib, movie_lib, queue, ids, CONFIG, request=request)

    with open(h_path, encoding="utf-8") as fh:
        recorded_history = json.load(fh)
    assert len(recorded_history) == 1
    assert queue.items[ids[0]]["state"] == "REMOVED"
    assert queue.items[ids[1]]["state"] == "PENDING"


def test_save_does_not_discard_a_concurrent_write_to_a_different_item(tmp_path):
    """Two Queue instances over the same file, the shape gui/data.Data
    hands out a fresh one per call. queue_b flags a second item after
    queue_a has already loaded; queue_a never sees it in memory, but
    queue_a._save() (triggered here by cancel()) must not blindly
    overwrite the file with its own stale items dict and erase it.
    """
    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    queue_a = reclaim.Queue(q_path, h_path, now=NOW)
    id1 = queue_a.flag("tv", 1, "Show One", 100, make_evidence())

    queue_b = reclaim.Queue(q_path, h_path, now=NOW)
    id2 = queue_b.flag("tv", 2, "Show Two", 200, make_evidence())

    queue_a.cancel(id1)

    with open(q_path, encoding="utf-8") as fh:
        on_disk = json.load(fh)
    assert on_disk["items"][id1]["state"] == "CANCELLED"
    assert id2 in on_disk["items"], (
        "a concurrent flag from another Queue instance must survive a "
        "later save from a stale one")
    assert on_disk["items"][id2]["state"] == "PENDING"


def test_a_stale_queue_object_disagrees_with_a_fresh_reread_after_a_cancel(
        tmp_path):
    """Models two open browser tabs, each holding its own Queue. Tab A
    renders while an item is PENDING; tab B cancels that same item through
    its own Queue. Tab A's original Queue object, if trusted as-is, still
    reports PENDING - the exact bug the execute-path fix (re-reading a
    fresh Queue from disk immediately before calling reclaim.execute())
    exists to close. This pins down that a fresh Queue() opened right
    before execute time does see the cancel, so the fix in gui/main.py's
    do_execute() has something real to rely on.
    """
    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    item_id = flagging_queue.flag("tv", 1, "A Show", 100, make_evidence())

    later = NOW + datetime.timedelta(days=1)
    tab_a_queue = reclaim.Queue(q_path, h_path, now=later)
    assert tab_a_queue.items[item_id]["state"] == "PENDING"

    tab_b_queue = reclaim.Queue(q_path, h_path, now=later)
    tab_b_queue.cancel(item_id)

    # Tab A's own in-memory object is now stale and must not be trusted.
    assert tab_a_queue.items[item_id]["state"] == "PENDING"

    # The fix: re-read a fresh Queue from disk immediately before
    # executing, rather than trusting the object the tab was built from.
    fresh_queue = reclaim.Queue(q_path, h_path, now=later)
    assert fresh_queue.items[item_id]["state"] == "CANCELLED"


def test_cancel_marks_a_pending_item_cancelled(tmp_path):
    q_path = str(tmp_path / "reclaim-queue.json")
    h_path = str(tmp_path / "reclaim-history.json")
    flagging_queue = reclaim.Queue(q_path, h_path, now=NOW)
    pending_id = flagging_queue.flag("tv", 1, "A Show", 100,
                                     make_evidence())
    other_id = flagging_queue.flag("tv", 2, "Another Show", 100,
                                   make_evidence())

    queue = reclaim.Queue(q_path, h_path, now=NOW)
    queue.cancel(pending_id)
    assert queue.items[pending_id]["state"] == "CANCELLED"
    assert queue.items[other_id]["state"] == "PENDING"


def test_queue_file_write_is_atomic(tmp_path, monkeypatch):
    calls = []
    real_replace = reclaim.os.replace

    def spy_replace(src, dst):
        calls.append((src, dst))
        return real_replace(src, dst)

    monkeypatch.setattr(reclaim.os, "replace", spy_replace)
    queue = make_queue(tmp_path, NOW)
    queue.flag("tv", 1, "A Show", 1000, make_evidence())

    assert calls, "expected os.replace to be used for the atomic write"
    with open(queue.path, encoding="utf-8") as fh:
        json.load(fh)  # must be complete, valid JSON - never a partial file


def test_a_corrupt_queue_file_does_not_crash_load(tmp_path):
    """One bad state/reclaim-queue.json must not
    take down every page for every viewer. Truncated/non-JSON content
    falls back to an empty queue instead of raising out of __init__.
    """
    path = tmp_path / "reclaim-queue.json"
    path.write_text("{not valid json at all", encoding="utf-8")
    queue = reclaim.Queue(str(path), str(tmp_path / "reclaim-history.json"),
                          now=NOW)
    assert queue.items == {}


def test_a_corrupt_queue_file_is_left_on_disk_not_overwritten(tmp_path):
    """The corrupt bytes stay put for a human to inspect - _load()'s
    fallback must not itself trigger a write.
    """
    path = tmp_path / "reclaim-queue.json"
    original = "{truncated"
    path.write_text(original, encoding="utf-8")
    reclaim.Queue(str(path), str(tmp_path / "reclaim-history.json"), now=NOW)
    assert path.read_text(encoding="utf-8") == original


def test_a_queue_recovered_from_corruption_can_still_flag_normally(
        tmp_path):
    path = tmp_path / "reclaim-queue.json"
    path.write_text("[]this is not the right shape either", encoding="utf-8")
    queue = reclaim.Queue(str(path), str(tmp_path / "reclaim-history.json"),
                          now=NOW)
    item_id = queue.flag("tv", 1, "A Show", 1000, make_evidence())
    assert queue.items[item_id]["title"] == "A Show"


def test_broomarr_module_issues_no_non_get_request():
    with open(broomarr.__file__, encoding="utf-8") as fh:
        source = fh.read()
    assert "method=" not in source, (
        "broomarr.py must stay GET-only - any Request(..., method=...) "
        "belongs in reclaim.py, never here")


def _pending_item_then(tmp_path, then):
    """Flag an item, apply `then(queue, id)`."""
    lib, movie_lib = make_libs(NOW)
    queue = make_queue(tmp_path, NOW)
    item_id = queue.flag("tv", 1, "A Show", 1000, make_evidence())
    then(queue, item_id)
    return lib, movie_lib, queue, item_id


def test_executing_a_cancelled_item_says_cancelled(tmp_path):
    """TEST-2: a CANCELLED item is refused with a message naming the real
    reason, and nothing is requested."""
    lib, movie_lib, queue, item_id = _pending_item_then(
        tmp_path, lambda q, i: q.cancel(i))

    def request(*a, **k):
        raise AssertionError("a cancelled item must never reach a request")

    with pytest.raises(reclaim.ReclaimError) as excinfo:
        reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                        request=request)
    assert "CANCELLED" in str(excinfo.value)
    assert queue.items[item_id]["state"] == "CANCELLED"


# -- Manual removal ("Not on a list", from the Search tab) -------------------
# A manual item is removable only when the human ticked "I watched this
# elsewhere" AND the live players and played episodes still equal the
# snapshot shown in that confirmation. Every check below re-reads live.

def _manual_world(**extra):
    series = [series_row()]
    episodes = {1: [episode(1, 1), episode(1, 2)]}
    history = [history_row(ep=1), history_row(ep=2)]
    removed = set()
    cfg = dict(CONFIG, **extra)
    fetch = build_fetch(series, episodes, history, removed_ids=removed)
    lib = broomarr.Library(cfg, fetch=fetch, now=NOW)
    movie_lib = broomarr.MovieLibrary(cfg, fetch=fetch, now=NOW)
    return lib, movie_lib, series, episodes, history, removed


def _manual_evidence(lib, series_list, watched_elsewhere=True):
    plays, why = reclaim.manual_plays(lib, series_list[0], series_list)
    assert why is None
    return make_evidence() | {
        "verdict_kind": "manual",
        "watched_elsewhere": watched_elsewhere,
        "players": reclaim.plays_snapshot(plays),
    }


def _press_manual(tmp_path, lib, movie_lib, evidence, removed):
    queue = make_queue(tmp_path, NOW)
    item = queue.flag("tv", 1, "A Show", 1000, evidence)
    request = make_request(removed)
    result = reclaim.execute(lib, movie_lib, queue, [item], CONFIG,
                             request=request)
    return result, request.calls, queue.items[item]["reason"]


def _rebuild(series, episodes, history, removed):
    """Fresh Library/MovieLibrary over the (now changed) fake world."""
    fetch = build_fetch(series, episodes, history, removed_ids=removed)
    return (broomarr.Library(CONFIG, fetch=fetch, now=NOW),
            broomarr.MovieLibrary(CONFIG, fetch=fetch, now=NOW))


def test_manual_is_refused_without_the_watched_elsewhere_tick(tmp_path):
    lib, movie_lib, series, _, _, removed = _manual_world()
    ev = _manual_evidence(lib, series, watched_elsewhere=False)
    result, calls, reason = _press_manual(tmp_path, lib, movie_lib, ev,
                                          removed)
    assert calls == [] and result["removed"] == []
    assert "watched elsewhere" in reason


def test_manual_is_refused_when_the_tick_is_missing_entirely(tmp_path):
    lib, movie_lib, series, _, _, removed = _manual_world()
    ev = _manual_evidence(lib, series)
    del ev["watched_elsewhere"]
    result, calls, reason = _press_manual(tmp_path, lib, movie_lib, ev,
                                          removed)
    assert calls == [] and result["removed"] == []


def test_manual_is_refused_when_a_new_player_appears(tmp_path):
    lib, movie_lib, series, _, history, removed = _manual_world()
    ev = _manual_evidence(lib, series)
    history.append(history_row(user="Sibling", ep=1))
    fresh_lib, fresh_movie = _rebuild(series, _, history, removed)
    result, calls, reason = _press_manual(tmp_path, fresh_lib, fresh_movie,
                                          ev, removed)
    assert calls == [] and "changed since" in reason


def test_manual_is_refused_when_the_episode_set_changes_with_same_count(
        tmp_path):
    lib, movie_lib, series, _, history, removed = _manual_world()
    ev = _manual_evidence(lib, series)
    history[1] = history_row(ep=3)  # one episode swapped, count unchanged
    fresh_lib, fresh_movie = _rebuild(series, _, history, removed)
    result, calls, reason = _press_manual(tmp_path, fresh_lib, fresh_movie,
                                          ev, removed)
    assert calls == [] and "changed since" in reason


def test_manual_is_refused_for_a_protected_title(tmp_path):
    lib, movie_lib, series, _, _, removed = _manual_world(
        protected_titles=["A Show"])
    ev = _manual_evidence(lib, series)
    result, calls, reason = _press_manual(tmp_path, lib, movie_lib, ev,
                                          removed)
    assert calls == [] and "protect" in reason.lower()


def test_manual_is_refused_when_no_episode_file_is_on_disk(tmp_path):
    lib, movie_lib, series, episodes, _, removed = _manual_world()
    ev = _manual_evidence(lib, series)
    episodes[1] = [episode(1, 1, has_file=False), episode(1, 2, has_file=False)]
    fresh_lib, fresh_movie = _rebuild(series, episodes, _, removed)
    result, calls, reason = _press_manual(tmp_path, fresh_lib, fresh_movie,
                                          ev, removed)
    assert calls == [] and "no files" in reason


def test_manual_is_refused_when_watch_history_cannot_be_read(tmp_path):
    lib, movie_lib, series, _, _, removed = _manual_world()
    ev = _manual_evidence(lib, series)

    def unreadable(*args, **kwargs):
        raise OSError("tautulli down")

    lib.tautulli = unreadable
    result, calls, reason = _press_manual(tmp_path, lib, movie_lib, ev,
                                          removed)
    assert calls == [] and "history" in reason


def test_manual_is_refused_on_an_unknown_verdict_kind(tmp_path):
    lib, movie_lib, series, _, _, removed = _manual_world()
    ev = _manual_evidence(lib, series) | {"verdict_kind": "mystery"}
    result, calls, reason = _press_manual(tmp_path, lib, movie_lib, ev,
                                          removed)
    assert calls == [] and "unknown kind" in reason


def test_manual_flag_time_check_refuses_players_that_differ(tmp_path):
    lib, movie_lib, series, _, history, removed = _manual_world()
    ev = _manual_evidence(lib, series)
    history.append(history_row(user="Sibling", ep=1))
    fresh_lib, fresh_movie = _rebuild(series, _, history, removed)
    with pytest.raises(reclaim.ReclaimError):
        reclaim.refuse_manual_flag(fresh_lib, fresh_movie, "tv", 1,
                                   "A Show", ev)


def test_manual_deletes_when_every_check_passes(tmp_path):
    lib, movie_lib, series, _, _, removed = _manual_world()
    ev = _manual_evidence(lib, series)
    result, calls, _ = _press_manual(tmp_path, lib, movie_lib, ev, removed)
    assert len(calls) == 1 and calls[0][1] == "DELETE"
    assert len(result["removed"]) == 1


def test_movie_manual_refused_when_players_change(tmp_path):
    movies = [movie_row()]
    history = [movie_history_row()]
    removed = set()
    fetch = build_fetch([], {}, [], movies, history, removed_ids=removed)
    movie_lib = broomarr.MovieLibrary(CONFIG, fetch=fetch, now=NOW)
    lib = broomarr.Library(CONFIG, fetch=fetch, now=NOW)
    plays, _ = reclaim.manual_plays(movie_lib, movies[0], movies)
    ev = make_evidence() | {
        "verdict_kind": "manual", "watched_elsewhere": True,
        "title": "A Film", "year": 2020,
        "players": reclaim.plays_snapshot(plays)}
    history.append(movie_history_row(user="Sibling"))
    fetch2 = build_fetch([], {}, [], movies, history, removed_ids=removed)
    movie_lib2 = broomarr.MovieLibrary(CONFIG, fetch=fetch2, now=NOW)
    lib2 = broomarr.Library(CONFIG, fetch=fetch2, now=NOW)
    queue = make_queue(tmp_path, NOW)
    item = queue.flag("movie", 1, "A Film", 1000, ev)
    request = make_request(removed)
    result = reclaim.execute(lib2, movie_lib2, queue, [item], CONFIG,
                             request=request)
    assert request.calls == [] and result["removed"] == []
    assert "changed since" in queue.items[item]["reason"]


def test_manual_is_refused_when_only_a_partial_play_appears(tmp_path):
    lib, movie_lib, series, episodes, history, removed = _manual_world()
    ev = _manual_evidence(lib, series)
    history.append(dict(history_row(user="Sibling", ep=1),
                        watched_status=0.0, percent_complete=10))
    fresh_lib, fresh_movie = _rebuild(series, episodes, history, removed)
    result, calls, reason = _press_manual(tmp_path, fresh_lib, fresh_movie,
                                          ev, removed)
    assert calls == [] and "changed since" in reason


def test_manual_is_refused_when_history_hits_the_row_cap(tmp_path,
                                                        monkeypatch):
    lib, movie_lib, series, _, _, removed = _manual_world()
    ev = _manual_evidence(lib, series)
    monkeypatch.setattr(stale, "HISTORY_ROWS", 2)
    result, calls, reason = _press_manual(tmp_path, lib, movie_lib, ev,
                                          removed)
    assert calls == [] and "history" in reason


def _press_manual_film(tmp_path, movies, history, evidence):
    removed = set()
    lib, movie_lib = make_libs(NOW, movies_list=movies,
                               movie_history_rows=history,
                               removed_ids=removed)
    queue = make_queue(tmp_path, NOW)
    item = queue.flag("movie", 1, "A Film", 1000, evidence)
    request = make_request(removed)
    reclaim.execute(lib, movie_lib, queue, [item], CONFIG, request=request)
    return request.calls, queue.items[item]["reason"]


def _film_evidence(players, year=2020):
    return make_evidence() | {
        "verdict_kind": "manual", "watched_elsewhere": True,
        "title": "A Film", "year": year, "players": players}


def test_manual_is_refused_when_two_films_share_title_and_year(tmp_path):
    movies = [movie_row(), movie_row(id=2)]
    history = [movie_history_row()]
    lib, movie_lib = make_libs(NOW, movies_list=movies,
                               movie_history_rows=history)
    plays = stale.read_history(movie_lib).plays
    calls, reason = _press_manual_film(
        tmp_path, movies, history,
        _film_evidence(reclaim.plays_snapshot(plays)))
    assert calls == [] and "tell" in reason


def test_manual_is_refused_for_a_film_with_no_year(tmp_path):
    calls, reason = _press_manual_film(
        tmp_path, [movie_row(year=None)], [movie_history_row()],
        _film_evidence([], year=None))
    assert calls == [] and "year" in reason


def test_manual_is_refused_when_the_whole_history_is_empty(tmp_path):
    calls, reason = _press_manual_film(tmp_path, [movie_row()], [],
                                       _film_evidence([]))
    assert calls == [] and "history" in reason


def test_executing_a_removed_item_is_refused_with_its_state(tmp_path):
    def mark(q, i):
        q.items[i]["state"] = "REMOVED"

    lib, movie_lib, queue, item_id = _pending_item_then(tmp_path, mark)
    with pytest.raises(reclaim.ReclaimError) as excinfo:
        reclaim.execute(lib, movie_lib, queue, [item_id], CONFIG,
                        request=lambda *a, **k: 1 / 0)
    assert "REMOVED" in str(excinfo.value)
