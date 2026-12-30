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
