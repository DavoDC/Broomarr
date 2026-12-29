"""Pure view helpers for the GUI: labels, counts and small rules that the
page code in main.py renders. No NiceGUI import, no I/O and no safety
logic - every safe/blocked call is still verdict(), untouched, and every
destructive action is still gated in reclaim.py.
"""


def remove_label(size_gb):
    """The popup's red button: names the space it frees. Display only."""
    return "Remove %.1f GB" % (size_gb or 0)


def can_remove(safe, admin, removed):
    """Whether the popup shows the tickbox and Remove button at all. Only a
    safe item, for an admin, not already removed. Display only: the press
    still goes through require_admin and reclaim.py again."""
    return bool(safe) and bool(admin) and not removed


# What the scan checks for a safe item, named for the popup. A safe verdict
# means every one held, so these are ticked; a blocked item ticks nothing
# because the scan records only the conditions that failed.
TV_CONDITIONS = (
    "Watch history found for the watcher",
    "Quiet period has passed",
    "Series has ended",
    "Every aired episode is on disk (specials excluded)",
    "Every episode on disk watched or partly watched (specials excluded)",
    "Nothing is still to air",
)
MOVIE_CONDITIONS = (
    "Found in Radarr's current list",
    "Only one movie with this title and year",
    "File is on disk",
    "Released",
    "Watcher watched or partly watched this movie",
    "Quiet period has passed",
)


def condition_lines(kind, item):
    """(met, text) per condition for the popup. Safe: every condition for the
    kind, met. Blocked: one unmet line per reason the scan recorded. An item
    with no recorded reason and no safe verdict is never ticked."""
    if item.get("safe"):
        names = TV_CONDITIONS if kind == "tv" else MOVIE_CONDITIONS
        return [(True, name) for name in names]
    reasons = list(item.get("reasons") or [])
    if not reasons:
        return [(False, "The scan did not mark this safe")]
    return [(False, reason) for reason in reasons]


def removed_ids(kind, scanned_at, queue_items, history):
    """Service ids of `kind` already removed since the cached scan was taken.

    The cached scan lists an item as safe until the next re-scan, even
    after a person removed it; the queue's REMOVED records and the history
    say otherwise. A removal that predates the scan is ignored, because that
    scan saw the item afresh (re-added in the service) and its verdict is
    current. Display only: nothing here can make an item safe, it can only
    withdraw the Remove control.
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


def status_lines(cfg):
    """The sidebar footer: the two settings that still matter, as sentences."""
    def shown(key, default=None):
        value = cfg.get(key, default)
        return None if value in (None, "") else value

    watcher, quiet = shown("watcher"), shown("quiet_days")
    return [
        "Watched by %s" % watcher if watcher else "No watcher set",
        "Kept %s after watching" % plural(int(quiet), "day")
        if quiet is not None else "Quiet period not set",
    ]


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
                "and press Scan to run the first scan.")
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
    """(label, value) pairs for the item popup, read straight from the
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


def page_title():
    """Browser-tab title: the app name on every view. It never changes."""
    return "Broomarr"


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


def header_text(group, tab_label):
    """Header-bar breadcrumb: which group, and so which kind of page."""
    return "%s / %s" % (group.capitalize(), tab_label)


# GUI-32: one Material icon per tab, so the nav is
# not text-only. Pure data; main.py passes these to NiceGUI.
TAB_ICONS = {
    "dashboard": "dashboard",
    "tv": "tv",
    "movies": "movie",
    "blocked": "block",
    "history": "history",
    "howto": "help_outline",
}

# GUI-30: the in-app guide for someone who did not install this. Plain
# words, no setup detail, nothing private. HOWTO_STEPS is the flow diagram,
# (heading, tone, text); HOWTO_NOTES sit under it. Tones match the lists.
HOWTO_STEPS = [
    ("Scan", "accent", "Broomarr finds what has been watched."),
    ("Open", "slate", "Click a poster marked safe. A window shows why it "
                      "is safe, and its size."),
    ("Remove", "safe", "Tick Delete this from disk, then press the red "
                       "Remove button, or close the window."),
]
HOWTO_NOTES = [
    ("Safe or blocked", "slate",
     "Not sure means blocked. Open the poster to see why."),
    ("Something wrong?", "accent",
     "Tell whoever runs Broomarr for you."),
]
HOWTO_PROMISE = ("Nothing is deleted until you tick Delete this from disk "
                 "and press Remove.")
HOWTO_SECTIONS = [(h, [t]) for h, _, t in HOWTO_STEPS + HOWTO_NOTES] + [
    ("The promise", [HOWTO_PROMISE])]


# -- Dashboard (UI overhaul) -------------------------------------------------
# Pure data: the headline and the service dots. The page paints exactly
# these and /state/dashboard.json serves exactly these.

SERVICE_NAMES = ("Sonarr", "Radarr", "Tautulli")
ASSURANCE = "nothing is deleted without you"


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _items(n):
    return plural(n, "item")


def blocked_rows(tv_blocked, movie_blocked):
    """Both sides' blocked items, fewest reasons then largest first, each
    tagged so a TV show and a movie of similar title are told apart."""
    rows = ([dict(i, kind="tv", kind_label="TV show",
                  testid="row-blocked-tv-%s" % i["id"]) for i in tv_blocked]
            + [dict(i, kind="movie", kind_label="Movie",
                    testid="row-blocked-movie-%s" % i["id"])
               for i in movie_blocked])
    return sorted(rows, key=lambda i: (len(i["reasons"]), -i["size_gb"]))


def headline(scanned, safe, problem=None, in_flight=False):
    """(text, tone) for the one line that answers: is anything safe to
    remove. A problem comes first; every scanned state restates that nothing
    is deleted without the person."""
    if problem:
        return (problem, "problem")
    if in_flight:
        return ("A scan is running. These numbers are from the last finished "
                "scan, and %s." % ASSURANCE, "idle")
    if not scanned:
        return ("Not scanned yet. Run a scan to see what is safe to remove.",
                "idle")
    if safe:
        verb = "looks" if safe == 1 else "look"
        return ("%s %s safe to remove, %s." % (_items(safe), verb,
                                               ASSURANCE), "safe")
    return ("Nothing needs you right now, %s." % ASSURANCE, "idle")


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
