"""GUI-3: /status.json payload and its auth behaviour."""
import json

import pytest

pytest.importorskip("nicegui")

from gui import auth, config, demo, main, status  # noqa: E402


@pytest.fixture
def seeded(tmp_path):
    old = config.STATE_DIR
    store, _ = demo.build(str(tmp_path))
    yield store
    config.set_state_dir(old)


def test_payload_shape(seeded):
    payload = status.build_status(seeded, list(main.TAB_LABELS), demo=True,
                                  sha="abc1234")
    assert payload["tabs"] == list(main.TAB_LABELS)
    assert payload["demo"] is True
    assert payload["build_sha"] == "abc1234"
    assert set(payload["counts"]) == set(main.TAB_LABELS)
    assert "hold" not in payload["counts"]
    assert payload["counts"]["history"] >= 1
    assert payload["counts"]["tv"] > 0
    assert payload["last_scan"] is not None
    json.dumps(payload)


def test_status_not_exempt_from_login_middleware():
    assert not auth._is_nicegui_internal("/status.json")


def test_handler_refuses_anonymous_when_auth_enabled(seeded, monkeypatch):
    monkeypatch.setattr(auth, "is_enabled", lambda cfg=None: True)
    monkeypatch.setattr(auth, "current_user", lambda: None)
    resp = main.status_json()
    assert resp.status_code == 401


def test_handler_serves_logged_in_user(seeded, monkeypatch):
    monkeypatch.setattr(main, "STORE", seeded)
    monkeypatch.setattr(auth, "is_enabled", lambda cfg=None: True)
    monkeypatch.setattr(auth, "current_user",
                        lambda: {"name": "x", "role": "viewer"})
    resp = main.status_json()
    assert resp.status_code == 200
    assert json.loads(resp.body)["tabs"]


def test_handler_open_when_auth_off(seeded, monkeypatch):
    monkeypatch.setattr(main, "STORE", seeded)
    monkeypatch.setattr(auth, "is_enabled", lambda cfg=None: False)
    assert main.status_json().status_code == 200
