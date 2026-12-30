"""The machine-readable map of the GUI for an agent: `GET /api/manifest.json`, read-only.

ROUTES is the one list of routes the app serves itself (NiceGUI's own
internal channels are not listed). `tests/test_gui_manifest.py` fails when
gui/main.py or gui/auth.py registers a path that is not here, or this lists
one that is not registered.
"""

READ = "read-only"
MUTATING = "mutating"

ROUTES = (
    ("GET", "/", READ, "the page; ?tab=<tab> deep-links a tab"),
    ("GET", "/login", READ, "login page (only used when gui_users is configured)"),
    ("GET", "/status.json", READ, "cross-tab counts, scan time, demo flag, build id"),
    ("GET", "/state.json", READ, "every tab's rows and counts"),
    ("GET", "/state/{tab}.json", READ, "one tab's rows and counts"),
    ("GET", "/api/build", READ, "build line and boot id"),
    ("GET", "/api/manifest.json", READ, "this document"),
    ("GET", "/favicon.svg", READ, "icon"),
    ("GET", "/poster/{kind}/{item_id}", READ, "cover art for one item (kind tv or movie, integer id); 404 otherwise"),
    ("GET", "/poster-removed/{item_id}", READ, "cover art for a removed title, by history id; 404 otherwise"),
    ("GET", "/__debug/state", READ,"status, every tab's state and boot id in one payload"),
    ("POST", "/__log", MUTATING, "client error line appended to the run log (same-origin and token required)"),
)


def build():
    return {
        "schema": 1,
        "routes": [{"method": m, "path": p, "access": a, "note": n}
                   for m, p, a, n in ROUTES],
    }
