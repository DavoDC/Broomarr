# Backend design, part 2: the empty-versus-unreadable collapse

Split out of `reclaim-backend-design.md` (section 2, text unchanged). Companion to `docs/References/reclaim-backend-design.md`.

## 2. The empty-versus-unreadable collapse

### 2.1 The defect as it stands

`episode_facts()` (`src/broomarr.py`, lines 172-210) loops over `self.sonarr("/api/v3/episode?seriesId=%s" % series_id)` and returns `(missing, upcoming, on_disk_eps)`. If Sonarr returns a literal empty JSON array, the loop body never executes and the function returns `([], [], set())` without raising. `verdict()`'s `except Exception` handler does not fire, because nothing was raised. Then:

- `if missing:` is false, so no block.
- `if upcoming:` is false, so no block.
- `unwatched = sorted(set() - users[watcher]["eps"])` is empty, so `if unwatched:` is false, so no block.

Three consecutive falsy checks no-op, and a series reads as safe on the strength of a response that established nothing. This is a fail-open sitting inside a design whose entire claim is that it fails closed, and it is the one defect class CLAUDE.md names as the only one that matters here.

`http_get` makes it slightly worse: it returns `None` for an empty response body, and `for episode in None` raises `TypeError`, which is not in `SERVICE_ERRORS` but *is* caught by `verdict()`'s broad `except Exception`. So that particular path happens to block, by accident rather than by design, and `explain()`'s separate handler catches it too. The literal `[]` path is the live hole.

### 2.2 The fix

Three changes, each independently sufficient, which is the point. This is the defect class where belt and braces is proportionate.

**(a) A named exception for an unusable response.** Add `class UnreadableFacts(Exception)` at module level. In `episode_facts()`, before the loop:

- If the response is `None`, or is not a `list`, raise `UnreadableFacts` naming the series id and what came back.
- If the response is an empty `list`, raise `UnreadableFacts` with the message "Sonarr returned no episodes for series N, which is not a fact about the series." A real Sonarr series always has at least one episode record; zero is a failure to answer, not an answer.

This must be a membership/type test, not a truthiness test, so that the three cases stay distinguishable in the message even though they all block.

**(b) `on_disk_eps` is `None`, never an empty set, when unestablished.** Change the return contract so the third element is `Optional[set]`. With (a) in place this is belt to (a)'s braces, and it is what makes the contract self-documenting at every call site: a reader of `verdict()` sees `if on_disk_eps is None: block` and knows immediately that emptiness and unreadability are different things here. Both `verdict()` and `dry_run_report.evaluate()` and `explain()` read this field and all three must be updated; `evaluate()`'s `except Exception: pass` at line 91 is currently relying on `verdict()` having already blocked, which stays true but should now also handle the `None` case explicitly rather than leaving `on_disk_eps` as the empty set it initialises to.

**(c) `verdict()` blocks on an empty on-disk set even when the read succeeded.** In the deep branch, after the missing/upcoming checks:

> If `on_disk_eps` is empty, append "no episodes with files found on disk, nothing to verify against."

A series that genuinely has zero episodes on disk is not a deletion candidate anyway: there is nothing to reclaim, and the watcher cannot have watched anything from it. Blocking it costs nothing real and removes the entire class of "empty set silently satisfies a set difference." **This is the change that would have prevented the bug regardless of its cause**, which is why it goes in alongside (a) and (b) rather than instead of them.

### 2.3 Should the TV side be fixed in this pass? Yes.

The brief left this as my call. It is not close.

The argument for deferring is that the backlog tracks it as a separate item and this pass is already large. The argument against is decisive: **this pass attaches a delete button to the output of `verdict()`.** The known failure mode of the unfixed bug is "a series reads as safe when the real cause was an unreadable response." Today that costs a wrong line in a printed list that a human then has to act on manually, with the reasoning in front of them. After this pass it costs a title appearing in the safe list, getting flagged by a human who has no way to tell the difference between a genuinely-empty evidence panel and a correctly-empty one, and then being deleted with its files.

Shipping the delete path while leaving a known fail-open in the function that feeds it would be indefensible, and it would also be exactly the failure `docs/ALTERNATIVES.md` names in its own post-mortem: facts gathered correctly, and the conclusion they contradicted left standing next to them.

So: **the TV-side fix lands first in the build order, with its tests, before any movie or GUI code is written.** It is also the cheapest item in the whole build, which makes the ordering free.

The movie-side equivalent is the `None`-not-empty discipline in section 1.3, plus the movie verdict's condition 1: a movie with no file blocks. The movie side has no set difference and therefore no empty-set-satisfies-everything path, but it has the same shape of hole in `movie_watch_index()`: a Tautulli history call that returns zero rows would produce an empty index, every lookup would miss, and every movie would block. That direction is safe but useless and indistinguishable from a working check, which is the same complaint DevContext already makes about the uncoerced-int case. **`movie_watch_index()` must therefore distinguish "Tautulli returned no movie history at all" and surface it as a loud warning in the same shape as `_warn_if_watcher_unmatched()`,** rather than producing a silently clean scan.

