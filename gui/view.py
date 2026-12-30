"""Pure view helpers for the GUI: labels, counts and small rules that the
page code in main.py renders. No NiceGUI import, no I/O and no safety
logic - every safe/blocked call is still verdict(), untouched, and every
destructive action is still gated in reclaim.py.
"""
import datetime
import re
from urllib.parse import quote


# The popup's red button says exactly what one press does.
REMOVE_LABEL = "Remove and delete from disk"


def can_remove(safe, admin, removed):
    """Whether a card and its popup offer removal at all. Only a safe item,
    for an admin, not already removed. Display only: the press still goes
    through require_admin and reclaim.py again."""
    return bool(safe) and bool(admin) and not removed


def can_protect(admin, removed):
    """Protect is for an admin, on anything still there."""
    return bool(admin) and not removed


# What the popup says for a safe item: every condition held, so all are ticked.
# The watch date is not a condition; it lives in Details (evidence_facts).
# Said when the scan has no specials count (unreadable, or cached before it had one).
TV_SPECIALS_NOTE = "Specials not counted"
MOVIE_CONDITIONS = ("Watched to the end", "Released and on disk")
KEEP_DETAIL = "Stays on disk. Undo it on the Protected tab."


def specials_note(item):
    """The popup line about specials, which Remove deletes with the series folder.
    None when there are no unwatched ones to warn about."""
    count = item.get("specials_unwatched")
    if count is None:
        return TV_SPECIALS_NOTE
    if not count:
        return None
    return "Also deletes %d unwatched special%s" % (count, "" if count == 1 else "s")


def _tv_conditions(item):
    return ["All %d episodes watched" % (item.get("episodes_on_disk") or 0),
            "Series ended, nothing left to air",
            "Every episode is on disk"]


# The scan's reason strings, as plain words for the popup. Ordered: the first
# pattern that matches wins. A reason no pattern matches is shown as it is.
_SHORT_REASONS = (
    (r"no watch history", lambda m: "No watch history"),
    (r"started but never finished", lambda m: "Never finished"),
    (r"^still airing", lambda m: "Still airing"),
    (r"no last-view timestamp", lambda m: "Watch date not recorded"),
    (r"^(\d+) aired episode\(s\) never downloaded",
     lambda m: plural(int(m.group(1)), "aired episode") + " not downloaded"),
    (r"^(\d+) episode\(s\) not yet aired",
     lambda m: plural(int(m.group(1)), "episode") + " not yet aired"),
    (r"never watched (\d+) episode\(s\) on disk",
     lambda m: plural(int(m.group(1)), "episode") + " never watched"),
    (r"^not yet released", lambda m: "Not released yet"),
    (r"^no file on disk", lambda m: "No file on disk"),
    (r"no episodes with files found", lambda m: "No episodes on disk"),
    (r"could not read episode list", lambda m: "Episode list unreadable"),
    (r"could not establish which episodes",
     lambda m: "Episodes on disk unknown"),
    (r"share", lambda m: "Shares its title and year with another movie"),
    (r"could not find this movie", lambda m: "Not in Radarr's current list"),
    (r"matches several Tautulli users",
     lambda m: "Watcher name matches several users"),
    (r"^unrecognised Radarr status", lambda m: "Radarr status not recognised"),
)


def short_reason(reason):
    """A scan reason as the short plain text the popup shows."""
    for pattern, text in _SHORT_REASONS:
        match = re.search(pattern, reason)
        if match:
            return text(match)
    return reason


def how_long_ago(days):
    """Plain words for a count of whole days: "today", "1 day ago",
    "9 days ago", then weeks from two weeks on ("3 weeks ago")."""
    if days <= 0:
        return "today"
    if days == 1:
        return "1 day ago"
    if days < 14:
        return "%d days ago" % days
    return "%d weeks ago" % (days // 7)


def _days_since(value, today=None):
    """Whole days from an ISO date (the scan's last_watched) to today, or None."""
    try:
        when = datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
    return ((today or datetime.date.today()) - when).days


def _day_text(value):
    """'2026-11-19' as '19/11/2026'; anything that is not a date is shown as it is."""
    try:
        return datetime.date.fromisoformat(str(value)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def episode_ranges(labels):
    """"S01E01-E09, S02E03": every episode named, runs joined. A label of
    any other shape passes through as it is."""
    runs = []  # [first label, season, first episode, last episode]
    for label in labels:
        match = re.match(r"S(\d+)E(\d+)$", label)
        season, number = map(int, match.groups()) if match else (None, None)
        last = runs[-1] if runs else None
        if match and last and last[1] == season and last[3] + 1 == number:
            last[3] = number
        else:
            runs.append([label, season, number, number])
    return ", ".join(
        first if start == end else "%s-E%02d" % (first, end)
        for first, _, start, end in runs)


def condition_lines(kind, item):
    """(met, text) per condition for the popup. Safe: every condition for the
    kind, met. Blocked: one unmet line per reason the scan recorded, in short
    plain words (short_reason). An item with no recorded reason and no safe
    verdict is never ticked."""
    if item.get("safe"):
        names = _tv_conditions(item) if kind == "tv" else MOVIE_CONDITIONS
        return [(True, name) for name in names]
    reasons = list(item.get("reasons") or [])
    if not reasons:
        return [(False, "The scan did not mark this safe")]
    return [(False, short_reason(reason)) for reason in reasons]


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
                    "font-size:15px;")
INACTIVE_NAV_STYLE = ("width:100%;justify-content:flex-start;"
                      "border-left:3px solid transparent;"
                      "text-transform:none;font-size:15px;")


def nav_button_style(active):
    """Inline style for a sidebar tab button; the active one is marked."""
    return ACTIVE_NAV_STYLE if active else INACTIVE_NAV_STYLE


def watcher_value(cfg):
    """The Settings tab's one value: the configured watcher, or a plain
    statement that none is set. Never a guess."""
    watcher = cfg.get("watcher")
    return watcher if watcher not in (None, "") else "No watcher set"


# Settings tab caption: what the watcher decides, and where it is changed.
SETTINGS_CAPTION = ("Who must have watched something before it can be removed. "
                    "Change it in config/config.json.")


def empty_state(scanned, n_safe, n_blocked, show_blocked, query, n_visible,
                n_close=None):
    """Which kind of empty a review list is, as (key, message), or None when
    rows are visible. Four different situations that all render as an empty
    list must not look alike (docs/design/gui-design.md): never scanned,
    scanned with no candidates, scanned with nothing safe, everything
    filtered out by the search box. n_close is the close calls the list can
    hold (None means all of n_blocked); only those are ever listed."""
    if n_close is None:
        n_close = n_blocked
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
                           else " or tick Show close calls too"))
    if not n_close:
        return ("nothing-safe",
                "The last scan found nothing safe to remove.")
    return ("nothing-safe",
            "The last scan found nothing safe to remove. "
            "%d close call(s) are hidden - tick Show close calls too "
            "to see why each one is held back." % n_close)


SORT_OPTIONS = {
    "default": "Scan order",
    "title-asc": "Title A-Z",
    "title-desc": "Title Z-A",
    "size-desc": "Size, largest first",
    "size-asc": "Size, smallest first",
    "watched-oldest": "Last watched, oldest first",
    "watched-newest": "Last watched, newest first",
}


def _clock(when):
    hour = when.hour % 12 or 12
    return "%d:%02d %s" % (hour, when.minute, "am" if when.hour < 12 else "pm")


def scan_label(when, now):
    """'Last scan 6:30 pm' today, 'Last scan yesterday 6:30 pm', otherwise
    'Last scan 27/12 6:30 pm'. `when` is the scan's local datetime or None."""
    if when is None:
        return "Not scanned yet"
    if when.date() == now.date():
        return "Last scan " + _clock(when)
    if when.date() == now.date() - datetime.timedelta(days=1):
        return "Last scan yesterday " + _clock(when)
    return "Last scan %s %s" % (when.strftime("%d/%m"), _clock(when))


# Posters painted per batch; 'Show more' adds the next batch. Search and sort
# run over the whole list first, so every title stays reachable.
BATCH = 60


def page(items, limit):
    """The first `limit` items and how many come after them."""
    return items[:limit], max(0, len(items) - limit)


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


def _watched_text(item):
    """'23/12/2026 (5 days ago)': the date the watch was last seen, and how long ago."""
    when = _day_text(item["last_watched"])
    days = item.get("days_since_watched")
    if days is None:
        days = _days_since(item["last_watched"])
    return when if days is None else "%s (%s)" % (when, how_long_ago(days))


def watched_on_disk(item):
    """Episodes on disk the watcher watched: the on-disk count less the
    unwatched-on-disk list. None when the scan did not record either. The
    scan's episodes_watched is not used: it also counts episodes no longer
    on disk, so it can push a show over a threshold it has not reached."""
    on_disk = item.get("episodes_on_disk")
    unwatched = item.get("unwatched_on_disk")
    if on_disk is None or unwatched is None:
        return None
    return on_disk - len(unwatched)


# Scan reasons a close call may carry, per kind. Anything else (a keep tag, a
# protected title, a doubtful identity, an unreadable value, a watch never
# finished) is never a close call, so an unknown still blocks, and only blocks.
CLOSE_CALL_REASONS = {
    "tv": (r"^still airing", r"aired episode\(s\) never downloaded",
           r"episode\(s\) not yet aired",
           r"never watched \d+ episode\(s\) on disk",
           r"^no last-view timestamp"),
    "movie": (r"^not yet released",
              r"^no last-view timestamp"),
}


def is_close_call(kind, item):
    """True when a blocked item is a close call: exactly one scan reason, and
    that reason is one CLOSE_CALL_REASONS allows. A TV show also needs at
    least 80% of its on-disk episodes watched (whole-number arithmetic, so
    no float edge). A movie needs the watcher to have finished it, which the
    scan records as last_watched (set only for a finished watch). Display
    only: this never changes safe or blocked."""
    if item.get("safe"):
        return False
    reasons = list(item.get("reasons") or [])
    if len(reasons) != 1:
        return False
    if not any(re.search(pattern, reasons[0])
               for pattern in CLOSE_CALL_REASONS.get(kind, ())):
        return False
    if kind == "tv":
        on_disk = item.get("episodes_on_disk")
        watched = watched_on_disk(item)
        if not on_disk or watched is None:
            return False
        return watched * 5 >= on_disk * 4
    return bool(item.get("last_watched"))


def evidence_facts(kind, item):
    """(label, value) pairs for the popup: only what the condition lines do
    not already say. A fact the scan did not record is left out, never
    guessed, and nothing here feeds a verdict."""
    facts = []
    if item.get("watcher_matched"):
        facts.append(("Watcher", item["watcher_matched"]))
    if item.get("last_watched"):
        facts.append(("Last watched", _watched_text(item)))
    if kind == "tv" and item.get("episodes_on_disk") is not None:
        text = "%d on disk" % item["episodes_on_disk"]
        watched = watched_on_disk(item)
        if watched is not None:
            text += ", %d watched" % watched
        facts.append(("Episodes", text))
    facts.append(("Size", "%.1f GB" % (item.get("size_gb") or 0)))
    return facts


def service_links(kind, item, cfg):
    """(name, url) for this item's page in Sonarr or Radarr and in Tautulli.
    The browser address is <service>_link_url when set (for people on another
    machine), else <service>_url. A service with no address, or no id to point
    at, is left out. Tautulli falls back to search with no rating key."""
    def address(service):
        return (cfg.get(service + "_link_url")
                or cfg.get(service + "_url") or "").rstrip("/")

    links = []
    name, service, path, ident = (
        ("Sonarr", "sonarr", "series", item.get("title_slug"))
        if kind == "tv" else
        ("Radarr", "radarr", "movie", item.get("tmdb_id")))
    base = address(service)
    if base and ident:
        links.append((name, "%s/%s/%s" % (base, path, quote(str(ident)))))
    base = address("tautulli")
    if base:
        links.append(("Tautulli", "%s/info?rating_key=%s" % (
            base, item["rating_key"]) if item.get("rating_key")
            else "%s/search?query=%s" % (base, quote(item["title"], safe=""))))
    return links


def protected_id(entry):
    """The one id the Protected tab names an entry by."""
    return (entry.get("service_id") or entry.get("tvdbId")
            or entry.get("tmdbId"))


def protected_rows(entries):
    """The Protected tab's rows, newest first."""
    rows = []
    for entry in sorted(entries, key=lambda e: -e["added_at"]):
        try:
            added = datetime.date.fromtimestamp(
                entry["added_at"]).strftime("%d/%m/%Y")
        except (OverflowError, OSError, ValueError):
            added = "unknown"
        row_id = protected_id(entry)
        rows.append({
            "kind": entry["kind"], "id": row_id, "title": entry["title"],
            "kind_label": "TV show" if entry["kind"] == "tv" else "Movie",
            "added": added, "added_at": entry["added_at"],
            "testid": "row-protected-%s-%s" % (entry["kind"], row_id)})
    return rows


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


def history_detail(record, local_name=None):
    """(facts, lines) for a removed title's popup, from the record alone.
    A line is (met, text); met is None when there is no snapshot to judge,
    so nothing is ever ticked on a guess."""
    kind = record.get("kind")
    evidence = record.get("evidence")
    evidence = evidence if isinstance(evidence, dict) else {}
    size_gb = (record.get("size_bytes") or 0) / 1e9
    facts = []
    if record.get("removed_at"):
        facts.append(("Removed", datetime.datetime.fromtimestamp(
            record["removed_at"]).strftime("%d/%m/%Y %H:%M")))
    if record.get("removed_by"):
        by = record["removed_by"]
        # "local" is what a removal with login off records.
        facts.append(("Removed by",
                      local_name if by == "local" and local_name else by))
    facts += evidence_facts(kind, dict(evidence, size_gb=size_gb))
    complete = (isinstance(evidence.get("safe"), bool)
                and isinstance(evidence.get("reasons"), list)
                and (kind != "tv" or not evidence["safe"]
                     or evidence.get("episodes_on_disk") is not None))
    if complete:
        return facts, condition_lines(kind, evidence)
    return facts, [(None, line) for line in evidence_verdict(evidence)]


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
    "protected": "favorite",
    "history": "history",
    "howto": "help_outline",
    "settings": "settings",
}

# GUI-30: the in-app guide for someone who did not install this. Plain
# words, no setup detail, nothing private. HOWTO_STEPS is the flow diagram,
# (heading, tone, text); HOWTO_NOTES sit under it. Tones match the lists.
HOWTO_STEPS = [
    ("Scan", "accent", "Broomarr finds what has been watched."),
    ("Open", "slate", "Click a poster marked safe. A window shows why it "
                      "is safe, and its size."),
    ("Remove", "safe", "Press Remove and delete from disk in that window, "
                       "or Close it."),
]
HOWTO_NOTES = [
    ("Keep", "accent",
     "Protect anything you love. It is never removed."),
    ("Safe or blocked", "slate",
     "Not sure means blocked. Close calls show when Show close calls is "
     "on; other blocked titles are not listed."),
    ("Something wrong?", "accent",
     "Tell whoever runs Broomarr for you."),
]
HOWTO_HEADINGS = ("How to clear space", "Good to know")
HOWTO_PROMISE = "Nothing is deleted until you press %s." % REMOVE_LABEL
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


# Shown under the toolbar when "Show close calls" is ticked: the held-back
# items are listed, but they are not safe to remove, so say so once.
CLOSE_CALLS_NOTE = ("Close calls are not safe to remove yet. "
                    "Open one to see why.")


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


def summary_chips(tiles):
    """(text, tone) chips for the TV Shows and Movies title row, built from the
    Dashboard's stat tiles for one kind (status.dashboard_stats). Empty when
    nothing has been scanned, so no chip ever shows a number the Dashboard
    does not show."""
    by_name = {tile["id"].rsplit("-", 1)[1]: tile for tile in tiles or []}
    if not by_name:
        return []
    total, safe, blocked, size = (by_name[n] for n in
                                  ("total", "safe", "blocked", "reclaimable"))
    return [("%s safe, %s" % (safe["value"], size["value"]), safe["tone"]),
            ("%s %s" % (total["value"], total["label"]), total["tone"]),
            ("%s blocked" % blocked["value"], blocked["tone"])]


def health_time(at):
    """'checked 18:05' for the last Services check at epoch `at`; blank before any check."""
    if not at:
        return ""
    return "checked " + datetime.datetime.fromtimestamp(at).strftime("%H:%M")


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
