"""Data.remove acts on the current scan and a fresh record, one item only."""
import pytest

import reclaim
from gui import config, demo


@pytest.fixture
def seeded(tmp_path):
    old = config.STATE_DIR
    store, services = demo.build(str(tmp_path))
    yield store, services
    config.set_state_dir(old)


def _safe_item(store):
    return store.load_cached_scan()["tv"]["safe"][0]


def _records(store, service_id):
    return [r for r in store.queue().items.values()
            if r["kind"] == "tv" and r["service_id"] == service_id]


def test_remove_deletes_only_the_pressed_item(seeded):
    store, services = seeded
    result = store.remove("tv", _safe_item(store))
    assert len(result["removed"]) == 1
    assert len(services.recorded) == 1


def test_old_pending_record_is_replaced_not_reused(seeded):
    store, _ = seeded
    item = _safe_item(store)
    old = store.queue().flag("tv", item["id"], item["title"], 1,
                             {"scanned_at": 0})
    result = store.remove("tv", item)
    assert result["removed"] and old not in result["removed"]
    assert store.queue().items[old]["state"] == "CANCELLED"
    done = store.queue().items[result["removed"][0]]
    assert done["size_bytes"] > 1
    assert not [r for r in _records(store, item["id"])
                if r["state"] == "PENDING"]


def test_page_showing_another_size_is_refused(seeded):
    store, services = seeded
    stale = dict(_safe_item(store))
    stale["size_gb"] = stale["size_gb"] + 5
    with pytest.raises(reclaim.ReclaimError, match="Reload"):
        store.remove("tv", stale)
    assert not services.recorded


def test_item_no_longer_safe_in_the_scan_is_refused(seeded):
    store, services = seeded
    gone = dict(_safe_item(store), id=999999)
    with pytest.raises(reclaim.ReclaimError, match="Reload"):
        store.remove("tv", gone)
    assert not services.recorded
