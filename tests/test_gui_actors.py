"""Every action has an owner: who is asking, and what Broomarr records."""
import json

import pytest

from gui import actors, auth, config, data, view

LOCAL = {"host": "127.0.0.1:8585"}
SERVED = {"host": "box.example.ts.net", "x-forwarded-for": "100.64.0.2",
          "tailscale-user-login": "sam@example.com",
          "tailscale-user-name": "Sam"}


def test_a_direct_visit_on_this_computer_is_local():
    assert actors.identity(LOCAL, "127.0.0.1") == "local"


def test_a_tailscale_visitor_is_named_by_their_account():
    assert actors.identity(SERVED, "100.64.0.2") == "Sam"


def test_an_encoded_name_is_decoded_and_the_login_is_the_fallback():
    encoded = dict(SERVED, **{"tailscale-user-name": "=?utf-8?q?Zo=C3=AB?="})
    assert actors.identity(encoded, "127.0.0.1") == "Zo\u00eb"
    nameless = dict(SERVED, **{"tailscale-user-name": ""})
    assert actors.identity(nameless, "127.0.0.1") == "sam@example.com"


@pytest.mark.parametrize("headers, client", [
    ({"host": "box.example.ts.net", "x-forwarded-for": "100.64.0.2"},
     "127.0.0.1"),
    ({"host": "box.example.ts.net"}, "127.0.0.1"),
    ({"host": "localhost:8585"}, "192.168.1.9"),
])
def test_a_visitor_with_no_name_is_nobody(headers, client):
    assert actors.identity(headers, client) is None


def test_identity_headers_are_ignored_off_loopback():
    assert actors.identity(SERVED, "100.64.0.2", trust_headers=False) is None


TAGGED = {"host": "box.example.ts.net", "x-forwarded-for": "100.64.0.9"}
PEOPLE = {"sam@example.com": "Sammy", "100.64.0.9": "Robin"}


def test_listed_people_get_their_configured_name():
    assert actors.identity(SERVED, "127.0.0.1", people=PEOPLE) == "Sammy"
    # a tagged device sends no login, so serve's forwarded address names it
    assert actors.identity(TAGGED, "127.0.0.1", people=PEOPLE) == "Robin"


@pytest.mark.parametrize("headers, client, trusted", [
    (dict(SERVED, **{"tailscale-user-login": "eve@example.com"}),
     "127.0.0.1", True),
    (dict(TAGGED, **{"x-forwarded-for": "100.64.0.8"}), "127.0.0.1", True),
    (dict(TAGGED, **{"x-forwarded-for": "100.64.0.9, 100.64.0.8"}),
     "127.0.0.1", True),
    (TAGGED, "127.0.0.1", False),
    # a login is never overridden by the address it came from
    (dict(TAGGED, **{"tailscale-user-login": "eve@example.com"}),
     "127.0.0.1", True),
])
def test_anyone_not_listed_is_nobody(headers, client, trusted):
    assert actors.identity(headers, client, trusted, PEOPLE) is None


def test_an_empty_list_lets_no_visitor_act():
    assert actors.identity(SERVED, "127.0.0.1", people={}) is None


def test_the_page_uses_the_configured_list(monkeypatch):
    class Client:
        host = "127.0.0.1"

    class Request:
        headers = TAGGED
        client = Client()

    context = type("C", (), {"client": type("P", (), {"request": Request()})})
    monkeypatch.setattr(auth.ui, "context", context, raising=False)
    monkeypatch.setattr(auth, "_load_cfg",
                        lambda: {"tailnet_people": PEOPLE})
    assert auth.is_admin() is True
    assert auth.username_for_record() == "Robin"


def test_an_unnamed_visitor_cannot_act(monkeypatch):
    monkeypatch.setattr(auth, "is_enabled", lambda cfg=None: False)
    monkeypatch.setattr(auth, "_visitor", lambda: None)
    assert auth.is_admin() is False
    assert auth.username_for_record() == "unknown"
    monkeypatch.setattr(auth, "_visitor", lambda: "Sam")
    assert auth.is_admin() is True
    assert auth.username_for_record() == "Sam"


def test_the_log_names_who_protected_and_who_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", str(tmp_path))
    actors.log("protect", "tv", 7, "Show", "Sam")
    assert actors.protected_by(actors.read(), "tv", 7, "Show") == "Sam"
    assert actors.protected_by(actors.read(), "movie", 7, "Show") is None
    actors.log("unprotect", "tv", 7, "Show", "local")
    events = actors.unprotected(actors.read())
    assert [(e["title"], e["by"]) for e in events] == [("Show", "local")]


def test_a_broken_log_line_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", str(tmp_path))
    actors.log("protect", "tv", 7, "Show", "Sam")
    with open(actors.path(), "a", encoding="utf-8") as fh:
        fh.write("{half\n[1]\n")
    assert len(actors.read()) == 1


def test_local_shows_the_configured_name():
    assert actors.shown("local", "Alex") == "Alex"
    assert actors.shown("local", None) == "local"
    assert actors.shown("Sam", "Alex") == "Sam"
    assert actors.shown(None, "Alex") is None


def test_an_aborted_run_still_stamps_what_it_removed(tmp_path, monkeypatch):
    path = tmp_path / "history.json"
    path.write_text(json.dumps([{"item_id": "old", "removed_at": 10},
                                {"item_id": "new", "removed_at": 200}]))
    monkeypatch.setattr(config, "HISTORY_PATH", str(path))
    data.Data().record_removal_actor(None, "Sam", since=100)
    old, new = json.loads(path.read_text())
    assert "removed_by" not in old
    assert new["removed_by"] == "Sam"
    assert ("Removed by", "Sam") in view.history_detail(new)[0]
