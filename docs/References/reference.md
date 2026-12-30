# Reference

## What blocks

The six show conditions and the movie rule are in the [README](../../README.md#what-it-checks). On top of them:

- **Movies:** the Radarr to Tautulli join is on (title, year). Two Radarr entries sharing both are blocked. A partial view blocks.
- **Keep tags:** `keep` in Sonarr or Radarr blocks in both scan passes and in the live re-read before delete. Unreadable tag list or unknown tag id blocks. Names: `keep_tags` (non-empty list, case-insensitive; a bad value means `["keep"]`).
- **Parents tags:** a `parents` item is judged by the parents' history, other rules unchanged. No history or several matching users blocks. `parents_tags` (default `["parents"]`), `parents_watcher` (default `"Parents"`); bad values mean the defaults. `keep` outranks it.
- **Protected media:** `protected_titles` (exact, case-insensitive) and `protected_categories` (Sonarr and Radarr genres, such as `anime`). A malformed list blocks everything; with categories set, an item with no readable genres blocks.
- **Protect button:** confirm, and the title moves to the Protected tab at once; Unprotect there (a new scan may be needed to see it again). Stored in `data/protected.json` (`protected_file` overrides), matched on service, TVDB or TMDB id, so it survives a re-add. Protect also puts a keep tag on the title in Sonarr or Radarr (the first of `keep_tags`, created if missing), so protected titles can be seen there; only tags are changed. Each scan tags any protected title that lacks it, including after a failed write. Unprotect removes a tag Broomarr added and leaves one added by hand, which keeps the title blocked. If Broomarr's tag cannot be removed, the title stays protected. Every tag write is in `data/logs/actions.log`. An unreadable file blocks everything. Admin only.
- **Same-titled shows:** joined by id against Tautulli's guids. A missing or duplicate id, or unreadable metadata, blocks every series with that title.

## Configuration

| Field | Meaning |
|---|---|
| `sonarr_url`, `sonarr_api_key` | Sonarr, Settings - General |
| `tautulli_url`, `tautulli_api_key` | Tautulli, Settings - Web Interface |
| `radarr_url`, `radarr_api_key` | optional; set both (movies on) or neither |
| `sonarr_link_url`, `radarr_link_url`, `tautulli_link_url` | addresses the popup links open, for other machines; default to `*_url`. `python scripts/set_link_host.py HOST` sets all three, ports kept, over https |
| `local_user_name` | name History shows for removals with login off (default "local"); `python scripts/set_local_name.py NAME` |
| `watcher` | Tautulli friendly name, whole name, case-insensitive; two matches block everything |
| `max_scan_age_days` | removal refused on an older scan, default 3 |
| `max_items` | per run, default 20; over it the whole run aborts |
| `max_bytes` | per run, default 250000000000 (250 GB); same abort |

**arrkit (optional, recommended if you run [arrkit](https://github.com/DavoDC/arrkit)):** use `sonarr_instance`, `radarr_instance` and `tautulli_instance` in place of url and key, never both. Resolved in memory at load. Found via `ARRKIT_ROOT` or a sibling `arrkit` folder; needs `API_VERSION` 1.2 or newer, major 1.

The GUI re-reads the file when it changes (a broken edit shows the config screen). `gui_host`, `gui_port` and login settings need a restart.

## Command line

```
python src/broomarr.py --check                     services, watcher, config source; no scan
python src/broomarr.py --all                       TV, plus movies if Radarr is set
python src/broomarr.py --movies                    movies only
python src/broomarr.py "Some Show"                 one show: missing episodes, who watched, every reason
python src/queue_cli.py --flag "Some Show"         queue one safe show
python src/queue_cli.py --flag-movie "Some Film"   queue one safe movie
python src/queue_cli.py --queue                    list the queue
python src/queue_cli.py --cancel <id or title>     cancel a pending item
```

The flag commands take titles from the last GUI scan's safe list. No command deletes; that needs Remove in the GUI, and a test enforces it.

## Removal

Remove on a poster only opens the popup. Confirming re-verifies against live Sonarr, Radarr and Tautulli. Removing a show deletes its whole series folder, so the popup counts the unwatched specials. Only pending items are accepted, and each is re-read right before removal. There is no schedule or daemon. State lives in `state/` (queue and removal history).

After a removal Broomarr asks Sonarr or Radarr whether the title's folder is still there, and never touches files itself. The popup message and History report one of: gone from disk; moved to the app's recycle bin (space is not freed until the bin is emptied); still on disk (delete the folder by hand); not confirmed (the app would not list the folder before or after, or its recycle bin setting could not be read). Removals made before this check show "Not checked".

## Web interface

- Tabs: Dashboard, TV Shows, Movies, Protected, History, Settings. Deep links: `/?tab=tv` and so on (`dashboard`, `movies`, `protected`, `history`, `settings`).
- Never scans on launch. Each Scan refetches Radarr's list.
- Poster grid with search and sort. Clicking a poster (no buttons on it) opens a popup: facts, each condition with a tick or the reason, then Remove, Protect, Close.
- Removed titles leave at once. History shows the verdict recorded at removal; every cover seen is kept in `state/covers` and served when the service cannot give it.
- A service outage shows numbered fix steps. A watcher matching nobody shows an amber banner (and a CLI warning), because "0 safe" would mislead. A missing or broken config shows a page saying what to fix.
- Sonarr-like dark theme, usable on a phone.
- Footer and CLI start-up print `Broomarr <sha> <date>` (`Broomarr unknown` outside git).

## Launcher

`scripts\run-gui.bat` checks Python, NiceGUI, config and port, replaces any running Broomarr, starts it windowless and opens the browser. Failures show a message box and go to `data/logs/launch-failures.log`; logs live in `data/logs/`. Flags: `--stop`, `--no-watch`, `--no-browser`, `--no-dialog`, `--demo [--demo-scenario NAME] [--port N]`. Without the bat: `python -m gui.launch --preflight|--launch|--stop|--check`. With `pystray` and `Pillow`, a tray icon shows health (`BROOMARR_NO_TRAY=1` skips it).

**Hot reload** (on by default from the launcher, or `BROOMARR_WATCH=1`): edits to `gui/*.py` or `src/*.py` restart the GUI once everything compiles, and the page reloads. `data/reload.trigger` forces it. A restart that fails is logged and retried.

## Who did it

With login off, the name comes from the identity headers `tailscale serve` adds (`Tailscale-User-Name`, else `Tailscale-User-Login`), trusted only while the GUI is bound to `127.0.0.1`. A direct visit on this computer counts as `local_user_name`. A proxied visitor with no identity can look but not act. Set `tailnet_people` to `{"login or tailnet IP": "Name"}` to let only those visitors act, under those names; use the IP for a tagged device, which sends no login. List yourself too. With login on, it is the signed-in user. Actions are appended to `state/protect-log.jsonl`; removals carry `removed_by`.

## Logs

`data/logs/actions.log` (set `BROOMARR_ACTION_LOG_DIR` to move it) holds one JSON line per state-changing action: protect, unprotect, each removal before and after the delete, scans, health checks, logins and logouts, refused attempts, app start and stop, and the command-line password, link and name changes. Fields: `time` (local ISO 8601 with offset), `action`, `outcome` (`start`, `ok`, `refused`, `failed`), `actor` (signed-in user, Tailscale name, `local_user_name`, or the OS user for command-line tools), `ip` (client address, or null), and `details` (title, kind, service id, size, counts, build stamp). Values under keys such as password, token, secret, cookie, api key or authorization are written as `[redacted]`, and passwords are never written. The file rotates at 20 MB, keeping three backups (`actions.log.1` to `.3`). A failed write prints to stderr and never blocks the action. `state/protect-log.jsonl` and the access log are unchanged.

## Demo mode

`python -m gui.main --demo` serves invented data on a free port, with no config, network or real service, and refuses the live port. Scenarios: `watcher-mismatch`, `missing-config`, `service-down`, `never-scanned`, `long-text`, `huge-list`, `in-flight`.

## Automation

`/status.json` and `/state.json`, `/state/<tab>.json` are read-only ([schemas](gui-state-contract.md)); the page also has `window.__debug` and `data-testid` handles. `python -m gui.ui_check --port 8473` checks tabs against state. `python scripts/capture.py` screenshots every tab and scenario and fails on errors.

## Remote access

No login by default, loopback only. Before exposing it (for example `tailscale serve`), set:

| Field | Meaning |
|---|---|
| `gui_users` | `{name: {"password_hash": ..., "role": "admin" or "viewer"}}`; hash from `python scripts/set-gui-password.py` |
| `gui_storage_secret` | long random string, required with users |
| `gui_host`, `gui_port` | default `127.0.0.1:8472` |
| `gui_allowed_hosts` | extra Host names to answer |
| `gui_allow_non_loopback` | must be `true` for a non-loopback `gui_host`; leave off |

Viewers cannot remove or protect, enforced at the action. `scripts/check-auth-enforced.py` probes a running GUI. All routes check Host, Origin and a per-launch token on writes, and send strict security headers (`gui/guard.py`).
