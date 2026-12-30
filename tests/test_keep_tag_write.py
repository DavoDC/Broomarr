"""Protect puts the keep tag on the title in Sonarr or Radarr."""
import json
import urllib.error

import pytest

import actionlog
import protect
from gui import config, demo


@pytest.fixture
def seeded(tmp_path):
    old = config.STATE_DIR
    store, services = demo.build(str(tmp_path))
    yield store, services
    config.set_state_dir(old)


def _first(store, kind):
    return store.load_cached_scan()["tv" if kind == "tv" else "movies"][
        "safe"][0]


def _record(services, kind, row_id):
    rows = services.series if kind == "tv" else services.movies
    return next(r for r in rows if r["id"] == row_id)


def _labels(services, kind, row_id):
    names = {t["id"]: t["label"] for t in services.tags[kind]}
    return [names[i] for i in _record(services, kind, row_id).get("tags", [])]


def _writes(services):
    return [(r["method"], r["url"].split(".invalid")[1], r["payload"])
            for r in services.recorded]


KINDS = [("tv", "/api/v3/series/editor", "seriesIds"),
         ("movie", "/api/v3/movie/editor", "movieIds")]


@pytest.mark.parametrize("kind,path,ids", KINDS)
def test_protect_creates_the_tag_and_adds_only_the_tag(seeded, kind, path,
                                                       ids):
    store, services = seeded
    item = _first(store, kind)
    assert store.protect_item(kind, item) is None
    assert _writes(services) == [
        ("POST", "/api/v3/tag", {"label": "keep"}),
        ("PUT", path, {ids: [item["id"]], "tags": [1], "applyTags": "add"})]
    assert _labels(services, kind, item["id"]) == ["keep"]
    assert store.protected_entries()[0]["tag_state"] == "added"


def test_an_existing_tag_is_reused_and_the_first_keep_tag_names_it(seeded):
    store, services = seeded
    store.cfg["keep_tags"] = ["Forever", "keep"]
    services.tags["tv"] = [{"id": 7, "label": "forever"}]
    item = _first(store, "tv")
    store.protect_item("tv", item)
    assert [w[0] for w in _writes(services)] == ["PUT"]
    assert _labels(services, "tv", item["id"]) == ["forever"]


@pytest.mark.parametrize("kind,path,ids", KINDS)
def test_unprotect_removes_the_tag_broomarr_added(seeded, kind, path, ids):
    store, services = seeded
    item = _first(store, kind)
    store.protect_item(kind, item)
    services.recorded.clear()
    assert store.unprotect_item(kind, item["id"]) is None
    assert _writes(services) == [
        ("PUT", path, {ids: [item["id"]], "tags": [1], "applyTags": "remove"})]
    assert _labels(services, kind, item["id"]) == []
    assert store.protected_entries() == []


def test_a_tag_added_by_hand_stays(seeded):
    store, services = seeded
    item = _first(store, "tv")
    services.tags["tv"] = [{"id": 4, "label": "keep"}]
    _record(services, "tv", item["id"])["tags"] = [4]
    store.protect_item("tv", item)
    note = store.unprotect_item("tv", item["id"])
    assert "keep" in note and "Sonarr" in note
    assert _writes(services) == []
    assert _labels(services, "tv", item["id"]) == ["keep"]
    assert store.protected_entries() == []


def test_a_failed_write_still_protects_and_the_next_scan_retries(seeded):
    store, services = seeded
    item = _first(store, "tv")
    good = store.request

    def broken(*args, **kwargs):
        raise urllib.error.URLError("refused")

    store.request = broken
    note = store.protect_item("tv", item)
    assert "Sonarr" in note
    entry = store.protected_entries()[0]
    assert entry["title"] == item["title"] and "tag_state" not in entry
    store.request = good
    store.run_scan()
    assert _labels(services, "tv", item["id"]) == ["keep"]
    assert store.protected_entries()[0]["tag_state"] == "added"


def test_a_scan_tags_titles_protected_earlier_once(seeded):
    store, services = seeded
    item = _first(store, "movie")
    protect.add(store.protected_path(), "movie", item["id"], item["title"],
                tmdb_id=item["tmdb_id"])
    store.run_scan()
    assert _labels(services, "movie", item["id"]) == ["keep"]
    services.recorded.clear()
    store.run_scan()
    assert _writes(services) == []


def test_an_empty_protected_list_writes_nothing(seeded):
    store, services = seeded
    store.run_scan()
    assert _writes(services) == []


def test_a_failed_untag_leaves_the_title_protected(seeded):
    store, _ = seeded
    item = _first(store, "tv")
    store.protect_item("tv", item)

    def broken(*args, **kwargs):
        raise urllib.error.URLError("refused")

    store.request = broken
    with pytest.raises(OSError):
        store.unprotect_item("tv", item["id"])
    assert store.protected_entries()[0]["title"] == item["title"]


def test_every_write_is_logged_with_who_and_where(seeded, tmp_path,
                                                  monkeypatch):
    store, _ = seeded
    monkeypatch.setenv("BROOMARR_ACTION_LOG_DIR", str(tmp_path / "log"))
    item = _first(store, "tv")
    store.protect_item("tv", item, "alice", "10.0.0.1")
    store.unprotect_item("tv", item["id"], "alice", "10.0.0.1")
    path = tmp_path / "log" / actionlog.FILE_NAME
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    tagged = [r for r in rows if r["action"].startswith("keep-tag")]
    assert [(r["action"], r["outcome"]) for r in tagged] == [
        ("keep-tag-create", "ok"), ("keep-tag-add", "ok"),
        ("keep-tag-remove", "ok")]
    assert all((r["actor"], r["ip"]) == ("alice", "10.0.0.1") for r in tagged)


def test_writes_are_sent_as_json(seeded):
    store, services = seeded
    store.protect_item("tv", _first(store, "tv"))
    assert all(r["headers"]["Content-Type"] == "application/json"
               for r in services.recorded)
