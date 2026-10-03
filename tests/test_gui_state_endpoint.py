"""UI-FB (b): every tab's rendered content is readable as JSON, no scraping."""
import json
import re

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


def test_every_tab_has_a_state_payload(seeded):
    for tab in main.TAB_LABELS:
        payload = status.tab_state(seeded, tab, main.TAB_LABELS)
        assert payload["tab"] == tab
        assert payload["label"] == main.TAB_LABELS[tab]
        json.dumps(payload)


def test_unknown_tab_is_none(seeded):
    assert status.tab_state(seeded, "nope", main.TAB_LABELS) is None


def test_counts_agree_with_status_counts(seeded):
    counts = status.build_status(seeded, list(main.TAB_LABELS))["counts"]
    tv = status.tab_state(seeded, "tv", main.TAB_LABELS)
    assert tv["counts"]["safe"] + tv["counts"]["blocked"] == counts["tv"]
    assert len(tv["rows"]) == counts["tv"]
    hold = status.tab_state(seeded, "hold", main.TAB_LABELS)
    assert len(hold["rows"]) == counts["hold"]
    hist = status.tab_state(seeded, "history", main.TAB_LABELS)
    assert len(hist["rows"]) == counts["history"]
    blocked = status.tab_state(seeded, "blocked", main.TAB_LABELS)
    assert len(blocked["rows"]) == counts["blocked"]
    dash = status.tab_state(seeded, "dashboard", main.TAB_LABELS)
    assert dash["counts"]["safe"] == counts["dashboard"]


def test_rows_carry_verdict_and_reasons(seeded):
    rows = status.tab_state(seeded, "tv", main.TAB_LABELS)["rows"]
    assert {r["verdict"] for r in rows} <= {"safe", "blocked"}
    for row in rows:
        assert {"id", "title", "size_gb", "reasons"} <= set(row)
        if row["verdict"] == "blocked":
            assert row["reasons"]


def test_hold_rows_say_on_hold_or_ready(seeded):
    rows = status.tab_state(seeded, "hold", main.TAB_LABELS)["rows"]
    assert {r["section"] for r in rows} <= {"on-hold", "ready"}
    assert all("item_id" in r for r in rows)


def test_never_scanned_state_is_explicit(tmp_path):
    old = config.STATE_DIR
    try:
        store, _ = demo.build(str(tmp_path), scenario="never-scanned")
        tv = status.tab_state(store, "tv", main.TAB_LABELS)
        assert tv["scanned"] is False and tv["rows"] == []
    finally:
        config.set_state_dir(old)


def test_routes_serve_state(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        code, body = get(port, "/state/hold.json")
        assert code == 200 and json.loads(body)["tab"] == "hold"
        code, body = get(port, "/state.json")
        assert code == 200
        assert set(json.loads(body)["tabs"]) == set(main.TAB_LABELS)
        assert get(port, "/state/nope.json")[0] == 404


def test_rendered_rows_match_state_for_every_tab(tmp_path):
    """The ui invariant: what the page paints is what the endpoint says."""
    from gui import ui_check
    with demo_server(str(tmp_path / "s.log")) as port:
        problems = ui_check.check("http://127.0.0.1:%d" % port)
    assert problems == []


def test_ui_check_catches_a_missing_row():
    from gui import ui_check
    state = {"tab": "tv", "rows": [{"id": 1, "verdict": "safe"},
                                    {"id": 2, "verdict": "safe"}]}
    html = '"data-testid":"row-tv-1"'
    assert ui_check.compare_rows("tv", state, html)
    assert re.search("row-tv-2", " ".join(ui_check.compare_rows("tv", state, html)))
