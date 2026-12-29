# Poster grid for TV shows and Movies

Status: planned. Delete this file once built and `gui-design.md` describes the result.

## What the owner asked for

Look like Sonarr and Radarr: cover art in a grid, no "Evidence" and "Remove" button pair. One action per item (the poster, with a trash icon) opens a centred popup with the details, the conditions as green ticks, and at the bottom a confirm tickbox and the Remove button.

## Look

Use the existing tokens in `gui/chrome.py` and `gui/tokens.py`; no new palette or typeface. The posters are the colour on the page, everything else stays quiet.

```
[poster] [poster] [poster] [poster]      grid: repeat(auto-fill, minmax(150px,1fr)), 2:3 posters
 17.4 GB  10.7 GB  8.1 GB                under each: a safe or blocked strip, size, title (one line)
```

Popup (max-width 640px, full screen on phones): poster on the left, title and size on the right, then one line per condition with a green tick (met) or red cross (not met, with the reason), then `[ ] Delete this from disk` and a red `Remove 17.4 GB` button, disabled until ticked. The popup replaces both the side drawer and the second confirm box.

## Rules

- Removal still goes through `Data.remove` (admin only, execute lock, every interlock in `src/reclaim.py`). No change to `src/` safety logic. One press removes one title.
- Blocked items open the same popup with no tickbox and no Remove button.
- The conditions shown come from the scan's own facts (`view.evidence_facts`); never invent a tick the scan did not record.
- Posters: a route in `gui/` fetches them from Sonarr or Radarr with a GET and serves the bytes, so the API key never reaches the browser. The id must be an integer, the route sits behind the same guard and login as the pages, and a missing poster shows the title on a plain tile.
- Demo mode draws its own placeholder posters; no real artwork in the repo, captures or tests.
- Keep the existing `row-<kind>-<id>` test ids on the tiles so `ui_check` keeps working. Tiles are reachable and openable by keyboard.

## Done when

`python scripts/verify.py` prints PASS, new tests cover the poster route and the disabled-until-ticked button, and captures at 1280 and 390 have been looked at.
