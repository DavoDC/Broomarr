"""GUI-33: an unreachable Sonarr, Radarr or Tautulli shows which one and
how to fix it, never a raw traceback. Modelled on test_gui_config_error.py."""
import pytest

pytest.importorskip("nicegui")

import broomarr  # noqa: E402
from gui import config, data, demo  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


@pytest.fixture
def restore_state():
    old = config.STATE_DIR
    yield
    config.set_state_dir(old)


def test_wrapped_service_failure_names_the_service():
    exc = broomarr._wrap_service_error("Sonarr", "http://s", OSError("boom"))
    assert isinstance(exc, broomarr.ServiceUnreachable)
    assert isinstance(exc, OSError)  # existing except OSError paths hold
    assert exc.service == "Sonarr"


@pytest.mark.parametrize("service", ["Sonarr", "Radarr", "Tautulli"])
def test_rescan_with_a_service_down_raises_a_named_service_error(
        tmp_path, restore_state, service):
    store, services = demo.build(str(tmp_path))
    # A first good scan fills MovieLibrary's Radarr cache; the Re-scan after
    # the outage must refetch rather than serve it (no hand reset here).
    store.run_scan()
    services.take_down(service)
    with pytest.raises(data.ServiceError) as info:
        store.run_scan()
    err = info.value
    assert service in err.title
    assert any("running" in s for s in err.steps)
    assert any("config.json" in s for s in err.steps)
    assert store.service_error is err


def test_a_later_successful_scan_clears_the_error(tmp_path, restore_state):
    store, services = demo.build(str(tmp_path))
    services.take_down("Sonarr")
    with pytest.raises(data.ServiceError):
        store.run_scan()
    services.bring_up()
    store.run_scan()
    assert store.service_error is None


def test_service_down_scenario_starts_with_the_failure_recorded(
        tmp_path, restore_state):
    store, _ = demo.build(str(tmp_path), scenario="service-down")
    assert store.service_error is not None
    assert "Sonarr" in store.service_error.title
    assert store.load_cached_scan() is not None  # old scan still readable


def test_api_key_query_never_appears_in_the_error(tmp_path, restore_state):
    store, services = demo.build(str(tmp_path))
    services.take_down("Tautulli")
    with pytest.raises(data.ServiceError) as info:
        store.run_scan()
    err = info.value
    text = " ".join([err.title, err.detail] + err.steps)
    assert "apikey" not in text.lower()


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    log = tmp_path_factory.mktemp("svcerr") / "server.log"
    with demo_server(str(log), ["--demo-scenario", "service-down"]) as port:
        yield port


@pytest.mark.parametrize("tab", ["dashboard", "tv", "movies", "blocked"])
def test_review_tabs_show_the_named_service_screen(server, tab):
    code, body = get(server, "/?tab=%s" % tab)
    assert code == 200
    assert "service-error" in body
    assert "Sonarr is not reachable" in body
    assert "Traceback" not in body


def test_rescan_refetches_the_radarr_movie_list(tmp_path, restore_state):
    store, services = demo.build(str(tmp_path))
    store.run_scan()
    before = store.last_scan["movies"]["total"]
    original = services.fetch
    extra = {"id": 99001, "title": "Added Later", "year": 2001,
             "hasFile": True, "status": "released", "tags": [],
             "sizeOnDisk": 1}

    def fetch(url, headers=None):
        out = original(url, headers)
        if url.rstrip("/").endswith("/api/v3/movie"):
            return list(out) + [extra]
        return out

    store.movie_lib.fetch = fetch
    store.run_scan()
    assert store.last_scan["movies"]["total"] == before + 1


def test_error_detail_states_the_failure_once_without_repeating_the_steps():
    exc = broomarr._wrap_service_error("Sonarr", "http://s", OSError("boom"))
    assert exc.cause == "OSError: boom"
    err = data.ServiceError.from_unreachable(exc)
    assert err.detail == "Sonarr did not answer at http://s (OSError: boom)."
    assert "Check the URL" not in err.detail
