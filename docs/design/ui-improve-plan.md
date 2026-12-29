# Broomarr UI improvement loop

Goal: as simple and easy to use as possible. Standard: the webapp design checklist; use the frontend-design skill.

Source: owner request, 2026-12-29.

## Each run (one item)
1. If a previous run's verify or edits are still in flight, do nothing.
2. Run `python scripts/capture.py`, look at the dashboard, TV and history captures.
3. Pick the top unchecked item below (add any new defect seen), test first, fix, run `python scripts/verify.py`, commit path-scoped.
4. Tick it and add one log line.

Limits: demo data only, never the Remove button, no change to `src/` safety logic, repo text stays free of personal data.

## Items
- [x] Look at the new broom icon at native 16px (favicon and tray)
- [x] Dashboard: plain words for service details ("distinct friendly names")
- [x] Dashboard: fewer tiles, each media type with one clear Review action
- [x] Recheck button shows in capitals: sentence case like the rest
- [x] Sidebar footer divider stops short of the sidebar's right edge
- [x] Drop the "review / dashboard" breadcrumb if it repeats the sidebar
- [x] Sentence-case tab labels
- [x] Blocked tab: decide if the TV and Movies "show blocked" box makes it redundant (propose only)
- [ ] Blocked and History intro lines: plain words (no "count-based rule", "append-only", "executed")
- [ ] History "why was this safe?" starts with a capital
- [x] 390px width check of the big Scan button

## Proposal awaiting the owner

Keep the Blocked tab and remove the "Show blocked items too" box from TV and Movies. The tab lists every blocked title with its reasons on one screen; the box mixes titles that cannot be removed into the review grid.

## Finish line

Done when: all items are ticked and one full capture review finds no new defect.

## Way out
Stop if: two runs in a row fail verify on the same item, or 12 runs have happened. Then delete the cron (CronDelete) and report.

## Log

Log line: each run adds `date, item, verify result, commit`. 2026-12-29, 390px check, verify PASS, initial change commit 2026-12-29, 16px icon, first verify FAIL (plan doc was in docs root), then PASS, 9d71e8b 2026-12-29, service detail words, verify PASS, af8902c
2026-12-29, dashboard cards, verify PASS, 37f8658 2026-12-29, button labels in sentence case, verify PASS, 3ca6671
2026-12-29, sidebar footer divider, verify PASS, b9cd47e
2026-12-29, breadcrumb hidden (screen readers only), verify PASS, 02cde66
2026-12-29, Blocked tab proposal and capture review (2 wording defects added), no code change
