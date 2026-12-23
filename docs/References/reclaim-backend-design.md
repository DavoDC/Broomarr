# Backend design: movies, the reclaim path, and the empty-versus-unreadable fix

Status: built. The hold queue and the gated delete path are in `src/reclaim.py` (`Queue`, `execute`), and the empty-versus-unreadable fix is in `src/broomarr.py` (`UnreadableFacts`). Where this text and the code disagree, the code is the truth. Companion to `docs/design/gui-design.md` (the interface) and `docs/References/build-brief.md` (the ordered build steps).

**Why this file is here and not appended to `docs/References/DevContext.md`.** DevContext is the account of the architecture that exists and the arguments that produced it, and one of those arguments is "Why it cannot delete," which this design contradicts. Writing a proposal into that file would leave DevContext simultaneously asserting and denying the same property, which is worse than either. So the proposal lives here while it is a proposal. Section 5 (now `docs/References/proposed-replacement-text.md`) drafts the replacement text for the affected invariant sections of `CLAUDE.md`, `README.md` and DevContext itself, to be applied by the builder **in the same commit as the code that makes it true**, never before and never after.

---

Sections of this design now live in separate files, each unchanged apart from its own heading:

- Section 1, movie support via Radarr: `docs/References/movie-support-design.md`

- Section 2, the empty-versus-unreadable collapse: `docs/References/empty-vs-unreadable-design.md`

- Section 5, proposed replacement text: `docs/References/proposed-replacement-text.md`

This file keeps sections 3 and 4, the reclaim path and the answer to "Why it cannot delete".

---


## 3. The reclaim path

### 3.1 Where it lives, and what stays true

**A new module, `src/reclaim.py`, stdlib only.** `src/broomarr.py` gains no write capability whatsoever: no `--delete` flag, no non-GET request, no filesystem write. Its module docstring's claim about being read-only stays literally true of that file, and the test asserting no non-GET call originates from it stays and is extended.

This is not cosmetic. It means the decision engine and the write engine are separable, separately testable, and separately reviewable, and it means the sentence "the module that decides is not the module that acts" is a property of the code rather than a promise in a document. Maintainerr's third failing, per DevContext, is precisely that rule evaluation and deletion are the same system. This design keeps them apart on purpose, and that separation is the thing that earns the right to add the delete path at all.

`reclaim.py` imports `broomarr` and calls `verdict()`. `broomarr.py` never imports `reclaim`.

### 3.2 The state machine

Four states, persisted in one JSON file at `state/reclaim-queue.json` (gitignored, alongside a `state/` entry added to `.gitignore`):

```
        [ human flags it ]
                |
                v
          PENDING  ------ [ human cancels ] ------> CANCELLED
                |
        [ hold elapses ]
                |
                v
            DUE  --------- [ human cancels ] ------> CANCELLED
                |          [ re-verify fails ] ----> PENDING, hold restarts
        [ human confirms, typed, re-verified ]
                |
                v
          REMOVED (terminal, appended to history)
```

**Nothing moves out of PENDING or DUE without a human.** The hold elapsing is the only automatic transition in the machine, and it moves an item from "cannot be executed" to "can be offered for a second confirmation." There is no scheduler, no cron entry, no background thread and no timer that can reach a delete call. The GUI computes DUE-ness at render time from the stored flag timestamp; nothing is running when nobody has the tab open.

Each queue record holds: kind (`tv` or `movie`), the service id, the title, the size at flag time, the flag timestamp, the full evidence snapshot from `dry_run_report.evaluate()`'s item dict as it stood at flag time, and the state. Writes are atomic (write to a sibling temp file, `os.replace`), because a half-written queue file at the wrong moment is a state nobody has designed for.

`hold_days` is a new optional config key, default 7.

### 3.3 The execute path, interlock by interlock

`reclaim.execute(lib, movie_lib, queue, item_ids, now)` runs the following in order and aborts the whole run on any failure. Each interlock is listed with what it is protecting against, because an interlock whose purpose nobody can state is one somebody will later remove as redundant.

1. **Scan freshness.** Refuse if the cached scan backing the evidence is older than `max_scan_age_days` (new optional config key, default 3). Protects against acting on a verdict computed before the watcher started a rewatch.
2. **Hold elapsed.** Refuse any item whose flag timestamp plus `hold_days` is in the future. Protects against the cooling-off period being bypassed by a direct call.
3. **Re-verify against live services.** For each item, re-fetch and re-run `verdict()` or `MovieLibrary.verdict()` now. Any item that does not come back safe is returned to PENDING with the new reason, its hold restarted, and excluded from the run. Protects against everything that changed during the hold, which is the whole reason the hold exists.
4. **Cap.** Refuse the entire run if it exceeds `max_items` (default 10) or `max_bytes` (default 250 GB). **Abort, never truncate.** Truncating lets sort order pick the victims, which is reaper's point and it is a good one.
5. **Canary.** Execute the smallest item alone. Verify it: re-fetch the series or movie by id and confirm the service reports it gone. Only then proceed to the rest. Protects against a systematically broken delete call costing fifty items instead of one.
6. **Per-item re-read before each call.** Immediately before each delete, re-fetch that item's record and confirm it still exists and still has a file. Protects against acting on a record that changed since step 3.
7. **Record before acting is impossible, so record immediately after.** Append to history and rewrite the queue file after each individual deletion, not once at the end of the run. A crash mid-run must leave a truthful record of what was already removed.

A failure at any point stops the run, leaves every remaining item flagged and untouched, and surfaces the error. There is no partial-success-continue mode.

### 3.4 The actual API calls

`src/broomarr.py`'s `http_get` handles only GET. `reclaim.py` needs a writer, and it should be its own function in `reclaim.py` rather than a generalisation of `http_get`, so that no code path reachable from `broomarr.py` can issue a non-GET request even by accident:

```
http_request(url, method, headers=None, payload=None)
```

built on `urllib.request.Request(url, data=..., headers=..., method=method)`. A 200 or 202 with an empty body is success for both services.

**Sonarr, delete a series and its files:**

```
DELETE {sonarr_url}/api/v3/series/{id}?deleteFiles=true&addImportListExclusion=false
X-Api-Key: <key>
```

`deleteFiles=true` removes the files from disk as well as the database row. `addImportListExclusion=false` is deliberate and must be passed explicitly rather than left to the default: excluding the series from import lists is a separate, stickier decision that would quietly prevent it ever being re-added, and this tool has no mandate to make it. Re-downloadability is a load-bearing part of the risk argument in the project's planning notes, and silently adding an exclusion would undermine it.

**Radarr, delete a movie and its files:**

```
DELETE {radarr_url}/api/v3/movie/{id}?deleteFiles=true&addImportExclusion=false
X-Api-Key: <key>
```

Note the parameter name differs from Sonarr's (`addImportExclusion`, not `addImportListExclusion`). Verify both against the running instances' own `/api/v3/system/status` and their Swagger docs at build time rather than trusting this document; an API parameter typo on a delete call fails silently in exactly the wrong direction, because an unrecognised query parameter is ignored and the delete proceeds with the default.

**The soft-delete option, considered and not chosen for this build.** The backlog's auto-delete sketch proposes unmonitoring plus moving files to a holding location. Unmonitoring is available on both services in bulk (`PUT /api/v3/series/editor` with `{"seriesIds": [...], "monitored": false}`, `PUT /api/v3/movie/editor` with `{"movieIds": [...], "monitored": false}`) and does not touch files. It is not in this build because the hold queue already provides the reversal window it was meant to provide, and because moving files to a holding location means Broomarr gaining filesystem access and path-mapping awareness, which is a far larger change than the delete call itself and is where reaper's canary exists to catch broken path mappings. **The hold is the reversal window; a second one made of moved files is not worth its complexity here.** If that turns out to be wrong, the editor endpoints above are where it would be added, and the state machine already has the state to hang it on.

### 3.5 Rate and blast radius

Deletes are issued serially with a short pause between them, never concurrently. There is no throughput problem to solve (the largest plausible run is ten items) and serial execution is what makes the canary and the per-item re-read meaningful.

---

## 4. Answering DevContext's "Why it cannot delete"

DevContext's argument, in full, is this:

> A tool with the power to delete has to be right every time it runs, including runs nobody watched, runs after a service outage, and runs after a config change somebody made six weeks ago. A tool that only prints a list has to be right only in the moment somebody reads the list and acts on it, with the full reasoning in front of them. The second bar is achievable; the first is not, for a decision this asymmetric.

The argument is correct and this design does not dispute it. **It disputes that the design proposed here is on the first side of that line.**

The argument's premise is the phrase "every time it runs, including runs nobody watched." It is an argument about *unattended* execution: a tool that acts on its own schedule accumulates runs nobody read, and its correctness bar is therefore the union of every state the system could be in across all of them. That is the bar this design does not have to clear, because **there is no run nobody watched.** Concretely:

- **Nothing in this system executes without a person present.** There is no scheduler, no daemon, no cron entry, no background thread, and no timer that can reach a delete call. The only automatic transition in the state machine moves an item from "cannot be executed" to "may be offered," and the offer is made to a human who is looking at the screen. If nobody opens the application, nothing happens, forever. The property DevContext identifies as making an unrun script safe ("an unrun script deletes nothing") is preserved exactly.
- **The decision to delete is never made by the algorithm.** `verdict()` produces candidates, as it always has. A human selects from them, twice, days apart, with the evidence rendered in front of them both times. The algorithm's output is a proposal; the human's confirmation is the decision. The interface is built so that rejecting a proposal is cheaper than accepting one at every step.
- **The service-outage case is handled by the same rule that already handles it.** An unreachable Sonarr blocks, today, in `verdict()`. After this change an unreachable Sonarr additionally aborts the execute path at interlock 3. A failure to establish a fact cannot become a deletion in this design any more than it can become a "safe" in the current one, and the empty-versus-unreadable fix in section 2 closes the one place where it could have.
- **The six-week-old config case is handled by freshness and re-verification.** Interlock 1 refuses to act on a scan older than a few days, and interlock 3 recomputes the verdict from live data at the moment of execution. A stale configuration cannot carry a stale decision through to a file.
- **The asymmetry argument is answered by the hold, not waved away.** DevContext is right that "deleted and should not have been" and "kept and should not have been" are not symmetric outcomes. The response is a reversal window measured in days during which cancelling costs one click, plus a cap that aborts rather than truncates, plus a canary that makes a systematic fault cost one item. The asymmetry is real; the design's answer is to buy back time and bound the blast radius, which is what you do with an asymmetric risk you have decided to take on for a reason.

**What has actually changed, stated honestly:** Broomarr previously could not delete, and now it can, under a specific and narrow set of conditions. That is a real reduction in the safety guarantee and it should be recorded as one rather than argued into nothing. The old guarantee was absolute and cost nothing to state. The new one is conditional and depends on interlocks continuing to work. What justifies the trade is that the manual step was the main friction in actually using the tool, an unused safety tool protects nothing, and the person confirming knows what they watched better than any heuristic does. That is a judgment, not a proof, and the honest version of this documentation says so.

**What has not changed, and must not:** unknown still blocks, no decision is made from a count, `verdict()` is still incapable of expressing "delete" as an outcome (it returns candidates and reasons, and nothing downstream of it acts without a human), and `src/broomarr.py` still contains no write call.

