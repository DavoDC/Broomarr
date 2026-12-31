"""Media drive space for the Dashboard card: which physical drive holds each
root folder, how full it is, and the wording and tone the card paints.

Pure data: no NiceGUI import, no network. The numbers come from Sonarr's and
Radarr's /api/v3/rootfolder and /api/v3/diskspace (read in data.py). A number
that is missing, non-numeric, inconsistent or a zero total is never guessed: the root
folder on that drive counts as unreadable and the card says so.
"""
import math

# Two rows describe one physical drive when the totals match within this
# share of the total, and the free space is within FREE_TOLERANCE bytes
# (free space moves a little between the Sonarr and Radarr reads).
TOTAL_TOLERANCE = 0.001
FREE_TOLERANCE = 1024 ** 3

# Usage percentages (rounded half up, as the card displays them).
WARN_PCT = 85
DANGER_PCT = 95

UNREADABLE_TEXT = "Could not read drive space"
_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def _usable_number(value):
    """A positive whole number of bytes, or None. Booleans, strings, NaN,
    infinity, zero and negatives are all unusable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return int(value)


def _key(path):
    """A path as a lower-case, forward-slash key ending in one slash, so a
    prefix test matches whole path segments only. None for an empty path."""
    if not isinstance(path, str) or not path.strip():
        return None
    text = path.strip().replace("\\", "/").casefold()
    return text.rstrip("/") + "/"


def mount_for(root_path, mounts):
    """The mount row whose path is the longest whole-segment prefix of
    root_path, or None. A shorter match is never used when the longest one
    exists but has unusable numbers: that is decided by build()."""
    root = _key(root_path)
    best_key, best = None, None
    for row in mounts:
        key = _key(row.get("path")) if isinstance(row, dict) else None
        if key is None or root is None or not root.startswith(key):
            continue
        if best_key is None or len(key) > len(best_key):
            best_key, best = key, row
    return best


def drive_from_mount(mount):
    """{label, total, free} for one diskspace row, or None when its numbers
    are not usable or free space exceeds the total."""
    total = _usable_number(mount.get("totalSpace"))
    free = mount.get("freeSpace")
    # A full drive reports zero free: the reading that matters most.
    if free != 0 or isinstance(free, bool):
        free = _usable_number(free)
    if total is None or free is None or free > total:
        return None
    label = mount.get("label")
    return {"label": label.strip() if isinstance(label, str) else "",
            "total": total, "free": free}


def same_drive(a, b):
    """True when two drive rows describe one physical drive."""
    biggest = max(a["total"], b["total"])
    return (abs(a["total"] - b["total"]) <= TOTAL_TOLERANCE * biggest
            and abs(a["free"] - b["free"]) <= FREE_TOLERANCE)


def build(root_paths, mounts, failed=0):
    """(drives, unreadable). Each root folder is matched to its drive; a root
    with no usable drive row adds one to `unreadable`. `failed` counts
    services that could not be asked at all. Drives are de-duplicated, so a
    drive reported by both Sonarr and Radarr is listed once."""
    found, unreadable = [], int(failed)
    for root in root_paths:
        row = mount_for(root, mounts)
        drive = drive_from_mount(row) if row is not None else None
        if drive is None:
            unreadable += 1
        elif not any(same_drive(drive, seen) for seen in found):
            found.append(drive)
    return found, unreadable


def format_bytes(count):
    """Bytes in the largest unit that fits, binary steps: '1.2 TB', '512 B'.
    One decimal below 100 of a unit, none above."""
    value, unit = float(count), 0
    while value >= 1024 and unit < len(_UNITS) - 1:
        value /= 1024.0
        unit += 1
    if unit == 0:
        return "%d B" % value
    digits = 0 if value >= 100 else 1
    return "%.*f %s" % (digits, value, _UNITS[unit])


def usage(total, free):
    """(percent used, tone). The percentage is rounded half up, and the tone
    is decided by that same shown number: 'problem' (red) from 95 up,
    'hold' (amber) from 85 up, otherwise 'size' (the accent)."""
    used = total - free
    pct = (used * 200 + total) // (2 * total)
    if pct >= DANGER_PCT:
        return pct, "problem"
    if pct >= WARN_PCT:
        return pct, "hold"
    return pct, "size"


def card_model(drives_found, unreadable):
    """What the card paints. One entry per drive; the label is shown only
    when there is more than one drive. `unreadable` is True when any root
    folder could not be read, or when no drive could be read at all."""
    cards = []
    for drive in drives_found:
        total, free = drive["total"], drive["free"]
        pct, tone = usage(total, free)
        cards.append({
            "label": drive["label"] if len(drives_found) > 1 else "",
            "free": "%s free" % format_bytes(free),
            "used": "%s of %s used (%d%%)" % (
                format_bytes(total - free), format_bytes(total), pct),
            "pct": pct,
            "tone": tone,
        })
    return {"cards": cards,
            "unreadable": unreadable > 0 or not drives_found}
