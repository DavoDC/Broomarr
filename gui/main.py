"""Broomarr GUI - NiceGUI app entry point.

Run:  python -m gui.main   (or scripts/run-gui.bat on Windows)

Six tabs behind a left nav, grouped by mutate-vs-observe, per
docs/design/gui-design.md: REVIEW (Dashboard, TV Shows, Movies, Blocked) is
read-only in the strict sense - nothing there can reach a write call to any
service, except flagging, which only ever writes the local hold-queue file.
RECLAIM (Hold Queue, History) is the only group whose code path can issue
an HTTP method other than GET, and that only happens inside reclaim.py,
called from the Hold Queue tab, never anywhere else.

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

from gui import access_log, auth, chrome, clientlog, config, data, debug_handle, favicon, tray, guard, hot_reload, manifest, status, tokens, view
from gui import demo as demo_mod

import reclaim  # noqa: E402
import broomarr  # noqa: E402 - gui.data puts src/ on sys.path first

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
    ("REVIEW", ["dashboard", "tv", "movies", "blocked"]),
    ("RECLAIM", ["hold", "history"]),
    ("HELP", ["howto"]),
]

TAB_LABELS = {
    "dashboard": "dashboard",
    "tv": "tv shows",
    "movies": "movies",
    "blocked": "blocked",
    "hold": "hold queue",
    "history": "history",
    "howto": "how it works",
}

# Colour discipline (docs/design/gui-design.md "Visual system"): red
# appears in exactly one place, the execute control in the Hold Queue.
SAFE_COLOR = "var(--safe)"
AMBER_COLOR = "var(--amber)"
SLATE_COLOR = "var(--slate)"
RED_COLOR = "var(--red)"


def _badge(text, color):
    return ('<span style="background:%s;color:var(--on-accent);padding:1px 8px;'
           'border-radius:10px;font-size:11px;font-weight:600;">%s</span>'
           % (color, text))


REVIEW_KEYS = NAV_GROUPS[0][1]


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
            "color:var(--text-secondary);font-size:12px;")


def _build_dashboard(container):
    with container:
        state = status.tab_state(STORE, "dashboard", TAB_LABELS)
        scan = STORE.load_cached_scan()
        client_id = _current_client_id()

        ui.label(state["headline"]["text"]).classes("bm-headline").props(
            "data-testid=status-line role=status aria-live=polite").style(
            "border-left-color:%s;"
            % tokens.tone(state["headline"]["tone"]))

        # Services: one dot each, filled in on load, Recheck to refresh.
        with ui.row().classes("w-full items-center").style(
                "gap:20px;").props("data-testid=services"):
            ui.label("Services").classes("bm-section")
            dots_row = ui.row().classes("items-center").style("gap:20px;")
            recheck_button = ui.button("Recheck").props(
                "outline dense data-testid=health-button")
            recheck_button.tooltip(
                "Tests that Sonarr, Radarr and Tautulli answer. Does not scan.")

        def paint_dots(results):
            dots_row.clear()
            with dots_row:
                for dot in view.service_dots(results):
                    _dot(dot["tone"], dot["name"], dot["detail"],
                         dot["shown"])

        async def do_check():
            recheck_button.set_enabled(False)
            recheck_button.set_text("Checking...")
            try:
                try:
                    results = await nicegui_run.io_bound(STORE.check_health)
                except data.ConfigError as exc:
                    ui.notify(exc.title, type="negative", timeout=0,
                              close_button=True)
                    return
                except Exception as exc:
                    ui.notify("Health check failed: %s" % exc,
                              type="negative", timeout=0,
                              close_button=True)
                    return
                _HEALTH.update(at=time.time(), results=results)
                paint_dots(results)
            finally:
                recheck_button.set_text("Recheck")
                recheck_button.set_enabled(True)

        recheck_button.on_click(do_check)
        paint_dots(_HEALTH["results"] if _health_fresh() else None)
        if not _health_fresh() and scan:
            ui.timer(0.2, do_check, once=True)

        if not scan:
            with ui.column().style(view._card_style()):
                ui.label("The library has not been scanned yet in this "
                        "install. Click Scan to run the first one.")
            return

        for key, title in (("tv", "TV shows"), ("movies", "Movies")):
            tiles = state["stats"][key]
            if not tiles:
                continue
            ui.label(title).classes("bm-section").style("margin-top:8px;")
            with ui.element("div").classes("bm-grid"):
                for tile in tiles:
                    with ui.column().classes("bm-tile").props(
                            "data-testid=stat-%s" % tile["id"]):
                        ui.label(tile["value"]).classes("bm-num").style(
                            "color:%s;" % tokens.tone(tile["tone"]))
                        ui.label(tile["label"]).classes("bm-cap")

        preview = state["hold_preview"]

        def open_hold():
            tab_state_for(client_id)["switch"]("hold")

        with ui.row().classes("w-full items-center justify-between").style(
                "margin-top:8px;"):
            ui.label("Hold queue (%d)" % preview["total"]).classes(
                "bm-section").style(
                "border-left:3px solid %s;padding-left:8px;" % AMBER_COLOR)
            ui.button("Open hold queue", on_click=open_hold).props(
                "flat dense data-testid=hold-link")
        if not preview["items"]:
            ui.label("Nothing is in hold. Flag a safe item from the TV shows "
                     "or Movies tab to start one.").style(
                "color:var(--text-secondary);")
        hold_days = state["hold_days"]
        for item in preview["items"]:
            elapsed = hold_days - item["days_left"]
            pct = 100 if item["due"] else max(
                4, min(100, int(100.0 * elapsed / max(1, hold_days))))
            row = ui.row().classes("w-full items-center bm-link bm-hold-row").style(
                view._card_style("gap:16px;")).props(
                "data-testid=hold-preview-%s tabindex=0" % item["item_id"])
            row.on("click", open_hold)
            row.on("keydown.enter", open_hold)
            with row:
                ui.label(item["title"]).style("flex:1;min-width:0;")
                with ui.element("div").classes("bm-track").style(
                        "flex:0 0 28%;"):
                    ui.element("div").classes(
                        "bm-fill" + (" is-due" if item["due"] else "")).style(
                        "width:%d%%;" % pct)
                ui.label("ready for your decision" if item["due"]
                         else view.days_left_text(item["days_left"])).style(
                    "flex:0 0 11em;text-align:right;color:%s;" % (
                        SAFE_COLOR if item["due"] else AMBER_COLOR))
        if preview["total"] > len(preview["items"]):
            ui.label("and %d more, oldest shown first." % (
                preview["total"] - len(preview["items"]))).style(
                "color:var(--text-secondary);font-size:12px;")


def _reason_badge(safe, reasons):
    if safe:
        return _badge("SAFE", SAFE_COLOR)
    if len(reasons) <= 1:
        return _badge("CLOSE CALL", AMBER_COLOR)
    return _badge("BLOCKED", SLATE_COLOR)


def _render_empty_state(kind, safe_items, blocked_items, scanned,
                        show_blocked, query=""):
    state = view.empty_state(scanned, len(safe_items), len(blocked_items),
                             show_blocked, query, 0)
    key, message = state
    with ui.column().props("data-testid=empty-%s-%s" % (key, kind)).style(
            view._card_style("gap:4px;")):
        ui.label(message)


def _verdict_lines(evidence):
    """The verdict text for one evidence snapshot - the single rendering
    shared by the review drawer, the Hold Queue rows and History rows."""
    for line in view.evidence_verdict(evidence):
        ui.label(line)


def _why_expansion(record, testid):
    """Collapsed "why was this safe?" panel for a queue or history record,
    from the evidence snapshot persisted at flag time (GUI-34)."""
    with ui.expansion("why was this safe?").props(
            "dense data-testid=%s" % testid).classes("w-full"):
        _verdict_lines(record.get("evidence"))


def _evidence_drawer(kind, item, quiet_days):
    """Right-hand drawer for one item: the scanned facts (view.
    evidence_facts) and the verdict reasons, exactly as scan() recorded
    them. Read-only; the Flag control stays on the row, not here."""
    with ui.dialog().props("position=right") as dialog:
        with ui.card().props(
                "data-testid=drawer-%s-%s" % (kind, item["id"])).style(
                "width:min(420px,100vw);height:100vh;overflow:auto;"
                "border-radius:0;gap:6px;"):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label(item["title"]).classes("text-lg font-bold")
                ui.button(icon="close", on_click=dialog.close).props(
                    "flat dense round aria-label=Close")
            ui.html(_reason_badge(item["safe"], item["reasons"]))
            for label, value in view.evidence_facts(kind, item, quiet_days):
                with ui.row().classes("w-full no-wrap").style("gap:8px;"):
                    ui.label(label).style(
                        "color:var(--text-secondary);font-size:12px;min-width:130px;")
                    ui.label(value).style("font-size:13px;")
            ui.label("Verdict").classes("text-sm font-bold").style(
                "margin-top:8px;color:var(--text-secondary);")
            _verdict_lines(item)
    return dialog


def _build_review_table(container, kind, safe_items, blocked_items,
                        scanned=True):
    # Per-build state: the checkbox below is the only thing that reads or
    # writes it, and every rebuild starts it unchecked.
    show_all_state = [False]
    with container:
        ui.label(TAB_LABELS["movies" if kind == "movie" else kind]).classes(
            "text-xl font-bold")
        if not safe_items and not blocked_items:
            _render_empty_state(kind, safe_items, blocked_items, scanned,
                                False)
            return

        with ui.row().classes("w-full items-center"):
            show_all = ui.checkbox(
                "Show blocked items too", value=show_all_state[0]).props(
                "data-testid=show-blocked-%s" % kind)
            search = ui.input(placeholder="Search titles").props(
                "dense outlined clearable aria-label=\"Search titles\" "
                "data-testid=search-%s" % kind)
            sort = ui.select(view.SORT_OPTIONS, value="default",
                             label="Sort").props(
                "dense outlined data-testid=sort-%s" % kind).style(
                "min-width:200px;")

        def on_flag(kind_, item_):
            try:
                auth.require_admin()
            except PermissionError as exc:
                ui.notify(str(exc), type="negative")
                return
            try:
                item_id = STORE.flag(kind_, item_)
            except data.reclaim.ReclaimError as exc:
                ui.notify(str(exc), type="negative")
                return
            # Resolved before render_rows(), which deletes the clicked
            # button and with it the slot context.
            refresh = tab_state_for(_current_client_id()).get("refresh_nav")
            ui.notify("Flagged %r for the hold queue (item %s)."
                      % (item_["title"], item_id), type="positive")
            render_rows()
            if refresh is not None:
                refresh()

        rows_container = ui.column().classes("w-full").props(
            "data-testid=table-%s" % kind)

        def render_rows():
            show_all_state[0] = show_all.value
            rows_container.clear()
            # Re-read the queue fresh so a flag from this tab (or another
            # tab, or the CLI) already on the books shows up immediately -
            # otherwise "Flag for removal" stays clickable after a
            # successful flag and a second click would just be silently
            # deduped by Queue.flag() with no visible feedback.
            queue = STORE.queue()
            flagged_ids = {
                record["service_id"]
                for record in queue.items.values()
                if record["state"] == "PENDING" and record["kind"] == kind
            }
            scan_at = (STORE.load_cached_scan() or {}).get("scanned_at")
            removed = view.removed_ids(kind, scan_at, queue.items,
                                       STORE.history())
            with rows_container:
                pool = safe_items + (blocked_items if show_all.value else [])
                query = (search.value or "").strip()
                items = view.filter_sort(pool, query, sort.value)
                if not items:
                    _render_empty_state(kind, safe_items, blocked_items,
                                        scanned, show_all.value, query)
                    return
                for item in items:
                    with ui.row().classes(
                            "w-full items-center").style(
                                view._card_style()).props(
                                    "data-testid=row-%s-%s"
                                    % (kind, item["id"])):
                        is_removed = item["id"] in removed
                        ui.html(_badge("REMOVED", SLATE_COLOR) if is_removed
                                else _reason_badge(item["safe"],
                                                   item["reasons"]))
                        with ui.column().style("flex:1 1 12em;min-width:min(12em,100%);"):
                            title = item["title"]
                            if item.get("year"):
                                title += " (%s)" % item["year"]
                            ui.label(title).classes("font-bold")
                            ui.label("%.1f GB" % item["size_gb"]).style(
                                "color:var(--text-secondary);font-size:12px;")
                        drawer = _evidence_drawer(kind, item, quiet_days)
                        ui.button("Evidence", on_click=drawer.open).props(
                            "outline dense data-testid=evidence-%s-%s"
                            % (kind, item["id"]))
                        if is_removed:
                            ui.label("Removed - scan to refresh").props(
                                "data-testid=removed-%s-%s"
                                % (kind, item["id"])).style(
                                "color:var(--text-secondary);font-size:12px;")
                        elif item["safe"]:
                            if item["id"] in flagged_ids:
                                label, props = view.flagged_button_props(
                                    kind, item["id"])
                                ui.button(label, on_click=lambda _: tab_state_for(
                                    _current_client_id())["switch"]("hold")
                                ).props(props)
                            elif auth.is_admin():
                                ui.button(
                                    "Flag for removal",
                                    on_click=lambda _, i=item: on_flag(
                                        kind, i)).props(
                                    "data-testid=flag-%s-%s"
                                    % (kind, item["id"]))
                            # A viewer sees the same evidence with no
                            # flag control at all.

        quiet_days = STORE.ensure_libraries().get("quiet_days", 14)
        show_all.on_value_change(lambda _: render_rows())
        search.on_value_change(lambda _: render_rows())
        sort.on_value_change(lambda _: render_rows())
        render_rows()


def _build_tv(container):
    scan = STORE.load_cached_scan()
    tv = (scan or {}).get("tv") or {}
    _build_review_table(container, "tv", tv.get("safe", []),
                        tv.get("blocked", []),
                        scanned=scan is not None)


def _build_movies(container):
    scan = STORE.load_cached_scan()
    movies = (scan or {}).get("movies")
    with container:
        if movies is None:
            ui.label(TAB_LABELS["movies"]).classes("text-lg font-bold")
            if STORE.ensure_libraries() and STORE.movie_lib is None:
                ui.label("Radarr is not configured in config.json - "
                        "movies are optional. Set radarr_url and "
                        "radarr_api_key to enable this tab.")
                return
    _build_review_table(container, "movie", (movies or {}).get("safe", []),
                        (movies or {}).get("blocked", []),
                        scanned=scan is not None)


def _build_blocked(container):
    with container:
        ui.label(TAB_LABELS["blocked"]).classes("text-lg font-bold")
        ui.label("Everything a count-based rule would get wrong. Read-only "
                "- there is no override control here, deliberately.").style(
            "color:var(--text-secondary);")
        scan = STORE.load_cached_scan() or {}
        tv_blocked = (scan.get("tv") or {}).get("blocked", [])
        movie_blocked = ((scan.get("movies") or {}).get("blocked", [])
                        if scan.get("movies") else [])
        all_blocked = view.blocked_rows(tv_blocked, movie_blocked)
        if not all_blocked:
            ui.label("Nothing is blocked - or nothing has been scanned yet.")
            return
        for item in all_blocked:
            with ui.column().style(view._card_style()).classes("w-full").props(
                    "data-testid=%s" % item["testid"]):
                with ui.row().classes("items-baseline gap-2"):
                    ui.label(item["title"]).classes("font-bold")
                    ui.label(item["kind_label"]).style(
                        "color:var(--text-secondary);font-size:12px;")
                with ui.element("ul").style(
                        "margin:0;padding-left:1.2em;list-style:disc;"):
                    for reason in item["reasons"]:
                        with ui.element("li"):
                            ui.label(reason)


def _build_hold(container):
    with container:
        ui.label(TAB_LABELS["hold"]).classes("text-lg font-bold").style(
            "border-left:3px solid %s;padding-left:8px;" % AMBER_COLOR)
        ui.label("These are flagged, not deleted. Nothing here is removed "
                "by a timer. When the hold elapses you confirm a second "
                "time, or cancel.").style("color:var(--text-secondary);")

        # Read-only rendering for a viewer role: the same two lists, the
        # same evidence, no Cancel and no remove/confirm controls at all
        # - can_mutate is True whenever auth is
        # off entirely, so a single-user localhost install is unaffected.
        can_mutate = auth.is_admin()
        if not can_mutate:
            ui.label("View-only - this account cannot cancel or remove "
                    "anything.").style("color:var(--text-secondary);font-style:italic;")

        queue = STORE.queue()
        cfg = STORE.ensure_libraries()
        hold_days = cfg.get("hold_days", reclaim.DEFAULT_HOLD_DAYS)

        pending, due = [], []
        for item_id, record in queue.items.items():
            if record["state"] != "PENDING":
                continue
            (due if queue.is_due(item_id, hold_days) else pending).append(
                (item_id, record))

        ui.label("On hold").classes("text-sm font-bold").style(
            view.hold_section_style("on-hold")["header"]).props(
            "data-testid=section-on-hold")
        if not pending:
            ui.label("Nothing on hold.")
        for item_id, record in pending:
            elapsed_days = ((queue.now().timestamp() - record["flagged_at"])
                           / 86400)
            remaining = view.days_left(hold_days, elapsed_days)
            with ui.row().classes(
                    "w-full items-center").style(view._card_style(
                        view.hold_section_style("on-hold")["row"])).props(
                        "data-testid=row-hold-%s" % item_id):
                with ui.column().style("flex:1 1 12em;min-width:min(12em,100%);"):
                    title, size = view.hold_row_parts(record)
                    with ui.row().classes("items-baseline gap-2"):
                        ui.label(title).style("font-weight:600;")
                        ui.label(size).style(
                            "color:var(--text-secondary);font-size:12px;")
                    ui.label("hold ends in %s" % view.plural(
                        remaining, "day"))
                    _why_expansion(record, "why-hold-%s" % item_id)

                if can_mutate:
                    def do_cancel(i=item_id):
                        try:
                            auth.require_admin()
                        except PermissionError as exc:
                            ui.notify(str(exc), type="negative")
                            return
                        queue.cancel(i)
                        ui.notify("Cancelled.", type="positive")
                        build_active_tab()

                    ui.button("Cancel", on_click=do_cancel).props(
                        "outline color=grey data-testid=cancel-%s"
                        % item_id)

        ui.label("Ready to remove").classes("text-sm font-bold").style(
            view.hold_section_style("ready")["header"]).props(
            "data-testid=section-ready")
        if not due:
            ui.label("Nothing is ready to remove.")
        for item_id, record in due:
            with ui.row().classes(
                    "w-full items-center").style(view._card_style(
                        view.hold_section_style("ready")["row"])).props(
                        "data-testid=row-ready-%s" % item_id):
                with ui.column().style("flex:1 1 12em;min-width:min(12em,100%);"):
                    title, size = view.hold_row_parts(record)
                    with ui.row().classes("items-baseline gap-2"):
                        ui.label(title).style("font-weight:600;")
                        ui.label(size).style(
                            "color:var(--text-secondary);font-size:12px;")
                    ui.label("hold elapsed").style("color:var(--text-secondary);font-size:12px;")
                    _why_expansion(record, "why-ready-%s" % item_id)

                if can_mutate:
                    def do_cancel(i=item_id):
                        try:
                            auth.require_admin()
                        except PermissionError as exc:
                            ui.notify(str(exc), type="negative")
                            return
                        queue.cancel(i)
                        ui.notify("Cancelled.", type="positive")
                        build_active_tab()

                    ui.button("Cancel", on_click=do_cancel).props(
                        "outline color=grey data-testid=cancel-%s"
                        % item_id)

        if due:
            scan_age = STORE.scan_age_days()
            max_scan_age = cfg.get("max_scan_age_days", 3)
            with ui.row().classes(
                    "w-full items-center").style(view._card_style()):
                total_bytes = sum(r["size_bytes"] for _, r in due)
                ui.label("%s, %.1f GB." % (view.plural(len(due), "item"),
                                           total_bytes / 1e9))
                if not can_mutate:
                    pass  # viewer sees the summary only, per item 4.
                elif scan_age is not None and scan_age > max_scan_age:
                    ui.label("Scan is stale - re-scan from the Dashboard "
                            "before removing anything.").style(
                        "color:%s;" % AMBER_COLOR)
                else:
                    # Accessibility fix (audit finding): a
                    # persistent visible label rather than a placeholder
                    # that vanishes on the first keystroke, .strip()-
                    # tolerant matching so a trailing space does not
                    # silently no-op, and an explicit message on a
                    # mismatch instead of a button that just stays
                    # disabled with no explanation.
                    ui.label("Type REMOVE (exact, case-sensitive) to "
                            "enable removal:").style(
                        "font-size:12px;color:var(--text-soft);")
                    confirm_input = ui.input().props(
                        'aria-label="Type REMOVE to enable removal" '
                        'autofocus data-testid=confirm-input')
                    mismatch_label = ui.label("").style(
                        "color:%s;font-size:12px;min-height:16px;"
                        % AMBER_COLOR)
                    remove_button = ui.button("Remove %s"
                                             % view.plural(len(due), "item"))
                    remove_button.props(view.remove_button_props(False))
                    remove_button.set_enabled(False)

                    # Deliberately a label, not a toast (GUI-28): a toast
                    # per keystroke would be a toast storm.
                    def check_confirm(e):
                        typed = (confirm_input.value or "").strip()
                        matched = view.confirm_matches(typed)
                        remove_button.props(view.remove_button_props(matched))
                        if matched:
                            remove_button.set_enabled(True)
                            mismatch_label.text = ""
                        else:
                            remove_button.set_enabled(False)
                            mismatch_label.text = (
                                "" if not typed else
                                "Type REMOVE exactly (case-sensitive - "
                                "leading/trailing spaces are ignored) to "
                                "enable the button.")

                    confirm_input.on_value_change(check_confirm)

                    async def do_execute():
                        try:
                            auth.require_admin()
                        except PermissionError as exc:
                            ui.notify(str(exc), type="negative")
                            return
                        # Module-level lock (re-entrancy guard): a
                        # second invocation - a queued double-click, or a
                        # second tab - must not be able to start a
                        # concurrent reclaim.execute() run against items
                        # the first run may already have deleted.
                        if not _execute_lock.acquire(blocking=False):
                            ui.notify(
                                "A removal is already running - please "
                                "wait for it to finish.", type="warning")
                            return
                        remove_button.set_enabled(False)
                        remove_label = remove_button.text
                        remove_button.set_text("Removing...")
                        try:
                            # Re-read the queue from disk right now,
                            # rather than trusting `queue` above (bound
                            # when this tab was rendered) - another open
                            # tab may have cancelled one of these items in
                            # the meantime, and a stale in-memory Queue
                            # must never be the thing that decides an
                            # item is still executable.
                            fresh_queue = STORE.queue()
                            still_due = [
                                i for i, _ in due
                                if fresh_queue.items.get(i, {}).get("state")
                                == "PENDING"
                                and fresh_queue.is_due(i, hold_days)]
                            if not still_due:
                                ui.notify(
                                    "Nothing left to remove - it may "
                                    "have been cancelled elsewhere.",
                                    type="warning")
                                return
                            try:
                                # Offloaded to a thread so the delete
                                # calls (network I/O to Sonarr/Radarr)
                                # never block the event loop for every
                                # connected client - see item 5.
                                result = await nicegui_run.io_bound(
                                    reclaim.execute, STORE.lib,
                                    STORE.movie_lib, fresh_queue,
                                    still_due, cfg,
                                    request=STORE.request)
                                STORE.record_removal_actor(
                                    result["removed"],
                                    auth.username_for_record())
                                ui.notify("Removed %d item(s)."
                                         % len(result["removed"]),
                                         type="positive")
                            except reclaim.ReclaimError as exc:
                                ui.notify("Run aborted: %s" % exc,
                                         type="negative")
                            except broomarr.ServiceUnreachable as exc:
                                err = data.ServiceError.from_unreachable(exc)
                                ui.notify(
                                    "Run stopped: %s. Anything already "
                                    "removed is in History; the rest stay "
                                    "in the Hold Queue. %s"
                                    % (err.title, err.steps[0]),
                                    type="negative", timeout=0,
                                    close_button=True)
                        finally:
                            _execute_lock.release()
                            build_active_tab()

                    remove_button.on_click(do_execute)


def _build_history(container):
    with container:
        ui.label(TAB_LABELS["history"]).classes("text-lg font-bold")
        ui.label("Append-only record of every executed removal. "
                "Read-only.").style("color:var(--text-secondary);")
        history = STORE.history()
        if not history:
            ui.label("Nothing has been removed yet.")
            return
        for record in sorted(history, key=lambda r: -r.get("removed_at", 0)):
            when = datetime.datetime.fromtimestamp(
                record.get("removed_at", 0)).strftime("%Y-%m-%d %H:%M")
            line = "%s   %.1f GB   removed %s" % (
                record["title"], record["size_bytes"] / 1e9, when)
            # Attribution recorded at execute time.
            # Absent on any record written before this field existed.
            if record.get("removed_by"):
                line += "   by %s" % record["removed_by"]
            with ui.column().style(view._card_style()).classes("w-full").props(
                    "data-testid=row-history-%s" % record.get("item_id")):
                ui.label(line)
                _why_expansion(record, "why-history-%s"
                               % record.get("item_id"))


def _howto_card(heading, tone, text, number=None):
    with ui.column().classes("bm-how").style(
            "border-top-color:var(--%s);" % tone).props(
            "data-testid=howto-section"):
        if number:
            ui.label(str(number)).classes("bm-how-num").style(
                "background:var(--%s);" % tone)
        ui.label(heading).classes("bm-how-title")
        ui.label(text).classes("bm-how-text")


def _build_howto(container):
    with container:
        ui.label(view.HOWTO_PROMISE).classes("bm-headline").style(
            "border-left-color:var(--safe);")
        with ui.element("div").classes("bm-flow").props(
                "data-testid=howto-flow"):
            for number, (heading, tone, text) in enumerate(
                    view.HOWTO_STEPS, 1):
                if number > 1:
                    ui.icon("arrow_forward").classes("bm-how-arrow")
                _howto_card(heading, tone, text, number)
        with ui.element("div").classes("bm-flow"):
            for heading, tone, text in view.HOWTO_NOTES:
                _howto_card(heading, tone, text)


BUILDERS = {
    "dashboard": _build_dashboard,
    "tv": _build_tv,
    "movies": _build_movies,
    "blocked": _build_blocked,
    "hold": _build_hold,
    "history": _build_history,
    "howto": _build_howto,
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


def build_active_tab(client_id=None):
    if client_id is None:
        client_id = _current_client_id()
    state = tab_state_for(client_id)
    key, container = state["key"], state["container"]
    if container is None or key is None:
        return
    container.clear()
    try:
        if key in REVIEW_KEYS:
            render_watcher_banner(container)
            render_service_error(container)
        BUILDERS[key](container)
    except data.ConfigError as exc:
        container.clear()
        render_config_error(exc, container)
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
    """GET /favicon.svg - a disc coloured by the one health verdict."""
    refused = _login_refusal()
    if refused is not None:
        return refused
    return Response(favicon.svg(status.health(STORE)["state"]),
                    media_type="image/svg+xml")


app.add_api_route("/favicon.svg", favicon_svg, methods=["GET"])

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
def index(tab: str = "dashboard"):
    ui.add_head_html(tokens.style_block())
    ui.add_head_html(guard.token_meta())
    client = ui.context.client
    client_id = client.id
    client.on_delete(lambda: forget_client(client_id))
    if tab not in BUILDERS:
        tab = "dashboard"
    # Visible focus rings everywhere - the accessibility finding
    # was not limited to the destructive confirm,
    # and this is the cheap global fix for all of it.
    ui.add_head_html("<style>%s</style>" % chrome.base_css())
    ui.add_head_html(chrome.error_handler_html())
    ui.add_head_html('<link rel="icon" type="image/svg+xml" '
                     'href="/favicon.svg?s=%s">'
                     % status.health(STORE)["state"])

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
                "width:220px;background:var(--bg-sidebar);padding:16px 0;"
                "min-height:100vh;gap:4px;"):
            ui.label("Broomarr").classes("text-lg font-bold").style(
                "padding:0 16px;")
            if DEMO:
                ui.label("DEMO DATA").props("data-testid=demo-badge").style(
                    "margin:0 16px;background:%s;color:var(--on-accent);padding:1px 8px;"
                    "border-radius:10px;font-size:11px;font-weight:700;"
                    "width:fit-content;" % AMBER_COLOR)
            if DEMO and STORE.scenario:
                ui.label("FIXTURE: %s" % STORE.scenario).props(
                    "data-testid=fixture-banner role=note").style(
                    "margin:0 16px;border:1px dashed %s;color:%s;"
                    "padding:1px 8px;border-radius:3px;font-size:11px;"
                    "font-weight:700;width:fit-content;"
                    % (AMBER_COLOR, AMBER_COLOR))
            scan_button = ui.button("Scan").props(
                "size=lg unelevated no-caps icon=refresh "
                "data-testid=rescan-button").style(
                "margin:8px 16px 0;width:calc(100% - 32px);height:56px;"
                "font-size:18px;font-weight:700;")
            scan_button.tooltip(
                "Reads your libraries and watch history to find what "
                "is safe to remove. Deletes nothing.")
            if STORE.scan_in_flight:
                scan_button.set_text("Scanning...")
                scan_button.props("disable")
            age_label = ui.label("").props("data-testid=scan-banner")

            async def do_rescan():
                # Off the event loop: a full library scan can take minutes.
                scan_button.set_enabled(False)
                scan_button.set_text("Scanning...")
                try:
                    await nicegui_run.io_bound(STORE.run_scan)
                    _HEALTH["results"] = None
                    ui.notify("Scan complete.", type="positive")
                except data.ConfigError as exc:  # includes ServiceError
                    ui.notify("%s. %s" % (exc.title, exc.steps[0]),
                              type="negative", timeout=0, close_button=True)
                except Exception as exc:
                    ui.notify("Scan failed: %s" % exc, type="negative",
                              timeout=0, close_button=True)
                finally:
                    scan_button.set_text("Scan")
                    scan_button.set_enabled(True)
                refresh_nav()
                build_active_tab(client_id)

            scan_button.on_click(do_rescan)

            if auth.is_enabled():
                user = auth.current_user()
                if user is not None:
                    with ui.row().classes("items-center justify-between"
                                          ).style("padding:4px 16px;"):
                        ui.label("%s (%s)" % (user["name"], user["role"])
                                ).style("color:var(--text-secondary);font-size:11px;")

                        def do_logout():
                            auth.log_out()
                            ui.notify("Logged out.", type="positive")
                            ui.navigate.to("/login")

                        ui.button("Log out", on_click=do_logout).props(
                            "flat dense size=sm")

            def switch(key, initial=False):
                tab_state_for(client_id)["key"] = key
                group = next(g for g, keys in NAV_GROUPS if key in keys)
                header_label.set_text(view.header_text(group,
                                                       TAB_LABELS[key]))
                header_label.style(replace="color:%s;" % (
                    "var(--amber)" if group == "RECLAIM" else "inherit"))
                ui.page_title(view.page_title(
                    TAB_LABELS[key],
                    view.pending_count(STORE.queue().items)))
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
                        "history.replaceState(null, '', '/?tab=%s');"
                        % (json.dumps(key), key))

            nav_buttons = {}
            for group_label, keys in NAV_GROUPS:
                if group_label != NAV_GROUPS[0][0]:
                    ui.separator().classes("bm-group").style(
                        "margin:6px 0;background:%s;" % (
                            AMBER_COLOR if group_label == "RECLAIM"
                            else "var(--border-card)"))
                for key in keys:
                    nav_buttons[key] = ui.button(
                        TAB_LABELS[key], on_click=lambda _, k=key: switch(k)
                    ).props("flat align=left icon=%s data-testid=tab-%s "
                            "role=tab aria-selected=false"
                            % (view.TAB_ICONS[key], key)).style(
                        view.nav_button_style(False))

            status_box = ui.column().props(
                "data-testid=sidebar-status").classes("bm-side-status").style(
                "padding:12px 16px;margin-top:auto;gap:2px;"
                "border-top:1px solid var(--border-card);")

            def refresh_nav():
                nav_buttons["hold"].set_text(view.hold_label(
                    TAB_LABELS["hold"],
                    view.pending_count(STORE.queue().items)))
                status_box.clear()
                age_days = STORE.scan_age_days()
                stale = age_days is None or age_days > status.STALE_SCAN_DAYS
                age_label.set_text(data.format_age(age_days))
                age_label.style(replace="padding:0 16px 8px;font-size:12px;"
                                "color:%s;" % (
                                    AMBER_COLOR if stale
                                    else "var(--text-secondary)"))
                cfg = STORE.ensure_libraries()
                with status_box:
                    # Queue changes (flag, cancel, remove) land here, so the
                    # tab title's pending count follows them too.
                    ui.page_title(view.page_title(
                        TAB_LABELS[tab_state_for(client_id)["key"] or tab],
                        view.pending_count(STORE.queue().items)))
                    for line in view.status_lines(
                            cfg, default_hold=reclaim.DEFAULT_HOLD_DAYS):
                        ui.label(line).style(
                            "color:var(--text-secondary);font-size:12px;")

            tab_state_for(client_id)["refresh_nav"] = refresh_nav
            refresh_nav()

        with ui.column().classes("w-full").style("gap:0;min-width:0;"):
            header_bar = ui.row().classes("w-full items-center").props(
                "data-testid=header-bar").style(
                "background:var(--bg-card);"
                "border-bottom:1px solid var(--border-card);"
                "padding:10px 16px;")
            with header_bar:
                header_label = ui.label("").classes("font-bold").props(
                    "data-testid=header-text aria-live=polite")
            with ui.column().classes("w-full bm-content").props(
                    "data-testid=tab-content").style(
                    "padding:16px;") as content:
                tab_state_for(client_id)["container"] = content

    tab_state_for(client_id)["switch"] = switch
    switch(tab, initial=True)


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
    DEMO = True
    CLIENT_LOG.directory = os.path.join(config.STATE_DIR, "logs")
    chrome.set_demo(True)
    # Auth stays off in demo whatever the live config says.
    auth.set_cfg_override(dict(demo_mod.DEMO_CFG))
    app.add_middleware(guard.GuardMiddleware)
    # Demo traffic (fixtures, ui_check, capture) stays in the temp state dir.
    app.add_middleware(access_log.AccessLogMiddleware,
                       directory=os.path.join(config.STATE_DIR, "logs"))
    if hot_reload.watch_enabled():
        hot_reload.start_watcher()
    print("Broomarr demo listening on http://127.0.0.1:%d/" % port,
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
    if tray.requested(port, live_port=port):
        tray.start(port, on_stop=app.shutdown)
    ui.run(title="Broomarr", host=host, port=port,
          storage_secret=storage_secret, reload=False,
          favicon="\U0001F9F9", dark=True, show=False)


if __name__ in {"__main__", "__mp_main__"}:
    _args = parse_args(sys.argv[1:])
    if _args.demo:
        run_demo(_args.port, _args.demo_scenario)
    else:
        run()
