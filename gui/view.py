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
