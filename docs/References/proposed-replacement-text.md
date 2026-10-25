# Backend design, part 5: proposed replacement text

Split out of `reclaim-backend-design.md` (section 5, text unchanged). Companion to `docs/References/reclaim-backend-design.md`.

## 5. Proposed replacement text

Apply these **in the same commit as the code that makes them true.** A document that claims a safety property the code does not have is worse than no document; a document that denies a property the code does have teaches the reader to stop believing it.

### 5.1 Proposed `CLAUDE.md` replacement text

Replace the current first Invariants paragraph:

> **Broomarr never deletes.** No `--delete` flag, no write call to any API, no filesystem access. If a request would add one, say no and explain why - `docs/References/DevContext.md` has the argument. This is the property the whole safety case rests on.

with:

> **Nothing deletes without a human confirming it twice, days apart.** Deletion lives in `src/reclaim.py` and nowhere else. `src/broomarr.py` is still read-only: no `--delete` flag, no non-GET request, no filesystem access, and it never imports `reclaim`. The decision engine and the write engine are separate modules on purpose, because Maintainerr's third failing was that rule evaluation and deletion were one system.
>
> **No schedule, no daemon, no timer ever reaches a delete call.** A flagged item sits in a hold queue for `hold_days`; the hold elapsing only makes it *offerable*, and a person must then confirm again, by typing, against a freshly recomputed verdict. If nobody opens the GUI, nothing is ever deleted. "An unrun script deletes nothing" still holds, and it is still why this is safe to rely on.
>
> **Seven interlocks guard the execute path** (`src/reclaim.py`): scan freshness, hold elapsed, live re-verification, caps that abort rather than truncate, a canary delete of the smallest item first, a per-item re-read before each call, and a record written after each individual deletion rather than at the end of the run. Removing or weakening any of them is the change to refuse. `docs/References/reclaim-backend-design.md` section 4 states what each one protects against; an interlock whose purpose nobody can state is one somebody will delete as redundant.
>
> **`verdict()` still cannot express "delete."** It returns candidates and reasons, exactly as before, and nothing downstream of it acts without a human. Every rule below about unknowns and counts applies unchanged, and matters more now than it did when the output was only ever printed.

Also replace, in the Layout section:

> `src/broomarr.py` is the whole tool - standard library only, no dependencies, Python 3.8+.

with:

> `src/broomarr.py` is the decision engine and `src/reclaim.py` is the write path: both standard library only, no dependencies, Python 3.8+, both unit-testable with an injectable `fetch` and `now` and no network. The CLI must keep working on a bare Python install with no `pip install` step, forever. `gui/` is the interactive interface and is the only part of the repo permitted a dependency (NiceGUI); it contains no safety logic, and `tests/test_no_gui_dependency.py` asserts that neither core module imports it.

### 5.2 Proposed `README.md` replacement text

Replace the section currently headed "Broomarr never deletes anything":

> ## Broomarr never deletes anything
>
> No `--delete` flag, no write call to any API, no filesystem access. This is not a feature waiting to be added - it is the property everything else rests on. A tool that can delete has to be right on every run, including the ones nobody watched. A tool that prints a list has to be right only while somebody is reading it, with the reasoning in front of them.

with:

> ## Broomarr never deletes on its own
>
> There is no schedule, no daemon and no timer that can delete anything. Nothing is ever removed by a run nobody watched, because there are no runs nobody watched: if you do not open Broomarr, nothing happens.
>
> What it can do, since you asked for it in the interface, is carry out a removal **you confirm twice, days apart**. You flag a candidate; it sits in a hold queue for a week; when the hold elapses Broomarr recomputes the whole verdict against live data, tells you if anything changed while it waited, and only then offers you a confirmation you have to type. Cancelling is one click at any point, and it never asks you to confirm the cancel.
>
> Around that sit seven interlocks: it refuses to act on a stale scan, it re-verifies every item against live Sonarr, Radarr and Tautulli at the moment of execution, it aborts rather than truncates when a run exceeds its caps, it deletes the smallest item first and checks that it worked before touching anything else, it re-reads each item immediately before removing it, and it writes the record after each removal rather than at the end. A tool that deletes needs to be right on every run; this one only ever runs while you are watching it, and it spends that run trying to talk you out of it.
>
> The decision engine cannot delete. `src/broomarr.py` makes no write call to anything and holds no `--delete` flag; the removal path is a separate module you have to deliberately reach. The part that decides is not the part that acts, and that is enforced by the code rather than promised by this paragraph.

Also replace the Scope section's status line:

> **Status:** Active development. TV support is complete; movie support is next.

with:

> **Status:** Active development. TV and movie support, a local web interface, and a confirm-then-hold removal flow.

And the Scope paragraph's first sentence:

> TV only. Movies are a simpler version of the same join and are planned next.

with:

> TV and movies. The movie join is a simpler version of the same idea: Radarr has no episodes, so one film either has a file or does not, and the join is on title and year rather than a per-episode set. Radarr is optional - a config without it is a valid TV-only install.

### 5.3 Proposed `docs/References/DevContext.md` replacement text

Replace the closing section:

> ## Why it cannot delete
>
> Broomarr makes no write calls and touches no files. It is not a limitation to be lifted later - it is the property that makes the rest tolerable.
>
> A tool with the power to delete has to be right every time it runs, including runs nobody watched, runs after a service outage, and runs after a config change somebody made six weeks ago. A tool that only prints a list has to be right only in the moment somebody reads the list and acts on it, with the full reasoning in front of them. The second bar is achievable; the first is not, for a decision this asymmetric.
>
> Deletion stays a deliberate manual action in Sonarr. That is the design, not a milestone.

with:

> ## Why it could not delete, and what changed
>
> This section previously argued that Broomarr must never delete. The argument was this: a tool with the power to delete has to be right every time it runs, including runs nobody watched, runs after a service outage, and runs after a config change somebody made six weeks ago, whereas a tool that only prints a list has to be right only in the moment somebody reads the list and acts on it, with the full reasoning in front of them. The second bar is achievable; the first is not, for a decision this asymmetric.
>
> That argument is still correct, and it is worth reading it as an argument about **unattended execution** rather than about deletion as such. Its load-bearing phrase is "every time it runs, including runs nobody watched." A tool that acts on its own schedule accumulates runs nobody read, so its correctness bar becomes the union of every state the system could be in across all of them. That bar is the one that cannot be cleared.
>
> Broomarr now has a removal path, and it is built to stay on the achievable side of that line rather than to argue the line away.
>
> **There are no runs nobody watched.** No scheduler, no daemon, no cron entry, no background thread, no timer can reach a delete call. The only automatic transition in the reclaim state machine moves an item from "cannot be executed" to "may be offered," and the offer is made to a person looking at the screen. If nobody opens the application, nothing happens, indefinitely. "An unrun script deletes nothing" is preserved exactly.
>
> **The algorithm never decides.** `verdict()` produces candidates and reasons, unchanged. A person selects from them twice, days apart, with the evidence rendered both times, and the interface is built so that rejecting a candidate is cheaper than accepting one at every step. The proposal is the algorithm's; the decision is the person's.
>
> **The outage and stale-config cases are answered by the same rule that already answered them.** An unreachable service blocks in `verdict()` and additionally aborts the execute path. A scan older than a few days cannot be executed against at all, and every item is re-verified against live data at the moment of removal, so a stale configuration cannot carry a stale decision through to a file.
>
> **The asymmetry is answered, not denied.** "Deleted and should not have been" and "kept and should not have been" remain unequal outcomes. The response is a reversal window of days during which cancelling costs one click, caps that abort rather than truncate, and a canary delete that makes a systematic fault cost one item rather than fifty.
>
> **What is genuinely worse than before, stated plainly.** The old guarantee was absolute and cost nothing to state. The new one is conditional and depends on seven interlocks continuing to work, which means it depends on nobody removing one as redundant. `CLAUDE.md` names them and `docs/References/reclaim-backend-design.md` states what each protects against, for that reason. What justifies the trade is that the manual step was the main friction in actually using the tool, an unused safety tool protects nothing, and the person confirming knows what they watched better than any heuristic does. That is a judgment rather than a proof, and pretending otherwise would be the more dangerous document.
>
> **What has not changed:** unknown still blocks, no decision is ever made from a count, and `src/broomarr.py` still contains no write call of any kind. The decision engine and the write engine are separate modules, which is the specific thing Maintainerr does not do and the third reason it was retired.
