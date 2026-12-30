"""Each title has its own URL: ?tab=<tab>&title=<stable id>. The id is the
tvdb id for a show, the tmdb id for a movie and the history item id for
History. The protected list mixes shows and movies, so its token names the
kind too (title=tv-81189). Parsing and matching are pure; a
value that matches no known item only shows the tab."""
import pytest

pytest.importorskip("nicegui")

from gui import view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def test_movie_url_names_the_tab_and_the_tmdb_id():
    param = view.title_param("movies", "movie", 603)
    assert param == "603"
    assert view.title_url("movies", param) == "/?tab=movies&title=603"


def test_protected_url_names_the_kind_because_the_tab_mixes_both():
    param = view.title_param("protected", "tv", 81189)
    assert param == "tv-81189"
    assert view.title_url("protected", param) == "/?tab=protected&title=tv-81189"


def test_unwatched_url_is_a_plain_title_because_one_kind_is_on_the_tab():
    param = view.title_param("tv", "tv", 81189)
    assert param == "81189"
    assert view.title_url("tv", param, "unwatched") == (
        "/?tab=tv&view=unwatched&title=81189")


def test_tab_url_without_a_title_is_the_plain_tab():
    assert view.title_url("tv") == "/?tab=tv"


def test_a_title_without_a_stable_id_gets_no_url():
    assert view.title_param("tv", "tv", None) is None
    assert view.title_param("movies", "movie", "") is None


@pytest.mark.parametrize("tab,raw,expected", [
    ("tv", "81189", (None, "81189")),
    ("movies", "603", (None, "603")),
    ("history", "12", (None, "12")),
    ("protected", "tv-81189", ("tv", "81189")),
    ("protected", "movie-603", ("movie", "603")),
])
def test_well_formed_values_parse(tab, raw, expected):
    assert view.parse_title(tab, raw) == expected


@pytest.mark.parametrize("tab,raw", [
    ("movies", ""), ("movies", "movie-603"), ("movies", "603 "),
    ("movies", " 603"), ("movies", "-1"), ("movies", "1" * 13),
    ("movies", "../etc"), ("movies", "<script>alert(1)</script>"),
    ("movies", "603&tab=tv"), ("protected", "603"), ("protected", "tv-"),
    ("protected", "show-81189"), ("protected", "tv-81189-2"), ("tv", None),
])
def test_malformed_values_parse_to_nothing(tab, raw):
    assert view.parse_title(tab, raw) is None


def test_a_known_title_is_matched_by_its_stable_id():
    titles = [("movie", "603", {"title": "A"}), ("movie", "604", {"title": "B"})]
    assert view.match_title("movies", "604", titles) == {"title": "B"}


def test_an_unknown_id_matches_nothing():
    titles = [("movie", "603", {"title": "A"})]
    assert view.match_title("movies", "999", titles) is None


def test_leading_zeros_do_not_match_an_id():
    titles = [("movie", "603", {"title": "A"})]
    assert view.match_title("movies", "0603", titles) is None


def test_the_kind_must_match_on_a_mixed_tab():
    titles = [("tv", "603", {"title": "Show"}),
              ("movie", "603", {"title": "Film"})]
    assert view.match_title("protected", "movie-603", titles) == {"title": "Film"}
    assert view.match_title("protected", "tv-603", titles) == {"title": "Show"}


def test_a_title_no_longer_in_the_list_shows_just_the_tab():
    assert view.match_title("tv", "81189", []) is None


def test_title_id_is_the_tvdb_id_for_tv_and_tmdb_for_movies():
    assert view.title_id("tv", {"tvdb_id": 81189}) == "81189"
    assert view.title_id("movie", {"tmdb_id": 603}) == "603"
    assert view.title_id("tv", {"tvdb_id": None}) is None
    assert view.title_id("movie", {}) is None


def test_title_id_rejects_a_boolean_and_a_non_positive_number():
    assert view.title_id("tv", {"tvdb_id": True}) is None
    assert view.title_id("movie", {"tmdb_id": 0}) is None


def test_title_id_for_history_is_the_item_id_when_it_is_numeric():
    assert view.title_id("history", {"item_id": "12"}) == "12"
    assert view.title_id("history", {"item_id": "a<b"}) is None


def test_protected_rows_carry_the_stable_id():
    rows = view.protected_rows([
        {"kind": "tv", "service_id": 4, "tvdbId": 81189, "tmdbId": None,
         "title": "T", "added_at": 0},
        {"kind": "movie", "service_id": 4, "tvdbId": None, "tmdbId": 603,
         "title": "M", "added_at": 0}])
    assert sorted((r["kind"], r["title_id"]) for r in rows) == [
        ("movie", "603"), ("tv", "81189")]


def test_index_with_a_hostile_title_shows_the_tab_and_echoes_nothing(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        status, page = get(port, "/?tab=movies&title=<script>alert(1)</script>")
    assert status == 200
    assert "alert(1)" not in page
    assert "tab-movies" in page
