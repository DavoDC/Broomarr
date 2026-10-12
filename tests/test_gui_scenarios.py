"""WS-071, WS-114: fixture scenarios for the awkward states (long text, a
huge list, a scan in flight) next to the empty and error ones, each marked
by a FIXTURE banner so a screenshot can never be mistaken for live data."""
import json

import pytest

pytest.importorskip("nicegui")

from gui import config, demo, main, status, ui_check, view  # noqa: E402
from gui_server import demo_server, get  # noqa: E402

NEW = ("long-text", "huge-list", "in-flight")


def build(tmp_path, scenario):
    return demo.build(str(tmp_path), scenario=scenario)[0]


@pytest.fixture(autouse=True)
def restore_state():
    old = config.STATE_DIR
    yield
    config.set_state_dir(old)


def test_new_scenarios_are_registered():
    for name in NEW:
        assert name in demo.SCENARIOS
    assert {"never-scanned", "service-down"} <= set(demo.SCENARIOS)


def test_content_wraps_unbroken_text():
    from gui import chrome
    assert "overflow-wrap:anywhere" in chrome.base_css()


def test_long_text_has_a_very_long_title_and_an_unbroken_token(tmp_path):
    scan = build(tmp_path, "long-text").load_cached_scan()
    titles = [i["title"] for i in scan["tv"]["safe"] + scan["tv"]["blocked"]]
    assert max(len(t) for t in titles) >= 150
    assert any(len(w) >= 60 for t in titles for w in t.split(" "))


def test_huge_list_is_hundreds_of_rows(tmp_path):
    st = build(tmp_path, "huge-list")
    state = status.tab_state(st, "tv", main.TAB_LABELS)
    assert len(state["rows"]) >= 200
    assert state["counts"]["safe"] >= 100


def test_in_flight_reports_a_scan_running_everywhere(tmp_path):
    st = build(tmp_path, "in-flight")
    assert st.scan_in_flight is True
    assert status.envelope(st)["scan_in_flight"] is True
    assert status.build_status(st, main.TAB_LABELS)["scan_in_flight"] is True
    text = status.tab_state(st, "dashboard", main.TAB_LABELS)["headline"]["text"]
    assert "scan is running" in text.lower()


def test_a_real_scan_flips_the_flag_and_clears_it(tmp_path):
    st = build(tmp_path, None)
    seen = []
    original = st._run_scan
    st._run_scan = lambda: (seen.append(st.scan_in_flight), original())[1]
    assert st.scan_in_flight is False
    st.run_scan()
    assert seen == [True]
    assert st.scan_in_flight is False


def test_the_flag_clears_when_the_scan_fails(tmp_path):
    st = build(tmp_path, None)

    def boom():
        raise RuntimeError("x")
    st._run_scan = boom
    with pytest.raises(RuntimeError):
        st.run_scan()
    assert st.scan_in_flight is False


def test_headline_in_flight_outranks_scanned_text_but_not_a_problem():
    text, tone = view.headline(True, 3, 0, 0, in_flight=True)
    assert "scan is running" in text.lower() and tone == "idle"
    text, tone = view.headline(True, 3, 0, 0, problem="Sonarr is down",
                               in_flight=True)
    assert tone == "problem"


def test_status_names_the_scenario(tmp_path):
    st = build(tmp_path, "long-text")
    assert status.build_status(st, main.TAB_LABELS)["scenario"] == "long-text"
    st = build(tmp_path, None)
    assert status.build_status(st, main.TAB_LABELS)["scenario"] is None


@pytest.mark.parametrize("scenario", NEW + ("never-scanned", "service-down"))
def test_server_shows_fixture_banner_and_ui_check_passes(tmp_path, scenario):
    with demo_server(str(tmp_path / "log"), ["--demo-scenario", scenario]) as port:
        code, html = get(port, "/?tab=dashboard")
        assert code == 200
        html = html.replace('\\"', '"')
        assert 'data-testid":"fixture-banner' in html
        assert "FIXTURE: " + scenario in html
        assert json.loads(get(port, "/status.json")[1])["scenario"] == scenario
        assert ui_check.check("http://127.0.0.1:%d" % port) == []


def test_default_demo_has_no_fixture_banner(tmp_path):
    with demo_server(str(tmp_path / "log")) as port:
        html = get(port, "/?tab=dashboard")[1].replace('\\"', '"')
        assert "fixture-banner" not in html
