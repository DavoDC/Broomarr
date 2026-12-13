"""Tray icon for the dashboard (WS-011, WS-052, WS-016), hosted by the GUI
process in a daemon thread.

Menu: "Open dashboard" (left-click default), "Reload dashboard" (touches the
hot-reload trigger), a status line from the one health verdict (read from the
dashboard's own /status.json over loopback, so a hung server shows "Dashboard
not answering") and "Quit dashboard". Quit dashboard stops ONLY this GUI
process. There is deliberately no delete, remove or reclaim item: removals
stay a typed, confirmed action in the page.

pystray and Pillow are optional and imported lazily: without them the
dashboard runs with no icon. BROOMARR_NO_TRAY=1 opts out; only the live
(non-demo) GUI gets a tray; a named mutex allows one tray per session.
No safety logic, never imports reclaim.
"""
import json
import os
import threading
import urllib.request
import webbrowser

from gui import hot_reload, tokens, tray_identity
from gui.favicon import STATE_TOKEN

REFRESH_SECONDS = 5
NO_TRAY_ENV = "BROOMARR_NO_TRAY"
NOT_ANSWERING = "Dashboard not answering"
OPEN_LABEL = "Open dashboard"
STOP_LABEL = "Quit dashboard"
RELOAD_LABEL = "Reload dashboard"
MUTEX_NAME = "Local\\BroomarrTray"
_mutex_handle = None


def requested(port, live_port, env=None):
    env = os.environ if env is None else env
    return env.get(NO_TRAY_ENV) != "1" and int(port) == int(live_port)


def state_of(status):
    """ok, attention or problem; an unreachable or malformed answer is a problem."""
    health = (status or {}).get("health") or {}
    return health.get("state") if health.get("state") in STATE_TOKEN else "problem"


def status_text(status):
    health = (status or {}).get("health")
    if not health or health.get("state") not in STATE_TOKEN:
        return NOT_ANSWERING
    reasons = health.get("reasons") or []
    if health["state"] == "ok":
        return "OK: nothing needs you"
    word = "Attention" if health["state"] == "attention" else "Problem"
    return "%s: %s" % (word, reasons[0] if reasons else "see the dashboard")


def tooltip(status):
    return "Broomarr: " + status_text(status)


def menu_labels(status):
    return [OPEN_LABEL, RELOAD_LABEL, status_text(status), STOP_LABEL]


def request_reload(trigger_path=None):
    path = trigger_path or hot_reload.TRIGGER_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("reload from tray")


def stop_dashboard(on_stop):
    """Stop this GUI process only. Deletes nothing and starts nothing."""
    on_stop()


def fetch_status(port, timeout=2.0):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open("http://127.0.0.1:%d/status.json" % port,
                         timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def _acquire_mutex(name):
    """True if this process now owns the named mutex (one tray per session)."""
    global _mutex_handle
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        handle = k32.CreateMutexW(None, False, name)
        if k32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return False
        _mutex_handle = handle
        return True
    except Exception:  # noqa: BLE001 - no windll (not Windows): allow
        return True


def _load_backend():
    try:
        import pystray
        from PIL import Image, ImageDraw
        return pystray, Image, ImageDraw
    except ImportError:
        return None


def render_icon(backend, state, size=64):
    """Dark rounded badge with a disc in the state colour (palette tokens)."""
    _, Image, ImageDraw = backend
    big = size * 4
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    back = tokens.PALETTE["bg-sidebar"]
    draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 0.19,
                           fill=back)
    margin = big * 0.16
    draw.ellipse((margin, margin, big - margin, big - margin),
                 fill=tokens.PALETTE[STATE_TOKEN[state]])
    draw.line((big * 0.34, big * 0.64, big * 0.66, big * 0.34), fill=back,
              width=int(big * 0.07))
    return img.resize((size, size), Image.LANCZOS)


def start(port, on_stop, log=print, fetch=fetch_status):
    """Start the tray in a daemon thread. False (and a log line) when
    unavailable, already running, or it cannot start."""
    backend = _load_backend()
    if backend is None:
        log("Tray icon skipped: pystray and Pillow are not installed "
            "(pip install pystray pillow).")
        return False
    if not _acquire_mutex(MUTEX_NAME):
        log("Tray icon skipped: a Broomarr tray is already running.")
        return False
    pystray = backend[0]
    url = "http://localhost:%d/" % port
    shown = {"status": None}

    def open_dash(icon=None, item=None):
        webbrowser.open(url)

    def stop_item(icon=None, item=None):
        if icon is not None:
            icon.visible = False
        stop_dashboard(on_stop)

    def reload_item(icon=None, item=None):
        request_reload()

    menu = pystray.Menu(
        pystray.MenuItem(OPEN_LABEL, open_dash, default=True),
        pystray.MenuItem(RELOAD_LABEL, reload_item),
        pystray.MenuItem(lambda item: status_text(shown["status"]), None,
                         enabled=False),
        pystray.MenuItem(STOP_LABEL, stop_item),
    )
    icon = pystray.Icon("Broomarr", render_icon(backend, "problem"),
                        "Broomarr", menu)
    tray_identity.apply_guid(icon, tray_identity.TRAY_GUID, log=log)
    halt = threading.Event()
    # execv skips atexit: remove the icon before a hot-reload restart.
    hot_reload.add_pre_exec_hook(
        lambda: (halt.set(), setattr(icon, "visible", False), icon.stop()))

    def refresh():
        while not halt.is_set():
            shown["status"] = fetch(port)
            icon.icon = render_icon(backend, state_of(shown["status"]))
            icon.title = tooltip(shown["status"])
            icon.update_menu()
            halt.wait(REFRESH_SECONDS)

    def runner():
        try:
            icon.run(setup=lambda i: (
                setattr(i, "visible", True),
                threading.Thread(target=refresh, daemon=True).start()))
        except Exception as exc:  # noqa: BLE001
            log("Tray icon stopped: %s: %s" % (type(exc).__name__, exc))

    threading.Thread(target=runner, name="broomarr-tray", daemon=True).start()
    log("Tray icon started.")
    return True
