"""The Watched and Unwatched toggle rebuilds the tab from inside the button
that was clicked. build_active_tab clears the tab container, which deletes
that button's row, so the rebuild must not look up the client through the
deleted slot. These tests press the real toggle in a NiceGUI user simulation
and check that the list body is still there afterwards.
"""
import asyncio

import pytest

pytest.importorskip("nicegui")

from nicegui import ui  # noqa: E402
from nicegui.testing import user_simulation  # noqa: E402

from gui import main  # noqa: E402


def _press_unwatched(monkeypatch):
    """Build a review tab with the real toggle, press Unwatched, and return
    (labels left on the page, the view the client now holds)."""
    clients = []

    def builder(container):
        # As _build_review does: the view is read before the container is
        # entered, so the lookup runs in the slot of the button just clicked.
        which = main._review_view()
        with container:
            main._view_toggle("tv", 1, 1, which)
            ui.label("LIST BODY")

    monkeypatch.setattr(main, "BUILDERS", {"tv": builder})
    monkeypatch.setattr(main, "REVIEW_KEYS", [])

    def root():
        client = ui.context.client
        clients.append(client.id)
        with ui.column() as content:
            pass
        main.tab_state_for(client.id).update(
            container=content, key="tv", view="watched", page=client)
        main.build_active_tab(client.id)

    async def scenario():
        async with user_simulation(root) as user:
            await user.open("/")
            user.find(content="Unwatched").click()
            await asyncio.sleep(0)
            labels = [el.text for el in user.find(ui.label).elements]
            return labels, main.tab_state_for(clients[0])["view"]

    try:
        return asyncio.run(scenario())
    finally:
        for client_id in clients:
            main.forget_client(client_id)


def test_pressing_unwatched_keeps_the_list_body(monkeypatch):
    labels, view_after = _press_unwatched(monkeypatch)
    assert view_after == "unwatched", "the click never reached _pick_view"
    assert "LIST BODY" in labels
