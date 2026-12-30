# Broomarr

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/G2G31WKOCN)

**Find the TV Shows and movies you can safely delete, without ever suggesting one somebody was halfway through.**

Broomarr reads your Sonarr library (and Radarr, if you have it configured) and your Tautulli watch history, and answers one question per show or movie: has the person who was watching this actually finished it, and is there genuinely nothing left for them to watch? It prints a shortlist. You delete through Sonarr or Radarr yourself.

**Status:** Active development. TV and movie support, a local web interface, and a poster-grid removal flow: press Remove on a poster, check the conditions, press Remove and delete from disk. Press Protect on anything you love and it is kept for good.

## What it checks

Broomarr makes **one decision** - safe to delete, or not - and on the TV side it applies **six conditions, all of which must hold**. It is not a rule engine and there is nothing to configure beyond who the watcher is. That is deliberate: a rule you can express is a rule you can express wrongly.

A show is safe to delete only when all six are true:

| # | Condition | It blocks when |
|---|---|---|
| 1 | The watcher has history for the show | they never started it |
| 2 | Every episode on disk has been fully watched by them | any episode sitting there not fully watched (a partial view does not count) |
| 3 | Every episode that has aired is on disk | a season was never fetched |
| 4 | No episodes are still to be broadcast | more are coming |
| 5 | Sonarr says the series has finished airing | it is still running |
| 6 | The watcher's last view is dated | no last-watched date is recorded |

There is no waiting period: **a show the watcher fully watched is removable at once**, however recently they watched it. A partly watched episode never counts as watched, because Tautulli records a partial view as history too.

A movie is a simpler version of the same idea, since there is no season or episode structure to check: it must have a file on disk, Radarr must report it as released (not announced or in cinemas), the watcher's Tautulli history for it must show a fully watched view (a partial view blocks - for a film that partial view is the entire watch signal, there is no per-episode set difference to fall back on), and that view must carry a last-watched date. The join between Radarr and Tautulli is on (title, year), never title alone, and two Radarr entries that happen to share both are treated as indistinguishable and both blocked rather than guessed at.

**Keep tags.** A series or movie tagged `keep` in Sonarr or Radarr is never a candidate: `verdict()` blocks it with a named reason in both scan passes, removing it is refused (against a live re-read of the record, not the cached scan), and the pre-delete live re-verification refuses it again, leaving it PENDING and deleting nothing. It fails closed: if the tag list cannot be read, or an item carries a tag id the service does not list, the item blocks. The tag names are configurable with `keep_tags` in `config/config.json` (a non-empty list of labels, matched case-insensitively); a missing or malformed value falls back to `["keep"]`, never to "no protection".

**Parents-tagged items.** A series or movie carrying a `parents` tag is judged by the parents' Tautulli watch history instead of the owner's: it blocks until that user's history shows it watched (every on-disk episode for a show, a finished view for a film), with every other rule unchanged. No upstream tag scheme defines this, so it reads fail-closed: if the parents user has no history, or the name matches several users, the item blocks. The labels are `parents_tags` (default `["parents"]`) and the user is `parents_watcher` (default `"Parents"`) in `config/config.json`; malformed values fall back to the defaults, never to no rule. A `keep` tag still outranks it.

**Protected media.** `protected_titles` (exact title, case-insensitive) and `protected_categories` (matched against the genres Sonarr and Radarr hold for the item, for example `anime`) in `config/config.json` name items that are never offered, whatever their watch state. `verdict()` blocks them first with a reason such as `protected title ... excluded, not evaluated` or `protected category 'anime' ...`, so the item popup and `explain()` show why; the live re-verification applies the same list, so a title protected after the scan is refused instead of deleted. Both default to empty. A malformed list (not a list of non-empty strings) blocks every item rather than excluding none, and while categories are configured an item with no readable genres blocks.

**Protect (keep forever).** Watched it, but want it to stay? Press the broom button on a poster (or click it and use Protect in the popup) and confirm. The title leaves the TV Shows and Movies lists and the dashboard counts at once, with no rescan, and shows on the Protected tab with its type and the date you added it, where Unprotect (with a confirm) puts it back; you may need a new scan to see it again. The list is a local file, `data/protected.json` (gitignored; override the path with `protected_file` in `config/config.json`), matched on the service id or the TVDB or TMDB id, so it survives a library re-add. Nothing is written to Sonarr or Radarr. `verdict()` blocks a protected item and the live pre-delete re-verification refuses it, so the command line honours it too, and it fails closed: if the file is unreadable or malformed every item blocks until it is fixed (a missing file just means nothing is protected). Only an admin can protect or unprotect.

**Same-titled shows never share history.** The Sonarr to Tautulli join is by title, so when two Sonarr series share a title (a remake, a reboot) the title alone would merge their watched episodes. In that case Broomarr joins by id instead: each series' tvdb, tmdb or imdb id against the guids Tautulli's metadata lists for each show under that title, and a series gets only the history of the one show it matches. If no unambiguous id join can be made (an id missing, metadata unreadable, two Sonarr entries claiming the same id) every series with that title blocks with a reason saying so, shown in the item popup and by `python src/broomarr.py "Title"`. Titles that appear once are unaffected.

## The two ideas that make it different

**An unknown value blocks.** Rule engines usually skip a condition they cannot evaluate, which switches a safety check off while the configuration still reads as correct. Here, anything that cannot be established is a reason not to delete. No watch history, an unreachable Sonarr, a missing timestamp - all block.

**No decision is ever made from a count.** Condition 2 is not "watched 10, and 10 are on disk". It is a comparison of which episodes, one by one. Counts hide things: Sonarr's own `episodeCount` and `episodeFileCount` both exclude unmonitored episodes, so they can agree while an entire season is missing. Two numbers agreeing is not corroboration when both carry the same hidden filter.

Together these are why Broomarr asks Sonarr rather than the media server. Plex, Jellyfin and Emby can only tell you about episodes that were downloaded, so a half-fetched series reports as fully watched the moment somebody finishes a later season. Sonarr knows the real episode list. `docs/References/DevContext.md` makes the full argument, including a fair account of why [Maintainerr](https://github.com/jorenn92/Maintainerr) was used first and then replaced.

## Broomarr never deletes on its own

There is no schedule, no daemon and no timer that can delete anything. Nothing is ever removed by a run nobody watched, because there are no runs nobody watched: if you do not open Broomarr, nothing happens.

What it can do, since you asked for it in the interface, is remove an item **when you press "Remove and delete from disk"** in that item's popup. The Remove button on a poster only opens that popup; nothing is deleted by a single press. The popup names the item and its size. Removing a show deletes its whole series folder, so the popup also says how many unwatched specials go with it. Broomarr re-verifies every item against live Sonarr, Radarr and Tautulli at the moment you confirm, and deletes nothing that is now blocked.

Around that sit seven interlocks: it refuses to act on a stale scan, it refuses anything not still pending, it re-verifies every item against live services at the moment of execution, it aborts rather than truncates when a run exceeds its caps, it deletes the smallest item first and checks that it worked before touching anything else, it re-reads each item immediately before removing it, and it writes the record after each removal rather than at the end. A tool that deletes needs to be right on every run; this one only ever runs while you are watching it, and it spends that run trying to talk you out of it. An item that is not still PENDING (cancelled or already removed) is refused outright with a message naming its state. Each item's exact byte size is stored, TV and movies alike, so the byte cap sums the same number on both sides.

The decision engine cannot delete. `src/broomarr.py` makes no write call to anything and holds no `--delete` flag; the removal path is a separate module (`src/reclaim.py`) you have to deliberately reach through the GUI's Remove button. The part that decides is not the part that acts, and that is enforced by the code rather than promised by this paragraph.

## Setup

Python 3.8 or newer. The command-line tool needs nothing else: no dependencies, standard library only. The optional GUI needs NiceGUI, installed once with `pip install -r gui/requirements.txt`; the launcher's preflight tells you if it is missing.

```
git clone https://github.com/DavoDC/Broomarr.git
cd Broomarr
copy config\config.example.json config\config.json
```

Fill in `config/config.json`, which is gitignored so your keys stay local:

| Field | Where to find it |
|---|---|
| `sonarr_url`, `sonarr_api_key` | Sonarr, Settings - General - API Key |
| `tautulli_url`, `tautulli_api_key` | Tautulli, Settings - Web Interface - API Key |
| `radarr_url`, `radarr_api_key` (optional) | Radarr, Settings - General - API Key. Set both to enable movies, or leave both out - one without the other is refused at startup rather than silently half-working. |
| `sonarr_link_url`, `radarr_link_url`, `tautulli_link_url` (optional) | the address the popup links open, for anyone browsing from another machine (a VPN or LAN name); defaults to the matching `*_url`. `python scripts/set_link_host.py HOST` fills all three, keeping each port over https |
| `local_user_name` (optional) | the name History shows for removals made with login off, instead of "local" |
| `watcher` | the Tautulli friendly name whose viewing decides, matched case-insensitively against the whole name, never a substring (`alex` does not match `samantha`); if two users match, everything blocks as ambiguous |
| `max_scan_age_days` | removal is refused when the scan behind an item is older than this, default 3 |
| `max_items` | most items one removal run may touch; a bigger run aborts entirely rather than removing part of it, default 10 |
| `max_bytes` | most bytes one removal run may free, with the same abort-not-truncate behaviour, default 250000000000 (250 GB) |

**Optional: keep keys out of this file with arrkit.** If you already run [arrkit](https://github.com/DavoDC/arrkit), which holds one named entry per app, name those entries instead of repeating the url and key: `"sonarr_instance": "sonarr"`, `"radarr_instance": "radarr"` and `"tautulli_instance": "tautulli"`. Broomarr resolves each name through arrkit at load time, in memory only, so rotating a key touches arrkit and nothing here. This is the recommended form when arrkit is present. For each service use either the instance name or the literal url and key, never both (that is refused). arrkit is found through the `ARRKIT_ROOT` environment variable, else a folder named `arrkit` next to this repo, and its `API_VERSION` must be 1.2 or newer within major 1; if it is missing or too old Broomarr stops with a message saying so. Without arrkit, the literal `*_url` and `*_api_key` fields above work exactly as before, and `--check` prints where each service came from.

The GUI re-reads `config/config.json` whenever the file changes, so an edit to `watcher` or the removal limits shows on the next page load with no restart (a broken edit shows the config screen until fixed). `gui_host`, `gui_port` and the login settings are read once at startup and still need a restart.

## Running it

Run this first. It confirms every configured service answers and that your `watcher` matches a real Tautulli name, without scanning anything:

```
python src/broomarr.py --check
```

Then:

```
python src/broomarr.py --all              scan TV, and movies too if Radarr is configured
python src/broomarr.py --movies           scan movies only (needs radarr_url/radarr_api_key)
python src/broomarr.py "Some Show"        explain one show in full (names missing episodes as an incomplete-series protection)
```

`--check` first prints the source of each service (a literal config value, or `via arrkit instance 'radarr'`), and also checks Radarr when `radarr_url` and `radarr_api_key` are set, and prints `Radarr not configured, movies skipped` when they are not.

The queue is also operable without the browser, through a separate module so the decision engine never imports the write path:

```
python src/queue_cli.py --flag "Some Show"         flag one safe TV show
python src/queue_cli.py --flag-movie "Some Film"   flag one safe movie
python src/queue_cli.py --queue                    list the queue (state, title, flagged at, reason)
python src/queue_cli.py --cancel <id or title>     cancel a PENDING item
```

`--flag` and `--flag-movie` take a title from the cached scan's safe list (`state/last-scan.json`, written by the GUI's Scan), run the same code as the GUI's Remove button (live keep-tag re-read, local queue write only) and tell you to press Remove in the GUI. Blocked, ambiguous or unknown titles are refused. There is deliberately no remove command: real deletion stays in the GUI behind the Remove press in the item popup, and a test asserts the CLI module has no path to `reclaim.execute`.

The single-show form prints what Sonarr holds, which episodes were never downloaded, who watched how many and when, and every reason the show is or is not a candidate. Reach for it whenever you disagree with the scan - it is the same six conditions, shown working.

On Windows, `scripts\run.bat` prompts for the mode and keeps the window open.

For the GUI - Dashboard, TV Shows, Movies, Protected, and History - run:

```
python -m gui.main
```

or `scripts\run-gui.bat` on Windows. It binds to `127.0.0.1` only by default and serves at `http://localhost:8472`. `python -m gui.main` does not open a browser; the launcher does. It never scans on launch; press Scan once it is open. Every Scan refetches Radarr's movie list rather than reusing the one from an earlier scan.

The sidebar highlights the tab you are on (including when you arrive by a `?tab=` link), and ends in a status footer with the last scan age and the watcher. An item removed is marked REMOVED on the TV Shows and Movies tabs and no longer offers Remove, until the next scan. Empty lists say which kind of empty they are: never scanned, scanned with no candidates, scanned with nothing safe (with how many blocked items are hidden), and nothing matching the search. TV Shows and Movies show a poster grid; each poster carries one small broom button (labelled "Handle") that opens the same popup as clicking the poster. Clicking a poster or its broom button opens a popup in three columns (poster, facts, conditions) that stacks on a phone: the facts (watcher, last watched, episodes on disk against watched, size) and one line per condition (a green tick when met, a red cross with the reason and every episode when not), with the Remove and delete from disk, Protect and Close buttons along the bottom. Both lists have a title search and a sort menu. Below 768px wide the sidebar collapses into a compact bar above the content and the page does not scroll sideways.

The browser tab is always titled `Broomarr`. Success toasts (scan complete, removed) render green rather than grey. Protected and History use the same poster grid as TV Shows and Movies, and a click opens the same popup. A History popup shows the verdict recorded when the item was removed, so a reviewer sees the reasons later; a record with no stored snapshot says so instead of reading as safe. A removed title leaves the lists and counts at once, with no rescan. Its History cover is looked up by exact title in Sonarr or Radarr and kept under `state/covers`; if there is no single match, a named placeholder shows. Removals made with login off read "local", or your name after `python scripts/set_local_name.py NAME` (kept in the gitignored config). The RECLAIM group label is amber and ruled off from REVIEW, group labels meet 4.5:1 contrast on the sidebar, and a header bar above the content names the group and tab (for example "RECLAIM / History"). Every sidebar tab and group label carries an icon, so the navigation is not text-only. The login page (shown only when `gui_users` is configured) is a card with the app icon, a real form that submits on Enter from either field, and standard username and current-password fields so password managers offer to save and fill. A HELP group holds a How it works tab (`/?tab=howto`), a plain-words guide for a non-technical user covering Scan, Open and Remove, plus Protect, and stating that nothing is deleted until you press Remove and delete from disk.

The launcher is windowless: it checks Python, NiceGUI, `config/config.json` and the port (run inside the windowless launcher; a failure is a message box plus a line in `data/logs/launch-failures.log`, and no console window ever stays open), replaces any Broomarr already on the port, starts the server detached under `pythonw`, waits until it answers, opens your browser and exits. Logs go to `data/logs/` (gitignored). Hot reload is on by default (`--no-watch` disables it). Flags: `--demo [--demo-scenario NAME] [--port N]`, `--no-browser`, `--no-watch`, `--no-dialog` (skip the failure message box), `--no-pause` (accepted, ignored); `run-gui.bat --stop` (first argument) stops it. The same logic is available without the bat as `python -m gui.launch --preflight|--launch|--stop|--check`. A port still closing after a replace is retried a few times. If `pystray` and `Pillow` are installed, the live dashboard also shows a tray icon (green, amber or red from one health verdict) with Open, Reload, a status line and Quit dashboard, which stops only the dashboard and deletes nothing; set `BROOMARR_NO_TRAY=1` to skip it. The browser tab icon follows the same verdict.

#### Demo mode

```
python -m gui.main --demo
```

Serves the whole GUI from invented fixture data on a free port it prints (for example `http://localhost:54321`) with no config file, no network and no real service. State lives in a fresh temp directory, every page carries a "DEMO DATA" badge, and it refuses to start on the live GUI port. The fake services answer GET only: a removal confirmed in the demo is recorded in memory and never sent anywhere. `--port N` picks another demo port. `--demo-scenario NAME` starts in a named state: `watcher-mismatch`, `missing-config`, `service-down` (Sonarr unreachable, to see the named error screen) `never-scanned` (no scan yet, to see the empty states), `long-text` (very long and unbroken titles), `huge-list` (hundreds of rows) or `in-flight` (a scan that never finishes). Every scenario but the default carries a "FIXTURE: name" banner. When Sonarr, Radarr or Tautulli stops answering during a Scan or a removal run, the GUI names the service, shows numbered fix steps in a red panel on the review tabs, and keeps a persistent notification, instead of a raw traceback.

#### Hot reload

With `BROOMARR_WATCH=1` set (the Windows launcher does this by default) the GUI watches `gui/*.py` and `src/*.py`. After a change settles it syntax-checks every file and, only if they all compile, restarts itself; a syntax error is logged and the old process keeps running. The open page polls `/status.json` and reloads itself when its `build_id` changes, so an edit shows up within a few seconds. Creating `data/reload.trigger` restarts immediately. A passing syntax check does not prove the new code works at runtime, so glance at the page after a risky edit.

#### Watcher matches nobody

Every show and movie blocks when the `watcher` in `config/config.json` does not equal any Tautulli friendly name, which makes "0 safe" look like a clean result when it is really a misconfiguration. Each scan records whether the watcher matched anyone, and when it did not, all three REVIEW tabs (Dashboard, TV Shows, Movies) open with a full-width amber banner saying the result is untrustworthy and how to fix it. The banner is display only; the verdict logic is unchanged. The command-line `--all` and `--movies` scans print the same warning up front when the watcher matches nobody in the relevant Tautulli history.

#### Missing or broken config

If `config/config.json` is absent, has missing keys or is not valid JSON, every page shows a full-page screen naming the file or key and the steps to fix it (copy `config/config.example.json`, fill in the keys, reload) instead of a traceback or a dead server. The GUI itself still starts.

#### Build line

Every GUI page (login included) carries a small footer such as `Broomarr 1a2b3c4 2026-10-03`, the short sha and commit date of the checkout that is running, plus `DEMO` in demo mode. `python src/broomarr.py` prints the same line to stderr on start-up. Outside a git checkout it reads `Broomarr unknown`.

#### Status endpoint and test handles

`GET /status.json` returns read-only JSON: `tabs`, `counts` per tab, `last_scan` (epoch seconds or null), `demo`, `build_sha` and `build_id`. When `gui_users` is configured it needs a login like every other route. The same snapshot is on the page as `window.__debug` (plus `active_tab`). Each tab has a deep link, `/?tab=history` (`dashboard`, `tv`, `movies`, `blocked`, `protected`, `history`, `howto`), and the interactive parts carry `data-testid` attributes such as `tab-history`, `row-tv-<id>`, `card-protect-tv-<id>`, `item-popup`, `remove-tv-<id>`, `row-protected-tv-<id>` and `demo-badge`.

The GUI follows Sonarr's look so it sits naturally beside it: sentence-case labels, a dark left sidebar with a blue active marker, dense rows, Sonarr's success, warning and danger colours and its font stack. Broomarr's own content (verdicts, criteria, history) is unchanged.

`GET /state.json` and `GET /state/<tab>.json` return what each tab shows as data: its rows (id, title, verdict, reasons, size) and counts, so a tool can read the GUI without scraping it. `python -m gui.ui_check --port 8473` checks that every tab paints exactly the rows its state endpoint lists. `python scripts/capture.py` screenshots every tab in every demo scenario at desktop and phone width and fails on a console error, an error banner, an empty tab or sideways scroll; the payload schemas are in `docs/References/gui-state-contract.md`. All of these follow the login rule above when `gui_users` is configured.

Every request must carry a Host of `localhost` or `127.0.0.1` (or a name in `gui_allowed_hosts`), every write needs a same-origin Origin and a per-launch token, a WebSocket handshake from another origin is closed, and every response carries `nosniff`, a same-origin-only Content-Security-Policy with `frame-ancestors 'none'`, and `Cache-Control: no-store`; the guard is `gui/guard.py` and has no say over deletion, which stays behind the reclaim interlocks.

### Giving someone else access

By default the GUI has no login at all, since it only ever listens on `127.0.0.1` - nothing outside your own machine can reach it. If you plan to make it reachable beyond that (for example through a private tunnel to one specific other person), set these in `config/config.json` first:

| Field | What it does |
|---|---|
| `gui_users` | A map of username to `{"password_hash": ..., "role": "admin" or "viewer"}`. Leave empty or omit it to keep the GUI login-free. |
| `gui_storage_secret` | A long random string used to sign the session cookie. Required once `gui_users` is non-empty. |
| `gui_host`, `gui_port` | Where the GUI listens. Default to `127.0.0.1:8472`. The GUI refuses to start on any other host (so never `0.0.0.0`) unless `gui_allow_non_loopback` is true; reach it from elsewhere through a reverse proxy such as `tailscale serve` instead. |
| `gui_allowed_hosts` | Extra Host names the GUI answers to, for example the name a reverse proxy forwards. Every other Host header gets a 403, which is what stops DNS rebinding. Empty by default. |
| `gui_allow_non_loopback` | `true` lets `gui_host` be a non-loopback address. Off by default; leave it off. |

Generate a password hash rather than typing a plaintext password into config.json:

```
python scripts/set-gui-password.py
```

It prompts for a password (never echoed, never written to any log) and prints a `gui_users` snippet to paste in. A `viewer` account can see everything but cannot remove anything, at the point each of those actions runs, not only in which buttons the page happens to show. `scripts/check-auth-enforced.py` sends unauthenticated requests at a running GUI and confirms every route redirects to `/login` or refuses instead of serving app content.

## Tests

```
python -m pytest tests -q
```

The suite is mostly deletions that must not happen, including regression fixtures for the two failures that shaped the design: a series whose counts agree while a whole season is missing, and one where the watcher's episode count matches the number on disk but they are not the same episodes.

## Scope

TV and movies. The movie join is a simpler version of the same idea: Radarr has no episodes, so one film either has a file or does not, and the join is on title and year rather than a per-episode set. Radarr is optional - a config without it is a valid TV-only install.

The decision engine (`src/broomarr.py`) still reads from Sonarr, Radarr and Tautulli and writes to none of them. The optional reclaim path (`src/reclaim.py`, reached through the GUI) keeps its own local state under `state/` (gitignored - a queue and a removal history) and, only after a Remove press and a confirm, deletes through the same APIs Sonarr's and Radarr's own UIs use.

## Licence

MIT.
