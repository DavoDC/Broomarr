"""Harness gaps closed in the UI overhaul: ARIA roles, the global error
handler, reduced motion, /api/build, and the state contract document."""
import json
import os
import re

import pytest

pytest.importorskip("nicegui")

from gui import chrome, hot_reload, main, status  # noqa: E402
from gui_server import demo_server, get  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASHES = (chr(0x2014), chr(0x2013))


def _page(tmp_path, path):
    with demo_server(str(tmp_path / "s.log")) as port:
        return get(port, path)[1].replace('\\"', '"')


def test_nav_is_a_tablist_with_selected_state(tmp_path):
    page = _page(tmp_path, "/?tab=hold")
    assert '"role":"tablist"' in page
    assert page.count('"role":"tab"') == len(main.TAB_LABELS)
    states = {}
    for key in main.TAB_LABELS:
        m = re.search(r'\{[^{}]*"data-testid":"tab-%s"[^{}]*\}' % key, page)
        assert m, key
        sel = re.search(r'"aria-selected":"(\w+)"', m.group(0))
        assert sel, key
        states[key] = sel.group(1)
    assert states == {k: ("true" if k == "hold" else "false")
                      for k in main.TAB_LABELS}


def test_header_text_is_a_polite_live_region(tmp_path):
    page = _page(tmp_path, "/?tab=tv")
    m = re.search(r'\{[^{}]*"data-testid":"header-text"[^{}]*\}', page)
    assert m and '"aria-live":"polite"' in m.group(0)


def test_error_handler_logs_and_shows_a_red_banner():
    html = chrome.error_handler_html()
    assert "window.onerror" in html
    assert "unhandledrejection" in html
    assert "[app-error]" in html
    assert "error-banner" in html and "var(--red)" in html
    assert not any(d in html for d in DASHES)


def test_base_css_honours_reduced_motion_and_focus():
    css = chrome.base_css()
    assert "prefers-reduced-motion: reduce" in css
    assert "transition:none" in css.replace(" ", "")
    assert ":focus-visible" in css
    assert css.count("{") == css.count("}")


def test_page_carries_error_handler_and_reduced_motion(tmp_path):
    page = _page(tmp_path, "/?tab=dashboard")
    assert "unhandledrejection" in page and "[app-error]" in page
    assert "prefers-reduced-motion" in page


def test_api_build_returns_line_and_boot_id(tmp_path):
    with demo_server(str(tmp_path / "s.log")) as port:
        code, body = get(port, "/api/build")
        _, st = get(port, "/status.json")
    assert code == 200
    data = json.loads(body)
    assert set(data) == {"line", "boot_id"}
    assert data["line"].startswith("Broomarr ")
    assert data["boot_id"] == json.loads(st)["build_id"]


def test_reload_snippet_polls_api_build_for_the_boot_id():
    js = hot_reload.reload_snippet("id-1")
    assert "/api/build" in js and "boot_id" in js and "id-1" in js
    assert "location.reload" in js


def test_page_always_embeds_the_reload_snippet(tmp_path):
    page = _page(tmp_path, "/?tab=tv")  # hot reload watching is off here
    assert "/api/build" in page


def test_no_request_handler_spawns_a_process():
    with open(os.path.join(REPO, "gui", "main.py"), encoding="utf-8") as fh:
        src = fh.read()
    assert "subprocess" not in src and "os.system" not in src


def test_state_contract_doc_names_every_endpoint_and_payload_key(tmp_path):
    from gui import config, demo
    old = config.STATE_DIR
    store, _ = demo.build(str(tmp_path))
    try:
        with open(os.path.join(REPO, "docs", "References",
                               "gui-state-contract.md"),
                  encoding="utf-8") as fh:
            doc = fh.read()
        for endpoint in ("/state.json", "/state/<tab>.json", "/status.json",
                         "/api/build"):
            assert endpoint in doc, endpoint
        keys = set(status.build_status(store, list(main.TAB_LABELS)))
        for tab in main.TAB_LABELS:
            keys |= set(status.tab_state(store, tab, main.TAB_LABELS))
        for key in sorted(keys):
            assert "`%s`" % key in doc, "contract doc misses key %s" % key
    finally:
        config.set_state_dir(old)


def test_no_in_page_feedback_box():
    """WS-095 retired: feedback goes to the maintainer directly, so no
    module, route or widget for it may come back."""
    assert not os.path.exists(os.path.join(REPO, "gui", "feedback.py"))
    for name in ("main.py", "chrome.py"):
        with open(os.path.join(REPO, "gui", name), encoding="utf-8") as fh:
            src = fh.read()
        assert "feedback.json" not in src and "render_feedback" not in src


def test_debug_handle_is_a_live_object_with_the_contract_methods():
    """WS-057 and WS-091: window.__debug has version, state(), setTab(),
    forceStatus() and help(), not a static snapshot."""
    from gui import debug_handle
    html = debug_handle.script({"build_id": "abc", "tabs": ["tv"]}, "tv")
    assert html.startswith("<script>") and html.endswith("</script>")
    for member in ("h.version", "h.state = function", "h.setTab = function",
                   "h.forceStatus = function", "h.help = function"):
        assert member in html, member
    for method in debug_handle.METHODS:
        assert "h.%s = function" % method in html
    assert "</" not in html[len("<script>"):-len("</script>")]
    # the old snapshot keys stay readable at the top level
    assert "Object.keys(snap)" in html


def test_build_footer_stops_floating_over_content_on_phones():
    css = chrome.base_css().replace(" ", "")
    mobile = css.split("@media(max-width:768px){", 1)[1]
    assert ".bm-footer{position:static!important" in mobile
