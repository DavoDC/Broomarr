"""Pure view helpers for the GUI: labels, counts and small rules that the
page code in main.py renders. No NiceGUI import, no I/O and no safety
logic - every safe/blocked call is still verdict(), untouched, and every
destructive action is still gated in reclaim.py.
"""
import datetime
import re
from urllib.parse import quote, urlencode

import reclaim
import stale


# TV Shows and Movies each show one of two lists. Watched is the safe list
# and the default; Unwatched is the list nobody has played (the scan's
# stale list, named only in code). Never both at once.
VIEWS = ("watched", "unwatched")


def clean_view(raw):
    """The view a ?view= value names; anything but 'unwatched' is Watched."""
    return "unwatched" if raw == "unwatched" else "watched"


def view_label(name, count):
    """The two-way toggle's label, with the list's count: 'Watched (3)'."""
    return "%s (%d)" % (name.capitalize(), count)


def rule_line(kind, cfg):
    """The one line under the Unwatched toggle: the rule with the configured
    days, and where its facts come from. Kind is 'tv' or 'movie'."""
    never = stale.days(cfg or {}, "stale_never_days")
    barely = stale.days(cfg or {}, "stale_barely_days")
    if kind == "movie":
        first = ("Never played %d+ days after arrival, or stopped in the first "
                 "%d%% with under %d minutes played, last played %d+ days ago."
                 % (never, stale.SHORT_PLAY_PERCENT,
                    stale.SHORT_PLAY_SECONDS // 60, barely))
    else:
        first = ("Never played %d+ days after arrival, or at most one episode, "
                 "last played %d+ days ago." % (never, barely))
    return first + " " + UNWATCHED_CHECK


# The second sentence of the rule line: the limit of what the scan can see.
UNWATCHED_CHECK = "Offline viewing may not be recorded, so check before removing."


def selection_words(items):
    """The bar under the posters in Select mode."""
    return "%d selected \u00b7 %.1f GB" % (
        len(items), sum(i.get("size_gb") or 0 for i in items))


def selection_limit(items, cfg):
    """Why this selection is too big for one run, or None. The same caps
    reclaim.execute() enforces, said early so the confirm is never refused."""
    max_items = cfg.get("max_items", reclaim.DEFAULT_MAX_ITEMS)
    max_bytes = cfg.get("max_bytes", reclaim.DEFAULT_MAX_BYTES)
    if len(items) > max_items:
        return "over the %d title limit: untick some" % max_items
    total = sum(i.get("size_bytes") or (i.get("size_gb") or 0) * 1e9
                for i in items)
    if total > max_bytes:
        return "over the %d GB limit: untick some" % (max_bytes // 10 ** 9)
    return None


# The popup's red button; its tooltip (remove_tooltip) says what one press does.
REMOVE_LABEL = "Remove"


def can_remove(safe, admin, removed):
    """Whether a card and its popup offer removal at all. Only a safe item,
    for an admin, not already removed. Display only: the press still goes
    through require_admin and reclaim.py again."""
    return bool(safe) and bool(admin) and not removed


def removable(item):
    """Whether a list offers this item for removal: safe, or on the Unwatched
    list (verdict_kind 'stale'). reclaim.py re-checks either by its own rules
    before deleting."""
    return bool(item.get("safe")) or item.get("verdict_kind") == "stale"


def _unwatched_since(item):
    """The date an Unwatched title has sat unwatched from: its last play, or
    its arrival when it was never played. None when neither is recorded."""
    return item.get("last_watched") or item.get("arrived") or None


def stale_card_lines(item):
    """The line under an Unwatched poster: how long it has sat unwatched, in
    the same words as the popup but without 'ago'. Dates and who played stay
    in the popup."""
    since = _unwatched_since(item)
    days = _days_since(since) if since else None
    if days is None:
        return []
    return ["Unwatched " + _card_age(days)]


def _card_age(days):
    """The card's age words: weeks, then months from nine weeks, then years
    from 24 months. Months are 30 days here, for a plain count."""
    if days < 63:
        return how_long_ago(days).replace(" ago", "")
    months = days // 30
    if months < 24:
        return plural(months, "month")
    return plural(months // 12, "year")


def can_protect(admin, removed):
    """Protect is for an admin, on anything still there."""
    return bool(admin) and not removed


# What the popup says for a safe item: every condition held, so all are ticked.
# The watch date is not a condition; it lives in Details (evidence_facts).
# Said when the scan has no specials count (unreadable, or cached before it had one).
TV_SPECIALS_NOTE = "Specials not counted"
MOVIE_CONDITIONS = ("Watched to the end", "Released and on disk")
KEEP_DETAIL = ("Stays on disk and gets a keep tag in Sonarr or Radarr. "
               "Undo it on the Protected tab.")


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
    (r"share", lambda m: "Shares its title and year with another Movie"),
    (r"could not find this Movie", lambda m: "Not in Radarr's current list"),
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


def _stale_played_text(kind, item):
    """The condition for a stale title that was played at least once."""
    if kind == "movie":
        return "Under 15 minutes played in total, never finished, not lately"
    return "At most one episode ever played, not lately"


def condition_lines(kind, item):
    """(met, text) per condition for the popup. Safe: every condition for the
    kind, met. Blocked: one unmet line per reason the scan recorded, in short
    plain words (short_reason). An item with no recorded reason and no safe
    verdict is never ticked."""
    if item.get("verdict_kind") == "stale":
        return [(True, _stale_played_text(kind, item)
                 if item.get("last_watched") else "Never played by anyone"),
                (True, "Arrived after the watch history begins")]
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


def empty_state(scanned, n_safe, n_held, query, n_visible):
    """Which kind of empty a review list is, as (key, message), or None when
    rows are visible. Four different situations that all render as an empty
    list must not look alike (docs/design/gui-design.md): never scanned,
    scanned with no candidates, scanned with nothing safe, everything
    filtered out by the search box. n_held is how many items the scan held
    back; they are never listed, the count only tells 'no candidates' apart
    from 'nothing safe'."""
    if n_visible:
        return None
    if not scanned:
        return ("never-scanned",
                "This library has not been scanned yet. Open the Dashboard "
                "and press Scan to run the first scan.")
    if not n_safe and not n_held:
        return ("no-candidates",
                "The last scan found no candidates in this library, so "
                "there is nothing to review.")
    if query:
        return ("filtered",
                "Nothing matches \"%s\". Clear the search to see the "
                "rest." % query)
    return ("nothing-safe", "The last scan found nothing safe to remove.")


# The Sort menu is a field plus one direction button beside it.
_DIRECTIONS = {
    "size": ("Largest first", "Smallest first"),
    "title": ("Title Z-A", "Title A-Z"),
    "watched": ("Newest first", "Oldest first"),
    "unwatched": ("Longest unwatched first", "Shortest unwatched first"),
}


def sort_fields(unwatched):
    """The Sort menu's fields for one list. Size and Title on both; the date
    field is Unwatched time on the Unwatched view, Last watched on Watched."""
    fields = {"size": "Size", "title": "Title"}
    if unwatched:
        fields["unwatched"] = "Unwatched time"
    else:
        fields["watched"] = "Last watched"
    return fields


def default_sort(unwatched):
    """The field a list opens on: longest unwatched first on the Unwatched
    view, largest first on Watched."""
    return "unwatched" if unwatched else "size"


def direction_text(field, descending):
    """What the direction button says the list is doing now."""
    words = _DIRECTIONS.get(field, ("", ""))
    return words[0] if descending else words[1]


# The way each field runs when it is picked: Title A to Z, the rest biggest or
# longest or newest first.
_NATURAL_ASCENDING = {"title"}


def natural_direction(field):
    """True when picking this field runs it descending (its natural order)."""
    return field not in _NATURAL_ASCENDING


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


def filter_sort(items, query, field, descending=True):
    """Search (case-insensitive substring of the title) then sort by one field
    in one direction. Display only: it never adds an item, so nothing can
    become offerable here. An item with no date for a date field stays last
    whichever way the list runs; an unknown field keeps scan order."""
    needle = (query or "").strip().lower()
    out = [i for i in items if needle in (i.get("title") or "").lower()]
    if field == "size":
        out.sort(key=lambda i: i.get("size_gb") or 0, reverse=descending)
    elif field == "title":
        out.sort(key=lambda i: (i.get("title") or "").lower(),
                 reverse=descending)
    elif field in ("watched", "unwatched"):
        date_of = (lambda i: i.get("last_watched")) if field == "watched" \
            else _unwatched_since
        dated = [i for i in out if date_of(i)]
        undated = [i for i in out if not date_of(i)]
        # Longest unwatched is the oldest date, so that direction runs the other way.
        reverse = descending if field == "watched" else not descending
        dated.sort(key=date_of, reverse=reverse)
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


def evidence_facts(kind, item):
    """(label, value) pairs for the popup: only what the condition lines do
    not already say. A fact the scan did not record is left out, never
    guessed, and nothing here feeds a verdict."""
    facts = []
    if item.get("verdict_kind") == "stale":
        played = item.get("last_watched")
        return [("Arrived", _day_text(item.get("arrived"))),
                ("Last played", _day_text(played) if played else "never"),
                ("Played by", ", ".join(item.get("played_by") or [])
                 or "nobody"),
                ("Size", "%.1f GB" % (item.get("size_gb") or 0))]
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
    base = address("seerr")
    if base and item.get("seerr_id"):
        links.append(("Seerr", "%s/%s/%s" % (
            base, "tv" if kind == "tv" else "movie", quote(str(item["seerr_id"])))))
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
        stable = entry.get("tvdbId" if entry["kind"] == "tv" else "tmdbId")
        rows.append({
            "kind": entry["kind"], "id": row_id, "title": entry["title"],
            "kind_label": "TV Show" if entry["kind"] == "tv" else "Movie",
            "added": added, "added_at": entry["added_at"],
            "title_id": title_id(entry["kind"], {"tvdb_id": stable,
                                                 "tmdb_id": stable}),
            "testid": "row-protected-%s-%s" % (entry["kind"], row_id)})
    return rows


# Each title's own URL: ?tab=<tab>&title=<stable id>. The id is the tvdb id
# for a show, the tmdb id for a movie, the history item id for History. Tabs
# that mix shows and movies (Protected) name the kind too. The value
# is only ever matched against known items; it is never echoed.
MIXED_TITLE_TABS = ("protected",)
_TITLE_ID = r"[0-9]{1,12}"
_MIXED_TITLE = re.compile(r"(tv|movie)-(%s)" % _TITLE_ID)
_PLAIN_TITLE = re.compile(_TITLE_ID)


def title_id(kind, item):
    """The stable id a title's URL names as a string, or None. Only a
    positive whole number (or a numeric history id) counts."""
    if kind == "history":
        value = item.get("item_id")
        text = str(value) if isinstance(value, str) else ""
        return text if _PLAIN_TITLE.fullmatch(text) else None
    value = item.get("tvdb_id" if kind == "tv" else "tmdb_id")
    if type(value) is int and value > 0:
        return str(value)
    return None


def title_param(tab, kind, stable):
    """The title= value for a popup on this tab, or None without a stable id."""
    if stable in (None, ""):
        return None
    if tab in MIXED_TITLE_TABS:
        return "%s-%s" % (kind, stable)
    return str(stable)


def title_url(tab, param=None, view=None):
    """A relative URL for the tab, with its list (only Unwatched is named,
    Watched is the default) and its popup's title when one is given."""
    query = [("tab", tab)]
    if clean_view(view) == "unwatched":
        query.append(("view", "unwatched"))
    if param:
        query.append(("title", param))
    return "/?" + urlencode(query)


def current_location(tab, raw_view, raw_title):
    """(tab, view, title) for a request. The old Stale tab is gone: its links
    land on the Unwatched view of TV Shows or Movies, the title kept when it
    names one (tv-81189 or movie-603). Every other link is only cleaned up."""
    if tab != "stale":
        return tab, clean_view(raw_view), raw_title or ""
    match = _MIXED_TITLE.fullmatch(raw_title or "")
    if match is None:
        return "tv", "unwatched", ""
    kind, stable = match.groups()
    return ("tv" if kind == "tv" else "movies"), "unwatched", stable


def parse_title(tab, raw):
    """(kind, stable id) from a title= value for this tab, or None. The kind
    is None on a tab that holds one kind only. Anything else is None."""
    if not isinstance(raw, str):
        return None
    if tab in MIXED_TITLE_TABS:
        match = _MIXED_TITLE.fullmatch(raw)
        return (match.group(1), match.group(2)) if match else None
    match = _PLAIN_TITLE.fullmatch(raw)
    return (None, match.group(0)) if match else None


def match_title(tab, raw, titles):
    """The object whose (kind, stable id) the title= value names, from
    `titles` as (kind, stable id, object) tuples, or None. A title no longer
    in the list matches nothing, so the page just shows the tab."""
    parsed = parse_title(tab, raw)
    if parsed is None:
        return None
    kind, stable = parsed
    for item_kind, item_stable, obj in titles:
        if item_stable is None or item_stable != stable:
            continue
        if kind is None or kind == item_kind:
            return obj
    return None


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


# record["disk"] (reclaim.disk_outcome) -> (card badge, popup words). A record
# from before the check has no value.
DISK_WORDS = {
    "freed": ("REMOVED", "Gone from disk"),
    "recycled": ("IN BIN", "Moved to the recycle bin. Space is not freed "
                           "until the bin is emptied"),
    "left": ("ON DISK", "Still on disk. Delete the folder by hand"),
    "unknown": ("UNCONFIRMED", "Not confirmed. Check the folder by hand"),
    None: ("REMOVED", "Not checked"),
}


APP_BY_KIND = {"tv": "Sonarr", "movie": "Radarr"}


def service_name(kind):
    """The app a title is removed from: Sonarr for shows, Radarr for movies."""
    return APP_BY_KIND[kind]


def services_for(kinds):
    """'Radarr', 'Radarr and Sonarr' or '' for no kinds, movies named first."""
    return " and ".join(service_name(kind) for kind in ("movie", "tv")
                        if kind in kinds)


def seerr_configured(cfg):
    """Seerr is in use only with both its URL and its key set."""
    return bool(cfg.get("seerr_url") and cfg.get("seerr_api_key"))


def remove_tooltip(kind, seerr):
    """What one press of Remove does, in full, for the popup's tooltip."""
    where = "removes it from %s" % service_name(kind)
    if seerr:
        where += " and clears it in Seerr"
    return "Deletes the files from disk, %s. This cannot be undone." % where


def _removed_words(kinds):
    """'1 movie from Radarr', '2 shows from Sonarr', or both joined."""
    parts = []
    for kind, one, many in (("movie", "movie", "movies"),
                            ("tv", "show", "shows")):
        count = sum(1 for k in kinds if k == kind)
        if count:
            noun = one if count == 1 else many
            parts.append("%d %s from %s" % (count, noun, service_name(kind)))
    return " and ".join(parts)


def removal_message(result, kinds=None):
    """(text, notify type) for a finished removal; the worst outcome wins.
    `kinds` (one per removed title, "tv" or "movie") names the app it left;
    without a matching list the count stays generic."""
    if kinds and len(kinds) == len(result["removed"]):
        count = "Removed %s." % _removed_words(kinds)
    else:
        count = "Removed %d item(s)." % len(result["removed"])
    seen = set(result.get("disk", {}).values())
    note, failed = seerr_words(result.get("seerr", {}).values())
    for outcome, tone in (("left", "negative"), ("recycled", "warning"),
                          ("unknown", "warning")):
        if outcome in seen:
            return "%s %s.%s" % (count, DISK_WORDS[outcome][1], note), tone
    return (count + " Files are gone from disk." + note,
            "warning" if failed else "positive")


def seerr_words(results):
    """(sentence to append, whether any failed) from (outcome, why) pairs."""
    results = list(results)
    whys = sorted({why for outcome, why in results if outcome == "failed"})
    if whys:
        return (" Not cleared in Seerr, clear it there by hand: %s."
                % "; ".join(whys), True)
    if any(outcome == "cleared" for outcome, _ in results):
        return " Cleared from Seerr.", False
    return "", False


def removed_badge(record):
    return DISK_WORDS.get(record.get("disk"), DISK_WORDS["unknown"])[0]


# record["seerr"] (reclaim.set_seerr) -> popup words. No value when Seerr was
# not asked, so no row.
SEERR_WORDS = {
    "cleared": "Cleared",
    "absent": "Not tracked there",
    "failed": "Not cleared, clear it by hand",
}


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
    facts.append(("Files", DISK_WORDS.get(record.get("disk"),
                                          DISK_WORDS["unknown"])[1]))
    if record.get("seerr") in SEERR_WORDS:
        facts.append(("Seerr", SEERR_WORDS[record["seerr"]]))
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
    "search": "search",
    "blocked": "block",
    "protected": "favorite",
    "history": "history",
    "settings": "settings",
}

# Search tab: the word shown on each result row (src/search.py statuses).
SEARCH_STATUS_LABELS = {
    "watched": "Watched",
    "unwatched": "Unwatched",
    "protected": "Protected",
    "not_listed": "Not on a list",
}


def search_status_label(status):
    return SEARCH_STATUS_LABELS[status]


def title_with_year(title, year):
    """Same-named titles are told apart by year, so it is always shown."""
    if not year:
        return "%s (year unknown)" % title
    suffix = "(%s)" % year
    return title if title.endswith(suffix) else "%s %s" % (title, suffix)


def player_line(player, when):
    """One player on the manual popup: what was finished, what was only
    partly played and how far, and the last date."""
    if player["watched"] is None:
        parts = ["%d episode(s) finished" % player["episodes"]]
    else:
        parts = ["watched" if player["watched"] else "not finished"]
    for label, percent in player["partial"]:
        progress = ("(progress unknown)" if percent is None
                    else "%d%%" % percent)
        parts.append(" ".join(x for x in ("partly played", label, progress)
                              if x))
    return "%s: %s, last played %s" % (player["user"], ", ".join(parts), when)


def manual_remove_enabled(ticked, admin):
    """A "Not on a list" title's Remove button: on only when the person has
    ticked "I watched this elsewhere" and is an admin. Reclaim re-checks the
    tick on the server, so this only stops a click that could not succeed."""
    return bool(ticked) and bool(admin)


# -- Dashboard (UI overhaul) -------------------------------------------------
# Pure data: the headline and the service dots. The page paints exactly
# these and /state/dashboard.json serves exactly these.

SERVICE_NAMES = ("Sonarr", "Radarr", "Tautulli")
ASSURANCE = "nothing is deleted without you"


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _items(n):
    return plural(n, "item")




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
    Dashboard's stat tiles for one kind (status.dashboard_stats): the safe
    count and its size. Empty when nothing has been scanned, so no chip ever
    shows a number the Dashboard does not show."""
    by_name = {tile["id"].rsplit("-", 1)[1]: tile for tile in tiles or []}
    if not by_name:
        return []
    safe, size = (by_name[n] for n in ("safe", "reclaimable"))
    return [("%s safe" % safe["value"], safe["tone"]),
            (size["value"], size["tone"])]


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
