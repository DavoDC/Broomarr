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
