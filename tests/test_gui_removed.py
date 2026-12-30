"""A removed title leaves the lists at once and keeps its cover and the name
of whoever removed it in History."""
import json

import pytest

from gui import config, demo, posters, view
from scripts import set_local_name

RECORD = {"kind": "tv", "item_id": "3", "title": "Old Tides", "removed_at": 1}
JPEG = (b"\xff\xd8jpeg", "image/jpeg")
CFG = {"sonarr_url": "http://localhost:8989", "sonarr_api_key": "k"}


@pytest.fixture
def seeded(tmp_path):
    previous = config.set_state_dir(str(tmp_path))
    try:
        store, _ = demo.build(str(tmp_path))
        store.run_scan()
        yield store
    finally:
        config.set_state_dir(previous)


def test_a_removed_title_leaves_the_lists_without_a_rescan(seeded):
    item = seeded.load_cached_scan()["tv"]["safe"][0]
    assert seeded.remove("tv", item)["removed"]
    after = seeded.load_cached_scan()["tv"]
    assert item["id"] not in [i["id"] for i in after["safe"] + after["blocked"]]


class _Store:
    def ensure_libraries(self):
        return CFG


def _service(results, calls):
    def get(url, headers):
        calls.append((url, headers))
        if "/lookup?" in url:
            return json.dumps(results).encode(), "application/json"
        return JPEG
    return get


def _found(title="Old Tides", url="https://art.example/p.jpg"):
    return {"title": title, "images": [{"coverType": "poster",
                                        "remoteUrl": url}]}


@pytest.fixture
def state(tmp_path, monkeypatch):
    previous = config.set_state_dir(str(tmp_path))
    monkeypatch.setattr(posters, "DEMO", False)
    yield
    config.set_state_dir(previous)


def test_a_removed_cover_is_looked_up_once_and_never_sends_the_key_out(state):
    calls = []
    get = _service([_found("Old Tides Returns", "https://art.example/x.jpg"),
                    _found()], calls)
    assert posters.removed_cover(_Store(), RECORD, get=get) == JPEG
    assert calls[1] == ("https://art.example/p.jpg", {})
    assert posters.removed_cover(_Store(), RECORD, get=get) == JPEG
    assert len(calls) == 2


@pytest.mark.parametrize("results", [
    [], [_found(), _found()], [_found("Another")],
    [_found(url="http://art.example/p.jpg")]])
def test_a_doubtful_removed_cover_is_the_placeholder(state, results):
    _, ctype = posters.removed_cover(_Store(), RECORD,
                                     get=_service(results, []))
    assert ctype == "image/svg+xml"


@pytest.mark.parametrize("kind,key,field", [
    ("movie", "tmdb_id", "tmdbId"), ("tv", "tvdb_id", "tvdbId")])
def test_two_titles_of_one_name_are_told_apart_by_id(state, kind, key, field):
    older = dict(_found(url="https://art.example/old.jpg"), **{field: 1})
    wanted = dict(_found(), **{field: 2})
    calls = []
    store = _Store()
    store.ensure_libraries = lambda: dict(
        CFG, radarr_url="http://localhost:7878", radarr_api_key="k")
    record = dict(RECORD, kind=kind, evidence={key: 2})
    assert posters.removed_cover(store, record,
                                 get=_service([older, wanted], calls)) == JPEG
    assert calls[1][0] == "https://art.example/p.jpg"
    # The other title of the same name does not get this cached cover.
    other = dict(record, evidence={key: 1})
    posters.removed_cover(store, other, get=_service([older, wanted], calls))
    assert calls[-1][0] == "https://art.example/old.jpg"


def test_a_placeholder_is_never_cached_by_the_browser():
    assert posters.cache_control("image/svg+xml") == "no-store"
    assert "max-age=" in posters.cache_control("image/jpeg")


def test_demo_never_looks_a_removed_cover_up(state, monkeypatch):
    monkeypatch.setattr(posters, "DEMO", True)
    calls = []
    posters.removed_cover(_Store(), RECORD, get=_service([_found()], calls))
    assert calls == []


@pytest.mark.parametrize("by,name,shown", [
    ("local", "Sam", "Sam"), ("local", None, "local"),
    ("admin", "Sam", "admin")])
def test_local_removals_show_the_configured_name(by, name, shown):
    facts, _ = view.history_detail(dict(RECORD, removed_by=by), name)
    assert dict(facts)["Removed by"] == shown


def test_set_local_name_writes_only_that_key(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"watcher": "x"}', encoding="utf-8")
    set_local_name.apply(str(path), "Sam")
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "watcher": "x", "local_user_name": "Sam"}


def test_a_tmdb_cover_is_asked_for_at_card_size(state):
    calls = []
    big = _found(url="https://image.tmdb.org/t/p/original/a.jpg")
    assert posters.removed_cover(_Store(), RECORD,
                                 get=_service([big], calls)) == JPEG
    assert calls[1][0] == "https://image.tmdb.org/t/p/w342/a.jpg"
    # Other sources have no sizes: the limit must fit a full-size poster.
    assert posters.MAX_BYTES >= 8000000
