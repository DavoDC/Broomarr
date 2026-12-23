# Backend design, part 1: movie support via Radarr

Split out of `reclaim-backend-design.md` (section 1, text unchanged). Status: built. The Radarr-backed verdict is `MovieLibrary` in `src/broomarr.py`. Where this text and the code disagree, the code is the truth. Companion to `docs/References/reclaim-backend-design.md`.

## 1. Movie support via Radarr

### 1.1 What is genuinely simpler, and what is not

Radarr has no episode concept, so the per-episode set difference has nothing to operate on. One film either has a file or does not, and Tautulli's `media_type=movie` history gives a single watched-or-not fact per user per film. That removes the enumeration machinery and, with it, the two traps DevContext's second and third sections describe: there is no count that can carry a hidden filter, because there is no count.

What does **not** get simpler is the join, and this is where the movie side can quietly reintroduce the failure the TV side was built to prevent. "Never decide from a count" translates on the movie side to: **never decide from how many films somebody watched, and never decide from an aggregate on the Radarr side either.** The decision is per film, keyed on an identifier, or it is not made.

It also does not get simpler on the unknown-blocks axis. Fewer facts to establish means each one carries more weight, and a movie that cannot be matched to any Tautulli history row is indistinguishable from a movie nobody watched unless the code makes it distinguishable. That is the same collapse Deleterr ships with (`docs/ALTERNATIVES.md`), and the movie side is where Broomarr would be most likely to acquire it, because the natural shape of "did they watch this film?" is a boolean and a boolean has no room to say "could not tell."

### 1.2 The join key

Sonarr's `/api/v3/series` carries `tvdbId`; Radarr's `/api/v3/movie` carries `tmdbId` and `imdbId`. Tautulli's `get_history` rows carry neither. They carry `title`, `year`, `rating_key`, `friendly_name`, `watched_status` and `stopped`.

So the join key is **`(normalised_title, year)`**, a two-part identifier, not a title alone. This is strictly better than the TV side's current lowercased-title-only join, whose collision risk the backlog already tracks as a structural gap: two films sharing a title are common (remakes are the norm in film, not the exception) but two films sharing a title *and* a release year are not.

Normalisation is `title.strip().lower()` and nothing more. Resist the temptation to strip punctuation, articles or diacritics: every such rule makes the join looser, and a looser join on this side means crediting one film's watch history to a different film, which produces a false safe. A film that fails to match because of a stray colon blocks, which is the correct direction to fail.

`year` is coerced through the existing `_to_int()`. A Tautulli row whose year will not coerce is skipped, exactly as a row with an uncoercible season or episode is skipped today. A Radarr movie with no year cannot be joined and must block with a named reason.

**Ambiguity blocks.** If two Radarr movies normalise to the same `(title, year)` key, both block with "two library entries share this title and year, cannot tell which was watched." This is the warning the backlog asks for on the TV side, implemented on the movie side from the start rather than retrofitted. The TV-side equivalent is left as its existing backlog item; do not scope-creep it into this build.

### 1.3 The movie facts, and the `None` discipline

```
MovieFacts:
    on_disk    bool           does Radarr hold a file for this movie
    released   bool           has it been released (see below)
    size_bytes int
```

`movie_facts()` returns a `MovieFacts` **or `None`**, and `None` means "could not establish," never "there is nothing." This is reaper's `Mapping | None` idiom (`docs/ALTERNATIVES.md`, "Adopt from reaper regardless of the fork decision") applied at the point where it was needed.

The critical detail, and the reason this is not just a type annotation: **`movie_facts()` derives its facts from the single movie record Radarr returns, and it must verify that a record was actually returned for the requested id.** `GET /api/v3/movie/{id}` returns the movie object; an id that no longer exists returns 404, which raises through `SERVICE_ERRORS`. But the bulk `GET /api/v3/movie` path used by the scan returns a list, and a movie missing from that list is silently absent rather than an error. So the scan builds its index from the bulk response and any id lookup that misses returns `None`, which blocks.

`released` is derived conservatively. Radarr's `status` field takes `announced`, `inCinemas`, `released` and `deleted`. Only `released` counts as released. `inCinemas` explicitly does not: a film in cinemas has a digital release still to come, which is the movie-side analogue of "more episodes are coming." A `status` value the code does not recognise blocks rather than defaulting either way, on the same unknown-blocks logic, and this must be a literal membership test against a known set rather than a truthiness check or an inequality, per the absent-versus-malformed rule.

### 1.4 The movie verdict

`MovieLibrary.verdict(movie, users)` returns `(safe, reasons)` with the same contract as `Library.verdict()`: every branch that cannot establish a fact appends a reason.

Conditions, all of which must hold:

| # | Condition | Blocks when |
|---|---|---|
| 1 | The movie has a file in Radarr | nothing on disk, so nothing to reclaim and nothing to reason about |
| 2 | Radarr's `status` is a recognised value | an unrecognised status is an unknown |
| 3 | Radarr's `status` is `released` | still announced or in cinemas, a digital release is still coming |
| 4 | Tautulli has history for this `(title, year)` | never started, or the join failed, and those are not distinguishable so both block |
| 5 | The configured watcher appears in that history | somebody else watched it, which is not the same fact |
| 6 | The watcher's view is a real watch, not a partial | `watched_status < 0.5`, same threshold `watch_index()` already uses |
| 7 | A last-view timestamp exists and is outside the quiet period | recent viewing blocks, exactly as on the TV side |
| 8 | The `(title, year)` key is unambiguous in Radarr | two entries share it |

Condition 6 deserves emphasis because it is where the movie side is weakest and the TV side is strong. On the TV side, a partial view of one episode is harmless because the set difference still names the other forty-one episodes. On the movie side, a partial view is the entire signal: somebody who watched thirty minutes of a two-hour film and stopped has not finished it, and if that row is counted as a watch the film reads as safe. Tautulli's `watched_status` is the only thing standing between that person and a deleted film, so **the movie-side watch test must use the same `>= 0.5` threshold and must never fall back to "a history row exists at all."** A film with history rows of which none clears the threshold blocks with "started but never finished," which is a genuinely useful reason string and should be worded as such.

There is no cheap-versus-deep split on the movie side. The bulk `GET /api/v3/movie` already carries `hasFile`, `status`, `year` and `sizeOnDisk` for every film in one call, so there is no per-item request to prefilter away. `MovieLibrary.verdict()` takes no `deep` parameter. Do not add one for symmetry with the TV side; a parameter that is always the same value is a place for a future bug to hide.

### 1.5 Structure

`MovieLibrary` is a sibling class to `Library` in `src/broomarr.py`, sharing `http_get`, `_to_int`, `SERVICE_ERRORS` and `_wrap_service_error` at module level. It gets its own `radarr(path)` method mirroring `sonarr(path)` (API key in an `X-Api-Key` header), its own `movie_watch_index()` mirroring `watch_index()` (one bulk `get_history` call with `media_type=movie`, keyed on `(normalised_title, year)`), and reuses `matches_watcher()`.

`matches_watcher()` should move to a module-level function or a shared mixin rather than being duplicated, so the matching rule still lives in exactly one place. CLAUDE.md's rationale for centralising it holds identically on the movie side: a second copy of the rule will eventually drift and then lie.

Config gains `radarr_url` and `radarr_api_key`. **Both are optional.** `load_config()`'s existing required-key check must not gain them. A config with neither is a valid TV-only install; a config with one but not the other is a misconfiguration and must fail loudly at load, naming which one is missing, rather than half-initialising.

