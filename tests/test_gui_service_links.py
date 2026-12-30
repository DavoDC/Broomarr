"""The popup links to the item in Sonarr or Radarr and in Tautulli."""

from gui import chrome, view

CFG = {"sonarr_url": "http://arr.invalid:8989/",
       "radarr_url": "http://arr.invalid:7878",
       "tautulli_url": "http://stats.invalid:8181"}


def test_tv_links_go_to_the_show():
    item = {"title": "A & B", "title_slug": "a-b", "rating_key": 42}
    assert view.service_links("tv", item, CFG) == [
        ("Sonarr", "http://arr.invalid:8989/series/a-b"),
        ("Tautulli", "http://stats.invalid:8181/info?rating_key=42")]


def test_movie_links_fall_back_to_a_tautulli_search():
    item = {"title": "A & B", "tmdb_id": 7}
    assert view.service_links("movie", item, CFG) == [
        ("Radarr", "http://arr.invalid:7878/movie/7"),
        ("Tautulli", "http://stats.invalid:8181/search?query=A%20%26%20B")]


def test_missing_config_or_id_gives_no_broken_link():
    assert view.service_links("tv", {"title": "A"}, {}) == []
    names = [n for n, _ in view.service_links("tv", {"title": "A"}, CFG)]
    assert names == ["Tautulli"]


def test_cards_are_wide_enough_for_badge_size_and_title():
    css = chrome.base_css()
    assert "minmax(180px,1fr)" in css
    assert ".bm-posters{grid-template-columns:repeat(auto-fill,minmax(150px" in css
    assert ".bm-fact-v{white-space:nowrap;}" in css
