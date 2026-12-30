# Broomarr interface design

This is the entry point for the look and behavior of the web interface only. The backend (scan, verdict, staged reclaim) is not described here; see `docs/References/reclaim-backend-design.md` and `docs/References/DevContext.md`. The full specification, with the reasoning, is `docs/design/gui-design.md`; the data the pages expose is `docs/References/gui-state-contract.md`.

## Principles

- **Believed about deletions.** The interface exists so a person can trust what it says before anything is removed. Copy is derived from state, never written beside it, and a test checks the headline and sidebar against the counts for every demo scenario.
- **Review first, act last.** The review tabs (Dashboard, TV Shows, Movies) only read. The delete controls are the Remove button in a safe item's popup and the confirm button of a multi-selection, and nothing else is red.
- **"Movie" and "TV Show" are always capitalised** (`gui/casing.py`), checked on the source text, on words handed to `plural()` and on every captured page. No explaining line or card for what the screen already says.
- **Dashboard reads top down:** the combined total with the status sentence, then the TV Shows and Movies cards, then a Services panel (its Recheck button bottom left, the check time beside it). No chart or bar that repeats the two cards.
- **Empty states say which kind of empty.** Never scanned, nothing is safe, the watcher matches nobody and a service being down are four different screens.
- **Local only.** Loopback bind, Host allowlist, same-origin writes and a per-launch token (see the Request guard section of `CLAUDE.md`). No external fonts, scripts, styles or images: the page loads nothing from the internet, and a test enforces it.

## Visual system

- **Theme:** dark, single theme, `color-scheme: dark` so native scrollbars and form controls match.
- **Tokens:** every colour is a custom property declared once in `gui/tokens.py` and used as `var(--name)`. No hex values at call sites.
- **Tones:** green means safe or up, slate means blocked or idle, amber means held or waiting on a person, red means a problem or the execute control and nothing else. A blocked item is working as intended, so it is never red.
- **Accent:** the logo's purple, lightened to read on dark surfaces. It is the only accent: buttons, links, tick boxes, the current menu item, focus rings and sizes. The framework's default blue is overridden in `tokens.style_block()`; filled buttons take dark text.
- **Sizes:** every GB figure is the accent purple (accent text, or dark text on an accent pill): totals, cards, badges, popups and toolbars. Never green, which is a verdict. `scripts/capture.py` fails on any other colour.
- **Listings:** TV Shows and Movies list only safe items. No blocked counts, no close-call box, and no library totals (series in Sonarr, movies in Radarr) appear anywhere.
- **Type:** system sans stack, tabular numerals for every count and day figure.
- **Density:** compact, tight within sections and generous between them.
- **Motion:** none beyond the framework defaults, and none at all under `prefers-reduced-motion`.
- **Focus:** always visible, two pixel accent outline.
- **Narrow screens:** below 768 pixels the sidebar becomes a row and the tile grid drops to two columns.

## Structure

A left sidebar with one large Scan button at the top, then the tabs (dividers set the groups apart), a content pane on the right, a build footer showing repo, short sha and commit date. Each tab is a deep link, `/?tab=<name>`, and carries `data-testid` handles on tabs, rows and actions.

## One layout for every list of titles

TV Shows, Movies, Protected and History are the same thing to look at. A new list of titles follows this too.

- **Grid:** posters (2:3), columns at least 180px wide (150px on a phone). Never a table or a list of text rows.
- **Card:** the poster, then one line: a state badge and one short figure. No title text (the art names it, and hover shows it). No buttons on the poster; a click opens the popup. Every cover seen is saved, so an outage or a removal keeps the art; a flat tile carrying the name is only for a title with no art anywhere (and the demo).
- **Click:** opens one popup, the same on every tab: title and service links, then poster, details and reasons, then the buttons along the bottom.
- **Card labels never wrap or clip**, down to a 390px phone. `scripts/capture.py` fails on one, and on a popup that does not open.
- **Actions live in the popup**, never only on a card or row: Remove (safe items), Protect, Unprotect. History has none.
- **Several at once (TV Shows, Movies):** Select turns posters into tick boxes, so the normal view stays clean. Shift-click ticks the whole range in reading order. The count, size, Protect selected and Review removal sit beside the Select button in a toolbar that stays at the top. Popup buttons are on the left. Review is the single confirm: each title, its size, why, and Untick. Over `max_items` or `max_bytes` it is disabled; a selection is never split into several runs. The result popup stays until closed and lists removed, skipped and not removed.
- **Every action has an owner:** Protect, Unprotect and Remove record who did it. Protected and History show the name on the card (its own line) and in the popup; an older record with none says "not recorded". Protected and History sit together in the menu.
- **A removed title leaves at once:** its card drops out of the list and the counts as soon as Remove succeeds, and History shows it with its cover.
- **Never claim more than was checked:** a History card says REMOVED only when the folder was seen to go and no recycle bin holds it (or predates the check); otherwise IN BIN, ON DISK or UNCONFIRMED. The popup's "Files" line says which.

## Icon

An upright broom on a tile in the health colour, authored on a 16px grid in `gui/favicon.py`; the tray draws the same shapes.

## Checking it

- `python -m gui.ui_check` compares the served page with the state it should show, including the chrome rules above.
- `python scripts/capture.py` drives headless Chrome over the demo scenarios, writes screenshots and fails on horizontal scroll, a native scrollbar in the header or sidebar, an error banner, or a `window.__debug` handle that is static or disagrees with the visited tab.
- `window.__debug` is a live handle: `state()`, `setTab(key)`, `forceStatus(obj|null)`, `help()`.
