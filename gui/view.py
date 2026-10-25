"""Pure view helpers for the GUI: labels, counts and small rules that the
page code in main.py renders. No NiceGUI import, no I/O and no safety
logic - every safe/blocked call is still verdict(), untouched, and every
destructive action is still gated in reclaim.py.
"""


def pending_count(queue_items):
    """Number of PENDING records in a queue's items mapping."""
    return sum(1 for r in queue_items.values() if r["state"] == "PENDING")


def hold_label(base, pending):
    """Sidebar label for the Hold Queue: the count appears only when > 0."""
    return "%s (%d)" % (base, pending) if pending else base


def confirm_matches(typed):
    """True only when the typed text is exactly REMOVE (case-sensitive;
    surrounding whitespace is ignored, as the on-screen hint says)."""
    return (typed or "").strip() == "REMOVE"


def remove_button_props(enabled):
    """Quasar props for the Hold Queue Remove button. Red appears only once
    removal is actually possible; until then it is grey and disabled so it
    cannot read as a live destructive control."""
    if enabled:
        return "color=red data-testid=remove-button"
    return "color=grey disable data-testid=remove-button"


def removed_ids(kind, scanned_at, queue_items, history):
    """Service ids of `kind` already removed since the cached scan was taken.

    The cached scan lists an item as safe until the next re-scan, even
    after a person removed it from the Hold Queue; the queue's REMOVED
    records and the history say otherwise. A removal that predates the scan
    is ignored, because that scan saw the item afresh (re-added in the
    service) and its verdict is current. Display only: nothing here can
    make an item safe or flaggable, it can only withdraw the Flag control.
    """
    def newer(record):
        return scanned_at is None or (record.get("removed_at") or 0) >= scanned_at

    found = set()
    for record in list(queue_items.values()) + list(history):
        if record.get("kind") != kind or "service_id" not in record:
            continue
        if record.get("state", "REMOVED") != "REMOVED":
            continue
        if scanned_at is not None and "removed_at" not in record:
            continue
        if newer(record):
            found.add(record["service_id"])
    return found


ACTIVE_NAV_STYLE = ("width:100%;justify-content:flex-start;"
                    "background:var(--bg-active);color:var(--accent);"
                    "border-left:3px solid var(--accent);text-transform:none;"
                    "font-size:13px;")
INACTIVE_NAV_STYLE = ("width:100%;justify-content:flex-start;"
                      "border-left:3px solid transparent;"
                      "text-transform:none;font-size:13px;")


def nav_button_style(active):
    """Inline style for a sidebar tab button; the active one is marked."""
    return ACTIVE_NAV_STYLE if active else INACTIVE_NAV_STYLE


def status_lines(cfg, scan_age_text, default_hold=None):
    """(label, value) pairs for the sidebar status footer."""
    def shown(key, default=None):
        value = cfg.get(key, default)
        return "not set" if value in (None, "") else str(value)

    return [("Last scan", scan_age_text),
            ("Watcher", shown("watcher")),
            ("Quiet days", shown("quiet_days")),
            ("Hold days", shown("hold_days", default_hold))]


def empty_state(scanned, n_safe, n_blocked, show_blocked, query, n_visible):
    """Which kind of empty a review list is, as (key, message), or None when
    rows are visible. Four different situations that all render as an empty
    list must not look alike (docs/design/gui-design.md): never scanned,
    scanned with no candidates, scanned with nothing safe, everything
    filtered out by the search box."""
    if n_visible:
        return None
    if not scanned:
        return ("never-scanned",
                "This library has not been scanned yet. Open the Dashboard "
                "and press Re-scan to run the first scan.")
    if not n_safe and not n_blocked:
        return ("no-candidates",
                "The last scan found no candidates in this library, so "
                "there is nothing to review.")
    if query:
        return ("filtered",
                "Nothing matches \"%s\". Clear the search%s to see the "
                "rest." % (query, "" if show_blocked
                           else " or tick Show blocked items too"))
    return ("nothing-safe",
            "The last scan found nothing safe to remove. "
            "%d blocked item(s) are hidden - tick Show blocked items too "
            "to see why each one is held back." % n_blocked)


SORT_OPTIONS = {
    "default": "Scan order",
    "title-asc": "Title A-Z",
    "title-desc": "Title Z-A",
    "size-desc": "Size, largest first",
    "size-asc": "Size, smallest first",
    "watched-oldest": "Last watched, oldest first",
    "watched-newest": "Last watched, newest first",
}


def filter_sort(items, query, sort):
    """Search (case-insensitive substring of the title) then sort. Display
    only: it never adds an item, so nothing can become offerable here. An
    unknown sort key keeps scan order; items with no last-watched date sort
    after the dated ones in both watched orders."""
    needle = (query or "").strip().lower()
    out = [i for i in items if needle in (i.get("title") or "").lower()]
    if sort in ("title-asc", "title-desc"):
        out.sort(key=lambda i: (i.get("title") or "").lower(),
                 reverse=sort == "title-desc")
    elif sort in ("size-asc", "size-desc"):
        out.sort(key=lambda i: i.get("size_gb") or 0,
                 reverse=sort == "size-desc")
    elif sort in ("watched-oldest", "watched-newest"):
        dated = [i for i in out if i.get("last_watched")]
        undated = [i for i in out if not i.get("last_watched")]
        dated.sort(key=lambda i: i["last_watched"],
                   reverse=sort == "watched-newest")
        out = dated + undated
    return out


def _episode_list(item, key):
    value = item.get(key)
    if value is None:
        return "unknown"
    return ", ".join(value) if value else "none"


def evidence_facts(kind, item, quiet_days):
    """(label, value) pairs for the evidence drawer, read straight from the
    scanned item. A fact the scan did not record reads "unknown" or "no
    recorded view" - it is never guessed, and nothing here feeds a verdict."""
    watcher = item.get("watcher_matched")
    facts = []
    if kind == "tv":
        facts.append(("Series status", item.get("status") or (
            "ended" if item.get("ended") else "unknown")))
    else:
        facts.append(("Status", item.get("status") or "unknown"))
    facts.append(("Watcher", watcher or "no match in watch history"))
    facts.append(("Last watched", item.get("last_watched")
                  or "no recorded view"))
    if kind == "tv":
        on_disk = item.get("episodes_on_disk")
        if on_disk is None:
            facts.append(("Episodes", "unknown"))
        else:
            facts.append(("Episodes", "%d on disk, %s watched by %s" % (
                on_disk, item.get("episodes_watched", 0),
                watcher or "nobody")))
        facts.append(("Unwatched on disk",
                      _episode_list(item, "unwatched_on_disk")))
        facts.append(("Missing episodes",
                      _episode_list(item, "missing_episodes")))
        facts.append(("Upcoming episodes",
                      _episode_list(item, "upcoming_episodes")))
        margin = item.get("quiet_margin_days")
        if margin is not None:
            facts.append(("Quiet period", "%d day(s) %s the %d-day quiet "
                          "period" % (abs(margin),
                                      "past" if margin >= 0 else "short of",
                                      quiet_days)))
    facts.append(("Size", "%.1f GB" % (item.get("size_gb") or 0)))
    return facts


def page_title(tab_label, pending):
    """Browser-tab title for one GUI tab (GUI-27): the tab's name, plus the
    pending hold-queue count when there is one, so a background tab that
    changes its own title is a passive notification."""
    base = "Broomarr - %s" % tab_label
    return "%s (%d)" % (base, pending) if pending else base


def evidence_verdict(evidence):
    """Lines for the "why was this safe" panel, from the evidence snapshot
    stored on a queue or history record at flag time. A record with no
    usable snapshot says so; it is never read as safe."""
    if (not isinstance(evidence, dict)
            or not isinstance(evidence.get("safe"), bool)
            or not isinstance(evidence.get("reasons"), list)):
        return ["No evidence snapshot was recorded for this item."]
    if evidence["safe"]:
        return ["All conditions hold."]
    return ["- %s" % reason for reason in evidence["reasons"]]


def group_label_style(group):
    """Style for a sidebar group label (GUI-35). RECLAIM, the group whose
    code can mutate a service, is amber and ruled off from the read-only
    REVIEW group above it; REVIEW stays neutral."""
    base = ("padding:12px 16px 4px;font-size:11px;font-weight:600;"
            "text-transform:lowercase;")
    if group == "RECLAIM":
        return (base + "color:var(--amber);border-top:2px solid var(--amber);"
                "margin-top:8px;")
    return base + "color:var(--text-group);"


def hold_section_style(section):
    """Header and row styles for the Hold Queue's two physically separate
    lists, so ON HOLD (slate, waiting) and READY TO REMOVE (amber, a person
    can act) cannot read as one list with two captions."""
    if section == "ready":
        return {"header": "margin-top:16px;color:var(--amber);"
                          "border-left:3px solid var(--amber);"
                          "padding-left:8px;",
                "row": "border-left:3px solid var(--amber);"
                       "background:var(--bg-warn);"}
    return {"header": "margin-top:12px;color:var(--text-secondary);"
                      "border-left:3px solid var(--slate);padding-left:8px;",
            "row": "border-left:3px solid var(--slate);"}


def header_text(group, tab_label):
    """Header-bar breadcrumb: which group, and so which kind of page."""
    return "%s / %s" % (group.lower(), tab_label)


# GUI-32: one Material icon per tab and per sidebar group, so the nav is
# not text-only. Pure data; main.py passes these to NiceGUI.
TAB_ICONS = {
    "dashboard": "dashboard",
    "tv": "tv",
    "movies": "movie",
    "blocked": "block",
    "hold": "pause_circle",
    "history": "history",
    "howto": "help_outline",
}

GROUP_ICONS = {"REVIEW": "visibility", "RECLAIM": "delete_sweep",
               "HELP": "help"}

# GUI-30: the in-app guide for someone who did not install this. Plain
# words, no setup detail, nothing private. (heading, [paragraphs]).
HOWTO_SECTIONS = [
    ("What Broomarr does", [
        "Broomarr helps free up disk space by finding TV shows and movies "
        "that have already been watched all the way through and are no "
        "longer needed.",
        "It only ever suggests. Nothing is deleted without a person "
        "confirming it twice, days apart.",
    ]),
    ("Reading the lists", [
        "The TV Shows and Movies tabs list what looks safe to remove, "
        "largest first. CLOSE CALL means it only just cleared the quiet "
        "period after the last viewing, so look at it first.",
        "The Blocked tab lists everything Broomarr refuses to suggest, "
        "with the reason: unfinished, still airing, missing episodes, "
        "tagged to keep, or anything it could not be sure about. When in "
        "doubt it blocks.",
        "Press Evidence on any row to see exactly why.",
    ]),
    ("Step 1: Flag", [
        "Flag means \"I think this can go.\" Press Flag on a row. It "
        "moves to the Hold Queue. Nothing has been deleted.",
    ]),
    ("Step 2: Hold", [
        "A flagged item waits in the Hold Queue for the hold period, a "
        "week by default. This is a cooling-off time to change your mind. "
        "While it waits it is listed as ON HOLD and cannot be removed.",
    ]),
    ("Cancel", [
        "Press Cancel on any held item, at any time, to take it out of "
        "the queue. It is never asked to be confirmed and nothing is lost.",
    ]),
    ("Step 3: Remove", [
        "Once the hold period is over the item is listed as READY TO "
        "REMOVE. Broomarr checks it again against live information first "
        "and tells you if anything changed.",
        "To remove it you must type the word REMOVE yourself and press "
        "the button. Nothing is deleted without typing REMOVE after the "
        "hold period, and if nobody opens Broomarr, nothing is ever "
        "deleted. Everything removed is recorded in History.",
    ]),
    ("If something looks wrong", [
        "Do not try to fix settings yourself. Cancel anything you are "
        "unsure about and message the person who runs this for you.",
    ]),
]


# -- Dashboard (UI overhaul) -------------------------------------------------
# Pure data: the headline, the hold preview and the service dots. The page
# paints exactly these and /state/dashboard.json serves exactly these.

SERVICE_NAMES = ("Sonarr", "Radarr", "Tautulli")
ASSURANCE = "nothing is deleted without you"


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _items(n):
    return plural(n, "item")


def days_left(hold_days, elapsed_days):
    """Whole days left on a hold, rounded up, 0 once elapsed. Display only:
    queue.is_due() still decides what is offerable."""
    import math
    return max(0, int(math.ceil(hold_days - elapsed_days)))


def days_left_text(n):
    return "%s left" % plural(n, "day")


def blocked_rows(tv_blocked, movie_blocked):
    """Both sides' blocked items, fewest reasons then largest first, each
    tagged so a TV show and a movie of similar title are told apart."""
    rows = ([dict(i, kind_label="TV show", testid="row-blocked-tv-%s" % i["id"]) for i in tv_blocked]
            + [dict(i, kind_label="Movie",
                testid="row-blocked-movie-%s" % i["id"]) for i in movie_blocked])
    return sorted(rows, key=lambda i: (len(i["reasons"]), -i["size_gb"]))


def hold_row_parts(record):
    """(title, size) shown as two labels so the size does not read as part
    of the title."""
    return record["title"], "%.1f GB" % (record["size_bytes"] / 1e9)


def flagged_button_props(kind, item_id):
    """An already-flagged row links to the hold queue instead of showing a
    disabled button that goes nowhere."""
    return ("In hold queue",
            "outline data-testid=flagged-%s-%s" % (kind, item_id))


def headline(scanned, safe, ready, on_hold, problem=None, in_flight=False):
    """(text, tone) for the one line that answers: is anything waiting on
    me, is anything unsafe. A problem comes first; every scanned state
    restates that nothing is deleted without the person."""
    if problem:
        return (problem, "problem")
    if in_flight:
        return ("A scan is running. These numbers are from the last finished "
                "scan, and %s." % ASSURANCE, "idle")
    if not scanned:
        return ("Not scanned yet. Run a scan to see what is safe to remove.",
                "idle")
    if ready:
        return ("%s waiting for your decision, %s." % (_items(ready),
                                                       ASSURANCE), "hold")
    if on_hold:
        return ("%s in hold, none ready yet, %s." % (_items(on_hold),
                                                     ASSURANCE), "hold")
    if safe:
        verb = "looks" if safe == 1 else "look"
        return ("%s %s safe to remove, %s." % (_items(safe), verb,
                                               ASSURANCE), "safe")
    return ("Nothing needs you right now, %s." % ASSURANCE, "idle")


def hold_preview(queue_items, hold_days, now, limit=3):
    """The oldest PENDING hold items first, each with whole days left (0 and
    due once the hold has elapsed), plus the total pending count. Display
    only: it never marks anything offerable, is_due() still decides that."""
    pending = [(iid, r) for iid, r in queue_items.items()
               if r.get("state") == "PENDING"]
    pending.sort(key=lambda pair: pair[1]["flagged_at"])
    out = []
    for iid, record in pending[:limit]:
        elapsed = (now - record["flagged_at"]) / 86400.0
        left = hold_days - elapsed
        out.append({"item_id": iid, "title": record["title"],
                    "kind": record["kind"],
                    "days_left": days_left(hold_days, elapsed),
                    "due": left <= 0})
    return {"total": len(pending), "items": out}


def service_dots(results):
    """One dot per service: green up, red down, grey ring until a check has
    run. `results` is Data.check_health() output or None."""
    by_name = {name: (ok, detail) for name, ok, detail in (results or [])}
    dots = []
    for name in SERVICE_NAMES:
        if name not in by_name:
            detail = "not checked" if results is None else "not configured"
            dots.append({"name": name, "tone": "idle", "detail": detail,
                         "shown": detail})
        else:
            # A down service shows a short label; the full error is the
            # dot's tooltip and the banner above, not a third copy here.
            ok, detail = by_name[name]
            dots.append({"name": name, "tone": "safe" if ok else "problem",
                         "detail": detail,
                         "shown": detail if ok else "not reachable"})
    return dots


def _card_style(extra=""):
    return ("background:var(--bg-card);border:1px solid var(--border-card);border-radius:3px;"
           "padding:6px 12px;" + extra)
