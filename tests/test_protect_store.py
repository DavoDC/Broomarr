"""Titles protected by hand (data/protected.json, src/protect.py): kept
forever. Enforced in protected_reason(), so verdict(), both TV passes and
reclaim's live re-verification all honour it. A missing file is empty; an
unreadable or malformed one blocks everything.
"""
import json
import os

import pytest

import broomarr
import protect
import reclaim
from test_keep import libs, tv, film, users_tv, users_movie, LATER
from test_reclaim import CONFIG, NOW, make_request


def cfg(path):
    return dict(CONFIG, protected_file=str(path))


def series(sid=1, tvdb=501, **extra):
    return dict(tv([], id=sid), tvdbId=tvdb, **extra)


def movie(mid=1, tmdb=901, **extra):
    return dict(film([], id=mid), tmdbId=tmdb, **extra)


def _verdicts(path, show=None, mv=None):
    show, mv = show or series(), mv or movie()
    lib, mlib = libs([show], [mv], cfg=cfg(path))
    return (lib.verdict(show, users_tv()),
            mlib.verdict(mv, users_movie()))


# -- the file ---------------------------------------------------------------

def test_a_missing_file_protects_nothing(tmp_path):
    path = tmp_path / "protected.json"
    assert protect.load(str(path)) == []
    (tv_ok, _), (movie_ok, _) = _verdicts(path)
    assert tv_ok is True and movie_ok is True


def test_default_path_is_the_gitignored_data_folder():
    assert broomarr.protect is protect
    assert protect.REPO_DEFAULT.replace("\\", "/").endswith(
        "/data/protected.json")


def test_add_records_kind_ids_title_and_time(tmp_path):
    path = str(tmp_path / "sub" / "protected.json")
    protect.add(path, "tv", 7, "A Show", tvdb_id=501, now=1000.0)
    protect.add(path, "movie", 8, "A Film", tmdb_id=901, now=2000.0)
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    assert raw == [
        {"kind": "tv", "service_id": 7, "tvdbId": 501, "tmdbId": None,
         "title": "A Show", "added_at": 1000.0},
        {"kind": "movie", "service_id": 8, "tvdbId": None, "tmdbId": 901,
         "title": "A Film", "added_at": 2000.0}]
    assert os.listdir(os.path.dirname(path)) == ["protected.json"]


def test_adding_the_same_title_twice_keeps_one_entry(tmp_path):
    path = str(tmp_path / "protected.json")
    protect.add(path, "tv", 7, "A Show", tvdb_id=501)
    protect.add(path, "tv", 7, "A Show", tvdb_id=501)
    assert len(protect.load(path)) == 1


def test_a_failed_write_leaves_the_old_file_and_no_temp(tmp_path,
                                                        monkeypatch):
    path = str(tmp_path / "protected.json")
    protect.add(path, "tv", 7, "A Show")

    def boom(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(protect.os, "replace", boom)
    with pytest.raises(OSError):
        protect.add(path, "tv", 8, "Another")
    assert [e["service_id"] for e in protect.load(path)] == [7]
    assert os.listdir(str(tmp_path)) == ["protected.json"]


def test_remove_drops_only_the_matching_title(tmp_path):
    path = str(tmp_path / "protected.json")
    protect.add(path, "tv", 7, "A Show", tvdb_id=501)
    protect.add(path, "movie", 7, "A Film", tmdb_id=901)
    assert protect.remove(path, "tv", 7, tvdb_id=501) == 1
    assert [e["kind"] for e in protect.load(path)] == ["movie"]


# -- verdict() --------------------------------------------------------------

@pytest.mark.parametrize("deep", [True, False])
def test_protected_by_service_id_blocks_a_series(tmp_path, deep):
    path = tmp_path / "protected.json"
    protect.add(str(path), "tv", 1, "A Show")
    lib, _ = libs([series()], cfg=cfg(path))
    safe, reasons = lib.verdict(series(), users_tv(), deep=deep)
    assert safe is False
    assert any("protected by you" in r for r in reasons)


def test_protected_by_external_id_blocks_after_a_new_service_id(tmp_path):
    path = tmp_path / "protected.json"
    protect.add(str(path), "tv", 99, "A Show", tvdb_id=501)
    protect.add(str(path), "movie", 98, "A Film", tmdb_id=901)
    (tv_ok, _), (movie_ok, _) = _verdicts(path)
    assert tv_ok is False and movie_ok is False


def test_the_other_kind_with_the_same_id_is_not_protected(tmp_path):
    path = tmp_path / "protected.json"
    protect.add(str(path), "tv", 1, "A Show")
    (tv_ok, _), (movie_ok, _) = _verdicts(path)
    assert tv_ok is False and movie_ok is True


@pytest.mark.parametrize("unknown", [None, 0])
def test_an_unknown_external_id_matches_nothing(tmp_path, unknown):
    path = tmp_path / "protected.json"
    protect.add(str(path), "tv", 99, "Other", tvdb_id=unknown,
                tmdb_id=unknown)
    lib, _ = libs([series(tvdb=unknown, tmdbId=unknown)], cfg=cfg(path))
    assert lib.verdict(series(tvdb=unknown, tmdbId=unknown),
                       users_tv())[0] is True


def test_movie_protected_on_radarrs_live_entry_blocks_a_stale_copy(tmp_path):
    path = tmp_path / "protected.json"
    protect.add(str(path), "movie", 99, "A Film", tmdb_id=901)
    _, mlib = libs(movies=[movie()], cfg=cfg(path))
    stale = film([])
    assert mlib.verdict(stale, users_movie())[0] is False


def test_unprotect_makes_the_title_safe_again(tmp_path):
    path = tmp_path / "protected.json"
    protect.add(str(path), "tv", 1, "A Show", tvdb_id=501)
    protect.remove(str(path), "tv", 1, tvdb_id=501)
    assert _verdicts(path)[0][0] is True


MALFORMED = [
    b"", b"not json", b"{}", b"null", b"[5]", b"\xff\xfe\x00",
    b'[{"kind": "music", "service_id": 1, "title": "x", "added_at": 1}]',
    b'[{"kind": "tv", "title": "x", "added_at": 1}]',
    b'[{"kind": "tv", "service_id": "1", "title": "x", "added_at": 1}]',
    b'[{"kind": "tv", "service_id": 1, "tvdbId": "5", "title": "x",'
    b' "added_at": 1}]',
    b'[{"kind": "tv", "service_id": 1, "added_at": 1}]',
    b'[{"kind": "tv", "service_id": 1, "title": "x"}]',
]


@pytest.mark.parametrize("content", MALFORMED)
def test_a_malformed_file_blocks_everything(tmp_path, content):
    path = tmp_path / "protected.json"
    path.write_bytes(content)
    with pytest.raises(protect.ProtectedFileError):
        protect.load(str(path))
    (tv_ok, tv_why), (movie_ok, movie_why) = _verdicts(path)
    assert tv_ok is False and movie_ok is False
    assert "blocking everything" in tv_why[0]
    assert "blocking everything" in movie_why[0]


def test_an_unreadable_file_blocks_everything(tmp_path):
    path = tmp_path / "protected.json"
    path.mkdir()  # exists, cannot be read as a file
    (tv_ok, _), (movie_ok, _) = _verdicts(path)
    assert tv_ok is False and movie_ok is False


@pytest.mark.parametrize("bad", [5, "", "  ", ["a"]])
def test_an_unusable_path_override_blocks_everything(bad):
    lib, _ = libs([series()], cfg=dict(CONFIG, protected_file=bad))
    assert lib.verdict(series(), users_tv())[0] is False


def test_a_malformed_file_is_never_overwritten(tmp_path):
    path = tmp_path / "protected.json"
    path.write_bytes(b"not json")
    with pytest.raises(protect.ProtectedFileError):
        protect.add(str(path), "tv", 1, "A Show")
    with pytest.raises(protect.ProtectedFileError):
        protect.remove(str(path), "tv", 1)
    assert path.read_bytes() == b"not json"


# -- the live pre-delete re-verify -----------------------------------------

@pytest.mark.parametrize("kind", ["tv", "movie"])
def test_reclaim_refuses_a_title_protected_after_flagging(tmp_path, kind):
    path = tmp_path / "protected.json"
    c = cfg(path)
    q, h = str(tmp_path / "q.json"), str(tmp_path / "h.json")
    item = reclaim.Queue(q, h, now=NOW).flag(
        kind, 1, "A Show" if kind == "tv" else "A Film", 1000,
        {"scanned_at": LATER.timestamp()})
    protect.add(str(path), kind, 1, "X")
    queue = reclaim.Queue(q, h, now=LATER)
    lib, mlib = libs([tv([])], [film([])], cfg=c, now=LATER)
    request = make_request()
    assert reclaim.execute(lib, mlib, queue, [item], c,
                           request=request) == {"removed": []}
    assert request.calls == []
    assert "protected by you" in queue.items[item]["reason"]


# -- the display filter for a cached scan ------------------------------------

def _scan():
    return {"scanned_at": 1.0,
            "tv": {"total": 3, "safe": [{"id": 1, "tvdb_id": 501,
                                         "safe": True, "reasons": []}],
                   "blocked": [{"id": 2, "tvdb_id": 502, "safe": False,
                                "reasons": ["x"]}]},
            "movies": {"total": 1, "safe": [{"id": 1, "tmdb_id": 901,
                                             "safe": True, "reasons": []}],
                       "blocked": []}}


def _entry(kind, sid, **ids):
    return {"kind": kind, "service_id": sid, "tvdbId": ids.get("tvdb"),
            "tmdbId": ids.get("tmdb"), "title": "x", "added_at": 1}


def test_filter_scan_hides_protected_items_without_touching_the_cache():
    raw = _scan()
    out = protect.filter_scan(raw, [_entry("tv", 77, tvdb=501),
                                    _entry("tv", 2), _entry("movie", 1)])
    assert out["tv"]["safe"] == [] and out["tv"]["blocked"] == []
    assert out["movies"]["safe"] == []
    assert out["tv"]["total"] == 3
    assert raw == _scan()


def test_filter_scan_always_returns_new_lists():
    raw = _scan()
    out = protect.filter_scan(raw, [])
    assert out == raw
    assert out["tv"]["safe"] is not raw["tv"]["safe"]


def test_filter_scan_with_an_unreadable_list_offers_nothing():
    out = protect.filter_scan(_scan(), [], error="cannot read")
    assert out["tv"]["safe"] == [] and out["movies"]["safe"] == []
    moved = [i for i in out["tv"]["blocked"] if i["id"] == 1]
    assert moved[0]["safe"] is False and moved[0]["reasons"] == ["cannot read"]


def test_filter_scan_keeps_an_absent_radarr_absent():
    out = protect.filter_scan(dict(_scan(), movies=None), [])
    assert out["movies"] is None
