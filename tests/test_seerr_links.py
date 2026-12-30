"""Requested titles carry a Seerr link, to check them before and after a removal."""
import seerr
from gui import view

CFG = {"seerr_url": "http://localhost:5055", "seerr_api_key": "k"}


def test_requested_reads_every_page():
    pages = [{"pageInfo": {"results": 101}, "results": [
        {"type": "tv", "media": {"tmdbId": 5, "tvdbId": 50}}] * 100},
        {"pageInfo": {"results": 101}, "results": [
            {"type": "movie", "media": {"tmdbId": 7}}]}]
    urls = []

    def fetch(url, headers):
        urls.append(url)
        return pages[len(urls) - 1]

    assert seerr.requested(CFG, fetch) == {("tv", 50): 5, ("movie", 7): 7}
    assert urls[1].endswith("skip=100")


def test_requested_is_empty_when_unset_unsafe_or_down():
    def boom(url, headers):
        raise OSError("down")

    assert seerr.requested({}, boom) == {}
    assert seerr.requested(dict(CFG, seerr_url="http://example.com"), boom) == {}
    assert seerr.requested(CFG, boom) == {}


def test_mark_requested_tags_only_requested_items():
    scan = {"tv": {"safe": [{"tvdb_id": 50}, {"tvdb_id": 51}], "stale": [{"tvdb_id": 50}]},
            "movies": {"blocked": [{"tmdb_id": 7}]}}
    seerr.mark(scan, {("tv", 50): 5, ("movie", 7): 7})
    assert scan["tv"]["safe"] == [{"tvdb_id": 50, "seerr_id": 5}, {"tvdb_id": 51}]
    assert scan["tv"]["stale"][0]["seerr_id"] == 5
    assert scan["movies"]["blocked"][0]["seerr_id"] == 7


def test_link_uses_link_url_and_only_requested_titles():
    cfg = dict(CFG, seerr_link_url="https://box.example:5055/")
    assert ("Seerr", "https://box.example:5055/tv/5") in view.service_links(
        "tv", {"title": "A", "seerr_id": 5}, cfg)
    assert ("Seerr", "http://localhost:5055/movie/7") in view.service_links(
        "movie", {"title": "A", "seerr_id": 7}, CFG)
    assert view.service_links("movie", {"title": "A"}, CFG) == []
