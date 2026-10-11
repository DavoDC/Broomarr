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


def base_css():
    """The page-wide stylesheet, built only from tokens. Focus is always
    visible, motion is switched off for anyone who asks for less of it, and
    the dashboard's grid and tone classes live here so call sites carry no
    colour of their own."""
    return (
        "body,.q-btn,.q-field{font-family:Roboto,'Open Sans',system-ui,"
        "'Segoe UI',sans-serif;font-size:13px;}"
        "body.body--dark,.q-page,.q-layout{background:var(--bg-page) !important;}"
        "*:focus-visible{outline:2px solid var(--accent) !important;"
        "outline-offset:2px;}"
        ".bm-content{min-width:0;}"
        ".bm-section{font-size:15px;font-weight:600;color:var(--text-soft);"
        "margin:0;}"
        ".bm-headline{font-size:21px;font-weight:600;line-height:1.3;"
        "padding:4px 0 4px 14px;border-left:4px solid var(--text-secondary);"
        "max-width:46em;}"
        ".bm-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));"
        "gap:8px;width:100%;}"
        ".bm-tile{background:var(--bg-card);border:1px solid var(--border-card);"
        "border-radius:3px;padding:10px 14px;min-width:0;gap:0;}"
        ".bm-num{font-size:28px;font-weight:700;line-height:1.15;"
        "font-variant-numeric:tabular-nums;}"
        ".bm-cap{color:var(--text-secondary);font-size:12px;}"
        ".bm-dot{display:inline-block;width:10px;height:10px;"
        "border-radius:50%;box-sizing:border-box;flex:none;}"
        ".bm-dot.is-idle{background:transparent;border:2px solid var(--slate);}"
        ".bm-track{height:6px;border-radius:3px;background:var(--border-card);"
        "overflow:hidden;width:100%;}"
        ".bm-fill{height:100%;background:var(--amber);}"
        ".bm-fill.is-due{background:var(--safe);}"
        ".bm-link{cursor:pointer;}"
        "@media (max-width:768px){"
        ".bm-shell{flex-wrap:wrap !important;}"
        ".bm-side{width:100% !important;min-height:0 !important;"
        "flex-direction:row !important;flex-wrap:wrap !important;"
        "align-items:center !important;padding:8px !important;}"
        ".bm-side .q-btn{width:auto !important;}"
        ".bm-side-status,.bm-group{display:none !important;}"
        ".bm-content{padding:8px !important;}"
        ".bm-grid{grid-template-columns:repeat(2,minmax(0,1fr));}"
        ".bm-headline{font-size:18px;}"
        ".bm-hold-row .bm-track{flex:1 1 100% !important;order:3;}"
        ".bm-hold-row{gap:6px 12px !important;}}"
        "@media (prefers-reduced-motion: reduce){"
        "*,*::before,*::after{transition:none !important;"
        "animation:none !important;scroll-behavior:auto !important;}}"
    )


_ERROR_JS = (
    "(function(){function show(msg){"
    "console.error('[app-error] '+msg);"
    "var b=document.getElementById('error-banner');"
    "if(!b)return;b.textContent='Something went wrong in this page: '+msg;"
    "b.hidden=false;}"
    "function ensure(){if(document.getElementById('error-banner'))return;"
    "var b=document.createElement('div');b.id='error-banner';"
    "b.setAttribute('role','alert');b.hidden=true;"
    "b.setAttribute('data-testid','error-banner');"
    "document.body.insertBefore(b,document.body.firstChild);}"
    "if(document.body)ensure();"
    "else document.addEventListener('DOMContentLoaded',ensure);"
    "window.onerror=function(m,s,l){show(m+(s?' ('+s+':'+l+')':''));};"
    "window.addEventListener('unhandledrejection',function(e){"
    "show(String(e.reason&&e.reason.message||e.reason));});})();"
)


def error_handler_html():
    """Head markup: a global error and unhandled-rejection handler that logs
    `[app-error] <message>` to the console and reveals a red banner. The
    banner element always exists (hidden) so a capture can tell a page that
    loaded cleanly from one that never ran."""
    return ("<style>#error-banner{position:fixed;top:0;left:0;right:0;"
            "z-index:2000;padding:8px 16px;background:var(--bg-error);"
            "color:var(--text-soft);border-bottom:2px solid var(--red);"
            "font-weight:600;}#error-banner[hidden]{display:none;}</style>"
            "<script>%s</script>" % _ERROR_JS)
