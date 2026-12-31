"""GUI-11: the active tab must be per browser client, not a module global.

A live two-browser check needs a real NiceGUI client pair, which a pure
unit test cannot create. So the state lives behind a small helper keyed by
client id (gui.main.tab_state_for / build_active_tab(client_id)) and these
tests drive that helper directly with two ids: a rebuild for client A must
clear and fill only A's container.
"""
import contextlib

import pytest

pytest.importorskip("nicegui")

from gui import main  # noqa: E402


class FakeContainer:
    def __init__(self):
        self.cleared = 0
        self.built = []

    def clear(self):
        self.cleared += 1


@pytest.fixture
def builders(monkeypatch):
    calls = []

    def make(name):
        def build(container):
            container.built.append(name)
            calls.append(name)
        return build

    monkeypatch.setattr(main, "BUILDERS",
                        {"dashboard": make("dashboard"), "hold": make("hold")})
    yield calls
    main.forget_client("A")
    main.forget_client("B")


class FakePage:
    """Stands in for a client: a page root is entered with `with page.layout`."""
    layout = contextlib.nullcontext()


def test_rebuild_in_client_a_leaves_client_b_untouched(builders):
    a, b = FakeContainer(), FakeContainer()
    main.tab_state_for("A").update(container=a, key="hold", page=FakePage())
    main.tab_state_for("B").update(container=b, key="dashboard",
                                   page=FakePage())

    main.build_active_tab("A")

    assert a.cleared == 1 and a.built == ["hold"]
    assert b.cleared == 0 and b.built == []


def test_clients_have_independent_keys(builders):
    main.tab_state_for("A")["key"] = "hold"
    main.tab_state_for("B")["key"] = "dashboard"
    assert main.tab_state_for("A")["key"] == "hold"
    assert main.tab_state_for("B")["key"] == "dashboard"


def test_forget_client_drops_state(builders):
    main.tab_state_for("A")["key"] = "hold"
    main.forget_client("A")
    assert main.tab_state_for("A")["key"] is None


def test_build_with_no_container_is_a_noop(builders):
    main.build_active_tab("A")
    assert builders == []


def test_no_module_level_active_container():
    assert not hasattr(main, "_active_container")


def test_rebuild_refreshes_the_nav_count(builders):
    """The sidebar Hold Queue (N) must follow every queue change, not just
    page loads: each rebuild calls the client's registered nav refresher."""
    seen = []
    state = main.tab_state_for("A")
    state.update(container=FakeContainer(), key="hold", page=FakePage(),
                 refresh_nav=lambda: seen.append(1))
    main.build_active_tab("A")
    assert seen == [1]
