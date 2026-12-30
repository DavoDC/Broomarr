"""Select mode on TV Shows and Movies: tick posters, one combined confirm,
one result popup. Display only; data.remove_many() and reclaim.py decide what
is deleted."""
from __future__ import annotations

from nicegui import ui

from gui import view


def _row(title, lines, size=None, untick=None):
    """One title in the combined confirm or the result popup."""
    with ui.element("div").classes("bm-pick"):
        if untick:
            ui.button("Untick", on_click=untick).props("flat no-caps").style(
                "font-size:15px;")
        with ui.column().style("flex:1;min-width:0;gap:0;"):
            ui.label(title).style(
                "font-size:17px;font-weight:600;overflow-wrap:anywhere;")
            for line in lines:
                ui.label(line).style(
                    "font-size:15px;color:var(--text-secondary);")
        if size:
            ui.label(size).style("font-size:17px;white-space:nowrap;")


def _heading(text):
    ui.label(text).classes("font-bold").style("font-size:24px;")


class Picker:
    """The ticked titles of one list. `redraw` repaints the posters;
    `remove` and `keep` run the chosen operation on a list of items."""

    def __init__(self, kind, noun, popup, body, cfg, redraw, remove, keep):
        self.kind, self.noun = kind, noun
        self.popup, self.body = popup, body
        self.cfg, self.redraw = cfg, redraw
        self.remove, self.keep = remove, keep
        self.active = False
        self.picked = {}  # id -> item, including ones a search hides
        self.button = None
        self.bar = None
        self.anchor = None  # the last tile clicked without Shift

    def start_button(self):
        self.button = ui.button("Select", on_click=self.toggle_mode).props(
            "outline no-caps data-testid=select-%s" % self.kind)

    def make_bar(self):
        self.bar = ui.element("div").classes("bm-bar").props(
            "data-testid=select-bar")
        self.bar.set_visibility(False)

    def toggle_mode(self):
        self.active = not self.active
        self.picked.clear()
        self.anchor = None
        self.button.set_text("Done selecting" if self.active else "Select")
        self.redraw()

    def toggle(self, item, order=(), shift=False):
        """Flip one tick. With Shift, tick everything from the last plain
        click to here in `order`, the posters as they read on screen."""
        ids = [i["id"] for i in order]
        if shift and self.anchor in ids and item["id"] in ids:
            a, b = sorted((ids.index(self.anchor), ids.index(item["id"])))
            self.picked.update((i["id"], i) for i in order[a:b + 1])
        else:
            if self.picked.pop(item["id"], None) is None:
                self.picked[item["id"]] = item
            self.anchor = item["id"]
        self.redraw()

    def state(self, item):
        """None outside Select mode, else whether the item is ticked."""
        return item["id"] in self.picked if self.active else None

    def refresh(self, listed):
        """Forget ticks for titles that left the list, then repaint the bar."""
        here = {i["id"] for i in listed}
        for gone in [k for k in self.picked if k not in here]:
            del self.picked[gone]
        if self.bar is None:
            return
        self.bar.clear()
        self.bar.set_visibility(self.active)
        if not self.active:
            return
        items = list(self.picked.values())
        over = view.selection_limit(items, self.cfg())
        with self.bar:
            ui.label(view.selection_words(items)
                     + (" \u00b7 " + over if over else "")).style(
                "font-size:17px;font-weight:600;")
            keep = ui.button("Protect selected",
                             on_click=lambda: self.keep(items)).props(
                "outline no-caps data-testid=keep-selected")
            review = ui.button("Review removal", on_click=self.review).props(
                "unelevated no-caps data-testid=review-removal")
            keep.set_enabled(bool(items))
            review.set_enabled(bool(items) and not over)

    def review(self):
        """The one confirm step for every ticked title."""
        self.body.clear()
        items = sorted(self.picked.values(), key=lambda i: -i["size_gb"])
        if not items or view.selection_limit(items, self.cfg()):
            self.popup.close()
            return

        async def confirm():
            self.popup.close()
            await self.remove(items)

        with self.body:
            _heading("Remove %s \u00b7 %.1f GB" % (
                view.plural(len(items), self.noun),
                sum(i["size_gb"] for i in items)))
            for item in items:
                lines = ["%s: %s" % fact
                         for fact in view.evidence_facts(self.kind, item)
                         if fact[0] in ("Last watched", "Episodes")]
                note = (view.specials_note(item)
                        if self.kind == "tv" else None)
                if note:
                    lines.append(note)
                _row(item["title"], lines, "%.1f GB" % item["size_gb"],
                     lambda _=None, i=item: self._untick(i))
            ui.label("Each title is checked again first. Any no longer safe "
                     "is skipped and listed.").style(
                "font-size:15px;color:var(--text-secondary);")
            with ui.element("div").classes("bm-popup-foot"):
                ui.button("Remove and delete %d from disk" % len(items),
                          on_click=confirm).props(
                    "unelevated no-caps color=negative "
                    "data-testid=batch-remove").style("font-size:17px;")
                ui.button("Cancel", on_click=self.popup.close).props(
                    "flat no-caps data-testid=batch-cancel").style(
                    "font-size:17px;")
        self.body.parent_slot.parent.classes("bm-batch")
        self.popup.open()

    def _untick(self, item):
        self.toggle(item)
        self.review()

    def result(self, out):
        """Removed, skipped and not removed, each title with its reason."""
        self.body.clear()
        total = sum(len(v) for v in out.values())
        with self.body:
            _heading("Removed %d of %d" % (len(out["removed"]), total))
            for title, disk in out["removed"]:
                words = view.DISK_WORDS.get(disk, view.DISK_WORDS["unknown"])
                _row(title, ["Removed: %s" % words[1]])
            for label, key in (("Skipped", "skipped"),
                               ("Not removed", "not_removed")):
                for title, why in out[key]:
                    _row(title, ["%s: %s" % (label, why)])
            with ui.element("div").classes("bm-popup-foot"):
                ui.button("Close", on_click=self.popup.close).props(
                    "flat no-caps data-testid=batch-close").style(
                    "font-size:17px;")
        self.popup.open()
