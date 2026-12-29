"""WS-052, WS-124: one health verdict (ok, attention, problem) with reasons,
shared by /status.json, the favicon and the tray."""
import re

import pytest

pytest.importorskip("nicegui")

from gui import config, demo, favicon, main, status, tokens  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


@pytest.fixture(autouse=True)
def restore_state():
    old = config.STATE_DIR
    yield
    config.set_state_dir(old)


def verdict(tmp_path, scenario):
    if scenario == "missing-config":
        store = demo.build_missing_config(str(tmp_path))
    else:
        store = demo.build(str(tmp_path), scenario=scenario)[0]
    return status.health(store)


def test_default_demo_is_ok(tmp_path):
    h = verdict(tmp_path, None)
    assert h == {"state": "ok", "reasons": []}


@pytest.mark.parametrize("scenario,state,word", [
    ("never-scanned", "attention", "not been scanned"),
    ("watcher-mismatch", "attention", "watcher"),
    ("service-down", "problem", "Sonarr"),
    ("missing-config", "problem", "config"),
])
def test_each_trouble_state_and_its_reason(tmp_path, scenario, state, word):
    h = verdict(tmp_path, scenario)
    assert h["state"] == state
    assert any(word.lower() in r.lower() for r in h["reasons"]), h


def test_a_stale_scan_needs_attention(tmp_path):
    store = demo.build(str(tmp_path))[0]
    store.scan_age_days = lambda: status.STALE_SCAN_DAYS + 1
    h = status.health(store)
    assert h["state"] == "attention"
    assert any("old" in r.lower() or "stale" in r.lower() for r in h["reasons"])


def test_problem_outranks_attention(tmp_path):
    store = demo.build(str(tmp_path), scenario="service-down")[0]
    store.scan_age_days = lambda: 99
    assert status.health(store)["state"] == "problem"


def test_build_status_carries_the_health(tmp_path):
    store = demo.build(str(tmp_path), scenario="never-scanned")[0]
    assert status.build_status(store, main.TAB_LABELS)["health"]["state"] == "attention"


def test_favicon_colour_follows_state_and_uses_tokens():
    for state, token in (("ok", "safe"), ("attention", "amber"),
                         ("problem", "red")):
        svg = favicon.svg(state)
        assert svg.startswith("<svg") and tokens.PALETTE[token] in svg
    assert favicon.svg("anything else") == favicon.svg("problem")


def test_server_serves_the_state_favicon_and_links_it(tmp_path):
    with demo_server(str(tmp_path / "log"), ["--demo-scenario", "service-down"]) as port:
        code, body = get(port, "/favicon.svg")
        assert code == 200 and tokens.PALETTE["red"] in body
        html = get(port, "/?tab=dashboard")[1].replace('\\"', '"')
        assert re.search(r'rel="icon"[^>]*href="/favicon.svg', html) or \
            'href="/favicon.svg' in html


def test_service_check_uses_plain_words(tmp_path):
    store = demo.build(str(tmp_path))[0]
    text = " ".join("%s %s" % (name, msg)
                    for name, _, msg in store.check_health())
    assert "in watch history" in text
    for raw in ("friendly name", "matches", "watcher '"):
        assert raw not in text


def test_recheck_button_keeps_a_word_while_checking():
    import inspect
    src = inspect.getsource(main._build_dashboard)
    assert 'set_text("Checking...")' in src
    assert 'props("loading")' not in src


def test_no_busy_button_hides_its_word_behind_a_spinner():
    import inspect
    src = inspect.getsource(main)
    assert not re.search(r"""props\(["']loading""", src)


def test_scan_and_recheck_say_what_they_do(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        _, body = get(port, "/")
    assert "Deletes nothing." in body
    assert "Does not scan." in body
