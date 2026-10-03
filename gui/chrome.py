"""Page furniture shared by every page: the build footer. No safety logic."""
import buildinfo
from nicegui import ui

DEMO = False


def set_demo(value):
    global DEMO
    DEMO = bool(value)


def footer_text():
    return buildinfo.format_line(buildinfo.describe(), demo=DEMO)


def render_footer():
    """Fixed bottom strip: repo, short sha, commit date, DEMO when relevant."""
    ui.label(footer_text()).props("data-testid=build-footer").style(
        "position:fixed;bottom:0;right:0;padding:2px 10px;font-size:11px;"
        "color:var(--text-tertiary);background:var(--bg-sidebar);border-top-left-radius:6px;"
        "z-index:1000;")


# What the browser can say about its own view, sent with every note.
UI_SNAPSHOT_JS = (
    "return {url: location.pathname + location.search + location.hash,"
    " title: document.title,"
    " viewport: [window.innerWidth, window.innerHeight],"
    " row_count: document.querySelectorAll('[data-testid^=\"row-\"]').length,"
    " row_ids: Array.from(document.querySelectorAll('[data-testid^=\"row-\"]'))"
    ".slice(0, 100).map(function (e) { return e.getAttribute('data-testid'); }),"
    " active_tab: window.__debug ? window.__debug.active_tab : null};")


def render_feedback(current_tab, submit):
    """A small 'feedback' control on every page. Sending appends the note,
    the tab and a state snapshot to the gitignored feedback file (see
    gui/feedback.py). `submit(tab, text, ui_state)` raises ValueError for
    an empty note."""
    with ui.dialog() as dialog, ui.card().style(
            "min-width:340px;background:var(--bg-card);"):
        ui.label("feedback").classes("font-bold")
        ui.label("Saved with the tab you are on and what the page shows."
                 ).style("color:var(--text-secondary);font-size:12px;")
        text = ui.textarea(placeholder="What looks wrong or could be better?"
                           ).props("autogrow outlined "
                                   "data-testid=feedback-text").classes("w-full")

        async def send():
            try:
                ui_state = await ui.run_javascript(UI_SNAPSHOT_JS)
            except Exception:
                ui_state = None
            try:
                submit(current_tab(), text.value, ui_state)
            except ValueError:
                ui.notify("Write something first.", type="warning")
                return
            text.set_value("")
            dialog.close()
            ui.notify("Feedback saved.", type="positive")

        with ui.row().classes("w-full justify-end"):
            ui.button("cancel", on_click=dialog.close).props("flat dense")
            ui.button("send", on_click=send).props(
                "dense data-testid=feedback-send")
    ui.button("feedback", on_click=dialog.open).props(
        "flat dense size=sm icon=rate_review data-testid=feedback-open"
    ).style("position:fixed;bottom:24px;right:0;z-index:1000;"
            "color:var(--text-tertiary);background:var(--bg-sidebar);"
            "border-top-left-radius:6px;border-bottom-left-radius:6px;")
