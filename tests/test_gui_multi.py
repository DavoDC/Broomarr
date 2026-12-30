"""Multi-select: one combined confirm, one execute() run, honest results."""
import pytest

import reclaim
from gui import config, demo, multiselect, view


@pytest.fixture
def seeded(tmp_path):
    old = config.STATE_DIR
    store, services = demo.build(str(tmp_path))
    yield store, services
    config.set_state_dir(old)


def _safe(store, n):
    items = store.load_cached_scan()["tv"]["safe"]
    assert len(items) >= n
    return items[:n]


def test_batch_removes_every_picked_title_in_one_run(seeded):
    store, services = seeded
    picked = _safe(store, 2)
    out = store.remove_many("tv", picked)
    assert sorted(t for t, _ in out["removed"]) == sorted(
        i["title"] for i in picked)
    assert not out["skipped"] and not out["not_removed"]
    assert len(services.recorded) == 2


def test_changed_title_is_skipped_and_the_rest_go(seeded):
    store, services = seeded
    first, second = _safe(store, 2)
    stale = dict(second, size_gb=second["size_gb"] + 5)
    out = store.remove_many("tv", [first, stale])
    assert [t for t, _ in out["removed"]] == [first["title"]]
    assert [t for t, _ in out["skipped"]] == [second["title"]]
    assert len(services.recorded) == 1


def test_over_the_item_cap_deletes_nothing(seeded):
    store, services = seeded
    store.ensure_libraries()["max_items"] = 1
    out = store.remove_many("tv", _safe(store, 2))
    assert not out["removed"] and len(out["not_removed"]) == 2
    assert "cap" in out["not_removed"][0][1]
    assert not services.recorded


def test_abort_midway_still_reports_what_went(seeded, monkeypatch):
    store, _ = seeded
    store.ensure_libraries()
    real, calls = store.request, []

    def flaky(url, method="GET", **kwargs):
        if method == "DELETE":
            calls.append(url)
            if len(calls) > 1:
                raise OSError("down")
        return real(url, method, **kwargs)

    monkeypatch.setattr(store, "request", flaky)
    out = store.remove_many("tv", _safe(store, 2))
    assert len(out["removed"]) == 1 and len(out["not_removed"]) == 1
    assert "down" in out["not_removed"][0][1]


def test_limit_message_appears_only_over_a_cap():
    items = [{"size_gb": 100.0}] * 3
    assert view.selection_limit(items, {}) == "over the 250 GB limit: untick some"
    assert view.selection_limit(items[:2], {}) is None
    assert view.selection_limit(items[:2], {"max_items": 1}) == (
        "over the 1 title limit: untick some")
    assert view.selection_limit(
        items, {"max_bytes": 10 ** 12}) is None


def test_bar_words():
    assert view.selection_words([{"size_gb": 1.5}, {"size_gb": 2}]) == (
        "2 selected · 3.5 GB")
    assert reclaim.DEFAULT_MAX_ITEMS == 20


def test_shift_click_ticks_the_whole_range_in_reading_order():
    order = [{"id": n} for n in range(1, 8)]
    picker = multiselect.Picker("tv", "TV Show", None, None, dict,
                                lambda: None, None, None)
    picker.toggle(order[1], order)
    picker.toggle(order[4], order, shift=True)
    assert sorted(picker.picked) == [2, 3, 4, 5]
    picker.toggle(order[0], order, shift=True)  # backwards from the last
    assert sorted(picker.picked) == [1, 2, 3, 4, 5]
