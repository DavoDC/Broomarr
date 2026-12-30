"""The dashboard state payload carries what the page paints: headline,
equal TV and movie stat tiles with tones, and the hold preview."""
import json

import pytest

pytest.importorskip("nicegui")

from gui import config, demo, main, status  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


@pytest.fixture
def seeded(tmp_path):
    old = config.STATE_DIR
    store, _ = demo.build(str(tmp_path))
    yield store
    config.set_state_dir(old)


def test_dashboard_state_has_headline_and_stats(seeded):
    p = status.tab_state(seeded, "dashboard", main.TAB_LABELS)
    json.dumps(p)
    assert p["headline"]["text"] and p["headline"]["tone"]
    assert set(p["stats"]) == {"tv", "movies"}
    # equal groups: same number of tiles, so the grid has no orphan row
    assert len(p["stats"]["tv"]) == len(p["stats"]["movies"])
    tiles = {t["id"]: t for g in p["stats"].values() for t in g}
    assert tiles["tv-safe"]["tone"] == "safe"
    # Declutter: no blocked tile and no library-total tile.
    assert sorted(tiles) == ["movies-reclaimable", "movies-safe",
                             "tv-reclaimable", "tv-safe"]
    assert "hold_preview" not in p


def test_headline_counts_agree_with_the_counts_block(seeded):
    p = status.tab_state(seeded, "dashboard", main.TAB_LABELS)
    assert "pending" not in p["counts"]
    assert str(p["counts"]["safe_tv"]) == next(
        t["value"] for t in p["stats"]["tv"] if t["id"] == "tv-safe")


def test_never_scanned_headline_is_idle(tmp_path):
    old = config.STATE_DIR
    try:
        store, _ = demo.build(str(tmp_path), scenario="never-scanned")
        p = status.tab_state(store, "dashboard", main.TAB_LABELS)
    finally:
        config.set_state_dir(old)
    assert p["headline"]["tone"] == "idle"
    assert p["stats"] == {"tv": [], "movies": []}


def test_page_paints_the_headline_and_every_tile(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, page = get(port, "/?tab=dashboard")
        _, state = get(port, "/state/dashboard.json")
    page = page.replace('\\"', '"')
    p = json.loads(state)
    assert '"data-testid":"status-line"' in page
    assert p["headline"]["text"] in page
    for group in p["stats"].values():
        for tile in group:
            assert '"data-testid":"stat-%s"' % tile["id"] in page
    assert '"aria-live":"polite"' in page
