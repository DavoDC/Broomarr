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
