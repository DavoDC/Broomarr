"""GUI-1: demo mode serves fixture data and can never reach a service."""
import urllib.request

import pytest

import broomarr
import reclaim
from gui import config, demo


@pytest.fixture
def seeded(tmp_path):
    old = config.STATE_DIR
    store, services = demo.build(str(tmp_path))
    yield store, services
    config.set_state_dir(old)


def test_scan_has_candidates_and_blocked_items_with_reasons(seeded):
    store, _ = seeded
    scan = store.load_cached_scan()
    assert scan["tv"]["safe"], "demo needs safe candidates"
    assert scan["tv"]["blocked"], "demo needs blocked items"
    assert all(item["reasons"] for item in scan["tv"]["blocked"])
    assert scan["movies"]["safe"] and scan["movies"]["blocked"]


def test_hold_has_one_pending_and_one_offerable(seeded):
    store, _ = seeded
    queue = store.queue()
    hold_days = store.ensure_libraries()["hold_days"]
    states = {queue.is_due(i, hold_days)
              for i, r in queue.items.items() if r["state"] == "PENDING"}
    assert states == {True, False}


def test_history_has_entries(seeded):
    store, _ = seeded
    assert len(store.history()) >= 1


def test_state_dir_is_the_temp_dir_not_live_state(seeded, tmp_path):
    assert config.STATE_DIR == str(tmp_path)
    assert config.LAST_SCAN_PATH.startswith(str(tmp_path))
    assert config.QUEUE_PATH.startswith(str(tmp_path))
    assert config.HISTORY_PATH.startswith(str(tmp_path))


def test_demo_cfg_is_not_real_config(seeded):
    store, _ = seeded
    assert store.ensure_libraries()["sonarr_url"].endswith(".invalid")


def test_fake_fetch_unknown_url_fails_closed(seeded):
    _, services = seeded
    with pytest.raises(broomarr.SERVICE_ERRORS):
        services.fetch("http://demo-other.invalid/anything")


def test_no_non_get_leaves_the_process(seeded, monkeypatch):
    """Run the real execute path on the offerable item with the network
    primitives booby-trapped: the delete is recorded, never sent."""
    store, services = seeded

    def boom(*a, **k):
        raise AssertionError("network touched in demo mode")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(broomarr, "http_get", boom)
    monkeypatch.setattr(reclaim, "http_request", boom)

    cfg = store.ensure_libraries()
    queue = store.queue()
    due = [i for i, r in queue.items.items()
           if r["state"] == "PENDING"
           and queue.is_due(i, cfg["hold_days"])]
    assert due
    assert store.request is not reclaim.http_request
    result = reclaim.execute(store.lib, store.movie_lib, queue, due, cfg,
                             request=store.request)
    assert result["removed"] == due
    assert services.recorded, "the delete must be recorded"
    assert all(r["method"] == "DELETE" for r in services.recorded)
    assert services.get_count > 0


def test_main_hold_tab_routes_execute_through_store_request():
    pytest.importorskip("nicegui")
    import inspect
    from gui import main
    assert "request=STORE.request" in inspect.getsource(main._build_hold)


def test_default_store_uses_the_real_request():
    from gui import data
    assert data.Data().request is reclaim.http_request


def test_refuses_the_default_live_port():
    with pytest.raises(SystemExit):
        demo.check_port(config.DEFAULT_GUI_PORT, {})


def test_refuses_the_configured_live_port():
    with pytest.raises(SystemExit):
        demo.check_port(9123, {"gui_port": 9123})


def test_default_demo_port_is_allowed_and_differs():
    assert demo.DEMO_PORT != config.DEFAULT_GUI_PORT
    demo.check_port(demo.DEMO_PORT, {})


def test_never_scanned_scenario_has_no_scan_queue_or_history(tmp_path):
    old = config.STATE_DIR
    try:
        store, _ = demo.build(str(tmp_path), scenario="never-scanned")
        assert store.load_cached_scan() is None
        assert store.history() == []
        assert not store.queue().items
    finally:
        config.set_state_dir(old)


def test_movie_items_carry_last_watched_for_the_evidence_drawer(seeded):
    store, _ = seeded
    items = {i["title"]: i for i in store.load_cached_scan()["movies"]["safe"]
             + store.load_cached_scan()["movies"]["blocked"]}
    assert items["Paper Lanterns"]["last_watched"]  # a YYYY-MM-DD string
    assert len(items["Paper Lanterns"]["last_watched"]) == 10
    assert items["Nightbloom"]["last_watched"] is None
