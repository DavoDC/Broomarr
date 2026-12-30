"""Page furniture shared by every page: the build footer. No safety logic."""
import contextlib

import buildinfo
from nicegui import ui

DEMO = False


def set_demo(value):
    global DEMO
    DEMO = bool(value)


def footer_text():
    return buildinfo.footer_stamp(buildinfo.describe(), demo=DEMO)


def render_footer():
    """Fixed strip at the foot of the sidebar, bottom left: short sha and commit
    time (the day too when not today), DEMO when relevant. No app name."""
    ui.label(footer_text()).classes("bm-footer").props(
        "data-testid=build-footer").style(
        "position:fixed;bottom:0;left:0;width:240px;box-sizing:border-box;"
        "padding:2px 10px;font-size:14px;"
        "color:var(--text-tertiary);background:var(--bg-sidebar);border-top-right-radius:6px;"
        "z-index:1000;")


@contextlib.contextmanager
def on_page(client):
    """Enter the page root, which lives as long as the browser tab. UI work
    after an await goes here, never into the slot of a button or row that a
    re-render during the await may already have deleted."""
    with client.layout:
        yield


def tip_button(label, tip, tip_props="", **kwargs):
    """A button with its tooltip. The tip says in plain words what a press
    does. Every GUI button is built here, so none can ship without one."""
    button = ui.button(label, **kwargs)
    with button:
        ui.tooltip(tip).props("delay=400 " + tip_props)
    return button


def tip_link(target, tip, **kwargs):
    """A link with its tooltip, built the same way as tip_button."""
    link = ui.link(target=target, **kwargs)
    with link:
        ui.tooltip(tip).props("delay=400")
    return link


def base_css():
    """The page-wide stylesheet, built only from tokens. Focus is always
    visible, motion is switched off for anyone who asks for less of it, and
    the dashboard's grid and tone classes live here so call sites carry no
    colour of their own."""
    return (
        "html{color-scheme:dark;scrollbar-color:var(--border-card) "
        "var(--bg-page);}"
        ".nicegui-content{padding:0 !important;gap:0 !important;}"
        "body,.q-btn,.q-field{font-family:Roboto,'Open Sans',system-ui,"
        "'Segoe UI',sans-serif;font-size:15px;}"
        "body.body--dark,.q-page,.q-layout{background:var(--bg-page) !important;}"
        "*:focus-visible{outline:2px solid var(--accent) !important;"
        "outline-offset:2px;}"
        ".q-tooltip{font-size:15px !important;max-width:380px;line-height:1.35;}"
        ".bm-content{min-width:0;overflow-wrap:anywhere;}"
        ".bm-section{font-size:17px;font-weight:600;color:var(--text-soft);"
        "margin:0;}"
        ".bm-headline{font-size:24px;font-weight:600;line-height:1.3;"
        "padding:4px 0 4px 14px;border-left:4px solid var(--text-secondary);"
        "max-width:46em;}"
        ".bm-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));"
        "gap:8px;width:100%;}"
        ".bm-tile{background:var(--bg-card);border:1px solid var(--border-card);"
        "border-radius:3px;padding:10px 14px;min-width:0;gap:0;}"
        ".bm-num{font-size:40px;font-weight:700;line-height:1.15;"
        "font-variant-numeric:tabular-nums;}"
        ".bm-cap{color:var(--text-secondary);font-size:14px;}"
        ".bm-title-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;}"
        ".bm-chips{display:flex;flex-wrap:wrap;gap:8px;}"
        ".bm-chip{color:var(--on-accent);font-size:14px;font-weight:600;padding:2px 10px;border-radius:10px;white-space:nowrap;}"
        "@media (min-width:800px){.bm-nowrap{white-space:nowrap;}}"
        ".bm-dash{width:100%;max-width:1200px;gap:12px;}"
        ".bm-total{font-size:64px;font-weight:700;line-height:1.1;"
        "color:var(--accent);font-variant-numeric:tabular-nums;}"
        ".bm-media{display:grid;width:100%;gap:12px;"
        "grid-template-columns:repeat(auto-fit,minmax(260px,1fr));}"
        ".bm-dot{display:inline-block;width:10px;height:10px;"
        "border-radius:50%;box-sizing:border-box;flex:none;}"
        ".bm-dot.is-idle{background:transparent;border:2px solid var(--slate);}"
        ".bm-track{height:6px;border-radius:3px;background:var(--border-card);"
        "overflow:hidden;width:100%;}"
        ".bm-fill{height:100%;background:var(--amber);}"
        ".bm-fill.is-due{background:var(--safe);}"
        ".bm-link{cursor:pointer;}"
        ".bm-sr-only{position:absolute !important;width:1px;height:1px;"
        "overflow:hidden;clip-path:inset(50%);white-space:nowrap;}"
        ".bm-posters{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));"
        "gap:12px;width:100%;}"
        "@media (max-width:768px){"
        ".bm-posters{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));}}"
        ".bm-link{display:inline-flex;align-items:center;gap:6px;"
        "padding:2px 10px;border:1px solid var(--border-card);border-radius:3px;"
        "font-size:15px;text-decoration:none;white-space:nowrap;}"
        ".bm-fact-v{white-space:nowrap;}"
        ".bm-poster{position:relative;cursor:pointer;min-width:0;overflow:hidden;"
        "background:var(--bg-card);border:1px solid var(--border-card);border-radius:3px;}"
        ".bm-popup-foot{position:sticky;bottom:-16px;background:var(--q-dark);"
        "padding:8px 0 16px;margin-bottom:-16px;gap:8px;z-index:1;width:100%;"
        "display:flex;flex-wrap:wrap;justify-content:flex-start;"
        "border-top:1px solid var(--border-card);}"
        ".bm-popup.bm-popup{max-width:1080px !important;width:100%;}"
        ".bm-detail{display:grid;grid-template-columns:220px max-content "
        "minmax(0,1fr);gap:20px;width:100%;align-items:start;}"
        ".bm-detail-poster{width:100%;aspect-ratio:2/3;object-fit:cover;"
        "border-radius:3px;background:var(--bg-page);}"
        "@media (max-width:768px){.bm-popup.bm-popup{max-width:100vw !important;"
        "width:100vw !important;height:100vh !important;margin:0 !important;"
        "border-radius:0 !important;}"
        ".bm-detail{grid-template-columns:minmax(0,1fr);}"
        ".bm-detail-poster{width:140px;justify-self:center;}"
        ".bm-fact-k{flex-basis:100px !important;font-size:15px !important;}"
        ".bm-fact-v{font-size:15px !important;}}"
        ".bm-selecting .bm-poster::after{content:'';position:absolute;top:8px;"
        "left:8px;width:26px;height:26px;box-sizing:border-box;"
        "border-radius:4px;border:2px solid var(--q-primary);"
        "background:var(--bg-page);text-align:center;line-height:22px;"
        "font-size:18px;color:white;}"
        ".bm-selecting .bm-poster.bm-on{outline:3px solid var(--q-primary);"
        "outline-offset:-3px;}"
        ".bm-selecting .bm-poster.bm-on::after{content:'\\2713';"
        "background:var(--q-primary);}"
        ".bm-tools{position:sticky;top:0;z-index:2;background:var(--bg-page);"
        "padding:4px 0;}"
        # Its own line under Search, only as wide as what it holds.
        ".bm-tools>.bm-bar{flex:0 0 100%;}"
        ".bm-strip{display:inline-flex;flex-wrap:wrap;gap:12px;"
        "align-items:center;padding:8px 8px 8px 16px;background:var(--bg-card);"
        "border:1px solid var(--accent);border-radius:6px;}"
        ".bm-size{color:var(--accent);}"
        ".bm-protect.q-btn{color:var(--safe);}"
        ".bm-review.q-btn{background:var(--amber);color:var(--on-accent);}"
        ".bm-selecting .bm-poster{user-select:none;}"
        "@media (min-width:769px){"
        ".bm-popup.bm-popup.bm-batch{max-width:640px !important;}}"
        ".bm-pick{display:flex;gap:12px;align-items:center;width:100%;"
        "padding:8px 0;border-bottom:1px solid var(--border-card);}"
        ".bm-card{display:flex;flex-direction:column;min-width:0;}"
        ".bm-card>.bm-poster{flex:1 0 auto;}"
        ".bm-side{flex:0 0 240px;box-sizing:border-box;min-width:0;}"
        ".bm-side .q-btn__content .q-icon{font-size:20px;}"
        ".bm-scan .q-btn__content{flex-wrap:nowrap;gap:12px;white-space:nowrap;"
        "justify-content:flex-start;}"
        "@media (max-width:768px){"
        ".bm-shell{flex-wrap:wrap !important;}"
        ".bm-side{flex:0 0 100% !important;width:100% !important;min-height:0 !important;"
        "flex-direction:row !important;flex-wrap:wrap !important;"
        "align-items:center !important;padding:8px !important;}"
        ".bm-side .q-btn{width:auto !important;margin:0 !important;"
        "height:auto !important;font-size:15px !important;}"
        ".bm-side .bm-scan{min-width:150px !important;}"
        ".bm-group{display:none !important;}"
        ".bm-content{padding:8px !important;}"
        ".bm-grid{grid-template-columns:repeat(2,minmax(0,1fr));}"
        ".bm-headline{font-size:18px;}"
        ".bm-hold-row .bm-track{flex:1 1 100% !important;order:3;}"
        ".bm-hold-row{gap:6px 12px !important;}"
        ".bm-footer{position:static !important;display:block;"
        "text-align:left;order:99;border-radius:0 !important;}}"
        "@media (prefers-reduced-motion: reduce){"
        "*,*::before,*::after{transition:none !important;"
        "animation:none !important;scroll-behavior:auto !important;}}"
    )


_ERROR_JS = (
    "(function(){function show(msg){"
    "console.error('[app-error] '+msg);"
    "if(window.__debug)window.__debug.last_error=msg;"
    "try{var m=document.querySelector('meta[name=broomarr-token]');"
    "fetch('/__log',{method:'POST',keepalive:true,headers:{"
    "'Content-Type':'application/json','X-Broomarr-Token':m?m.content:''},"
    "body:JSON.stringify({message:String(msg).slice(0,500),"
    "source:location.pathname+location.search})}).catch(function(){});}"
    "catch(e){}"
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
