"""The Search tab's rows - src/search.py.

Read-only: these tests check what the page may offer, never a delete. Uses
the same injectable fakes as test_reclaim.py, so nothing touches a live
service.
"""
import broomarr
import search
import stale
from test_reclaim import (CONFIG, NOW, build_fetch, episode, history_row,
                          make_libs, movie_history_row, movie_row, series_row)


def _series_with_files(id=1, title="A Show"):
    row = series_row(id=id, title=title)
    row["statistics"]["episodeFileCount"] = 1
    return row


def _scan(tv_safe=(), tv_stale=(), movies_safe=(), movies_stale=()):
    return {"scanned_at": NOW.timestamp(),
            "tv": {"safe": list(tv_safe), "stale": list(tv_stale)},
            "movies": {"safe": list(movies_safe), "stale": list(movies_stale)}}


def _tv(series, episodes=None, history=None):
    episodes = episodes if episodes is not None else {
        s["id"]: [episode(1, 1), episode(1, 2)] for s in series}
    lib, movie_lib = make_libs(NOW, series, episodes, history or [])
    return lib, movie_lib


def test_match_is_case_insensitive_and_a_substring():
    lib, movie_lib = _tv([_series_with_files(title="Dark Skies")],
                         history=[history_row(show="Dark Skies")])
    out = search.search(lib, movie_lib, None, "DARK sk")
    assert out["total"] == 1
    assert [r["title"] for r in out["rows"]] == ["Dark Skies"]


def test_empty_query_returns_no_rows():
    lib, movie_lib = _tv([_series_with_files()])
    assert search.search(lib, movie_lib, None, "  ")["rows"] == []


def test_results_are_capped_at_fifty_and_the_total_is_reported():
    series = [_series_with_files(id=i, title="Show %02d" % i)
              for i in range(1, 61)]
    lib, movie_lib = _tv(series, history=[])
    out = search.search(lib, movie_lib, None, "show")
    assert len(out["rows"]) == search.SEARCH_LIMIT == 50
    assert out["total"] == 60


def test_a_protected_title_is_status_protected_with_no_item_or_manual():
    fetch = build_fetch([_series_with_files(title="Guarded")],
                        {1: [episode(1, 1)]}, [])
    cfg = dict(CONFIG, protected_titles=["Guarded"])
    lib = broomarr.Library(cfg, fetch=fetch, now=NOW)
    movie_lib = broomarr.MovieLibrary(cfg, fetch=fetch, now=NOW)
    row = search.search(lib, movie_lib, _scan(), "guarded")["rows"][0]
    assert row["status"] == "protected"
    assert row["item"] is None and row["manual"] is None


def test_a_title_on_the_safe_list_is_watched_with_the_scan_item():
    item = {"id": 1, "title": "A Show", "size_gb": 1.0, "safe": True}
    lib, movie_lib = _tv([_series_with_files()])
    row = search.search(lib, movie_lib, _scan(tv_safe=[item]), "show")["rows"][0]
    assert row["status"] == "watched"
    assert row["item"] is item


def test_a_title_on_the_stale_list_is_unwatched_with_the_scan_item():
    item = {"id": 1, "title": "A Show", "size_gb": 1.0,
            "verdict_kind": "stale"}
    lib, movie_lib = _tv([_series_with_files()])
    row = search.search(lib, movie_lib, _scan(tv_stale=[item]), "show")["rows"][0]
    assert row["status"] == "unwatched"
    assert row["item"] is item


def test_an_unlisted_title_with_files_gets_a_manual_item_listing_players():
    lib, movie_lib = _tv([_series_with_files()],
                         history=[history_row(user="Watcher", ep=1)])
    row = search.search(lib, movie_lib, _scan(), "show")["rows"][0]
    assert row["status"] == "not_listed"
    assert row["reason"]
    manual = row["manual"]
    assert manual["verdict_kind"] == "manual"
    assert manual["watched_elsewhere"] is False
    assert manual["players"]
    assert manual["players_view"][0]["user"] == "Watcher"
    assert manual["players_view"][0]["episodes"] == 1


def test_an_unlisted_title_without_files_has_no_manual_item():
    row = _series_with_files()
    row["statistics"]["episodeFileCount"] = 0
    lib, movie_lib = _tv([row], episodes={1: [episode(1, 1, has_file=False)]},
                         history=[])
    got = search.search(lib, movie_lib, _scan(), "show")["rows"][0]
    assert got["status"] == "not_listed"
    assert got["manual"] is None


def test_unreadable_history_gives_no_manual_item_and_says_why():
    lib, movie_lib = _tv([_series_with_files()])

    def unreadable(*args, **kwargs):
        raise OSError("tautulli down")

    lib.watch_index = unreadable
    got = search.search(lib, movie_lib, _scan(), "show")["rows"][0]
    assert got["manual"] is None
    assert "history" in got["reason"]


def test_a_film_is_classified_too():
    fetch = build_fetch([], {}, [], [movie_row(title="A Film")],
                        [movie_history_row(title="A Film")])
    lib = broomarr.Library(CONFIG, fetch=fetch, now=NOW)
    movie_lib = broomarr.MovieLibrary(CONFIG, fetch=fetch, now=NOW)
    row = search.search(lib, movie_lib, _scan(), "film")["rows"][0]
    assert row["kind"] == "movie"
    assert row["manual"]["players_view"][0]["watched"] is True


def _films(movies, rows):
    return make_libs(NOW, [], {}, [], movies, rows)


def test_two_films_sharing_title_and_year_get_no_manual_item():
    lib, movie_lib = _films([movie_row(), movie_row(id=2)],
                            [movie_history_row()])
    rows = search.search(lib, movie_lib, _scan(), "film")["rows"]
    assert [r["manual"] for r in rows] == [None, None]
    assert all("tell" in r["reason"] for r in rows)
    assert [r["year"] for r in rows] == [2020, 2020]


def test_two_shows_sharing_a_title_get_no_manual_item():
    series = [_series_with_files(id=1, title="A Show"),
              _series_with_files(id=2, title="A Show (2019)")]
    lib, movie_lib = _tv(series, history=[history_row()])
    rows = search.search(lib, movie_lib, _scan(), "show")["rows"]
    assert [r["manual"] for r in rows] == [None, None]


def test_a_film_with_no_year_gets_no_manual_item():
    lib, movie_lib = _films([movie_row(year=None)], [movie_history_row()])
    row = search.search(lib, movie_lib, _scan(), "film")["rows"][0]
    assert row["manual"] is None
    assert "year" in row["reason"]


def test_truncated_history_gets_no_manual_item(monkeypatch):
    monkeypatch.setattr(stale, "HISTORY_ROWS", 1)
    lib, movie_lib = _films([movie_row()], [movie_history_row()])
    row = search.search(lib, movie_lib, _scan(), "film")["rows"][0]
    assert row["manual"] is None
    assert "history" in row["reason"]


def test_partial_film_plays_are_listed_with_progress_and_date():
    partial = dict(movie_history_row(user="Sibling"), watched_status=0.0,
                   percent_complete=40)
    lib, movie_lib = _films([movie_row()], [movie_history_row(), partial])
    row = search.search(lib, movie_lib, _scan(), "film")["rows"][0]
    players = {p["user"]: p for p in row["manual"]["players_view"]}
    assert players["Sibling"]["watched"] is False
    assert players["Sibling"]["partial"] == [("", 40)]
    assert players["Sibling"]["last"]


def test_a_partial_episode_play_is_listed():
    partial = dict(history_row(user="Sibling", ep=2), watched_status=0.0,
                   percent_complete=30)
    lib, movie_lib = _tv([_series_with_files()],
                         history=[history_row(), partial])
    row = search.search(lib, movie_lib, _scan(), "show")["rows"][0]
    players = {p["user"]: p for p in row["manual"]["players_view"]}
    assert players["Sibling"]["episodes"] == 0
    assert players["Sibling"]["partial"] == [("S01E02", 30)]
