"""WS-050, WS-051, WS-061: every payload carries schema_version,
generated_at, stale and poll_interval; /__debug/state gives an agent the
whole server view in one read."""
import json
import time

import pytest

from gui import config, demo, hot_reload, main, status


@pytest.fixture(params=(None, "never-scanned"), ids=("scanned", "never"))
def store(request, tmp_path):
    old = config.STATE_DIR
    st, _ = demo.build(str(tmp_path), scenario=request.param)
    yield request.param, st
    config.set_state_dir(old)


def test_every_payload_carries_the_envelope(store):
    scenario, st = store
    before = time.time()
    payloads = [status.build_status(st, main.TAB_LABELS),
                status.tab_state(st, "dashboard", main.TAB_LABELS),
                status.tab_state(st, "tv", main.TAB_LABELS)]
    for p in payloads:
        assert p["schema_version"] == status.SCHEMA_VERSION == 1
        assert before <= p["generated_at"] <= time.time()
        assert p["poll_interval"] == status.POLL_INTERVAL_SECONDS
        assert p["stale"] is (scenario == "never-scanned")


def test_an_old_scan_is_stale(store):
    scenario, st = store
    if scenario:
        return
    assert status.envelope(st)["stale"] is False
    assert status.envelope(st, now=time.time())["stale"] is False
    st.scan_age_days = lambda: status.STALE_SCAN_DAYS + 1
    assert status.envelope(st)["stale"] is True


def test_stale_threshold_mirrors_the_reclaim_interlock():
    import reclaim
    assert status.STALE_SCAN_DAYS == reclaim.DEFAULT_MAX_SCAN_AGE_DAYS


def test_poll_interval_is_what_the_page_really_polls():
    snippet = hot_reload.reload_snippet("boot")
    assert "},%d);" % (status.POLL_INTERVAL_SECONDS * 1000) in snippet


def test_real_server_serves_envelope_and_debug_state(tmp_path):
    import http.client
    from gui_server import demo_server
    with demo_server(str(tmp_path / "log.txt")) as port:
        def get(path):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("GET", path)
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        for path in ("/status.json", "/state.json", "/state/dashboard.json"):
            code, body = get(path)
            assert code == 200 and body["schema_version"] == 1, path
            assert "generated_at" in body and "stale" in body, path
        code, dbg = get("/__debug/state")
        assert code == 200
        assert dbg["status"]["schema_version"] == 1
        assert set(dbg["tabs"]) == set(main.TAB_LABELS)
        assert dbg["boot_id"] and dbg["build_line"]
