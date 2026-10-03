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
                    "background:#262626;border-left:3px solid #4caf50;")
INACTIVE_NAV_STYLE = ("width:100%;justify-content:flex-start;"
                      "border-left:3px solid transparent;")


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
