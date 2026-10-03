"""GUI-7: a watcher that matches nobody must not hide behind a clean empty
state on any REVIEW tab."""
import pytest

pytest.importorskip("nicegui")

from gui import config, data, demo  # noqa: E402
from gui_server import demo_server, get  # noqa: E402

REVIEW_TABS = ["dashboard", "tv", "movies", "blocked"]


@pytest.fixture
def restore_state():
    old = config.STATE_DIR
    yield
    config.set_state_dir(old)


def test_normal_demo_scan_records_a_match(tmp_path, restore_state):
    store, _ = demo.build(str(tmp_path))
    scan = store.load_cached_scan()
    assert scan["watcher_matched"] is True
    assert data.watcher_mismatch(scan) is None


def test_mismatch_scenario_scan_records_no_match(tmp_path, restore_state):
    store, _ = demo.build(str(tmp_path), scenario="watcher-mismatch")
    scan = store.load_cached_scan()
    assert scan["watcher_matched"] is False
    assert scan["tv"]["safe"] == []
    message = data.watcher_mismatch(scan)
    assert "0 safe" in message
    assert scan["watcher"] in message


def test_old_scan_without_the_field_shows_no_banner():
    assert data.watcher_mismatch({"tv": {}, "movies": None}) is None
    assert data.watcher_mismatch(None) is None


@pytest.fixture(scope="module")
def mismatch_server(tmp_path_factory):
    log = tmp_path_factory.mktemp("wm") / "server.log"
    with demo_server(str(log), ["--demo-scenario", "watcher-mismatch"]) as p:
        yield p


@pytest.fixture(scope="module")
def normal_server(tmp_path_factory):
    log = tmp_path_factory.mktemp("wn") / "server.log"
    with demo_server(str(log)) as p:
        yield p


@pytest.mark.parametrize("tab", REVIEW_TABS)
def test_banner_on_every_review_tab(mismatch_server, tab):
    code, body = get(mismatch_server, "/?tab=%s" % tab)
    assert code == 200
    assert "watcher-banner" in body
    assert "untrustworthy" in body


@pytest.mark.parametrize("tab", ["hold", "history"])
def test_no_banner_on_reclaim_tabs(mismatch_server, tab):
    _, body = get(mismatch_server, "/?tab=%s" % tab)
    assert "watcher-banner" not in body


@pytest.mark.parametrize("tab", REVIEW_TABS)
def test_no_banner_when_watcher_matches(normal_server, tab):
    _, body = get(normal_server, "/?tab=%s" % tab)
    assert "watcher-banner" not in body
