"""GUI-12: a missing or broken config shows a friendly screen, never a
SystemExit inside a NiceGUI handler."""
import json

import pytest

pytest.importorskip("nicegui")

from gui import data  # noqa: E402
from gui_server import demo_server, get  # noqa: E402


def _store(tmp_path, text=None):
    path = tmp_path / "config.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return data.Data(config_path=str(path)), str(path)


def test_missing_file_raises_config_error_not_systemexit(tmp_path):
    store, _ = _store(tmp_path)
    with pytest.raises(data.ConfigError) as info:
        store.ensure_libraries()
    err = info.value
    assert "config/config.json not found" in err.title
    assert any("config.example.json" in s for s in err.steps)


def test_missing_keys_are_named(tmp_path):
    store, _ = _store(tmp_path, json.dumps({"sonarr_url": "http://x"}))
    with pytest.raises(data.ConfigError) as info:
        store.ensure_libraries()
    assert "sonarr_api_key" in info.value.detail
    assert "watcher" in info.value.detail


def test_invalid_json_is_a_config_error(tmp_path):
    store, _ = _store(tmp_path, "{not json")
    with pytest.raises(data.ConfigError) as info:
        store.ensure_libraries()
    assert "valid JSON" in info.value.title


def test_config_problem_is_none_when_fine(tmp_path):
    cfg = {"sonarr_url": "http://s", "sonarr_api_key": "k",
           "tautulli_url": "http://t", "tautulli_api_key": "k",
           "watcher": "someone"}
    store, _ = _store(tmp_path, json.dumps(cfg))
    assert store.config_problem() is None


def test_config_problem_returns_the_error(tmp_path):
    store, _ = _store(tmp_path)
    assert isinstance(store.config_problem(), data.ConfigError)


def test_no_systemexit_escapes_ensure_libraries(tmp_path):
    store, _ = _store(tmp_path)
    try:
        store.ensure_libraries()
    except SystemExit:
        pytest.fail("SystemExit escaped ensure_libraries")
    except data.ConfigError:
        pass


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    log = tmp_path_factory.mktemp("cfgerr") / "server.log"
    with demo_server(str(log), ["--demo-scenario", "missing-config"]) as port:
        yield port


@pytest.mark.parametrize("tab", ["dashboard", "tv", "movies", "blocked",
                                 "hold", "history"])
def test_every_tab_shows_the_friendly_screen(server, tab):
    code, body = get(server, "/?tab=%s" % tab)
    assert code == 200
    assert "config-error" in body
    assert "config/config.json not found" in body
    assert "config.example.json" in body
    assert "build-footer" in body


GOOD = {"sonarr_url": "http://s", "sonarr_api_key": "k",
        "tautulli_url": "http://t", "tautulli_api_key": "k",
        "watcher": "first", "hold_days": 7}


def _rewrite(path, cfg_or_text, bump):
    text = (cfg_or_text if isinstance(cfg_or_text, str)
            else json.dumps(cfg_or_text))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    import os
    st = os.stat(path)
    os.utime(path, (st.st_atime, st.st_mtime + bump))


def test_config_edit_is_picked_up_on_the_next_load(tmp_path):
    """GUI-14: no restart needed after editing config.json."""
    store, path = _store(tmp_path, json.dumps(GOOD))
    assert store.ensure_libraries()["watcher"] == "first"
    assert store.lib.watcher == "first"
    _rewrite(path, dict(GOOD, watcher="second", hold_days=3), bump=5)
    cfg = store.ensure_libraries()
    assert cfg["watcher"] == "second" and cfg["hold_days"] == 3
    assert store.lib.watcher == "second"


def test_unchanged_config_is_not_reloaded(tmp_path):
    store, _ = _store(tmp_path, json.dumps(GOOD))
    store.ensure_libraries()
    lib = store.lib
    store.ensure_libraries()
    assert store.lib is lib


def test_a_broken_edit_shows_the_config_screen_then_recovers(tmp_path):
    store, path = _store(tmp_path, json.dumps(GOOD))
    store.ensure_libraries()
    _rewrite(path, "{not json", bump=5)
    with pytest.raises(data.ConfigError):
        store.ensure_libraries()
    _rewrite(path, dict(GOOD, watcher="third"), bump=10)
    assert store.ensure_libraries()["watcher"] == "third"


def test_injected_config_is_never_reloaded(tmp_path):
    store = data.Data(cfg=dict(GOOD), lib=object(), movie_lib=None,
                      config_path=str(tmp_path / "missing.json"))
    assert store.ensure_libraries()["watcher"] == "first"
