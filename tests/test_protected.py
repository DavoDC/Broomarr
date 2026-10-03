"""SAFE-2: a config exclusion list, by title and by category (genre), makes
verdict() block with a named reason - in both libraries, both TV passes,
and through reclaim's live re-verification. Absent config excludes nothing;
a malformed list blocks everything rather than excluding nothing.
"""

import datetime

import pytest

import broomarr
import reclaim
from test_keep import libs, tv, film, users_tv, users_movie, LATER
from test_reclaim import CONFIG, NOW, make_request


def cfg(**extra):
    return dict(CONFIG, **extra)


def with_genres(obj, genres):
    return dict(obj, genres=genres)


def test_no_exclusion_config_excludes_nothing():
    lib, mlib = libs([tv([])], [film([])])
    assert lib.verdict(tv([]), users_tv())[0] is True
    assert mlib.verdict(film([]), users_movie())[0] is True


@pytest.mark.parametrize("deep", [True, False])
def test_protected_title_blocks_a_series_with_a_named_reason(deep):
    c = cfg(protected_titles=["  a SHOW "])
    lib, _ = libs([tv([])], cfg=c)
    safe, reasons = lib.verdict(tv([]), users_tv(), deep=deep)
    assert safe is False
    assert any("protected title" in r for r in reasons)


def test_protected_title_blocks_a_movie_and_other_titles_pass():
    c = cfg(protected_titles=["a film"])
    _, mlib = libs(movies=[film([])], cfg=c)
    safe, reasons = mlib.verdict(film([]), users_movie())
    assert safe is False and any("protected title" in r for r in reasons)
    other = dict(film([], id=2), title="Other")
    _, mlib2 = libs(movies=[other], cfg=c)
    assert mlib2.verdict(other, users_movie())[0] is True


@pytest.mark.parametrize("deep", [True, False])
def test_protected_category_blocks_a_series_by_genre(deep):
    c = cfg(protected_categories=["Anime"])
    show = with_genres(tv([]), ["Animation", "anime"])
    lib, _ = libs([show], cfg=c)
    safe, reasons = lib.verdict(show, users_tv(), deep=deep)
    assert safe is False
    assert any("protected category" in r and "anime" in r for r in reasons)


def test_protected_category_blocks_a_movie_and_other_genres_pass():
    c = cfg(protected_categories=["anime"])
    m = with_genres(film([]), ["Anime"])
    _, mlib = libs(movies=[m], cfg=c)
    safe, reasons = mlib.verdict(m, users_movie())
    assert safe is False and any("protected category" in r for r in reasons)
    d = with_genres(film([]), ["Drama"])
    _, mlib2 = libs(movies=[d], cfg=c)
    assert mlib2.verdict(d, users_movie())[0] is True


def test_missing_genres_with_categories_configured_blocks():
    c = cfg(protected_categories=["anime"])
    lib, mlib = libs([tv([])], [film([])], cfg=c)
    assert lib.verdict(tv([]), users_tv())[0] is False
    assert mlib.verdict(film([]), users_movie())[0] is False


@pytest.mark.parametrize("key", ["protected_titles", "protected_categories"])
@pytest.mark.parametrize("bad", ["anime", [5], [""], {"a": 1}])
def test_malformed_exclusion_config_blocks_everything(key, bad):
    lib, mlib = libs([with_genres(tv([]), ["x"])],
                     [with_genres(film([]), ["x"])], cfg=cfg(**{key: bad}))
    safe, reasons = lib.verdict(with_genres(tv([]), ["x"]), users_tv())
    assert safe is False and any("malformed" in r for r in reasons)
    assert mlib.verdict(with_genres(film([]), ["x"]),
                        users_movie())[0] is False


def test_empty_lists_mean_nothing_protected():
    lib, _ = libs([with_genres(tv([]), ["x"])],
                  cfg=cfg(protected_titles=[], protected_categories=[]))
    assert lib.verdict(with_genres(tv([]), ["x"]), users_tv())[0] is True


@pytest.mark.parametrize("kind", ["tv", "movie"])
def test_reclaim_reverification_refuses_a_title_protected_after_flagging(
        tmp_path, kind):
    c = cfg(protected_titles=["A Show", "A Film"])
    q, h = str(tmp_path / "q.json"), str(tmp_path / "h.json")
    item = reclaim.Queue(q, h, now=NOW).flag(
        kind, 1, "X", 1000, {"scanned_at": LATER.timestamp()})
    queue = reclaim.Queue(q, h, now=LATER)
    lib, mlib = libs([tv([])], [film([])], cfg=c, now=LATER)
    request = make_request()
    result = reclaim.execute(lib, mlib, queue, [item], c, request=request)
    assert result == {"removed": []}
    assert request.calls == []
    assert "protected" in queue.items[item]["reason"]
