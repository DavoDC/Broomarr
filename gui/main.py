"""Broomarr GUI - NiceGUI app entry point.

Run:  python -m gui.main   (or scripts/run-gui.bat on Windows)

Six tabs behind a left nav, grouped by mutate-vs-observe, per
docs/design/gui-design.md: REVIEW (Dashboard, TV Shows, Movies) is
read-only. TV Shows and Movies show a poster grid; a click opens one popup
with the conditions and, for an admin on a safe item, a tickbox and the
Remove button. That button is the only write path: it calls reclaim.py,
which is the only module that issues an HTTP method other than GET. RECLAIM
(History) only reads the record of past removals.

The server binds to localhost by default (config.DEFAULT_GUI_HOST), never
to 0.0.0.0.

No auto-scan on launch: the page reads the cached scan from
state/last-scan.json and renders instantly with a staleness marker. A scan
only ever runs from the explicit Scan button.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import threading
import time

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from nicegui import app, ui
from nicegui import run as nicegui_run

from gui import access_log, actors, auth,chrome, clientlog, config, data, debug_handle, favicon, perflog, tray, guard, hot_reload, manifest, posters, status, tokens, view
from gui import demo as demo_mod
from gui import drives
from gui import multiselect
from gui import logstamp
from gui.chrome import on_page

import reclaim  # noqa: E402
import broomarr  # noqa: E402 - gui.data puts src/ on sys.path first
import protect  # noqa: E402
import search as search_lib  # noqa: E402 - the Search tab's rows (src/search.py)
import actionlog  # noqa: E402
import build  # noqa: E402

STORE = data.Data()
# Changes on every restart and every watched-file edit (GUI-5): an open page
# polls /status.json and reloads itself when this differs from its own.
BUILD_ID = hot_reload.compute_build_id()
DEMO = False

# Guards the execute path specifically: a second do_execute() invocation
# must not be able to proceed while one is already running against the
# same queue (the re-entrancy audit finding).
_execute_lock = threading.Lock()

NAV_GROUPS = [
    ("REVIEW", ["dashboard", "tv", "movies", "search"]),
    ("RECLAIM", ["protected", "history"]),
    ("HELP", ["settings"]),
]

TAB_LABELS = {
    "dashboard": "Dashboard",
    "tv": "TV Shows",
    "movies": "Movies",
    "search": "Search",
    "protected": "Protected",
    "history": "History",
    "settings": "Settings",
}

# Each tab button's tooltip, in plain words (what the tab shows, nothing more).
TAB_TIPS = {
    "dashboard": "Shows what the last scan found and how much space it could free.",
    "tv": "TV Shows the last scan checked: Watched, or Unwatched behind its toggle.",
    "movies": "Movies the last scan checked: Watched, or Unwatched behind its toggle.",
    "search": "Find any TV Show or Movie by name and see its status. Searching changes nothing.",
    "protected": "Titles you protected. They are kept for good and never offered for removal.",
    "history": "Lists everything Broomarr has removed. Read-only.",
    "settings": "The one setting that decides removals. Read-only; change it in config.json.",
}

# Colour discipline (docs/design/gui-design.md "Visual system"): red marks
# only the popup's Remove button and its not-met crosses; the posters are
# the colour on the page.
SAFE_COLOR = "var(--safe)"
AMBER_COLOR = "var(--amber)"
SLATE_COLOR = "var(--slate)"
RED_COLOR = "var(--red)"


def _badge(text, color, pad="1px 8px", nowrap=""):
    return ('<span style="background:%s;color:var(--on-accent);padding:%s;'
           'border-radius:10px;font-size:14px;font-weight:600;white-space:nowrap;%s">%s</span>'
           % (color, pad, nowrap, text))


# The tabs that show scan results, so carry the watcher and service warnings.
# Protected lists a local file, not the scan.
REVIEW_KEYS = list(NAV_GROUPS[0][1])


def render_watcher_banner(container):
    """Full-width warning on every REVIEW tab when the watcher matches no
    Tautulli user (GUI-7). Display only; verdict() is untouched."""
    message = data.watcher_mismatch(STORE.load_cached_scan())
    if message is None:
        return
    with container:
        with ui.column().classes("w-full").props(
                "data-testid=watcher-banner role=alert").style(
                "background:var(--bg-warn);border:2px solid %s;border-radius:8px;"
                "padding:12px 16px;" % AMBER_COLOR):
            ui.label("Watcher matches nobody").classes(
                "text-lg font-bold").style("color:%s;" % AMBER_COLOR)
            ui.label(message)


def render_service_error(container):
    """Named screen when the last scan could not reach Sonarr, Radarr or
    Tautulli: which one, and numbered steps. Display only; it reads state
    recorded by an explicit Scan and never makes a request itself."""
    err = STORE.service_error
    if err is None:
        return
    with container:
        with ui.column().classes("w-full").props(
                "data-testid=service-error role=alert").style(
                "background:var(--bg-error);border:2px solid %s;border-radius:8px;"
                "padding:12px 16px;gap:4px;" % RED_COLOR):
            ui.label(err.title).classes("text-lg font-bold").style(
                "color:%s;" % RED_COLOR)
            ui.label(err.detail).style("color:var(--text-soft);")
            for number, step in enumerate(err.steps, 1):
                ui.label("%d. %s" % (number, step))


def render_config_error(err, container=None):
    """Friendly full-page screen for a missing or unusable config.json:
    names the file or key and says how to fix it. No safety logic."""
    def body():
        with ui.column().props("data-testid=config-error").style(
                view._card_style("max-width:640px;margin:60px auto;gap:8px;")):
            ui.label(err.title).classes("text-lg font-bold").style(
                "color:%s;" % AMBER_COLOR)
            ui.label(err.detail).style("color:var(--text-soft);")
            for number, step in enumerate(err.steps, 1):
                ui.label("%d. %s" % (number, step))

    if container is None:
        body()
    else:
        with container:
            body()


# Service health is checked automatically when the dashboard opens, then
# reused for HEALTH_TTL seconds so the many rebuilds a session causes do not
# each hit Sonarr, Radarr and Tautulli. Recheck forces a fresh read-only GET.
HEALTH_TTL = 60
_HEALTH = {"at": 0.0, "results": None}


def _health_fresh():
    return (_HEALTH["results"] is not None
            and time.time() - _HEALTH["at"] < HEALTH_TTL)


def _restore_health():
    """Load the last saved results once, so a restart paints them at once."""
    if _HEALTH["results"] is not None or not os.path.exists(config.HEALTH_PATH):
        return
    try:
        with open(config.HEALTH_PATH, encoding="utf-8") as fh:
            saved = json.load(fh)
    except (OSError, ValueError):
        return  # an unreadable file is just no saved results
    results = saved.get("results")
    if results is not None:  # JSON has lists; check_health returns tuples
        results = [tuple(row) for row in results]
    _HEALTH.update(at=float(saved.get("at") or 0.0), results=results)


def _save_health(results, at):
    if results is None:  # io_bound gives None when the check is cancelled
        return
    _HEALTH.update(at=at, results=results)
    data._atomic_write_json(config.HEALTH_PATH, {"at": at, "results": results})


def _mark_health_stale():
    """After a scan the last results stay on screen; the next dashboard
    build rechecks in the background because the timestamp is 0."""
    _HEALTH["at"] = 0.0


def _still_shown(*elements):
    """False once any element has been deleted (the user left the dashboard
    while a health check ran). Painting into it then raises."""
    return not any(e.is_deleted for e in elements)


def _dot(tone_name, name, detail, shown=None):
    with ui.row().classes("items-center no-wrap").style("gap:6px;").props(
            'data-testid=service-%s title="%s"'
            % (name.lower(), detail.replace('"', "'"))):
        ui.element("span").classes(
            "bm-dot" + (" is-idle" if tone_name == "idle" else "")).style(
            "" if tone_name == "idle"
            else "background:%s;" % tokens.tone(tone_name))
        ui.label(name).style("flex:none;white-space:nowrap;")
        ui.label(detail if shown is None else shown).style(
            "color:var(--text-secondary);font-size:14px;")


# The Media drive card reads Sonarr and Radarr disk space off the UI loop,
# and keeps the last reading for DRIVE_TTL seconds so rebuilds do not re-ask.
DRIVE_TTL = 60
_DRIVE = {"at": 0.0, "result": None}


def _drive_fresh():
    return (_DRIVE["result"] is not None
            and time.time() - _DRIVE["at"] < DRIVE_TTL)


def _drive_row(card):
    with ui.column().classes("w-full").style("gap:6px;"):
        if card["label"]:
            ui.label(card["label"]).props("data-testid=drive-label").style(
                "color:var(--text-secondary);font-size:14px;")
        ui.label(card["free"]).classes("bm-num").props(
            "data-testid=drive-free")
        with ui.element("div").classes("bm-track").props(
                "data-testid=drive-bar role=meter aria-valuemin=0 "
                "aria-valuemax=100 aria-valuenow=%d" % card["pct"]).style(
                "margin-top:4px;"):
            ui.element("div").classes("bm-fill").style(
                "width:%d%%;background:%s;" % (
                    card["pct"], tokens.tone(card["tone"])))
        ui.label(card["used"]).classes("bm-cap").props(
            "data-testid=drive-used")


def _paint_drive(box, result):
    """Paint the Media drive card into `box`. `result` is
    STORE.drive_space() output, or None while the first read is running."""
    box.clear()
    with box:
        ui.label("Media drive").classes("bm-section")
        if result is None:
            ui.label("Reading drive space...").props(
                "data-testid=drive-status").style(
                "color:var(--text-secondary);font-size:14px;")
            return
        model = drives.card_model(*result)
        for card in model["cards"]:
            _drive_row(card)
        if model["unreadable"]:
            ui.label(drives.UNREADABLE_TEXT).props(
                "data-testid=drive-unreadable").style(
                "color:var(--text-secondary);font-size:14px;")


def _build_dashboard(container):
    with container:
        state = status.tab_state(STORE, "dashboard", TAB_LABELS)
        scan = STORE.load_cached_scan()
        client_id = _current_client_id()

        # Three bands, top down: the total, the two halves, then Services.
        dash = ui.column().classes("bm-dash")
        with dash:
            with ui.column().classes("bm-tile w-full"):
                total = status.total_reclaimable(scan)
                if total:
                    ui.label(total).classes("bm-total").props(
                        "data-testid=stat-total")
                ui.label(state["headline"]["text"]).classes(
                    "bm-headline").props(
                    "data-testid=status-line role=status aria-live=polite"
                ).style("border-left-color:%s;"
                        % tokens.tone(state["headline"]["tone"]))
            sections = ui.column().classes("w-full").props(
                "data-testid=sections")
            with ui.column().classes("bm-tile w-full").style(
                    "gap:10px;").props("data-testid=services"):
                ui.label("Services").classes("bm-section")
                dots_row = ui.row().classes("items-center").style("gap:32px;")
                with ui.row().classes("items-center").style("gap:12px;"):
                    recheck_button = chrome.tip_button(
                        "Recheck", "Tests that Sonarr, Radarr and Tautulli "
                        "answer. Does not scan.").props(
                        "outline dense no-caps data-testid=health-button")
                    checked_label = ui.label("").props(
                        "data-testid=health-checked").style(
                        "color:var(--text-secondary);font-size:14px;")

        def paint_dots(results, at=0.0):
            dots_row.clear()
            with dots_row:
                for dot in view.service_dots(results):
                    _dot(dot["tone"], dot["name"], dot["detail"],
                         dot["shown"])
            checked_label.set_text(view.health_time(at))

        async def do_check():
            client = ui.context.client
            actor, ip = auth.username_for_record(), auth.client_ip()
            recheck_button.set_enabled(False)
            recheck_button.set_text("Checking...")
            try:
                try:
                    results = await nicegui_run.io_bound(
                        STORE.check_health, by=actor, ip=ip)
                except data.ConfigError as exc:
                    with on_page(client):
                        ui.notify(exc.title, type="negative", timeout=0,
                                  close_button=True)
                    return
                except Exception as exc:
                    with on_page(client):
                        ui.notify("Health check failed: %s" % exc,
                                  type="negative", timeout=0,
                                  close_button=True)
                    return
                _save_health(results, time.time())
                # The tab may have changed while the check ran: keep the
                # results for the next dashboard, paint only if still here.
                with on_page(client):
                    if _still_shown(dots_row):
                        paint_dots(results, _HEALTH["at"])
            finally:
                if _still_shown(recheck_button):
                    recheck_button.set_text("Recheck")
                    recheck_button.set_enabled(True)

        recheck_button.on_click(do_check)
        _restore_health()
        # Last results at once, even when stale; a stale or never-run check
        # starts in the background, so the row never reads 'not checked'
        # after a check has run.
        paint_dots(_HEALTH["results"], _HEALTH["at"])
        if not _health_fresh():
            # On the page root: a tab switch must not delete a pending timer.
            client = ui.context.client
            with on_page(client):
                ui.timer(0.2, do_check, once=True)

        # The drive card paints at once (last reading, or a placeholder); the
        # read itself runs off the UI loop from the page root, so a slow
        # Sonarr or Radarr never delays the page.
        with sections:
            drive_box = ui.column().classes("bm-tile w-full").props(
                "data-testid=drive-space").style("gap:6px;")
        _paint_drive(drive_box, _DRIVE["result"])
        if not _drive_fresh():
            client = ui.context.client

            async def do_drive():
                try:
                    result = await nicegui_run.io_bound(STORE.drive_space)
                except Exception:  # the card's contract: never an error page
                    result = ([], 1)
                _DRIVE.update(at=time.time(), result=result)
                with on_page(client):
                    if _still_shown(drive_box):
                        _paint_drive(drive_box, result)

            with on_page(client):
                ui.timer(0.2, do_drive, once=True)

        if not scan:
            with sections, ui.column().style(view._card_style()):
                ui.label("The library has not been scanned yet in this "
                        "install. Click Scan to run the first one.")
            return

        with sections, ui.element("div").classes("bm-media"):
            for key, title, review in (
                    ("tv", "TV Shows", "Review TV Shows"),
                    ("movies", "Movies", "Review Movies")):
                tiles = {t["id"]: t for t in state["stats"][key]}
                if not tiles:
                    continue
                safe, size = (
                    tiles["%s-%s" % (key, n)] for n in
                    ("safe", "reclaimable"))
                with ui.column().classes("bm-tile"):
                    ui.label(title).classes("bm-section")
                    ui.label(size["value"]).classes("bm-num").style(
                        "color:%s;" % tokens.tone(size["tone"])).props(
                        "data-testid=stat-%s" % size["id"])
                    ui.label("%s %s" % (safe["value"], safe["label"])).props(
                        "data-testid=stat-%s" % safe["id"])
                    ui.label("%d unwatched" % state["counts"][
                        "unwatched_%s" % key]).props(
                        "data-testid=stat-%s-unwatched" % key)
                    chrome.tip_button(
                        review, "Opens the %s tab to go through its titles." % title,
                        on_click=lambda _, k=key: (
                        ui.navigate.to("/?tab=%s" % k))).props(
                        "unelevated no-caps data-testid=review-%s" % key
                    ).style("margin-top:10px;")


def _render_empty_state(kind, safe_items, held, scanned, query=""):
    """`held` is how many items the scan held back; they are never listed."""
    state = view.empty_state(scanned, len(safe_items), held, query, 0)
    key, message = state
    with ui.column().props("data-testid=empty-%s-%s" % (key, kind)).style(
            view._card_style("gap:4px;")):
        ui.label(message)


def _removed_for(kind):
    """Service ids of `kind` already removed since the cached scan (display
    only: it only withdraws the Remove control)."""
    queue = STORE.queue()
    scan_at = (STORE.load_cached_scan() or {}).get("scanned_at")
    return view.removed_ids(kind, scan_at, queue.items, STORE.history())


def _make_popup():
    """One dialog per list. Its body is rebuilt on each open by _fill_popup,
    so it always shows the item clicked and no state carries over."""
    dialog = ui.dialog().props("data-testid=item-popup")
    client_id = _current_client_id()
    # Closing any popup puts the plain tab URL back in the address bar.
    dialog.on_value_change(
        lambda e: None if e.value else _show_tab_url(client_id))
    with dialog:
        with ui.card().classes("bm-popup w-full").props(
                "data-testid=item-popup-card").style(
                "border-radius:6px;gap:10px;"):
            body = ui.column().classes("w-full").style("gap:10px;")
    return dialog, body


def _replace_url(url):
    """Swap the address bar's URL without a reload or a history entry."""
    ui.run_javascript("history.replaceState(null, '', %s);" % json.dumps(url))


def _link_title(kind, stable):
    """While a title's popup is open its own URL is in the address bar, with
    the list it was opened from."""
    state = tab_state_for(_current_client_id())
    tab = state.get("key")
    param = view.title_param(tab, kind, stable)
    if param is not None:
        _replace_url(view.title_url(tab, param, view=state.get("view")))


def _show_tab_url(client_id):
    state = tab_state_for(client_id)
    key = state.get("key")
    if key:
        _replace_url(view.title_url(key, view=state.get("view")))


def _pending_title(titles):
    """The popup the page was opened on (?title=), matched on this tab against
    `titles` as (kind, stable id, object); None when none matches. Reads only:
    build_active_tab takes the value once, so a rebuild never reopens it."""
    state = tab_state_for(_current_client_id())
    return view.match_title(state.get("key"), state.get("open_title"), titles)


def _popup_title(title, links):
    with ui.element("div").classes("bm-title-row"):
        ui.label(title).classes("font-bold").style(
            "overflow-wrap:anywhere;font-size:24px;")
        for name, url in links:
            with chrome.tip_link(
                    url, "Opens this title in %s in a new tab." % name,
                    new_tab=True).classes("bm-link").props(
                    "data-testid=link-%s rel=noreferrer" % name.lower()):
                ui.label(name)
                ui.icon("open_in_new")


def _popup_facts(facts):
    ui.label("Details").classes("font-bold").style(
        "color:var(--text-secondary);font-size:17px;")
    for label, value in facts:
        with ui.row().classes("w-full items-start no-wrap").style("gap:8px;"):
            ui.label(label).classes("bm-fact-k").style(
                "color:var(--text-secondary);font-size:17px;flex:0 0 130px;")
            ui.label(value).classes("bm-fact-v").classes(
                "bm-size" if label == "Size" else "").style(
                "font-size:17px;min-width:0;")


def _popup_lines(lines):
    """(met, text) per condition; met None is a plain line with no mark."""
    ui.label("Conditions").classes("font-bold").style(
        "color:var(--text-secondary);font-size:17px;")
    for met, text in lines:
        with ui.row().classes("w-full items-start no-wrap").style("gap:8px;"):
            if met is not None:
                ui.icon("check_circle" if met else "cancel").props(
                    'aria-label="%s"' % ("met" if met else "not met")).style(
                    "color:%s;font-size:20px;flex:0 0 auto;"
                    % (SAFE_COLOR if met else RED_COLOR))
            ui.label(text).classes("bm-nowrap").style(
                "font-size:17px;min-width:0;")


def _record_popup(body, dialog, title, src, links, facts, lines, action=None):
    """The same popup as _item_popup, for a title on Protected or History.
    `action` is (label, testid, handler) for the one button beside Close."""
    body.clear()
    with body:
        _popup_title(title, links)
        with ui.element("div").classes("bm-detail"):
            ui.element("img").classes("bm-detail-poster").props(
                'src="%s" loading=lazy alt=""' % src)
            with ui.column().style("min-width:0;gap:6px;"):
                _popup_facts(facts)
            with ui.column().style("min-width:0;gap:6px;"):
                if lines:
                    _popup_lines(lines)
        with ui.element("div").classes("bm-popup-foot"):
            if action:
                label, testid, handler, tip = action

                def press():
                    dialog.close()
                    handler()

                chrome.tip_button(label, tip, on_click=press).props(
                    "outline no-caps data-testid=%s" % testid).style(
                    "font-size:17px;")
            chrome.tip_button(
                "Close", "Closes this window. Nothing is changed.",
                on_click=dialog.close).props(
                "flat no-caps data-testid=popup-close").style("font-size:17px;")


def _record_tile(testid, title, src, badge, figure, by, open_popup):
    """A poster card for a title on Protected or History, as _poster_tile."""
    with ui.element("div").classes("bm-card"):
        with ui.element("div").classes("bm-poster").props(
                "data-testid=%s role=button tabindex=0" % testid) as tile:
            tile.props["title"] = title
            tile.props["aria-label"] = title
            ui.element("img").props('src="%s" loading=lazy alt=""' % src).style(
                "display:block;width:100%;aspect-ratio:2/3;object-fit:cover;"
                "background:var(--bg-page);")
            with ui.row().classes("items-center no-wrap").style(
                    "gap:6px;padding:6px 8px;"):
                ui.html(_badge(badge, SLATE_COLOR))
                ui.label(figure).style(
                    "color:var(--text-secondary);font-size:14px;"
                    "white-space:nowrap;")
            if by:  # its own line: date and name do not fit a narrow card
                ui.label("by %s" % by).style(
                    "color:var(--text-secondary);font-size:14px;"
                    "white-space:nowrap;overflow:hidden;"
                    "text-overflow:ellipsis;padding:0 8px 6px;")
    tile.on("click", lambda _: open_popup())
    tile.on("keydown.enter", lambda _: open_popup())
    tile.on("keydown.space", lambda _: open_popup())


def _item_popup(body, dialog, kind, item, removed, on_remove,
                on_protect):
    """The popup for one item in three columns: poster, scanned facts, one
    line per condition (view.condition_lines). No fact appears twice. The
    buttons sit along the bottom: Remove (only for a safe item, an admin, not
    yet removed; this popup is the confirm step), Protect and Close."""
    body.clear()
    admin = auth.is_admin()
    show_remove = on_remove is not None and view.can_remove(
        view.removable(item), admin, removed)
    show_protect = on_protect is not None and view.can_protect(admin, removed)
    title = item["title"] + (" (%s)" % item["year"] if item.get("year") else "")
    with body:
        _popup_title(title, view.service_links(kind, item, STORE.cfg or {}))
        with ui.element("div").classes("bm-detail"):
            ui.element("img").classes("bm-detail-poster").props(
                'src=/poster/%s/%s loading=lazy alt=""' % (kind, item["id"]))
            with ui.column().style("min-width:0;gap:6px;"):
                _popup_facts(view.evidence_facts(kind, item))
                if removed:
                    ui.label("Removed - scan to refresh").props(
                        "data-testid=removed-%s-%s" % (kind, item["id"])).style(
                        "color:var(--text-secondary);font-size:17px;")
            with ui.column().style("min-width:0;gap:6px;"):
                _popup_lines(view.condition_lines(kind, item))
                note = view.specials_note(item) if kind == "tv" and item["safe"] else None
                if note:
                    # a count is a warning about this delete; no count is a footnote
                    ui.label(note).props("data-testid=popup-specials-note").style(
                        "font-size:17px;font-weight:600;color:var(--amber);"
                        if item.get("specials_unwatched") else
                        "color:var(--text-secondary);font-size:14px;")
        with ui.element("div").classes("bm-popup-foot"):
            if show_remove:
                async def press():
                    dialog.close()
                    await on_remove(kind, item)

                chrome.tip_button(
                    view.REMOVE_LABEL,
                    view.remove_tooltip(
                        kind, view.seerr_configured(STORE.cfg or {})),
                    icon="delete_outline", on_click=press).props(
                    "color=negative unelevated no-caps "
                    "data-testid=remove-%s-%s" % (kind, item["id"])).style(
                    "font-size:17px;")
            if show_protect:
                def keep():
                    dialog.close()
                    on_protect(kind, item)

                chrome.tip_button(
                    "Protect",
                    "Keeps this title for good and tags it keep in Sonarr or "
                    "Radarr, so it is never offered for removal.",
                    icon="favorite_border", on_click=keep).props(
                    "outline no-caps data-testid=popup-protect-%s-%s"
                    % (kind, item["id"])).style("font-size:17px;")
            chrome.tip_button(
                "Close", "Closes this window. Nothing is changed.",
                on_click=dialog.close).props(
                "flat no-caps data-testid=popup-close").style("font-size:17px;")


def _poster_tile(kind, item, open_popup, picked=None):
    """One grid cell: the poster (lazy, 2:3), a SAFE badge with the
    size; no title text (hover shows it) and no buttons. A click or
    Enter opens the popup, where Remove and Protect live."""
    title = item["title"] + (" (%s)" % item["year"] if item.get("year") else "")
    with ui.element("div").classes("bm-card"):
        with ui.element("div").classes("bm-poster").props(
                "data-testid=row-%s-%s role=button tabindex=0"
                % (kind, item["id"])) as tile:
            # Posters only, as in Sonarr and Radarr; the name is on hover.
            tile.props["title"] = title
            tile.props["aria-label"] = title
            ui.element("img").props(
                'src=/poster/%s/%s loading=lazy alt=""'
                % (kind, item["id"])).style(
                "display:block;width:100%;aspect-ratio:2/3;object-fit:cover;"
                "background:var(--bg-page);")
            with ui.column().style("padding:6px 8px;gap:2px;min-width:0;"):
                with ui.row().classes("items-center no-wrap").style(
                        "gap:6px;"):
                    old = item.get("verdict_kind") == "stale"
                    if not old:  # the Unwatched view names no badge
                        ui.html(_badge("SAFE", SAFE_COLOR))
                    ui.label("%.1f GB" % item["size_gb"]).classes(
                        "bm-size").style(
                        "font-size:14px;font-weight:600;white-space:nowrap;")
                for line in view.stale_card_lines(item) if old else ():
                    ui.label(line).style(
                        "color:var(--text-secondary);font-size:14px;"
                        "white-space:nowrap;overflow:hidden;max-width:100%;"
                        "text-overflow:ellipsis;")

    def press(e):
        if picked is None:
            open_popup(item)
        else:
            open_popup(item, bool((e.args or {}).get("shiftKey")))

    tile.on("click", press, ["shiftKey"])
    tile.on("keydown.enter", press, ["shiftKey"])
    tile.on("keydown.space", press, ["shiftKey"])
    if picked is not None:  # Select mode: the tile is a tick box
        tile.props["role"] = "checkbox"
        tile.props["aria-checked"] = "true" if picked else "false"
        if picked:
            tile.classes("bm-on")
    return tile


def _say(host, message, **kwargs):
    """Notify through an element that outlives the clicked button."""
    with host:
        ui.notify(message, **kwargs)


def _ask(host, title, detail, yes_label, yes_tip, on_yes):
    """A small confirm popup: the question, then the yes button and Cancel."""
    with host:
        with ui.dialog().props("data-testid=confirm-popup") as dialog:
            with ui.card().style("border-radius:6px;gap:10px;width:720px;"
                                 "max-width:720px;"):
                ui.label(title).classes("font-bold").style(
                    "overflow-wrap:anywhere;font-size:24px;")
                ui.label(detail).style(
                    "color:var(--text-soft);font-size:17px;")
                with ui.row().classes("w-full").style("gap:8px;"):
                    def yes():
                        dialog.close()
                        on_yes()

                    chrome.tip_button(yes_label, yes_tip, on_click=yes).props(
                        "unelevated no-caps data-testid=confirm-yes").style(
                        "font-size:17px;")
                    chrome.tip_button(
                        "Cancel", "Closes this question. Nothing is changed.",
                        on_click=dialog.close).props(
                        "flat no-caps data-testid=confirm-cancel").style(
                        "font-size:17px;")
    dialog.open()


def _ask_keep(host, kind, item, after):
    _ask(host, "Protect %s?" % item["title"], view.KEEP_DETAIL, "Yes",
         "Keeps this title for good and tags it keep in Sonarr or Radarr, "
         "so it is never offered for removal.",
         lambda: do_protect(kind, item, host, after))


def do_protect(kind, item, host, after):
    """Keep a title forever: record it in the protected list, tag it in
    Sonarr or Radarr, then `after` redraws the list."""
    actor, ip = auth.username_for_record(), auth.client_ip()
    try:
        auth.require_admin()
    except PermissionError as exc:
        data.log_refusal("protect", actor, ip, str(exc), kind=kind,
                         title=item.get("title"))
        _say(host, str(exc), type="negative")
        return
    # Same lock as removal: never change what is kept in the middle of a run.
    if not _execute_lock.acquire(blocking=False):
        data.log_refusal("protect", actor, ip, "a removal is running",
                         kind=kind, title=item.get("title"))
        _say(host, "A removal is running - please wait for it to finish.",
             type="warning")
        return
    try:
        note = STORE.protect_item(kind, item, actor, ip)
    except (protect.ProtectedFileError, OSError) as exc:
        _say(host, "Could not protect it: %s" % exc, type="negative",
             timeout=0, close_button=True)
        return
    finally:
        _execute_lock.release()
    with host:
        ui.notify("%s is protected. It will never be removed. %s"
                  % (item["title"], note or ""),
                  type="warning" if note else "positive")
        after(item)


def do_unprotect(row, host, after):
    """Stop keeping a title. It returns to the normal checks."""
    actor, ip = auth.username_for_record(), auth.client_ip()
    try:
        auth.require_admin()
    except PermissionError as exc:
        data.log_refusal("unprotect", actor, ip, str(exc), kind=row["kind"],
                         title=row.get("title"))
        _say(host, str(exc), type="negative")
        return
    if not _execute_lock.acquire(blocking=False):
        data.log_refusal("unprotect", actor, ip, "a removal is running",
                         kind=row["kind"], title=row.get("title"))
        _say(host, "A removal is running - please wait for it to finish.",
             type="warning")
        return
    try:
        note = STORE.unprotect_item(row["kind"], row["id"], actor, ip)
    except (protect.ProtectedFileError, OSError) as exc:
        _say(host, "Could not unprotect it: %s" % exc, type="negative",
             timeout=0, close_button=True)
        return
    finally:
        _execute_lock.release()
    with host:
        ui.notify("%s is no longer protected. %s" % (row["title"], note or
                  "You may need a new scan to see it in the lists."),
                  type="warning" if note else "positive")
        after()


def _summary_chips(chips):
    """The count chips beside a review title (view.summary_chips)."""
    with ui.row().classes("bm-chips").props("data-testid=summary-chips"):
        for text, tone in chips:
            ui.label(text).classes("bm-chip").style(
                "background:%s;" % tokens.tone(tone))


def _build_review_table(container, kind, safe_items, held,
                        scanned=True, chips=(), stale=False,
                        stale_error=None, top=None):
    """One list of posters. With `stale`, `safe_items` are the Unwatched
    view's items for this kind; the popup, select mode and Remove are the
    same. `top` paints the view toggle under the title."""
    # How many posters are painted; 'Show more' raises it by one batch.
    shown_limit = [view.BATCH]
    # Own copy: protecting a title drops it from this without a rebuild.
    # Only safe items are listed; `held` counts the rest (never shown).
    safe_items = list(safe_items)
    with container:
        with ui.row().classes("bm-title-row").props("data-testid=title-row"):
            ui.label(TAB_LABELS["movies" if kind == "movie" else kind]).classes(
                "text-xl font-bold")
            chip_host = ui.element("div")
            with chip_host:
                _summary_chips(chips)
        if top is not None:
            top()
        if stale and not safe_items:
            noun = "Movies" if kind == "movie" else "TV Shows"
            ui.label("Could not build this list: %s" % stale_error
                     if stale_error else
                     "No unwatched %s." % noun if scanned else
                     "Scan to see unwatched %s." % noun).props(
                "data-testid=empty-stale-%s" % kind)
            return
        if not safe_items and not held:
            _render_empty_state(kind, safe_items, held, scanned)
            return

        with ui.row().classes("w-full items-center bm-tools"):
            search = ui.input(placeholder="Search titles").props(
                "dense outlined clearable aria-label=\"Search titles\" "
                "data-testid=search-%s" % kind)
            order = {"descending": True}

            def sort_tip():
                return "Sorted: %s. Press to reverse." % view.direction_text(
                    sort.value, order["descending"])

            def sync_direction():
                direction.props("icon=%s" % (
                    "arrow_downward" if order["descending"] else "arrow_upward"))
                sort_tooltip.set_text(sort_tip())

            def flip_direction():
                order["descending"] = not order["descending"]
                sync_direction()
                fresh_list()

            # The Sort menu and its direction arrow stay on one row at 390px.
            with ui.row().classes("no-wrap items-center").props(
                    "data-testid=sort-group-%s" % kind):
                sort = ui.select(view.sort_fields(stale), value=view.default_sort(stale),
                                 label="Sort").props(
                    "dense outlined data-testid=sort-%s" % kind).style(
                    "min-width:150px;")
                direction = chrome.tip_button(
                    "", sort_tip(), on_click=flip_direction,
                    icon="arrow_downward").props(
                    "flat round data-testid=sort-direction-%s" % kind)
                # The tooltip chrome.tip_button built is the button's last child;
                # its text changes with each press, so keep a handle on it.
                sort_tooltip = direction.default_slot.children[-1]
            batch_popup, batch_body = _make_popup()
            picker = multiselect.Picker(
                kind, "Movie" if kind == "movie" else "TV Show",
                batch_popup, batch_body, lambda: STORE.cfg or {},
                lambda: render_rows(), lambda items: remove_picked(items),
                lambda items: keep_picked(items))
            if auth.is_admin():
                picker.start_button()
            picker.make_bar()  # beside Select, so the eye stays put

        async def remove_picked(items):
            # Actor and ip are read before the await: the page context is lost after it.
            actor, ip = auth.username_for_record(), auth.client_ip()
            try:
                auth.require_admin()
            except PermissionError as exc:
                data.log_refusal("remove", actor, ip, str(exc), kind=kind,
                                 items=len(items))
                _say(rows_container, str(exc), type="negative")
                return
            if not _execute_lock.acquire(blocking=False):
                data.log_refusal("remove", actor, ip, "a removal is already "
                                 "running", kind=kind, items=len(items))
                _say(rows_container, "A removal is already running - please "
                     "wait for it to finish.", type="warning")
                return
            client = ui.context.client
            refresh = tab_state_for(_current_client_id()).get("refresh_nav")
            started = time.time()
            out = None
            notice = None  # (message, notify kwargs) shown after the await
            try:
                out = await nicegui_run.io_bound(
                    STORE.remove_many, kind, items, by=actor, ip=ip)
            except broomarr.ServiceUnreachable as exc:
                err = data.ServiceError.from_unreachable(exc)
                notice = ("Run stopped: %s. %s" % (err.title, err.steps[0]),
                          {"type": "negative", "timeout": 0,
                           "close_button": True})
            finally:
                STORE.record_removal_actor(None, actor, since=started)
                _execute_lock.release()
            with on_page(client):
                if notice is not None:
                    ui.notify(notice[0], **notice[1])
                picker.picked.clear()
                render_rows()
                if refresh is not None:
                    refresh()
                if out is not None:
                    picker.result(out)

        def keep_picked(items):
            def yes():
                refresh = tab_state_for(
                    _current_client_id()).get("refresh_nav")

                def drop(gone):
                    safe_items[:] = [i for i in safe_items
                                     if i["id"] != gone["id"]]

                for item_ in items:
                    do_protect(kind, item_, container, drop)
                render_rows()
                if refresh is not None:
                    refresh()

            _ask(container, "Protect %d titles?" % len(items), view.KEEP_DETAIL,
                 "Yes",
                 "Keeps these titles for good and tags each one keep in Sonarr "
                 "or Radarr. None is removed.", yes)

        # One popup per table, rebuilt on each open (see _item_popup). Its
        # Remove button calls do_remove directly: no second dialog.
        popup, popup_body = _make_popup()

        visible = []  # the posters on screen, in reading order

        def open_popup(item_, shift=False, link=True):
            if picker.active:
                picker.toggle(item_, visible, shift)
                return
            with perflog.timed("popup-build"):
                _item_popup(popup_body, popup, kind, item_,
                            item_["id"] in _removed_for(kind), do_remove, keep)
            popup.open()
            if link:  # on page load the URL already names it
                _link_title(kind, view.title_id(kind, item_))

        def keep(kind_, item_):
            # Resolved before the redraw deletes the clicked button.
            refresh = tab_state_for(_current_client_id()).get("refresh_nav")

            def kept(gone):
                safe_items[:] = [i for i in safe_items if i["id"] != gone["id"]]
                render_rows()
                if refresh is not None:
                    refresh()

            _ask_keep(container, kind_, item_, kept)

        async def do_remove(kind_, item_):
            # Actor and ip are read before the await: the page context is lost after it.
            actor, ip = auth.username_for_record(), auth.client_ip()
            try:
                auth.require_admin()
            except PermissionError as exc:
                data.log_refusal("remove", actor, ip, str(exc), kind=kind_,
                                 title=item_.get("title"))
                ui.notify(str(exc), type="negative")
                return
            # Module-level lock (re-entrancy guard): a double-click or a
            # second tab must not start a second execute() run at once.
            if not _execute_lock.acquire(blocking=False):
                data.log_refusal("remove", actor, ip, "a removal is already "
                                 "running", kind=kind_,
                                 title=item_.get("title"))
                ui.notify("A removal is already running - please wait for "
                          "it to finish.", type="warning")
                return
            # Resolved before the await: render_rows() deletes the clicked
            # button and with it the slot context.
            client = ui.context.client
            refresh = tab_state_for(_current_client_id()).get("refresh_nav")
            # The popup body is cleared when another poster opens mid-run,
            # so notifications go through the rows container, which stays.
            # A re-render can delete the container too, so say() falls back
            # to the page root (see on_page) in that case.
            host = rows_container

            def say(message, **kwargs):
                if host.is_deleted:
                    with client.layout:
                        ui.notify(message, **kwargs)
                else:
                    with host:
                        ui.notify(message, **kwargs)

            notice = None  # (message, notify kwargs) shown after the await

            started = time.time()
            try:
                # Off the event loop: the delete calls are network I/O.
                result = await nicegui_run.io_bound(STORE.remove, kind_, item_,
                                                    by=actor, ip=ip)
                if result["removed"]:
                    words, tone = view.removal_message(
                        result, kinds=[kind_] * len(result["removed"]))
                    stay = ({} if tone == "positive"
                            else {"timeout": 0, "close_button": True})
                    notice = (words, dict(type=tone, **stay))
                else:
                    notice = ("Nothing was removed - the item is no longer "
                              "safe to delete. Scan again to refresh.",
                              {"type": "warning"})
            except data.reclaim.ReclaimError as exc:
                notice = ("Run aborted: %s" % exc, {"type": "negative"})
            except broomarr.ServiceUnreachable as exc:
                err = data.ServiceError.from_unreachable(exc)
                notice = ("Run stopped: %s. Anything already removed is in "
                          "History. %s" % (err.title, err.steps[0]),
                          {"type": "negative", "timeout": 0,
                           "close_button": True})
            finally:
                # Also after an abort: whatever was removed has an owner.
                STORE.record_removal_actor(None, actor, since=started)
                _execute_lock.release()
            # The page can be re-rendered during the run (tab switch, another
            # poster), so the post-await UI goes through the live page root.
            with on_page(client):
                if notice is not None:
                    say(notice[0], **notice[1])
                render_rows()
                if refresh is not None:
                    refresh()

        rows_container =ui.column().classes("w-full").props(
            "data-testid=table-%s" % kind)

        def render_rows():
            rows_container.clear()
            # Re-read the queue fresh so an item removed here, from another
            # tab or by the CLI leaves the list straight away.
            removed = _removed_for(kind)
            safe_items[:] = [i for i in safe_items if i["id"] not in removed]
            picker.refresh(safe_items)
            chip_host.clear()
            with chip_host:
                _summary_chips([] if stale else view.summary_chips(
                    status.dashboard_stats(STORE.load_cached_scan())[
                        "movies" if kind == "movie" else kind]))
            with rows_container:
                query = (search.value or "").strip()
                items = view.filter_sort(safe_items, query, sort.value,
                                         order["descending"])
                if not items:
                    _render_empty_state(kind, safe_items, held, scanned, query)
                    return
                shown, left = view.page(items, shown_limit[0])
                visible[:] = shown
                with perflog.timed("render-rows", items=len(shown)):
                    with ui.element("div").classes(
                            "bm-posters bm-selecting" if picker.active
                            else "bm-posters"):
                        for item in shown:
                            _poster_tile(kind, item, open_popup,
                                         picker.state(item))
                if left:
                    def more():
                        shown_limit[0] += view.BATCH
                        render_rows()

                    chrome.tip_button(
                        "Show %d more" % min(view.BATCH, left),
                        "Shows the next %d titles in this list. Nothing is "
                        "removed." % min(view.BATCH, left),
                        on_click=more).props(
                        "outline no-caps data-testid=show-more-%s" % kind)

        def fresh_list():
            # A new search or sort starts from the first batch.
            shown_limit[0] = view.BATCH
            render_rows()

        search.on_value_change(lambda _: fresh_list())
        def field_changed(_):
            # Each field starts in its natural direction (Title A to Z).
            order["descending"] = view.natural_direction(sort.value)
            sync_direction()
            fresh_list()

        sort.on_value_change(field_changed)
        render_rows()
        match = _pending_title([(kind, view.title_id(kind, i), i)
                                for i in safe_items])
        if match is not None:
            open_popup(match, link=False)


def _review_view():
    """Which list a review tab shows on this page: 'watched' or 'unwatched'."""
    return tab_state_for(_current_client_id()).get("view", "watched")


def _pick_view(name):
    """The toggle: show the other list. The address bar follows it, so a
    reload or a shared link keeps the view."""
    client_id = _current_client_id()
    state = tab_state_for(client_id)
    state["view"] = name
    _replace_url(view.title_url(state.get("key"), view=name))
    build_active_tab(client_id)


def _view_toggle(kind, watched_count, unwatched_count, which):
    """The two-way toggle under a review tab's title. The Unwatched button's
    tooltip is the rule, with the configured days. One list at a time."""
    counts = {"watched": watched_count, "unwatched": unwatched_count}
    tips = {"watched": "Shows the titles the last scan kept safe to remove.",
            "unwatched": view.rule_line(kind, STORE.cfg or {})}
    with ui.row().classes("items-center").props(
            'data-testid=view-toggle role=group aria-label="Which list"').style(
            "gap:8px;flex-wrap:wrap;"):
        for name in view.VIEWS:
            active = name == which
            chrome.tip_button(
                view.view_label(name, counts[name]), tips[name],
                on_click=lambda _, n=name: _pick_view(n)).props(
                "%s no-caps data-testid=view-%s aria-pressed=%s"
                % ("unelevated" if active else "outline", name,
                   "true" if active else "false"))


def _build_review(container, kind, scan):
    """TV Shows or Movies. Only one list is ever rendered, so Select and
    multi-remove cannot mix the Watched and the Unwatched list."""
    key = "tv" if kind == "tv" else "movies"
    section = (scan or {}).get(key) or {}
    which = _review_view()
    watched = section.get("safe", [])
    unwatched = section.get("stale", [])

    def top():
        _view_toggle(kind, len(watched), len(unwatched), which)

    if which == "unwatched":
        _build_review_table(container, kind, unwatched, 0,
                            scanned="stale" in section, stale=True,
                            stale_error=section.get("stale_error"), top=top)
        return
    _build_review_table(container, kind, watched,
                        len(section.get("blocked", [])),
                        scanned=scan is not None,
                        chips=view.summary_chips(
                            status.dashboard_stats(scan)[key]),
                        top=top)


def _build_tv(container):
    _build_review(container, "tv", STORE.load_cached_scan())


def _build_movies(container):
    scan = STORE.load_cached_scan()
    movies = (scan or {}).get("movies")
    with container:
        if movies is None:
            ui.label(TAB_LABELS["movies"]).classes("text-lg font-bold")
            if STORE.ensure_libraries() and STORE.movie_lib is None:
                ui.label("Radarr is not configured in config.json - "
                        "Movies are optional. Set radarr_url and "
                        "radarr_api_key to enable this tab.")
                return
    _build_review(container, "movie", scan)


def _run_search(scan, query):
    """Off the event loop: the Sonarr/Radarr/Tautulli reads are network I/O."""
    STORE.ensure_libraries()
    return search_lib.search(STORE.lib, STORE.movie_lib, scan, query)


def _when(epoch):
    if not epoch:
        return "never"
    return datetime.datetime.fromtimestamp(epoch).strftime("%d %b %Y")


async def _search_remove(kind, item, rerun):
    """Remove for a Search result: the same admin check, run lock, STORE
    remove and notices as a review tab's Remove. Only a popup's Remove button
    reaches here; reclaim re-checks every interlock, including the tick."""
    actor, ip = auth.username_for_record(), auth.client_ip()
    try:
        auth.require_admin()
    except PermissionError as exc:
        data.log_refusal("remove", actor, ip, str(exc), kind=kind,
                         title=item.get("title"))
        ui.notify(str(exc), type="negative")
        return
    if not _execute_lock.acquire(blocking=False):
        data.log_refusal("remove", actor, ip, "a removal is already running",
                         kind=kind, title=item.get("title"))
        ui.notify("A removal is already running - please wait for it to "
                  "finish.", type="warning")
        return
    client = ui.context.client
    started = time.time()
    notice = None
    try:
        result = await nicegui_run.io_bound(STORE.remove, kind, item,
                                            by=actor, ip=ip)
        if result["removed"]:
            words, tone = view.removal_message(
                result, kinds=[kind] * len(result["removed"]))
            stay = {} if tone == "positive" else {"timeout": 0,
                                                  "close_button": True}
            notice = (words, dict(type=tone, **stay))
        else:
            notice = ("Nothing was removed - the item is no longer safe to "
                      "delete. Scan again to refresh.", {"type": "warning"})
    except data.reclaim.ReclaimError as exc:
        notice = ("Run aborted: %s" % exc, {"type": "negative"})
    except broomarr.ServiceUnreachable as exc:
        err = data.ServiceError.from_unreachable(exc)
        notice = ("Run stopped: %s. Anything already removed is in History. "
                  "%s" % (err.title, err.steps[0]),
                  {"type": "negative", "timeout": 0, "close_button": True})
    finally:
        STORE.record_removal_actor(None, actor, since=started)
        _execute_lock.release()
    with on_page(client):
        if notice is not None:
            ui.notify(notice[0], **notice[1])
    if rerun is not None:
        await rerun()


def _search_open_manual(row, rerun):
    """The confirmation for a "Not on a list" title: who played it, an
    unticked "I watched this elsewhere" box, and a Remove that stays off
    until the box is ticked (view.manual_remove_enabled)."""
    item = row["manual"]
    kind = item["kind"]
    admin = auth.is_admin()
    dialog, body = _make_popup()
    body.clear()
    with body:
        ui.label(item["title"]).classes("text-lg font-bold").props(
            "data-testid=search-manual-title")
        ui.label("Not on a list: %s" % row["reason"]).style(
            "color:var(--text-secondary);font-size:16px;")
        ui.label("Who played it, according to Tautulli. Offline or other-device "
                 "viewing is not always recorded, so check before you tick.")
        players = item["players_view"]
        if not players:
            ui.label("Tautulli has no play recorded for this title.")
        for p in players:
            if p["watched"] is None:
                what = "%d episode(s)" % p["episodes"]
            else:
                what = "watched" if p["watched"] else "not watched"
            ui.label("%s: %s, last played %s"
                     % (p["user"], what, _when(p["last"]))).props(
                "data-testid=search-player")
        tick = ui.checkbox("I watched this elsewhere (offline, another device "
                           "or a disc)").props("data-testid=search-elsewhere")
        with ui.element("div").classes("bm-popup-foot"):
            if admin:
                async def press():
                    dialog.close()
                    await _search_remove(
                        kind, dict(item, watched_elsewhere=bool(tick.value)),
                        rerun)

                remove = chrome.tip_button(
                    view.REMOVE_LABEL,
                    "Deletes this title's files. Enabled only after you tick the "
                    "box above, and every live check runs again before anything "
                    "is deleted.",
                    icon="delete_outline", on_click=press).props(
                    "color=negative unelevated no-caps "
                    "data-testid=search-manual-remove").style("font-size:17px;")
                remove.bind_enabled_from(
                    tick, "value",
                    backward=lambda t: view.manual_remove_enabled(t, admin))
            chrome.tip_button(
                "Close", "Closes this window. Nothing is changed.",
                on_click=dialog.close).props(
                "flat no-caps data-testid=popup-close").style("font-size:17px;")
    dialog.open()


def _search_open_listed(kind, item, rerun):
    """A Watched or Unwatched result opens the review tabs' own popup."""
    dialog, body = _make_popup()
    _item_popup(body, dialog, kind, item, item["id"] in _removed_for(kind),
                lambda k, i: _search_remove(k, i, rerun), None)
    dialog.open()


def _search_row(row, rerun):
    kind = "tv" if row["kind"] == "tv" else "movie"
    gb = "%.1f GB" % (row["size_bytes"] / 1e9)
    with ui.row().classes("items-center w-full").props(
            "data-testid=search-row-%s-%s" % (kind, row["id"])).style(
            "gap:12px;flex-wrap:wrap;"):
        ui.label("TV Show" if kind == "tv" else "Movie").style(
            "color:var(--text-secondary);font-size:15px;min-width:70px;")
        ui.label(row["title"]).style("font-weight:600;font-size:17px;")
        ui.label(gb).style("color:var(--text-secondary);font-size:15px;")
        ui.label(view.search_status_label(row["status"])).props(
            "data-testid=search-status-%s" % row["status"]).style(
            "font-size:16px;")
        if row["status"] == "not_listed" and row["reason"]:
            ui.label(row["reason"]).style("color:var(--text-secondary);"
                                          "font-size:14px;")
        if row["item"] is not None:
            chrome.tip_button(
                "Open", "Opens this title's popup, the same one the review "
                "tabs use.",
                on_click=lambda _: _search_open_listed(kind, row["item"],
                                                       rerun)).props(
                "outline no-caps data-testid=search-open-%s-%s"
                % (kind, row["id"])).style("font-size:16px;")
        elif row["manual"] is not None:
            chrome.tip_button(
                "Check and remove", "Shows who played this title and asks you to "
                "confirm you watched it elsewhere before anything can be removed.",
                on_click=lambda _: _search_open_manual(row, rerun)).props(
                "outline no-caps data-testid=search-open-manual-%s-%s"
                % (kind, row["id"])).style("font-size:16px;")


def _build_search(container):
    """One box over every TV show and film in Sonarr and Radarr. The rows
    show each title's status; Watched and Unwatched open the review popup,
    Not on a list opens the confirmation, and Protected has no Remove."""
    with container:
        ui.label(TAB_LABELS["search"]).classes("text-lg font-bold")
        box = ui.input(placeholder="Title, TV Show or Movie").props(
            "data-testid=search-input clearable").style("min-width:320px;")
        results = ui.column().classes("w-full").style("gap:8px;")

        async def run():
            query = (box.value or "").strip()
            scan = STORE.load_cached_scan()
            try:
                out = await nicegui_run.io_bound(_run_search, scan, query)
            except broomarr.ServiceUnreachable as exc:
                ui.notify("Search could not reach a service: %s" % exc,
                          type="negative")
                return
            results.clear()
            with results:
                if not query:
                    ui.label("Type part of a title to search.")
                elif not out["total"]:
                    ui.label("No TV Show or Movie title contains that.")
                else:
                    if out["total"] > out["limit"]:
                        ui.label("Showing the first %d of %d matches. Type more "
                                 "of the title to narrow it."
                                 % (out["limit"], out["total"]))
                    for row in out["rows"]:
                        _search_row(row, run)

        box.on("keydown.enter", run)
        chrome.tip_button("Search", "Looks for titles that contain the words "
                          "you typed. Nothing is removed by searching.",
                          on_click=run).props(
            "unelevated no-caps data-testid=search-go")


def _build_protected(container):
    with container:
        ui.label(TAB_LABELS["protected"]).classes("text-lg font-bold")
        ui.label("Titles you keep for good. They stay on disk and are left "
                 "out of the other lists.").style(
            "color:var(--text-secondary);")
        entries, error = STORE.protected()
        if error:
            ui.label(error).props(
                "data-testid=protected-error role=alert").style(
                "color:%s;" % RED_COLOR)
            return
        if not entries:
            ui.label("Nothing is protected yet. Press Protect on any title to "
                     "keep it.").props("data-testid=empty-protected")
            return
        client_id = _current_client_id()
        admin = auth.is_admin()

        def ask_unprotect(row):
            _ask(container, "Stop protecting %s?" % row["title"],
                 "It goes back to the normal checks.", "Unprotect",
                 "Stops protecting this title, removes its keep tag in Sonarr "
                 "or Radarr, and puts it back in the normal checks.",
                 lambda: do_unprotect(row, container,
                                      lambda: build_active_tab(client_id)))

        popup, popup_body = _make_popup()
        events = actors.read()

        def owner(row):
            return actors.shown(
                actors.protected_by(events, row["kind"], row["id"],
                                    row["title"]),
                (STORE.cfg or {}).get("local_user_name"))

        def open_popup(row, src, link=True):
            kind = row["kind"]
            item = STORE.link_item(row)
            facts = [("Type", row["kind_label"]), ("Protected", row["added"]),
                     ("Protected by", owner(row) or "not recorded")]
            if "size_gb" in item:  # a scanned title, not just the link ids
                facts += view.evidence_facts(kind, item)
            action = ("Unprotect", "unprotect-%s-%s" % (kind, row["id"]),
                      lambda: ask_unprotect(row),
                      "Stops protecting this title and puts it back in the "
                      "normal checks. Its keep tag is removed in Sonarr or Radarr.",
                      ) if admin else None
            _record_popup(popup_body, popup, row["title"], src,
                          view.service_links(kind, item,
                                             STORE.cfg or {}),
                          facts, [], action)
            popup.open()
            if link:
                _link_title(kind, row["title_id"])

        rows = view.protected_rows(entries)
        with ui.element("div").classes("bm-posters"):
            for row in rows:
                src = "/poster/%s/%s" % (row["kind"], row["id"])
                _record_tile(row["testid"], row["title"], src, "KEPT",
                             row["added"], owner(row),
                             lambda r=row, s=src: open_popup(r, s))
        match = _pending_title([(r["kind"], r["title_id"], r) for r in rows])
        if match is not None:
            open_popup(match, "/poster/%s/%s" % (match["kind"], match["id"]),
                       link=False)


def _build_history(container):
    with container:
        ui.label(TAB_LABELS["history"]).classes("text-lg font-bold")
        ui.label("Everything Broomarr has removed. "
                "Read-only.").style("color:var(--text-secondary);")
        history = STORE.history()
        try:
            STORE.ensure_libraries()
        except data.ConfigError:
            pass  # History still lists; it just has no links or name.
        local_name = (STORE.cfg or {}).get("local_user_name")
        if not history:
            ui.label("Nothing has been removed yet.")
            return
        popup, popup_body = _make_popup()

        def open_popup(record, src, link=True):
            facts, lines = view.history_detail(
                record, (STORE.cfg or {}).get("local_user_name"))
            evidence = record.get("evidence") or {}
            # Gone from Sonarr and Radarr, so only Tautulli still has a page.
            links = view.service_links(
                record.get("kind"),
                {"title": record["title"],
                 "rating_key": evidence.get("rating_key"),
                 "seerr_id": record.get("seerr_id")}, STORE.cfg or {})
            _record_popup(popup_body, popup, record["title"], src, links,
                          facts, lines)
            popup.open()
            if link:
                _link_title("history", view.title_id("history", record))

        with ui.element("div").classes("bm-posters"):
            for record in sorted(history,
                                 key=lambda r: -r.get("removed_at", 0)):
                src = "/poster-removed/%s" % record.get("item_id")
                when = datetime.datetime.fromtimestamp(
                    record.get("removed_at", 0)).strftime("%d/%m/%Y")
                by = actors.shown(record.get("removed_by"), local_name)
                _record_tile(
                    "row-history-%s" % record.get("item_id"), record["title"],
                    src, view.removed_badge(record), when, by,
                    lambda r=record, s=src: open_popup(r, s))
        match = _pending_title([("history", view.title_id("history", r), r)
                                for r in history])
        if match is not None:
            open_popup(match, "/poster-removed/%s" % match.get("item_id"),
                       link=False)



def _build_settings(container):
    """Read-only: the one value that decides removals, shown so a person can
    see it. Changing it is a config.json edit, named in the caption."""
    cfg = STORE.ensure_libraries()
    value = view.watcher_value(cfg)
    with container:
        ui.label(TAB_LABELS["settings"]).classes("text-lg font-bold")
        with ui.column().style("max-width:320px;width:100%;gap:6px;"):
            ui.select([value], value=value, label="Watcher").props(
                "outlined disable data-testid=settings-watcher").classes(
                "w-full")
            ui.label(view.SETTINGS_CAPTION).style(
                "color:var(--text-secondary);font-size:14px;")


BUILDERS = {
    "dashboard": _build_dashboard,
    "tv": _build_tv,
    "movies": _build_movies,
    "search": _build_search,
    "protected": _build_protected,
    "history": _build_history,
    "settings": _build_settings,
}

# Per-client tab state (GUI-11). This used to be one module-level dict
# shared by every browser session, so a rebuild in one tab repainted
# whichever session had navigated last. Keyed by NiceGUI client id now;
# an entry is dropped when its client is deleted.
_TAB_STATE = {}


def tab_state_for(client_id):
    return _TAB_STATE.setdefault(client_id, {"container": None, "key": None})


def forget_client(client_id):
    _TAB_STATE.pop(client_id, None)


def _current_client_id():
    return ui.context.client.id


def build_active_tab(client_id):
    """Rebuild one client's tab on that client's page root. Callers pass the
    client id. The rebuild never looks the client up through the current
    slot: a caller is often a button inside the container this clears, and
    that slot is gone once the clear runs."""
    state = tab_state_for(client_id)
    key, container, page = state["key"], state["container"], state.get("page")
    if container is None or key is None or page is None:
        return
    with chrome.on_page(page):
        _fill_tab(state, key, container)


def _fill_tab(state, key, container):
    container.clear()
    # The ?title= the page opened with is used by the first build only.
    state["open_title"] = state.pop("title", None)
    try:
        if key in REVIEW_KEYS:
            render_watcher_banner(container)
            render_service_error(container)
        with perflog.timed("tab-build:" + key):
            BUILDERS[key](container)
    except data.ConfigError as exc:
        container.clear()
        render_config_error(exc, container)
    state["open_title"] = None
    # Every queue change (flag, cancel, remove) ends in a rebuild, so the
    # sidebar count is refreshed here rather than only at page load.
    refresh_nav = state.get("refresh_nav")
    if refresh_nav is not None:
        refresh_nav()


def status_json():
    """GET /status.json - read-only drive handle (GUI-3). Refuses an
    anonymous caller itself when gui_users is configured, on top of the
    login middleware, so the gate does not depend on middleware order."""
    if auth.is_enabled() and auth.current_user() is None:
        return JSONResponse({"error": "login required"}, status_code=401)
    return JSONResponse(status.build_status(STORE, TAB_LABELS, demo=DEMO,
                                         build_id=BUILD_ID))


app.add_api_route("/status.json", status_json, methods=["GET"])


def _login_refusal():
    if auth.is_enabled() and auth.current_user() is None:
        return JSONResponse({"error": "login required"}, status_code=401)
    return None


def state_json():
    """GET /state.json - every tab's rendered rows and counts as data."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    return JSONResponse({**status.envelope(STORE), "build_id": BUILD_ID,
                         "demo": bool(DEMO),
                         "tabs": status.all_tab_states(STORE, TAB_LABELS)})


def tab_state_json(tab: str):
    """GET /state/<tab>.json - one tab; 404 for a tab that does not exist."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    payload = status.tab_state(STORE, tab, TAB_LABELS)
    if payload is None:
        return JSONResponse({"error": "unknown tab"}, status_code=404)
    return JSONResponse(payload)


def api_build():
    """GET /api/build - {line, boot_id}: the footer's build line and this
    process's boot id. An open page reloads itself when boot_id changes."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    return JSONResponse({"line": chrome.footer_text(), "boot_id": BUILD_ID})


def debug_state_json():
    """GET /__debug/state - the server's whole view in one read-only
    payload for an agent: status snapshot, every tab's state, boot id. The
    guard already limits it to loopback hosts."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    return JSONResponse({
        "status": status.build_status(STORE, TAB_LABELS, demo=DEMO,
                                      build_id=BUILD_ID),
        "tabs": status.all_tab_states(STORE, TAB_LABELS),
        "boot_id": BUILD_ID, "build_line": chrome.footer_text()})


def api_manifest():
    """GET /api/manifest.json - the read-only route list (gui/manifest.py)."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    return JSONResponse(manifest.build())


app.add_api_route("/api/build", api_build, methods=["GET"])
app.add_api_route("/api/manifest.json", api_manifest, methods=["GET"])


def favicon_svg():
    """GET /favicon.svg - the violet broom icon."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    return Response(favicon.svg(),
                    media_type="image/svg+xml")


app.add_api_route("/favicon.svg", favicon_svg, methods=["GET"])


def poster(kind: str, item_id: str):
    """GET /poster/<kind>/<id> - one item's cover art (gui/posters.py).
    Bad kind or id is 404; a missing or failed cover is the placeholder."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    number = posters.parse_id(item_id)
    if kind not in posters.KINDS or number is None:
        return Response("not found", status_code=404, media_type="text/plain")
    body, content_type = posters.fetch(STORE, kind, number)
    return Response(body, media_type=content_type, headers={
        "Cache-Control": posters.cache_control(content_type)})


app.add_api_route("/poster/{kind}/{item_id}", poster, methods=["GET"])


def removed_poster(item_id: str):
    """GET /poster-removed/<history item id> - the cover of a removed title
    (posters.removed_cover). An id History does not hold is 404."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    record = next((r for r in STORE.history()
                   if str(r.get("item_id")) == item_id), None)
    if record is None:
        return Response("not found", status_code=404, media_type="text/plain")
    body, content_type = posters.removed_cover(STORE, record)
    return Response(body, media_type=content_type, headers={
        "Cache-Control": posters.cache_control(content_type)})


app.add_api_route("/poster-removed/{item_id}", removed_poster, methods=["GET"])

CLIENT_LOG = clientlog.ClientLog()


async def client_log(request: Request):
    """POST /__log - a page's [app-error] message into the daily client log.
    The guard has already required the same origin and the per-launch
    token; this only bounds and records. 204 written, 429 rate limited."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    try:
        body = await request.json()
        message = body["message"]
    except Exception:
        return JSONResponse({"error": "message required"}, status_code=400)
    if not isinstance(message, str) or not message.strip():
        return JSONResponse({"error": "message required"}, status_code=400)
    source = body.get("source") if isinstance(body.get("source"), str) else ""
    if not CLIENT_LOG.record(message, source):
        return JSONResponse({"error": "rate limited"}, status_code=429)
    return Response(status_code=204)


app.add_api_route("/__log", client_log, methods=["POST"])
app.add_api_route("/__debug/state", debug_state_json, methods=["GET"])
app.add_api_route("/state.json", state_json, methods=["GET"])
app.add_api_route("/state/{tab}.json", tab_state_json, methods=["GET"])


@ui.page("/")
def index(tab: str = "dashboard", title: str = ""):
    ui.add_head_html(tokens.style_block())
    ui.add_head_html(guard.token_meta())
    client = ui.context.client
    client_id = client.id
    client.on_delete(lambda: forget_client(client_id))
    # ?view= is read here: NiceGUI binds page arguments by name only, and
    # the name 'view' is the module. Old ?tab=stale links land on Unwatched.
    tab, which, title = view.current_location(
        tab, client.request.query_params.get("view", ""), title)
    if tab not in BUILDERS:
        tab = "dashboard"
    # Visible focus rings everywhere - the accessibility finding
    # was not limited to the destructive Remove press,
    # and this is the cheap global fix for all of it.
    ui.add_head_html("<style>%s</style>" % chrome.base_css())
    ui.add_head_html(chrome.error_handler_html())
    ui.add_head_html('<link rel="icon" type="image/svg+xml" '
                     # the query stops a browser reusing an older icon
                     'href="/favicon.svg?v=violet">')

    # window.__debug (GUI-3): the same snapshot /status.json serves, plus
    # the active tab, so a browser agent can read state without scraping.
    chrome.render_footer()
    problem = STORE.config_problem()
    if problem is not None:
        render_config_error(problem)
        return
    snapshot = status.build_status(STORE, TAB_LABELS, demo=DEMO,
                                         build_id=BUILD_ID)
    snapshot["active_tab"] = tab
    ui.add_head_html(hot_reload.reload_snippet(BUILD_ID))
    ui.add_head_html(debug_handle.script(snapshot, tab))

    with ui.row().classes("w-full no-wrap bm-shell").style(
            "gap:0;align-items:stretch;"):
        with ui.column().classes("bm-side").props(
                "role=tablist aria-orientation=vertical").style(
                "width:240px;background:var(--bg-sidebar);padding:16px 0;"
                "min-height:100vh;gap:4px;"):
            with ui.row().classes("items-center no-wrap").style(
                    "padding:0 16px;gap:10px;"):
                ui.element("img").props(
                    'src=/favicon.svg alt="" width=40 height=40').style(
                    "width:40px;height:40px;flex:0 0 auto;")
                ui.label("Broomarr").classes("font-bold").style(
                    "font-size:32px;line-height:1.1;")
            if DEMO:
                ui.label("DEMO DATA").props("data-testid=demo-badge").style(
                    "margin:0 16px;background:%s;color:var(--on-accent);padding:1px 8px;"
                    "border-radius:10px;font-size:14px;font-weight:700;"
                    "width:fit-content;" % AMBER_COLOR)
            if DEMO and STORE.scenario:
                ui.label("FIXTURE: %s" % STORE.scenario).props(
                    "data-testid=fixture-banner role=note").style(
                    "margin:0 16px;border:1px dashed %s;color:%s;"
                    "padding:1px 8px;border-radius:3px;font-size:14px;"
                    "font-weight:700;width:fit-content;"
                    % (AMBER_COLOR, AMBER_COLOR))
            # The tooltip sits beside the button, so it never covers the menu.
            scan_button = chrome.tip_button(
                "Scan", "Reads your libraries and watch history to find what "
                "is safe to remove. Deletes nothing.",
                tip_props='anchor="center right" self="center left"').props(
                "unelevated no-caps icon=refresh "
                "data-testid=rescan-button").style(
                "margin:8px 16px 0;width:calc(100% - 32px);"
                "font-size:16px;font-weight:600;").classes("bm-scan")
            if STORE.scan_in_flight:
                scan_button.set_text("Scanning...")
                scan_button.props("disable")
            age_label = ui.label("").props("data-testid=scan-banner")

            async def do_rescan():
                client = ui.context.client
                actor, ip = auth.username_for_record(), auth.client_ip()
                # Off the event loop: a full library scan can take minutes.
                scan_button.set_enabled(False)
                scan_button.set_text("Scanning...")
                try:
                    with perflog.timed("scan"):
                        await nicegui_run.io_bound(STORE.run_scan,
                                                   by=actor, ip=ip)
                    _mark_health_stale()
                    with on_page(client):
                        ui.notify("Scan complete.", type="positive")
                except data.ConfigError as exc:  # includes ServiceError
                    with on_page(client):
                        ui.notify("%s. %s" % (exc.title, exc.steps[0]),
                                  type="negative", timeout=0,
                                  close_button=True)
                except Exception as exc:
                    with on_page(client):
                        ui.notify("Scan failed: %s" % exc, type="negative",
                                  timeout=0, close_button=True)
                finally:
                    scan_button.set_text("Scan")
                    scan_button.set_enabled(True)
                with on_page(client):
                    refresh_nav()
                    build_active_tab(client_id)

            scan_button.on_click(do_rescan)

            if auth.is_enabled():
                user = auth.current_user()
                if user is not None:
                    with ui.row().classes("items-center justify-between"
                                          ).style("padding:4px 16px;"):
                        ui.label("%s (%s)" % (user["name"], user["role"])
                                ).style("color:var(--text-secondary);font-size:14px;")

                        def do_logout():
                            auth.log_logout(auth.username_for_record(),
                                            auth.client_ip())
                            auth.log_out()
                            ui.notify("Logged out.", type="positive")
                            ui.navigate.to("/login")

                        chrome.tip_button(
                            "Log out", "Signs you out of Broomarr on this browser.",
                            on_click=do_logout).props(
                            "flat dense no-caps size=sm")

            def switch(key, initial=False, which="watched"):
                tab_state_for(client_id)["key"] = key
                tab_state_for(client_id)["view"] = which
                group = next(g for g, keys in NAV_GROUPS if key in keys)
                header_label.set_text(view.header_text(group,
                                                       TAB_LABELS[key]))
                for nav_key, button in nav_buttons.items():
                    button.style(replace=view.nav_button_style(
                        nav_key == key))
                    if nav_key == key:
                        button.props("aria-current=page aria-selected=true")
                    else:
                        button.props(remove="aria-current")
                        button.props("aria-selected=false")
                build_active_tab(client_id)
                if not initial:
                    ui.run_javascript(
                        "if (window.__debug) window.__debug.active_tab = %s;"
                        "history.replaceState(null, '', %s);"
                        % (json.dumps(key), json.dumps(
                            view.title_url(key, view=which))))

            nav_buttons = {}
            for group_label, keys in NAV_GROUPS:
                if group_label != NAV_GROUPS[0][0]:
                    ui.separator().classes("bm-group").style(
                        "margin:6px 0;background:var(--border-card);")
                for key in keys:
                    nav_buttons[key] = chrome.tip_button(
                        TAB_LABELS[key], TAB_TIPS[key],
                        on_click=lambda _, k=key: switch(k)
                    ).props("flat no-caps align=left icon=%s data-testid=tab-%s "
                            "role=tab aria-selected=false"
                            % (view.TAB_ICONS[key], key)).style(
                        view.nav_button_style(False))

            def refresh_nav():
                age_days = STORE.scan_age_days()
                stale = age_days is None or age_days > status.STALE_SCAN_DAYS
                age_label.set_text(
                    STORE.scan_line(datetime.datetime.now()))
                age_label.style(replace="padding:0 16px 8px;font-size:14px;"
                                "color:%s;" % (
                                    AMBER_COLOR if stale
                                    else "var(--text-secondary)"))

            tab_state_for(client_id)["refresh_nav"] = refresh_nav
            refresh_nav()

        with ui.column().classes("w-full").style("gap:0;min-width:0;"):
            header_bar = ui.row().classes("bm-sr-only").props(
                "data-testid=header-bar")
            with header_bar:
                header_label = ui.label("").props(
                    "data-testid=header-text aria-live=polite")
            with ui.column().classes("w-full bm-content").props(
                    "data-testid=tab-content").style(
                    "padding:16px;") as content:
                tab_state_for(client_id)["container"] = content
                tab_state_for(client_id)["page"] = client

    tab_state_for(client_id)["switch"] = switch
    # Matched against the items by the tab's builder, never echoed.
    tab_state_for(client_id)["title"] = title
    switch(tab, initial=True, which=which)


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="python -m gui.main")
    parser.add_argument("--demo", action="store_true",
                        help="serve invented fixture data, no network, "
                             "on a free port it prints")
    parser.add_argument("--port", type=int, default=None,
                        help="demo mode only: a fixed port instead of "
                             "a free one")
    parser.add_argument("--demo-scenario", choices=demo_mod.SCENARIOS,
                        default=None,
                        help="demo mode only: start in a named state, e.g. "
                             "watcher-mismatch, missing-config, never-scanned or service-down")
    args = parser.parse_args(argv)
    if args.port is not None and not args.demo:
        parser.error("--port is only valid together with --demo")
    if args.demo_scenario is not None and not args.demo:
        parser.error("--demo-scenario is only valid together with --demo")
    return args


def log_app(outcome):
    """App start or stop, with the build stamp of the running code."""
    actionlog.log("app", outcome, "system", build=build.STAMP,
                  demo=bool(DEMO))


def run_demo(port=None, scenario=None):
    """Demo mode: temp state dir, fixture services, no config.json, no
    login, loopback only, and never the live port."""
    global STORE, DEMO
    port = port or demo_mod.free_port()
    live_cfg = auth._load_cfg()
    demo_mod.check_port(port, live_cfg)
    if scenario == "missing-config":
        STORE = demo_mod.build_missing_config()
    else:
        STORE, _services = demo_mod.build(scenario=scenario)
        demo_mod.seed_protected(STORE)
    DEMO = True
    actionlog.set_directory(os.path.join(config.STATE_DIR, "logs"))
    CLIENT_LOG.directory = os.path.join(config.STATE_DIR, "logs")
    chrome.set_demo(True)
    posters.set_demo(True)
    # Auth stays off in demo whatever the live config says.
    auth.set_cfg_override(dict(demo_mod.DEMO_CFG))
    app.add_middleware(guard.GuardMiddleware)
    # Demo traffic (fixtures, ui_check, capture) stays in the temp state dir.
    app.add_middleware(access_log.AccessLogMiddleware,
                       directory=os.path.join(config.STATE_DIR, "logs"))
    if hot_reload.watch_enabled():
        hot_reload.start_watcher()
    log_app("start")
    app.on_shutdown(lambda: log_app("stop"))
    print("Broomarr demo listening on http://localhost:%d/" % port,
          flush=True)
    ui.run(title="Broomarr (demo)", host=config.DEFAULT_GUI_HOST, port=port,
           reload=False, favicon="\U0001F9F9", dark=True, show=False)


def run():
    # A missing or invalid config.json must not stop the GUI from
    # starting at all - the Dashboard's cached-scan view has always
    # worked without one, and every tab that actually needs config
    # already calls STORE.ensure_libraries() itself and fails there
    # instead. gui_host/gui_port/gui_storage_secret/gui_users all default
    # to "off" behaviour in that case.
    try:
        cfg = STORE.ensure_libraries()
    except data.ConfigError:
        cfg = {}

    host = guard.bind_host(config.gui_host(cfg),
                           cfg.get("gui_allow_non_loopback"))
    port = config.gui_port(cfg)
    storage_secret = cfg.get("gui_storage_secret")
    auth.set_trust_identity(host == "127.0.0.1")

    if auth.is_enabled(cfg):
        if not storage_secret:
            raise SystemExit(
                "config.json defines gui_users but no gui_storage_secret "
                "- generate a long random string for gui_storage_secret "
                "before enabling login.")
        # Registered before ui.run() so NiceGUI's own SessionMiddleware
        # and request-tracking middleware (added inside ui.run() below)
        # end up outermost and have already prepared the session by the
        # time this one runs - see gui/auth.py's RequireLoginMiddleware
        # docstring for why the order matters.
        app.add_middleware(auth.RequireLoginMiddleware)

    app.add_middleware(guard.GuardMiddleware,
                       extra_hosts=cfg.get("gui_allowed_hosts") or ())
    # Added last so it is outermost of ours and records guard and login
    # refusals with their real status. Logs to data/logs/access.jsonl.
    app.add_middleware(access_log.AccessLogMiddleware)
    if hot_reload.watch_enabled():
        hot_reload.start_watcher()
    log_app("start")
    app.on_shutdown(lambda: log_app("stop"))
    if tray.requested(port, live_port=port):
        tray.start(port, on_stop=app.shutdown)
    ui.run(title="Broomarr", host=host, port=port,
          storage_secret=storage_secret, reload=False,
          favicon="\U0001F9F9", dark=True, show=False)


if __name__ in {"__main__", "__mp_main__"}:
    logstamp.install()
    _args = parse_args(sys.argv[1:])
    if _args.demo:
        run_demo(_args.port, _args.demo_scenario)
    else:
        run()
