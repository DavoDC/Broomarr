# Broomarr - working notes

**Treat everything in this repo as public.** Nothing personal goes in here: no real profile names, no real show titles, no household context, no paths outside this repo. `config/config.json` holds the live credentials and is gitignored - never commit it, never quote its contents in a commit message, an issue or a doc.

Architecture rationale (why Sonarr not Plex, why Maintainerr was retired) lives in `docs/References/DevContext.md` - CLAUDE.md stays orientation-only.

## Invariants

**Nothing deletes without a human pressing Remove and confirming one dialog.** Deletion lives in `src/reclaim.py` and nowhere else; `src/keeptag.py` writes tags only. `src/broomarr.py` is still read-only: no `--delete` flag, no non-GET request, no filesystem access, and it never imports `reclaim`. The decision engine and the write engine are separate modules on purpose, because Maintainerr's third failing was that rule evaluation and deletion were one system.

**No schedule, no daemon, no timer ever reaches a delete call.** There is no hold wait: a fresh Remove press opens a confirm box listing what goes, and execute re-verifies every item against live data before it deletes. If nobody opens the GUI, nothing is ever deleted. "An unrun script deletes nothing" still holds, and it is still why this is safe to rely on.

**Seven interlocks guard the execute path** (`src/reclaim.py`): scan freshness, PENDING state, live re-verification, caps that abort rather than truncate, a canary delete of the smallest item first, a per-item re-read before each call, and a record written after each individual deletion rather than at the end of the run. Removing or weakening any of them is the change to refuse. `docs/References/reclaim-backend-design.md` section 4 states what each one protects against; an interlock whose purpose nobody can state is one somebody will delete as redundant.

**`verdict()` still cannot express "delete."** It returns candidates and reasons, exactly as before, and nothing downstream of it acts without a human. Every rule below about unknowns and counts applies unchanged, and matters more now than it did when the output was only ever printed.

**An unknown value blocks.** Every branch in `verdict()` that cannot establish a fact must append a reason. Adding a code path where a failure results in a pass is the one defect class that matters here. Skip-on-unknown is what made the predecessor tool unsafe. An empty or unreadable episode list blocks too - a literal `[]` from Sonarr is a failure to answer, not a series with no episodes, and `episode_facts()` raises `UnreadableFacts` on it rather than letting three falsy checks no-op into a pass.

**Manual removal is the one override.** A title on neither list can be removed from Search only after the user confirms it was watched elsewhere. It still blocks on protected or keep-tagged titles, same-named titles, truncated or unreadable history, and any new play since the confirmation was shown.

**Never decide from a count.** `episodeCount` and `episodeFileCount` both exclude unmonitored episodes, so they can agree while a whole season is missing. Enumerate `/api/v3/episode` and check each episode. Do not filter missing episodes by `monitored` - that reintroduces exactly the hidden filter the enumeration exists to defeat. This invariant already lived here and was violated anyway: the count was in the watched-vs-on-disk check, not the missing-episodes check the invariant was written to guard, so nobody was watching for it there. The fix in `verdict()` is a set difference over `(season, episode)` int tuples - `on_disk_eps - users[watcher]["eps"]` - never a length comparison. Both sides go through `_to_int()` first; Tautulli returns season/episode as strings in some API versions, and an uncoerced mismatch would join to nothing and silently block every show instead of the right one. A history row whose season or episode will not coerce is skipped, not counted as watched. `episodeCount` and `episodeFileCount` must never appear inside `verdict()` at all - display-only, legitimate in `explain()` and `scan()`.

**The cheap prefilter must stay structurally weaker, never approximate.** `scan()` runs `verdict(deep=False)` over the whole library first; only survivors get the strict per-episode check. The cheap pass has to be the same function with the episode-list conditions skipped, not a different or approximate test - permissiveness has to be true by construction, because an approximation can disagree with the strict pass and silently drop a show it would have passed. Regression test: `tests/test_verdict.py::test_cheap_pass_never_blocks_what_the_strict_pass_would_examine`.

## Commands

```
python scripts/verify.py          one command: tests, ui_check, capture; last line is PASS or FAIL <step> (--fast: tests only, about 20s; default captures 2 scenarios; --full: every scenario, several minutes)
python -m pytest tests -q          run the suite
python src/broomarr.py --all       scan the library (needs live Sonarr + Tautulli)
python src/broomarr.py "Title"     explain one show
python scripts/audit_safe.py       second opinion on every SAFE item from raw API data, without verdict() (read-only, live, report in captures/)
python -m gui.main                 GUI, localhost only
scripts/run-gui.bat [--demo] [--no-browser]   windowless launcher (python -m gui.launch --preflight|--launch|--stop), logs in data/logs/
python -m gui.launch --check [--demo --port N]   one line: url, pid, boot id, sha, demo or live; exit 0 when running
python scripts/check_logs.py [--since ISO]   failed actions, tracebacks, missed Seerr clears; run after any live action or restart, exit 0 clean
python -m gui.clientlog problems|since 2h   triage client [app-error] lines posted to /__log (data/logs/client-DATE.log)
python -m gui.ui_check           check every tab's page against its state (starts its own demo; --port N for a running one)
python scripts/capture.py        headless screenshots of every tab and demo scenario into gitignored captures/, look at them
python -m gui.main --demo          GUI on fixture data, a free port it prints, no network or config
python -m gui.main --demo --demo-scenario missing-config|watcher-mismatch|never-scanned|service-down|long-text|huge-list|in-flight   demo in a named state (non-default ones show a FIXTURE banner)
(every CLI run prints the "Broomarr <sha> <date>" build line to stderr; the GUI shows it as a footer)
BROOMARR_WATCH=1 python -m gui.main ...   hot reload: restarts on gui/ or src/ edits, open page reloads itself
curl http://127.0.0.1:<port>/status.json   read-only tab counts, scan time, demo flag, sha (the port the demo or launcher printed)
```

## Request guard

`gui/guard.py` is a pure ASGI middleware registered in `run()` and `run_demo()`: Host allowlist (localhost, 127.0.0.1, plus config `gui_allowed_hosts`), same-origin Origin and the per-launch `X-Broomarr-Token` on every write, Origin check on every WebSocket handshake, nosniff, CSP and no-store on every response, and `bind_host` refusing a non-loopback `gui_host`. NiceGUI's own `/_nicegui_ws/` channel is exempt from the token and body rules only. It decides nothing about deletion and must never import `reclaim`. Tests: `tests/test_gui_guard.py`.

## GUI feedback loop (how an agent observes and verifies the GUI)

Read, in order of cost: (1) `GET /state.json` or `GET /state/<tab>.json` is each tab's rows (id, title, verdict, reasons, size) and counts as JSON, no scraping and no browser; (2) `GET /status.json` is the cross-tab counts, scan time, demo flag and build id; (3) `window.__debug` in the open page is a live handle (`version`, `state()` for the active tab, painted rows, badges and last poll or error, `setTab(key)`, `forceStatus(obj|null)`, `help()`; `gui/debug_handle.py`), and capture fails when it is static or disagrees with the visited tab; (4) a screenshot or `read_page` through the Chrome browser tool for anything visual. There is no in-page feedback box: feedback comes from the person directly, with screenshots.

Loop: start the demo (`scripts/run-gui.bat --demo --no-browser --no-pause`, it prints its free port, hot reload on), read the state endpoints, open `http://localhost:<port>/?tab=<tab>` in the browser tool (deep links per tab, `window.__debug` holds the status snapshot), make the edit, let hot reload restart the server and reload the page, read the state again and screenshot. After any UI change run `python -m gui.ui_check` (no `--port` starts its own demo on a free port; `--port N` checks a running one): it fetches every tab's page and `/state.json` and fails when a row the state lists is not painted, or the reverse. `--demo-scenario missing-config|watcher-mismatch|never-scanned|service-down|long-text|huge-list|in-flight` forces the rare states. Never press Remove in the real GUI while testing. `GET /api/build` is `{line, boot_id}` and every page polls it to reload on a restart. `python scripts/capture.py` (stdlib only, headless Chrome, fresh profile) visits every tab in every demo scenario at 1280 and 390 px into gitignored `captures/` and fails on an `[app-error]` console line, a visible `#error-banner`, a missing build line, an empty tab, an unselected tab, a native scrollbar in the header, tab area or beside a short tab (it no longer hides scrollbars), or horizontal scroll at 390 px. The endpoint schemas are in `docs/References/gui-state-contract.md`.

## Layout

`src/broomarr.py` is the decision engine and `src/reclaim.py` is the write path: both standard library only, no dependencies, Python 3.8+, both unit-testable with an injectable `fetch` and `now` and no network. The CLI must keep working on a bare Python install with no `pip install` step, forever. `gui/` is the interactive interface and is the only part of the repo permitted a dependency (NiceGUI); it contains no safety logic, and `tests/test_no_gui_dependency.py` asserts that neither core module imports it.

`Library` (TV) and `MovieLibrary` (movies) both take an injectable `fetch` and `now`, and both build on a shared `_ServiceClient` base (Tautulli client, `matches_watcher()`) so the two sides cannot drift; tests never hit the network. The movie join is `_movie_key()` - `(title.lower(), year)`, never title alone - and two Radarr entries sharing a key both block, since `verdict()` cannot tell them apart. `tests/test_verdict.py` and `tests/test_movie_verdict.py` are mostly deletions that must not happen. New safety behaviour gets a test first.
