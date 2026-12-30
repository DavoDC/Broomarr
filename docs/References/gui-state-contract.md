# GUI state contract

Every endpoint below is read-only, spawns no process, and follows the login rule: with `gui_users` configured an anonymous caller gets 401. The schemas are asserted by `tests/test_gui_harness.py` and `tests/test_gui_dashboard_state.py`, so a key added to a payload without a line here fails the suite.

## The envelope

Every payload from `/status.json`, `/state.json` and `/state/<tab>.json` starts with the same four keys, so a reader can tell how old and how trustworthy it is without guessing.

| Key | Meaning |
|---|---|
| `schema_version` | Integer, 1 today. Bumped when a key changes meaning or is removed, never for an added key. |
| `generated_at` | Epoch seconds when this response was built. |
| `stale` | True when nothing was ever scanned or the cached scan is older than 3 days (the same limit the reclaim freshness interlock uses; a test pins the two together). |
| `poll_interval` | Seconds between the page's `/api/build` polls (2). |
| `scan_in_flight` | True while a scan is running (the `in-flight` demo scenario pins it true). |

## GET /__debug/state

Read-only, for an agent: `{status, tabs, boot_id, build_line}` in one response, where `status` is the `/status.json` payload and `tabs` is every tab's state. The request guard limits it to loopback hosts like every other route.

## GET /status.json

Cross-tab counts and build identity, also embedded in the page as `window.__debug`.

| Key | Meaning |
|---|---|
| `state_url` | The literal template `/state/<tab>.json`. |
| `tabs` | Tab keys in nav order: dashboard, tv, movies, protected, history, settings. There is no stale tab; its lists live under the tv and movies tabs as the Unwatched view. |
| `counts` | Per tab: dashboard = safe candidates plus unwatched counts, tv and movies = `{safe, unwatched}` items listed, protected = titles kept, history = removals, settings = 0. |
| `last_scan` | Epoch seconds of the cached scan, or null when never scanned. |
| `demo` | True when serving invented fixture data. |
| `scenario` | The demo fixture scenario name, or null (default demo and live). |
| `health` | `{state, reasons}`: `ok`, `attention` (never scanned, old scan, watcher matches nobody) or `problem` (config unusable, a service failing). The favicon (`/favicon.svg`), tray and header all show this one verdict. |
| `build_sha` | Short commit sha of the running code. |
| `build_id` | Process boot id plus a hash of the watched files; changes on every restart and edit. |

## GET /api/build

`{line, boot_id}`. `line` is the footer text ("Broomarr <sha> <date>", with DEMO appended in demo mode). `boot_id` equals `build_id` from `/status.json`. Every page polls this every two seconds and reloads itself when `boot_id` differs from the one it was served with, so a restart or a hot-reload edit reaches an open browser with no keypress.

## GET /state.json and GET /state/<tab>.json

`/state.json` is `{build_id, demo, tabs: {<tab>: payload}}`. `/state/<tab>.json` is one payload, or 404 `{error: "unknown tab"}`. Every payload has:

| Key | Meaning |
|---|---|
| `tab` | The tab key. |
| `label` | The tab's display label. |
| `scanned` | True when a cached scan exists. |
| `last_scan` | Epoch seconds of that scan, or null. |
| `rows` | What the tab paints as rows (empty on dashboard and settings). |
| `counts` | Tab specific counts, below. |

Row shapes. Review tabs (tv, movies): `{id, kind, title, year, size_gb, verdict, reasons}` where `verdict` is `safe` or `blocked`; tv and movies list both, the page paints safe rows by default and close calls (blocked rows) once "Show close calls" is ticked. There is no Blocked tab. Protected: `{kind, id, title, kind_label, added, added_at, testid}`. History: `{item_id, kind, title, size_gb, removed_at, removed_by}`. Unwatched rows: the review row with `verdict` `unwatched` plus `{arrived, last_watched, played_by}` (`last_watched` null = never played), TV rows first. The tv and movies payloads carry both verdicts; the page paints one view at a time (`?tab=tv&view=unwatched` or `?tab=movies&view=unwatched`, default `watched`). The scan still stores these items under the key `stale`; only the screen and this payload say unwatched. Old `?tab=stale` links redirect to the tv or movies Unwatched view. There is no queue tab payload: a PENDING item appears only as a Remove button on its review row.

Counts by tab: tv and movies `{safe, unwatched}`; protected `{protected}`; history `{removed}`; dashboard `{safe, safe_tv, safe_movies, unwatched_tv, unwatched_movies, blocked, history}`.

### Extra keys on the tv and movies payloads

| Key | Meaning |
|---|---|
| `errors` | `{unwatched}`: why the unwatched list could not be built (for example watch history cut short), or null. |

### Extra keys on the dashboard payload

| Key | Meaning |
|---|---|
| `scan_age_days` | Days since the cached scan, or null. |
| `headline` | `{text, tone}`: the one plain sentence the page leads with (a problem outranks everything, then items that look safe). `tone` is one of safe, blocked, problem, idle. |
| `stats` | `{tv: [tile], movies: [tile]}`, two equal groups of four tiles `{id, label, value, tone}`; both groups are empty before the first scan. Tile ids paint as `data-testid="stat-<id>"`. |

## Tone vocabulary

One vocabulary for every colour, defined once in `gui/tokens.py` (`TONES`): `safe` is green (safe to remove, service up), `blocked` is slate (held back by a rule, working as intended, never red), `problem` is red (a service is down, the page errored), `idle` is grey (nothing to say, or not checked yet, drawn as a hollow dot), `size` is the accent, the logo's purple (every GB figure). The `hold` tone is a leftover palette entry with no screen using it.

## window.__debug

A live handle, installed by `gui/debug_handle.py`: `version` (the build id), `state()` (active tab read from the selected tab button, header text, painted row test ids and count, scan banner, error banner visibility, `last_error`, `last_poll`, and `status`, the `/status.json` snapshot with any forced fields), `setTab(key)` (clicks that tab button, false for an unknown key), `forceStatus(obj)` (overlays fields on `state().status` until `forceStatus(null)`, and sets `data-forced-status` on the html element; it never changes what the server rendered) and `help()`. The status snapshot's keys stay readable as top-level properties.

## Browser-side signals

The page installs a global `window.onerror` and `unhandledrejection` handler that logs `[app-error] <message>` to the console and reveals the red `#error-banner` (always present in the DOM, hidden until an error). `python scripts/capture.py` fails a visit on a logged `[app-error]`, a visible banner, a missing build line, an empty tab, a tab that is not `aria-selected`, or horizontal scroll at 390px.

## POST /__log

The same handler also posts `{message, source}` to `/__log` with the per-launch `X-Broomarr-Token` header (the guard requires same origin, JSON and the token). The server strips control characters, truncates to 500 characters, rate limits to a burst of 20 refilling 20 per minute (429 beyond that, 204 when written, 400 for a body without a message) and appends `<time> [app-error] <message>` to `data/logs/client-YYYY-MM-DD.log` (the demo writes under its temp state dir). Triage with `python -m gui.clientlog problems` (messages grouped by count) or `python -m gui.clientlog since 2h`.
