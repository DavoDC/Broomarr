# Architecture rationale: why Broomarr asks Sonarr instead of the media server

Broomarr exists because of one gap that every rule-based library cleaner shares, and because of one property of rule engines that turns that gap into deleted files.

## The gap: the media server only knows what was downloaded

The natural way to decide whether a show can go is to ask the media server "has this user watched every episode?" Plex, Jellyfin and Emby all answer that question, and every cleanup tool built on top of them uses the answer.

The answer is not to the question you asked. The media server enumerates the episodes in its own library and checks watch state for each. Episodes that exist in the world but were never downloaded do not appear in that enumeration, so they cannot fail the check. "Watched every episode" actually means "watched every episode currently present."

The consequence is specific and severe. A series where an early season was never fetched reports as fully watched the moment somebody finishes a later season. It looks like a completed show by every available signal, and deleting it destroys a series that person is midway through - the precise outcome the tool was installed to prevent. This is not a rare edge: partial libraries are the normal state of any long-running setup.

Sonarr is the only component in the chain that knows the true episode list, because it fetches from TVDB and tracks each episode independently of whether a file exists. So this is a data-source problem, not an application problem. No amount of extra rules in a tool that asks the media server can recover information the media server does not have.

## The second trap: counts carry filters you did not choose

Having decided to ask Sonarr, the obvious next move is to compare its own numbers. Sonarr publishes `statistics.episodeCount` (episodes aired) and `statistics.episodeFileCount` (episodes on disk) per series. If they are equal, nothing is missing.

They can be equal and something can still be missing, because **`episodeCount` excludes unmonitored episodes.** An entire unmonitored season is invisible to both numbers at once. Two fields agreeing looks like corroboration and is not, when the same hidden filter applies to each.

There is a real case in the fixtures: a fourteen-episode series where both fields read 6, both agreed, and all eight episodes of season 1 had never been downloaded.

So Broomarr enumerates. It calls `/api/v3/episode?seriesId=N`, walks the list, and classifies each episode itself: which aired episodes have no file, which have not aired yet, and the identifiers of every episode that does have one. An episode counts as missing when it has aired and has no file, **regardless of whether it is monitored** - an unmonitored episode is one Sonarr will never fetch, which makes it more permanently unwatchable, not less.

Two adjustments make enumeration usable in practice:

- **Season 0 is ignored.** TVDB puts extras, behind-the-scenes clips and specials there, and nobody downloads them. Counting them makes every complete series look permanently incomplete, which trains the operator to ignore the warning entirely - a safety check that cries wolf is worse than no check.
- **A cheap prefilter runs first.** Enumerating every series in a large library is a request per show, so `scan()` runs a cheap pass over the whole library before that request goes out. The cheap pass is the same verdict with the episode-list conditions skipped - it does not call Sonarr or look at any count, it just does not ask the question enumeration exists to answer. That is what makes it safely permissive: skipping a condition can only pass more shows than checking it would, never fewer, so the cheap pass can never block a show the strict pass would have let through. Only its survivors get the strict per-episode check. Fast and correct, in that order of discovery but not of priority.

## The third trap: a count is a set with the identities thrown away

The second trap says a count can carry a filter you did not choose. The third trap is more basic than that and does not need a hidden filter to bite: a count is a set with the identities thrown away, so comparing two counts is not a cheaper way of comparing two sets, it is a different question, and answering it says nothing about whether the two sets agree.

"The watcher watched 10 episodes and 10 episodes are on disk" does not establish that they are the same 10 episodes. A show can have a season sitting on disk that nobody watched while the totals agree exactly, because the watcher moved on to a later season instead of finishing the one they started. That is the shape of the case that matters: somebody midway through a show, the two figures equal, and a count-based check recommending deletion.

Broomarr shipped with this exact fault. `verdict()` decided whether the watcher had seen everything on disk by comparing `len(watched_eps)` to `stats["episodeFileCount"]` - two integers - in the same document that argues against counts two sections above. `episodeFileCount` is also the filtered count the second trap already discredits, so the comparison was wrong twice: once for being a count at all, and once for being that particular count. The argument in this file had been made about the missing-episodes check; the count was sitting in a different check, the watched-vs-on-disk one, where nobody was watching for it. The fix was to remove the count rather than correct it, because there was no version of "compare these two numbers" that answers the question being asked.

`episode_facts()` now returns the `(season, episode)` identifiers of every episode Sonarr has a file for, and `verdict()` takes the set difference between that and the identifiers Tautulli recorded as watched. Anything left over is an episode on disk nobody watched, named specifically rather than counted. Both sides of that difference are coerced to `int` first: Tautulli returns season and episode numbers as strings in some API versions, and comparing `"2"` to `2` unconverted would make the two sets never intersect at all, so every on-disk episode would read as unwatched. That fails closed rather than open - it blocks everything rather than passing the wrong thing - but it is also silent, and it would look exactly like a healthy check that never finds a finished show. A history row whose season or episode will not coerce to an int is dropped rather than counted as a watch, on the same unknown-blocks logic as everywhere else in this file.

## The property that makes rules dangerous: skip-on-unknown

Rule engines commonly evaluate a rule by removing items whose comparison returns false. When a value cannot be resolved - the service is down, the field is null, the item has no history - there is nothing to compare, so the item is skipped and stays in the working set.

That is the correct behaviour for a filter and the wrong behaviour for a safety check. A condition like "last viewed before 90 days ago" exists to remove recently-watched shows from the deletion set. If the timestamp is unavailable, skipping the rule means the show is not removed, so the check has silently stopped protecting while the configuration still reads as correct. Nothing in the interface indicates the difference between "this rule ran and passed" and "this rule could not run."

Every such failure biases the same way: towards deleting more. None of them can cause a missed deletion, only an unwanted one, and the two outcomes are not symmetric. A show that should have been deleted and was not costs disk space. A show that should not have been deleted and was is gone.

Broomarr inverts this. Every branch that cannot establish a fact returns a reason to block: no history at all, the watcher absent from the history, no last-view timestamp, an exception reading the episode list. There is no path through the logic where an unknown value results in a pass.

## Why not Maintainerr

Broomarr exists because [Maintainerr](https://github.com/jorenn92/Maintainerr) was tried first, for months, and turned out to be unsuitable for this particular job. That is worth stating plainly rather than leaving as a vague "I wanted something different", and it deserves to be said fairly: Maintainerr is a well-built, actively maintained tool that does what it advertises, and everything below is about a mismatch between what it is and what this job needs, not about defects in its craft. The findings are from **v3.18.0**, read from its source, and may not hold for other versions.

Three things made it the wrong fit here.

**Its rule engine skips what it cannot evaluate.** A rule is applied by removing items whose comparison returns false. When a value is unavailable there is nothing to compare, so the item is skipped - it stays in the set, and the log records `Skipping rule comparison because a value is unavailable`. For a rule that selects content, that is a reasonable default. For a rule that *protects* content, it means the protection silently stops applying while the configuration still reads as correct. There is no visible difference between a safety rule that ran and passed and one that never ran.

**Its "watched every episode" check is answered by the media server.** It asks Plex for the show's seasons, then each season's episodes, then checks history for those. Episodes that were never downloaded are not in that list and therefore cannot fail the check. The phrase means "watched every episode currently in Plex", which is not the same claim, and the difference only shows up on partly-downloaded series - which is most of them, in a real library.

**Rule evaluation and deletion are the same system.** Maintainerr flags media into a collection and hands that collection to a deletion handler after a grace period. That is its design and it works, but it means a rule that is subtly wrong becomes deleted files without anyone reading the list. Combined with the first two points, every failure mode biases the same way - towards deleting more - and the two outcomes are not symmetric.

What made this concrete: a review of eight shows Maintainerr had queued for deletion found that none of them was safe to delete, and two would have passed every check its rule engine can express. One of those was a series where an entire early season had never been downloaded, so it read as fully watched by every available signal.

**None of this is fixable by writing better rules,** which is the important part and the reason for a separate tool rather than a better configuration. The information needed - the real episode list, independent of what was downloaded - is not available to a tool that asks the media server. Sonarr has it. That makes it a data-source problem, and no rule expressed against the wrong data source can recover it.

If your library is fully downloaded and you want automated deletion, Maintainerr is the more capable tool by a wide margin, and it has a UI. Broomarr is narrower on purpose: partial libraries, one decision, no automation, and no deletion that a person did not confirm twice.

## Why it could not delete, and what changed

This section previously argued that Broomarr must never delete. The argument was this: a tool with the power to delete has to be right every time it runs, including runs nobody watched, runs after a service outage, and runs after a config change somebody made six weeks ago, whereas a tool that only prints a list has to be right only in the moment somebody reads the list and acts on it, with the full reasoning in front of them. The second bar is achievable; the first is not, for a decision this asymmetric.

That argument is still correct, and it is worth reading it as an argument about **unattended execution** rather than about deletion as such. Its load-bearing phrase is "every time it runs, including runs nobody watched." A tool that acts on its own schedule accumulates runs nobody read, so its correctness bar becomes the union of every state the system could be in across all of them. That bar is the one that cannot be cleared.

Broomarr now has a removal path, and it is built to stay on the achievable side of that line rather than to argue the line away.

**There are no runs nobody watched.** No scheduler, no daemon, no cron entry, no background thread, no timer can reach a delete call. The only automatic transition in the reclaim state machine moves an item from "cannot be executed" to "may be offered," and the offer is made to a person looking at the screen. If nobody opens the application, nothing happens, indefinitely. "An unrun script deletes nothing" is preserved exactly.

**The algorithm never decides.** `verdict()` produces candidates and reasons, unchanged. A person selects from them twice, days apart, with the evidence rendered both times, and the interface is built so that rejecting a candidate is cheaper than accepting one at every step. The proposal is the algorithm's; the decision is the person's.

**The outage and stale-config cases are answered by the same rule that already answered them.** An unreachable service blocks in `verdict()` and additionally aborts the execute path. A scan older than a few days cannot be executed against at all, and every item is re-verified against live data at the moment of removal, so a stale configuration cannot carry a stale decision through to a file.

**The asymmetry is answered, not denied.** "Deleted and should not have been" and "kept and should not have been" remain unequal outcomes. The response is a reversal window of days during which cancelling costs one click, caps that abort rather than truncate, and a canary delete that makes a systematic fault cost one item rather than fifty.

**What is genuinely worse than before, stated plainly.** The old guarantee was absolute and cost nothing to state. The new one is conditional and depends on seven interlocks continuing to work, which means it depends on nobody removing one as redundant. `CLAUDE.md` names them and `docs/References/reclaim-backend-design.md` states what each protects against, for that reason. What justifies the trade is that the manual step was the main friction in actually using the tool, an unused safety tool protects nothing, and the person confirming knows what they watched better than any heuristic does. That is a judgment rather than a proof, and pretending otherwise would be the more dangerous document.

**What has not changed:** unknown still blocks, no decision is ever made from a count, and `src/broomarr.py` still contains no write call of any kind. The decision engine and the write engine are separate modules, which is the specific thing Maintainerr does not do and the third reason it was retired.

## Reference documents

- `docs/References/reclaim-backend-design.md`: the reclaim path (state machine, interlocks, API calls) and the answer to "Why it cannot delete".
- `docs/References/movie-support-design.md`: movie support via Radarr.
- `docs/References/empty-vs-unreadable-design.md`: the empty-versus-unreadable collapse and its fix.
- `docs/References/proposed-replacement-text.md`: the drafted replacement text for CLAUDE.md, README.md and this file.
- `docs/References/build-brief.md`: the ordered build steps.
- `docs/References/gui-state-contract.md`: the GUI state endpoints.
- `docs/design/gui-design.md`: the visual and structural specification of the interface.
