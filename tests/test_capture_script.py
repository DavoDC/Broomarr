"""scripts/capture.py: the failure rules of the headless capture matrix."""
import importlib.util
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "capture", os.path.join(REPO, "scripts", "capture.py"))
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)

GOOD = ('<html data-hscroll="no" data-content-len="24" data-debug="ok" data-debug-tab="tv"><body>'
        '<div id="error-banner" hidden></div>'
        '<button data-testid="tab-tv" aria-selected="true" role="tab">tv</button>'
        '<div data-testid="tab-content">Some real content here</div>'
        '<span data-testid="build-footer">a24c457 7:54pm DEMO</span>'
        '</body></html>')


def test_a_good_page_passes():
    assert capture.verify_dom("tv", GOOD, "", width=390) == []


def test_visible_error_banner_fails():
    dom = GOOD.replace('id="error-banner" hidden>', 'id="error-banner">boom')
    assert any("banner" in p for p in capture.verify_dom("tv", dom, ""))


def test_missing_banner_element_fails():
    dom = GOOD.replace('<div id="error-banner" hidden></div>', "")
    assert any("banner" in p for p in capture.verify_dom("tv", dom, ""))


def test_app_error_in_console_fails():
    problems = capture.verify_dom("tv", GOOD, "x\n[app-error] bad thing")
    assert any("app-error" in p for p in problems)


def test_missing_build_line_fails():
    dom = GOOD.replace("a24c457 7:54pm DEMO", "")
    assert any("build" in p for p in capture.verify_dom("tv", dom, ""))


def test_empty_tab_fails():
    dom = GOOD.replace('data-content-len="24"', 'data-content-len="0"')
    assert any("empty" in p for p in capture.verify_dom("tv", dom, ""))


def test_horizontal_scroll_at_phone_width_fails():
    dom = GOOD.replace('data-hscroll="no"', 'data-hscroll="yes"')
    assert any("horizontal" in p
               for p in capture.verify_dom("tv", dom, "", width=390))
    assert capture.verify_dom("tv", dom, "") == []


def test_unselected_tab_fails():
    dom = GOOD.replace('aria-selected="true"', 'aria-selected="false"')
    assert any("selected" in p for p in capture.verify_dom("tv", dom, ""))


def test_matrix_covers_every_tab_and_scenario():
    assert {"dashboard", "protected", "howto", "settings"} <= set(capture.TABS)
    assert {"default", "never-scanned", "watcher-mismatch",
            "service-down"} <= set(capture.SCENARIOS)


def test_native_scrollbar_in_chrome_fails():
    """WS-127: a native scrollbar in the header, tab area or beside a short tab."""
    dom = GOOD.replace('<html ', '<html data-chrome-scrollbar="yes" ')
    assert any("scrollbar" in p for p in capture.verify_dom("tv", dom, ""))
    dom = GOOD.replace('<html ', '<html data-chrome-scrollbar="no" ')
    assert capture.verify_dom("tv", dom, "") == []


def test_capture_no_longer_hides_scrollbars():
    with open(os.path.join(REPO, "scripts", "capture.py"), encoding="utf-8") as fh:
        assert "--hide-scrollbars" not in fh.read().replace('"--hide-scrollbars" not in', "")


def test_a_static_or_wrong_debug_handle_fails():
    """WS-091: window.__debug must be live and agree with the visited tab."""
    dom = GOOD.replace('data-debug="ok"', 'data-debug="missing"')
    assert any("__debug" in p for p in capture.verify_dom("tv", dom, ""))
    dom = GOOD.replace('data-debug-tab="tv"', 'data-debug-tab="movies"')
    assert any("active tab" in p for p in capture.verify_dom("tv", dom, ""))


def test_scenario_capture_requires_the_fixture_banner():
    """WS-070: a fixture scenario's screenshot must say it is a fixture."""
    assert any("FIXTURE" in p for p in
               capture.verify_dom("tv", GOOD, "", scenario="long-text"))
    dom = GOOD.replace("</body>", '<span data-testid="fixture-banner">'
                       'FIXTURE: long-text</span></body>')
    assert capture.verify_dom("tv", dom, "", scenario="long-text") == []
    assert capture.verify_dom("tv", GOOD, "", scenario="default") == []
    assert capture.verify_dom("tv", GOOD, "") == []


def test_new_scenarios_are_captured():
    assert {"long-text", "huge-list", "in-flight"} <= set(capture.SCENARIOS)


def test_dashboard_is_also_captured_at_the_width_that_cut_off_a_card():
    assert ("dashboard", 1095) in capture.visits(["dashboard", "tv"], capture.WIDTHS)
    assert ("tv", 1095) not in capture.visits(["dashboard", "tv"], capture.WIDTHS)
    assert capture.visits(["dashboard"], [390]) == [("dashboard", 390)]
