"""WS-011, WS-016, WS-052: the tray shows the one health verdict and can
stop ONLY the dashboard. No real icon is created here."""
import os

import pytest

from gui import hot_reload, tray


def test_requested_only_for_the_live_port_and_not_when_opted_out():
    assert tray.requested(8765, live_port=8765, env={}) is True
    assert tray.requested(8765, live_port=8765, env={tray.NO_TRAY_ENV: "1"}) is False
    assert tray.requested(0, live_port=8765, env={}) is False
    assert tray.requested(9999, live_port=8765, env={}) is False


def test_status_text_names_the_state_and_first_reason():
    assert tray.status_text(None) == tray.NOT_ANSWERING
    ok = {"health": {"state": "ok", "reasons": []}}
    assert tray.status_text(ok) == "OK: nothing needs you"
    att = {"health": {"state": "attention", "reasons": ["Not scanned", "x"]}}
    assert tray.status_text(att) == "Attention: Not scanned"
    bad = {"health": {"state": "problem", "reasons": ["Sonarr is down"]}}
    assert tray.status_text(bad) == "Problem: Sonarr is down"
    assert tray.status_text({}) == tray.NOT_ANSWERING


def test_state_of_unknown_status_is_problem():
    assert tray.state_of(None) == "problem"
    assert tray.state_of({"health": {"state": "attention"}}) == "attention"


def test_menu_has_no_delete_or_reclaim_item():
    labels = tray.menu_labels(None)
    assert tray.STOP_LABEL in labels and tray.RELOAD_LABEL in labels
    for label in labels:
        assert not any(w in label.lower()
                       for w in ("delete", "remove", "reclaim", "execute"))


def test_stop_dashboard_calls_only_the_injected_stop():
    calls = []
    tray.stop_dashboard(lambda: calls.append("stop"))
    assert calls == ["stop"]


def test_request_reload_touches_the_trigger(tmp_path):
    path = str(tmp_path / "data" / "reload.trigger")
    tray.request_reload(path)
    assert os.path.exists(path)


def test_fetch_status_none_when_nothing_listens():
    assert tray.fetch_status(1, timeout=0.2) is None


def test_start_skips_without_pystray(monkeypatch):
    monkeypatch.setattr(tray, "_load_backend", lambda: None)
    logs = []
    assert tray.start(8765, on_stop=lambda: None, log=logs.append) is False
    assert "pystray" in logs[0]


def test_start_skips_when_a_tray_already_runs(monkeypatch):
    monkeypatch.setattr(tray, "_load_backend", lambda: ("p", "I", "D"))
    monkeypatch.setattr(tray, "_acquire_mutex", lambda name: False)
    logs = []
    assert tray.start(8765, on_stop=lambda: None, log=logs.append) is False
    assert "already running" in logs[0]


def test_icons_render_for_each_state():
    backend = tray._load_backend()
    if backend is None:
        pytest.skip("pystray/Pillow not installed")
    for state in ("ok", "attention", "problem"):
        assert tray.render_icon(backend, state, 32).size == (32, 32)


def test_pre_exec_hooks_run_before_a_hot_reload_restart(monkeypatch):
    ran = []
    hot_reload.add_pre_exec_hook(lambda: ran.append(1))
    monkeypatch.setattr(hot_reload.os, "execv", lambda *a: ran.append("exec"))
    hot_reload._restart()
    assert ran[-2:] == [1, "exec"]
    hot_reload._PRE_EXEC_HOOKS.clear()


def test_tray_is_never_started_by_demo():
    import inspect
    from gui import main
    assert "tray" not in inspect.getsource(main.run_demo)
