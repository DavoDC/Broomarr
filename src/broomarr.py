"""Broomarr - which TV shows and movies are actually safe to delete?

    python src/broomarr.py --check            check config against every configured service
    python src/broomarr.py --all              scan TV, and movies if Radarr is configured
    python src/broomarr.py --movies           scan movies only (needs radarr_url/radarr_api_key)
    python src/broomarr.py "Some Show"        explain one show

USAGE below is the user-facing text for --help and bare invocation. Keep
this docstring in step with it.

Asks Sonarr what episodes really exist, Radarr what movies really exist, and
Tautulli who watched them, and joins the two itself. That distinction is the
whole point: tools that ask the media server "has this been fully watched?"
only ever learn about episodes that were downloaded, so a half-fetched
series reads as finished. See docs/References/DevContext.md.

The one rule that keeps this safe: an unknown value blocks. Anything that
cannot be established is a reason not to delete, never a check that quietly
does not apply. Radarr is optional - config.json without radarr_url/
radarr_api_key simply skips the movie side; --movies and the movie half of
--all otherwise use the same MovieLibrary.verdict() joining on (title, year).

Read-only by design, permanently. This module must never grow a --delete
flag, a write call to any API, or filesystem access. Deletion lives in
src/reclaim.py and nowhere else, reached only through the GUI's Hold Queue
after a candidate has been flagged, held, re-verified against live data and
confirmed a second time - never from this scan. Nothing here ever imports
reclaim.
"""

import collections
import datetime
import contextlib
import threading
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import buildinfo
import protect

CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "config", "config.json")

SECONDS_PER_DAY = 86400

# Tag labels that protect an item when config has no usable `keep_tags`.
DEFAULT_KEEP_TAGS = ("keep",)

# SAFE-3: tag labels that mean "judge this by the parents' watch state", and
# the Tautulli user that is "the parents". No upstream scheme defines these
# (the media-server survey found no parents tag), so both are configurable
# and fall back to these defaults, never to "no parents rule".
DEFAULT_PARENTS_TAGS = ("parents",)
DEFAULT_PARENTS_WATCHER = "Parents"


def load_config(path=CONFIG):
    if not os.path.exists(path):
        raise SystemExit(
            "No config at %s\nCopy config/config.example.json to "
            "config/config.json and fill in your API keys." % path)
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    # Instance names ("sonarr_instance") resolve to url + key through
    # arr_bridge, the only file that knows arrkit. Literal keys skip it.
    if any(cfg.get(k + "_instance") for k in ("sonarr", "radarr", "tautulli")):
        import arr_bridge
        try:
            arr_bridge.resolve(cfg)
        except arr_bridge.BridgeError as exc:
            raise SystemExit("config.json: %s" % exc) from None
    else:
        cfg["_sources"] = {
            s: ("literal url and key in config.json"
                if cfg.get(s + "_url") or cfg.get(s + "_api_key")
                else "not configured")
            for s in ("sonarr", "radarr", "tautulli")}
    missing = [k for k in ("sonarr_url", "sonarr_api_key",
                           "tautulli_url", "tautulli_api_key", "watcher")
               if not cfg.get(k)]
    if missing:
        raise SystemExit("config.json is missing: %s" % ", ".join(missing))
    # Radarr is optional, but only as a pair - one key without the other is
    # a config that looks configured and silently never scans movies.
    has_radarr_url = bool(cfg.get("radarr_url"))
    has_radarr_key = bool(cfg.get("radarr_api_key"))
    if has_radarr_url != has_radarr_key:
        raise SystemExit(
            "config.json has radarr_url without radarr_api_key (or the "
            "other way round) - set both to enable movies, or neither.")
    return cfg


def _to_int(value):
    """Coerce a season/episode identifier to int, or None if it cannot be.

    Tautulli returns these as strings in some API versions and Sonarr
    already returns ints, but both sides are coerced here so the join in
    Library.verdict() compares like with like.
    """
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def direct_url(url):
    """Dial localhost as 127.0.0.1. Services listen on IPv4, and trying ::1
    first costs about 2 s on every request on Windows.
    """
    return re.sub(r"^(https?://)localhost(?=[:/]|$)", r"\g<1>127.0.0.1", url)


def http_get(url, headers=None):
    req = urllib.request.Request(direct_url(url), headers=headers or {})
    with urllib.request.urlopen(req, timeout=120) as response:
        body = response.read().decode("utf-8").strip()
    return json.loads(body) if body else None


# Everything a bad connection, a bad response body or a bad response shape
# can raise out of fetch(). urllib.error.URLError already covers HTTPError
# (it is a subclass), and both are themselves OSError subclasses, but all
# four are listed to say plainly what is being guarded against.
SERVICE_ERRORS = (urllib.error.URLError, urllib.error.HTTPError, OSError,
                  ValueError, KeyError)


class WatchIndex(dict):
    """watch_index() result: {title_lower: {user: {...}}}, plus `by_key`,
    the same history split by Tautulli grandparent rating key:
    {title_lower: {rating_key_or_None: {user: {...}}}}. by_key is what lets
    users_for() tell two same-titled shows apart. Each TV entry also has
    "when": {(season, episode): latest watch epoch}.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.by_key = {}


class BlockedJoin(dict):
    """An always-empty `users` mapping that carries why the Sonarr to
    Tautulli join could not be made. Library.verdict() blocks on it with
    `reason` instead of treating the show as merely unwatched.
    """

    def __init__(self, reason):
        super().__init__()
        self.reason = reason


_GUID_RE = re.compile(r"(thetvdb|tvdb|themoviedb|tmdb|imdb)://(tt\d+|\d+)")
_GUID_KIND = {"thetvdb": "tvdb", "tvdb": "tvdb", "themoviedb": "tmdb",
              "tmdb": "tmdb", "imdb": "imdb"}


class UnreadableFacts(Exception):
    """Raised by episode_facts()/movie_facts() when a response establishes
    nothing about the real state of a series or movie - None, the wrong
    shape, or (for episodes) a real series that came back with zero
    episodes. Distinct from "the show genuinely has none": a real Sonarr
    series always has at least one episode record, so an empty list is a
    failure to answer, not an answer. See docs/References/DevContext.md.
    """


def matches_watcher(watcher, name):
    """The one matching rule for "is this Tautulli friendly name the
    configured watcher" - case-insensitive, the whole name, never a
    substring (a watcher "alex" must not read "alexandra"'s history).
    Module-level so Library (TV) and MovieLibrary (movies) share exactly
    one copy; a fix to the rule cannot drift between the two sides.
    """
    return watcher.strip().lower() == name.strip().lower()


# Radarr statuses this side actually recognises. Anything else - a status
# Radarr adds later, or a bad response - blocks as unrecognised rather
# than being treated as "not released" by a fallback default. Only
# "released" ever counts as released; "inCinemas" is deliberately treated
# the same as "announced" here, because a cinema release is not the
# release this tool cares about - a digital/disk copy can still be coming.
RECOGNISED_MOVIE_STATUSES = ("announced", "inCinemas", "released")


def _movie_key(obj):
    """The two-part join key for movies: (lowercased title, year) - never
    title alone, since two different films can share a title. Works for
    both a Radarr movie dict and a Tautulli history row; both carry
    "title" and "year". Returns None if the title is missing or the year
    does not coerce to int, so a row that cannot be keyed is skipped
    rather than joined to the wrong film - see _to_int().
    """
    title = obj.get("title")
    year = _to_int(obj.get("year"))
    if not title or year is None:
        return None
    return (title.strip().lower(), year)


MovieFacts = collections.namedtuple("MovieFacts",
                                    ["on_disk", "released", "status"])


class ServiceUnreachable(OSError):
    """A Sonarr, Radarr or Tautulli call failed. Still an OSError, so every
    existing `except SERVICE_ERRORS` path behaves as before; the extra
    attributes let a front end name the service without parsing text."""

    def __init__(self, message, service=None, base_url=None, cause=None):
        super().__init__(message)
        self.service = service
        self.base_url = base_url
        self.cause = cause


def _wrap_service_error(service, base_url, exc):
    """Turn a low-level connection/parsing failure into a message a human
    can act on: which service, the configured base URL (never an API key -
    Sonarr's key travels in a header and is never in base_url; Tautulli's
    key is only ever appended to a per-call query string, never present in
    the configured base_url printed here), and what to check.
    """
    return ServiceUnreachable(
        "%s at %s did not respond as expected (%s: %s). Check the URL is "
        "correct, that %s is running, and the API key in config.json."
        % (service, base_url, type(exc).__name__, exc, service),
        service=service, base_url=base_url,
        cause="%s: %s" % (type(exc).__name__, exc))


class _ServiceClient:
    """Shared config/fetch/now setup and the Tautulli client - Library (TV)
    and MovieLibrary (movies) are otherwise independent, but querying
    Tautulli and knowing "is this my watcher" must not have two copies.

    `fetch` is injectable so the decision logic can be tested without a
    running Sonarr, Radarr or Tautulli.
    """

    def __init__(self, config, fetch=http_get, now=None):
        self.cfg = config
        self.fetch = fetch
        self._tag_scope = None
        self._now = now
        self.watcher = config["watcher"]

    def now(self):
        return self._now or datetime.datetime.now(datetime.timezone.utc)

    def tautulli(self, cmd, **params):
        query = "".join("&%s=%s" % (k, urllib.parse.quote(str(v)))
                        for k, v in params.items())
        # arr-raw-ok: legacy Tautulli read kept until its tests move to arrkit; migration pending
        url = "%s/api/v2?apikey=%s&cmd=%s%s" % (
            self.cfg["tautulli_url"].rstrip("/"),
            self.cfg["tautulli_api_key"], cmd, query)
        try:
            return self.fetch(url)["response"]["data"]
        except SERVICE_ERRORS as exc:
            raise _wrap_service_error(
                "Tautulli", self.cfg["tautulli_url"], exc) from exc

    def matches_watcher(self, name):
        """Shared by verdict() and the config-sanity checks in scan() and
        check() so a fix to the rule cannot drift between call sites.
        """
        return matches_watcher(self.watcher, name)

    def resolve_watcher(self, users, watcher=None):
        """(name, []) when exactly one user in `users` is the watcher,
        (None, []) when none is, (None, names) when several are (case
        variants of one name). Ambiguity never picks one: callers block.
        `watcher` overrides the configured one (SAFE-3 parents items).
        """
        who = self.watcher if watcher is None else watcher
        found = [n for n in users if matches_watcher(who, n)]
        if len(found) == 1:
            return found[0], []
        return None, (found if found else [])

    @contextlib.contextmanager
    def tags_cached(self):
        """Read the tag list once for the length of one scan, on this thread
        only: the delete path's re-verify always reads it fresh.
        """
        self._tag_scope = threading.local() if self._tag_scope is None \
            else self._tag_scope
        self._tag_scope.cache = {}
        try:
            yield
        finally:
            del self._tag_scope.cache

    def _tags(self):
        cache = getattr(self._tag_scope, "cache", None)
        if cache is None:
            return self._read_tags()
        if "tags" not in cache:
            cache["tags"] = self._read_tags()
        return cache["tags"]

    def keep_tag_names(self):
        """Lowercased tag labels that mean "never touch this". Config key
        `keep_tags` (a non-empty list of non-empty strings); anything else,
        absent, malformed or empty, falls back to ["keep"] rather than to
        "no keep tags" - a bad config must never switch the protection off.
        """
        configured = self.cfg.get("keep_tags")
        if (isinstance(configured, list) and configured
                and all(isinstance(n, str) and n.strip()
                        for n in configured)):
            return {n.strip().lower() for n in configured}
        return set(DEFAULT_KEEP_TAGS)

    def parents_tag_names(self):
        """Lowercased tag labels that route an item to the parents' watch
        state. Config key `parents_tags`; absent or malformed falls back to
        ["parents"], same shape as keep_tag_names().
        """
        configured = self.cfg.get("parents_tags")
        if (isinstance(configured, list) and configured
                and all(isinstance(n, str) and n.strip()
                        for n in configured)):
            return {n.strip().lower() for n in configured}
        return set(DEFAULT_PARENTS_TAGS)

    def parents_watcher_name(self):
        """The Tautulli user judged for a parents-tagged item. Config key
        `parents_watcher` (a non-empty string), else "Parents".
        """
        configured = self.cfg.get("parents_watcher")
        if isinstance(configured, str) and configured.strip():
            return configured.strip()
        return DEFAULT_PARENTS_WATCHER

    def is_parents_tagged(self, obj):
        """True if `obj` carries a parents tag. Fails closed: any tag
        problem reads as parents-tagged, so the stricter judge applies
        (keep_reason() already blocks unreadable tags before this runs).
        """
        tags = obj.get("tags")
        if not tags:
            return tags is not None and not isinstance(tags, list)
        if not isinstance(tags, list):
            return True
        try:
            labels = {t["id"]: str(t["label"]).strip().lower()
                      for t in self._tags()}
        except Exception:
            return True
        names = self.parents_tag_names()
        return any(labels.get(tag_id) is None or labels[tag_id] in names
                   for tag_id in tags)

    def watcher_for(self, obj):
        """The watcher name to DISPLAY for `obj`: the parents user for a
        parents-tagged item, else the configured owner. Display only -
        verdict() makes its own choice and this never feeds it.
        """
        return (self.parents_watcher_name() if self.is_parents_tagged(obj)
                else self.watcher)

    def _protected_list(self, key):
        """(set_of_lowercased_names, malformed). Absent or empty config is
        an empty set; anything that is not a list of non-empty strings is
        malformed, which the caller turns into a block - a typo in the
        exclusion list must never quietly exclude nothing.
        """
        value = self.cfg.get(key)
        if value is None:
            return set(), False
        if (not isinstance(value, list)
                or not all(isinstance(n, str) and n.strip() for n in value)):
            return set(), True
        return {n.strip().lower() for n in value}, False

    def protected_reason(self, obj):
        """None if `obj` is not on the protected-media exclusion list,
        otherwise the reason it must block. Titles protected by hand
        (data/protected.json, protect.py), read fresh on every call, plus
        config `protected_titles`
        (exact title, case-insensitive) and `protected_categories`
        (matched against the item's Sonarr/Radarr `genres`). Fails closed:
        a malformed list blocks everything, and an item with no readable
        `genres` blocks while categories are configured, since it cannot
        be ruled out.
        """
        try:
            entries = protect.load(protect.path_for(self.cfg))
        except protect.ProtectedFileError as exc:
            return "protected list: %s - blocking everything" % exc
        if protect.find(entries, self.KIND, obj.get("id"),
                        obj.get("tvdbId"), obj.get("tmdbId")):
            return "protected by you (kept forever) - excluded, not evaluated"
        titles, bad_titles = self._protected_list("protected_titles")
        cats, bad_cats = self._protected_list("protected_categories")
        if bad_titles or bad_cats:
            return ("protected-media config is malformed (must be a list "
                    "of non-empty strings) - blocking everything")
        title = (obj.get("title") or "").strip().lower()
        if title and title in titles:
            return "protected title %r - excluded, not evaluated" % title
        if cats:
            genres = obj.get("genres")
            if not isinstance(genres, list):
                return ("no readable genres - cannot rule out a protected "
                        "category")
            hit = sorted(str(g).strip().lower() for g in genres
                         if str(g).strip().lower() in cats)
            if hit:
                return ("protected category %r - excluded, not evaluated"
                        % hit[0])
        return None

    def _read_tags(self):
        raise NotImplementedError

    def keep_reason(self, obj):
        """None if `obj` (a Sonarr series or Radarr movie dict) carries no
        keep tag, otherwise the reason it must block. Fails closed: a tags
        field of the wrong shape, an unreadable tag list, or a tag id the
        service does not list all return a reason, never None. An item with
        no tags needs no lookup. Sonarr and Radarr always send `tags`; an
        absent field is read as untagged.
        """
        tags = obj.get("tags")
        if not tags:
            if tags is None or isinstance(tags, list):
                return None
            return "tags field is unreadable - cannot rule out a keep tag"
        if not isinstance(tags, list):
            return "tags field is unreadable - cannot rule out a keep tag"
        try:
            labels = {t["id"]: str(t["label"]).strip().lower()
                      for t in self._tags()}
        except Exception as exc:
            return ("could not read tags to rule out a keep tag: %s" % exc)
        keep = self.keep_tag_names()
        for tag_id in tags:
            label = labels.get(tag_id)
            if label is None:
                return ("tag id %r is not in the service's tag list - "
                        "cannot rule out a keep tag" % (tag_id,))
            if label in keep:
                return "tagged %r - never selected for removal" % label
        return None


class Library(_ServiceClient):
    """Everything Broomarr knows about TV, from Sonarr and Tautulli."""

    KIND = "tv"

    def sonarr(self, path):
        try:
            return self.fetch(self.cfg["sonarr_url"].rstrip("/") + path,
                              # arr-raw-ok: legacy read path kept until its tests move to arrkit; migration pending
                              {"X-Api-Key": self.cfg["sonarr_api_key"]})
        except SERVICE_ERRORS as exc:
            raise _wrap_service_error(
                "Sonarr", self.cfg["sonarr_url"], exc) from exc

    def series(self):
        return self.sonarr("/api/v3/series")

    def _read_tags(self):
        return self.sonarr("/api/v3/tag")

    def watch_index(self, titles=None):
        """Distinct episodes watched per show per user, from Tautulli history.

        Returns {show_title_lower: {user: {"eps": set(), "last": epoch}}}
        (a WatchIndex, which also carries the per-rating-key split that
        users_for() uses). One bulk call rather than one per show.
        """
        rows = self.tautulli("get_history", media_type="episode",
                             length=50000)["data"]
        index = WatchIndex()
        for row in rows:
            show = (row.get("grandparent_title") or "").strip()
            if not show or (titles is not None and show.lower() not in titles):
                continue
            # Tautulli records a partial view as history; only a fully
            # watched episode (watched_status 1) is a watch.
            if (row.get("watched_status") or 0) < 1:
                continue
            # A row whose season/episode cannot be identified must not
            # silently count as a watched episode - unknown blocks.
            season = _to_int(row.get("parent_media_index"))
            ep = _to_int(row.get("media_index"))
            if season is None or ep is None:
                continue
            stopped = row.get("stopped") or 0
            for users in (
                    index.setdefault(show.lower(), {}),
                    index.by_key.setdefault(show.lower(), {}).setdefault(
                        row.get("grandparent_rating_key"), {})):
                user = users.setdefault(row["friendly_name"],
                                        {"eps": set(), "last": 0, "when": {}})
                user["eps"].add((season, ep))
                user["last"] = max(user["last"], stopped)
                user["when"][season, ep] = max(
                    user["when"].get((season, ep), 0), stopped)
        return index

    def _guid_ids(self, rating_key):
        """Set of (kind, id) pairs (tvdb/tmdb/imdb) Tautulli metadata lists
        for one show, or None if they cannot be read. Cached per instance:
        a show guids do not change between calls.
        """
        cache = self.__dict__.setdefault("_guid_cache", {})
        if rating_key in cache:
            return cache[rating_key]
        ids = None
        if rating_key is not None:
            try:
                meta = self.tautulli("get_metadata", rating_key=rating_key)
                guids = list(meta.get("guids") or [])
                if meta.get("guid"):
                    guids.append(meta["guid"])
                ids = {(_GUID_KIND[m.group(1)], m.group(2))
                       for g in guids if isinstance(g, str)
                       for m in [_GUID_RE.search(g)] if m}
            except Exception:
                ids = None
        cache[rating_key] = ids
        return ids

    @staticmethod
    def _series_ids(series):
        ids = set()
        for kind, field in (("tvdb", "tvdbId"), ("tmdb", "tmdbId"),
                            ("imdb", "imdbId")):
            value = series.get(field)
            if value not in (None, "", 0):
                ids.add((kind, str(value).strip().lower()))
        return ids

    def _without_other_shows(self, series, title, index):
        """History under this title, minus rating keys whose ids positively
        differ from the series: a shared id kind and no id in common. Keys
        whose metadata cannot be read are kept.
        """
        by_key = getattr(index, "by_key", {}).get(title, {})
        if series.get("ended") is not True:
            return index.get(title, {})  # blocked anyway: no lookups
        ids = self._series_ids(series)
        kinds = {kind for kind, _ in ids}

        def foreign(key):
            found = self._guid_ids(key) if ids else None
            return (bool(found) and not ids & found
                    and any(kind in kinds for kind, _ in found))

        kept = [users for key, users in by_key.items() if not foreign(key)]
        if len(kept) == len(by_key):
            return index.get(title, {})
        merged = {}
        for users in kept:
            for name, data in users.items():
                user = merged.setdefault(
                    name, {"eps": set(), "last": 0, "when": {}})
                user["eps"] |= data["eps"]
                user["last"] = max(user["last"], data["last"])
                for ep, stopped in data["when"].items():
                    user["when"][ep] = max(user["when"].get(ep, 0), stopped)
        return merged

    def users_for(self, series, index, all_series):
        """The watch history for ONE Sonarr series. A title that appears
        once in Sonarr joins by lowercased title, dropping history whose ids
        belong to a different show. When two
        or more Sonarr series share a title, title cannot tell their
        histories apart, so the join goes by id instead: the series own
        tvdb/tmdb/imdb id against the guids Tautulli metadata lists for
        each rating key under that title. A series matching exactly one
        rating key, that no sibling also matches, gets that key history
        alone; anything else returns a BlockedJoin, which verdict() blocks
        on with a reason naming the duplicate title. Never merges.
        """
        title = (series.get("title") or "").strip().lower()
        siblings = [s for s in all_series
                    if (s.get("title") or "").strip().lower() == title]
        if len(siblings) <= 1:
            return self._without_other_shows(
                series, series["title"].lower(), index)
        by_key = getattr(index, "by_key", {}).get(title, {})
        if not by_key:
            return {}  # no history at all for this title: verdict blocks
        blocked = BlockedJoin(
            "%d Sonarr series share the title %r and no unambiguous id "
            "(tvdb/tmdb/imdb) join to Tautulli history could be made - "
            "blocked rather than merging their watch history"
            % (len(siblings), series.get("title")))

        def matched_keys(candidate):
            ids = self._series_ids(candidate)
            if not ids:
                return []
            return [k for k in by_key
                    if ids & (self._guid_ids(k) or set())]

        mine = matched_keys(series)
        if len(mine) != 1:
            return blocked
        for sibling in siblings:
            if sibling is series or sibling.get("id") == series.get("id"):
                continue
            if mine[0] in matched_keys(sibling):
                return blocked
        return by_key[mine[0]]

    def episode_facts(self, series_id):
        """Sonarr's real episode list, ignoring specials (season 0).

        Returns (missing, upcoming, on_disk_eps): aired but not downloaded,
        not yet aired, and the (season, episode) identifiers of every
        aired episode that has a file - or None for on_disk_eps on any path
        that did not establish it. Counting from the episode list rather
        than from the series statistics avoids two separate traps - see
        docs/References/DevContext.md.

        Raises UnreadableFacts if the response cannot be trusted at all:
        None, not a list, or a real Sonarr series answering with zero
        episodes. This is a membership/type test, not a truthiness test,
        so the three cases stay distinguishable in the message even though
        all three block.
        """
        now = self.now()
        response = self.sonarr("/api/v3/episode?seriesId=%s" % series_id)
        if response is None:
            raise UnreadableFacts(
                "Sonarr returned no response for series %s's episode list"
                % series_id)
        if not isinstance(response, list):
            raise UnreadableFacts(
                "Sonarr returned a %s, not a list, for series %s's episode "
                "list" % (type(response).__name__, series_id))
        if len(response) == 0:
            raise UnreadableFacts(
                "Sonarr returned no episodes for series %s, which is not "
                "a fact about the series" % series_id)
        missing, upcoming, on_disk_eps = [], [], set()
        air_times = self.__dict__.setdefault("_air_times", {})
        air_times[series_id] = {}
        # Display only: verdict() never looks at specials.
        specials = self.__dict__.setdefault("_specials_on_disk", {})
        specials[series_id] = set()
        for episode in response:
            season = _to_int(episode.get("seasonNumber"))
            if season is None:
                raise UnreadableFacts(
                    "Sonarr returned an episode with no season number for "
                    "series %s" % series_id)
            if season == 0:
                if episode.get("hasFile"):
                    specials[series_id].add(
                        (0, _to_int(episode.get("episodeNumber"))))
                continue
            aired, air_time = False, None
            air_date = episode.get("airDateUtc")
            if air_date:
                try:
                    air_time = datetime.datetime.fromisoformat(
                        air_date.replace("Z", "+00:00"))
                    aired = air_time <= now
                except ValueError:
                    aired = False
            label = "S%02dE%02d" % (season, episode.get("episodeNumber", 0))
            if not aired:
                upcoming.append(label)
            elif not episode.get("hasFile"):
                # Deliberately NOT filtered by episode["monitored"]. An
                # unmonitored episode is one Sonarr will not fetch - it is
                # still an episode nobody can watch, and Sonarr's own
                # episodeCount excludes it, which is exactly how a series
                # missing an entire season reads as complete.
                missing.append(label)
            else:
                # Sonarr already returns ints here; coerce anyway so both
                # sides of the join in verdict() are guaranteed comparable.
                key = (season, _to_int(episode.get("episodeNumber")))
                on_disk_eps.add(key)
                air_times[series_id][key] = air_time.timestamp()
        return missing, upcoming, on_disk_eps

    def specials_on_disk(self, series_id):
        """(0, episode) for each special with a file, as the last
        episode_facts() call for this series found them.
        """
        return self.__dict__.get("_specials_on_disk", {}).get(series_id, set())

    def verdict(self, series, users, deep=True):
        """Is this show safe to delete? Returns (safe, [reasons it is not]).

        Unknown blocks. Every path that cannot establish a fact returns a
        reason rather than passing.
        """
        reasons = []

        # A keep tag outranks everything, in the cheap pass too (it is not
        # an episode-list condition, so the prefilter stays weaker).
        keep = self.keep_reason(series)
        if keep:
            return False, [keep]
        protected = self.protected_reason(series)
        if protected:
            return False, [protected]

        if isinstance(users, BlockedJoin):
            return False, [users.reason]

        if not users:
            return False, ["no watch history at all - "
                           "cannot confirm anyone finished it"]

        who = (self.parents_watcher_name() if self.is_parents_tagged(series)
               else self.watcher)
        watcher, several = self.resolve_watcher(users, who)
        if several:
            return False, ["watcher %r matches several Tautulli users (%s) - "
                           "cannot tell whose history to trust"
                           % (who, ", ".join(sorted(several)))]
        if watcher is None:
            return False, ["%s has no watch history for this show"
                           % who]

        # No quiet period (owner decision): a fully watched show is removable
        # at once. A missing last-watched date still blocks, because the
        # date is what says when the watch happened.
        if not users[watcher]["last"]:
            reasons.append("no last-view timestamp - "
                           "cannot tell when it was watched")

        if series.get("ended") is not True:
            reasons.append("still airing (%s) - more episodes are coming"
                           % series.get("status"))

        if deep:
            try:
                missing, upcoming, on_disk_eps = self.episode_facts(series["id"])
            except Exception as exc:
                return False, reasons + [
                    "could not read episode list from Sonarr: %s" % exc]
            if missing:
                reasons.append("%d aired episode(s) never downloaded: %s"
                               % (len(missing), ", ".join(missing[:6])
                                  + (" ..." if len(missing) > 6 else "")))
            if upcoming:
                reasons.append("%d episode(s) not yet aired" % len(upcoming))
            if on_disk_eps is None:
                # Belt-and-braces: episode_facts() raises before returning
                # None today, so this path is not reachable, but the check
                # stays so the contract is self-documenting at the one call
                # site that matters most - a reader sees this and knows
                # emptiness and unreadability are different things here.
                reasons.append("could not establish which episodes are on "
                               "disk")
            elif not on_disk_eps:
                reasons.append("no episodes with files found on disk, "
                               "nothing to verify against.")
            else:
                # A watch from before the episode aired was of something
                # else with the same title. A day of slack covers air dates
                # that are out by a timezone.
                aired_at = self._air_times[series["id"]]
                when = users[watcher].get("when", {})
                watched = {
                    ep for ep in users[watcher]["eps"]
                    if not (when.get(ep) and ep in aired_at
                            and when[ep] < aired_at[ep] - 86400)}
                unwatched = sorted(on_disk_eps - watched)
                if unwatched:
                    labels = ["S%02dE%02d" % (s, e) for s, e in unwatched]
                    reasons.append(
                        "%s never watched %d episode(s) on disk: %s"
                        % (who, len(unwatched),
                           ", ".join(labels[:6])
                           + (" ..." if len(labels) > 6 else "")))
        # else (deep=False): the cheap prefilter in scan() deliberately
        # skips all of the above rather than approximating it with a
        # count. It is only safe because it is *structurally* a weaker
        # predicate than the strict pass - the same function with the
        # episode-list conditions skipped, never a different or
        # approximate test. A count-based approximation (comparing
        # episodeCount to episodeFileCount) can disagree with the strict
        # pass and block a show the strict pass would have passed,
        # silently dropping it from the scan. Permissiveness must be true
        # by construction, not by assertion.

        return (not reasons), reasons


class MovieLibrary(_ServiceClient):
    """Everything Broomarr knows about movies, from Radarr and Tautulli.

    The join is per-instance-cached and two-part: (title, year), never
    title alone - see _movie_key(). A partial view is the whole watch
    signal for a film (there is no per-episode set difference to fall
    back on the way there is on the TV side), so movie_watch_index()
    tracks "started but never finished" as its own distinct state rather
    than collapsing it into "no history".
    """

    KIND = "movie"

    def __init__(self, config, fetch=http_get, now=None):
        super().__init__(config, fetch=fetch, now=now)
        self._movies_cache = None

    def radarr(self, path):
        try:
            return self.fetch(self.cfg["radarr_url"].rstrip("/") + path,
                              # arr-raw-ok: legacy read path kept until its tests move to arrkit; migration pending
                              {"X-Api-Key": self.cfg["radarr_api_key"]})
        except SERVICE_ERRORS as exc:
            raise _wrap_service_error(
                "Radarr", self.cfg["radarr_url"], exc) from exc

    def _read_tags(self):
        return self.radarr("/api/v3/tag")

    def movies(self):
        """Radarr's bulk movie list, cached for this instance's lifetime -
        _duplicate_keys(), movie_facts() and verdict() all need it and a
        scan should not re-fetch it once per movie.
        """
        if self._movies_cache is None:
            self._movies_cache = self.radarr("/api/v3/movie")
        return self._movies_cache

    def refresh(self):
        """Drop the cached Radarr list so the next movies() refetches. A
        long-lived process (the GUI) calls this at the start of every scan;
        without it a Re-scan would judge a stale movie list.
        """
        self._movies_cache = None

    def _duplicate_keys(self):
        """(title, year) keys shared by two or more Radarr movies - both
        must block, since the join cannot tell them apart.
        """
        movies = self.movies()
        built = self.__dict__.get("_duplicates")
        if built and built[0] is movies:  # refresh() brings a new list
            return built[1]
        counts = {}
        for movie in movies:
            key = _movie_key(movie)
            if key is None:
                continue
            counts[key] = counts.get(key, 0) + 1
        duplicates = {key for key, count in counts.items() if count > 1}
        self._duplicates = (movies, duplicates)
        return duplicates

    def movie_watch_index(self):
        """Distinct watch state per film per user, from Tautulli history.

        Returns {(title_lower, year): {user: {"watched": bool, "last": epoch}}}.
        "watched" only becomes True on a row with watched_status >= 1 -
        Tautulli records a partial view as history too, and for a film
        that partial view is the only signal there is, so it must stay
        visible as "started but never finished" rather than vanish into
        "no history at all". A row whose year will not coerce to int is
        skipped entirely, never counted as watched.
        """
        rows = self.tautulli("get_history", media_type="movie",
                             length=50000)["data"]
        index = {}
        for row in rows:
            key = _movie_key(row)
            if key is None:
                continue
            user = index.setdefault(key, {}).setdefault(
                row["friendly_name"], {"watched": False, "last": 0})
            if (row.get("watched_status") or 0) >= 1:
                user["watched"] = True
                user["last"] = max(user["last"], row.get("stopped") or 0)
        return index

    def movie_facts(self, movie_id):
        """MovieFacts for one Radarr movie id, or None if no movie in the
        bulk list has that id - a missing map is None, never a
        MovieFacts of empty/false fields, so a caller cannot mistake "no
        such movie" for "a movie with nothing on disk".
        """
        match = next((m for m in self.movies() if m.get("id") == movie_id),
                     None)
        if match is None:
            return None
        return MovieFacts(on_disk=bool(match.get("hasFile")),
                          released=(match.get("status") == "released"),
                          status=match.get("status"))

    def verdict(self, movie, users):
        """Is this movie safe to delete? Returns (safe, [reasons it is not]).

        Unknown blocks, same as Library.verdict() - every path that
        cannot establish a fact returns a reason rather than passing.

        hasFile and status are read through movie_facts() - Radarr's own
        current bulk list, looked up by id - rather than off whatever
        fields happen to be on the movie dict the caller passed in. A
        caller can be holding a stale in-memory copy (a cached scan, a
        GUI tab open a while); trusting it directly would risk calling a
        since-deleted-on-disk file safe.
        """
        reasons = []

        # A keep tag outranks everything. Checked on the caller's copy AND
        # on Radarr's live list entry, so a stale untagged copy cannot hide
        # a tag added since.
        try:
            live = next((m for m in self.movies()
                         if m.get("id") == movie.get("id")), None)
        except Exception as exc:
            return False, ["could not read movie list from Radarr: %s" % exc]
        parents = False
        for candidate in (movie, live):
            if candidate is not None:
                parents = parents or self.is_parents_tagged(candidate)
                keep = self.keep_reason(candidate)
                if keep:
                    return False, [keep]
                protected = self.protected_reason(candidate)
                if protected:
                    return False, [protected]

        try:
            duplicates = self._duplicate_keys()
        except Exception as exc:
            return False, ["could not read movie list from Radarr: %s" % exc]

        key = _movie_key(movie)
        if key is not None and key in duplicates:
            reasons.append("another movie in Radarr and this one share "
                           "this title and year - cannot tell them apart")

        facts = self.movie_facts(movie.get("id"))
        if facts is None:
            reasons.append("could not find this movie in Radarr's current "
                           "list")
            return False, reasons

        if not facts.on_disk:
            reasons.append("no file on disk")

        status = facts.status
        if status == "released":
            pass
        elif status in RECOGNISED_MOVIE_STATUSES:
            reasons.append("not yet released (status: %s)" % status)
        else:
            reasons.append("unrecognised Radarr status: %r" % status)

        if not users:
            reasons.append("no watch history at all - "
                           "cannot confirm anyone finished it")
        else:
            who = self.parents_watcher_name() if parents else self.watcher
            watcher, several = self.resolve_watcher(users, who)
            if several:
                reasons.append("watcher %r matches several Tautulli users "
                               "(%s) - cannot tell whose history to trust"
                               % (who, ", ".join(sorted(several))))
            elif watcher is None:
                reasons.append("%s has no watch history for this movie"
                               % who)
            elif not users[watcher]["watched"]:
                reasons.append("%s started but never finished this movie"
                               % who)
            else:
                # No quiet period (owner decision); a missing last-watched
                # date still blocks.
                if not users[watcher]["last"]:
                    reasons.append("no last-view timestamp - "
                                   "cannot tell when it was watched")

        return (not reasons), reasons


def _friendly_names(index):
    """Every distinct Tautulli friendly name seen across watch_index()."""
    names = set()
    for users in index.values():
        names.update(users.keys())
    return names


def _warn_if_watcher_unmatched(lib, friendly_names, kind="show"):
    """Trap: a wrong `watcher` in config.json is otherwise indistinguishable
    from a genuinely clean library - every show blocks with "no watch
    history for this show" and nothing hints the config, not the library,
    is wrong. Print a loud warning up front instead of failing silently.
    """
    if any(lib.matches_watcher(n) for n in friendly_names):
        return
    names_desc = (", ".join(sorted(friendly_names)) if friendly_names
                  else "(none - Tautulli returned no watch history at all)")
    print("[WARNING] configured watcher %r matches none of the Tautulli "
          "friendly name(s) seen in history: %s" % (lib.watcher, names_desc))
    print("[WARNING] every %s will block until config.json's 'watcher' "
          "is corrected." % kind)
    print()


def explain(lib, series, users):
    stats = series["statistics"]
    print("=" * 72)
    print("%s   (tvdb %s)" % (series["title"], series.get("tvdbId")))
    print("=" * 72)
    print()
    print("SONARR")
    print("  status            : %s (finished airing: %s)"
          % (series.get("status"), series.get("ended")))
    print("  episodes on disk  : %s of %s aired"
          % (stats["episodeFileCount"], stats["episodeCount"]))
    print("  size on disk      : %.1f GB" % (stats["sizeOnDisk"] / 1e9))
    try:
        missing, upcoming, on_disk_eps = lib.episode_facts(series["id"])
        print("  never downloaded  : %s"
              % (", ".join(missing) if missing else "none"))
        if missing:
            print("  PROTECTION: incomplete series - %d aired episode(s) "
                  "are missing, so this show is protected from removal "
                  "until they are downloaded" % len(missing))
        print("  not yet aired     : %d" % len(upcoming))
        if on_disk_eps is None:
            print("  on disk           : UNAVAILABLE - could not establish "
                  "which episodes have files")
        elif not on_disk_eps:
            print("  on disk           : none - nothing to verify against")
    except Exception as exc:
        print("  episode list      : UNAVAILABLE (%s)" % exc)
    print()
    print("TAUTULLI")
    if isinstance(users, BlockedJoin):
        print("  join blocked: %s" % users.reason)
    elif not users:
        print("  no watch history found for this title")
    for name, user in sorted(users.items(), key=lambda kv: -len(kv[1]["eps"])):
        when = (datetime.datetime.fromtimestamp(user["last"]).strftime("%Y-%m-%d")
                if user["last"] else "unknown")
        print("  %-22s %3d distinct episodes, last viewed %s"
              % (name, len(user["eps"]), when))
    print()
    safe, reasons = lib.verdict(series, users)
    if safe:
        print("VERDICT: safe to delete - %s finished every episode that "
              "exists," % lib.watcher_for(series))
        print("         the series has ended, and nothing is missing or pending.")
    else:
        print("VERDICT: DO NOT DELETE")
        for reason in reasons:
            print("  - %s" % reason)
    print()


def scan(lib):
    print("Scanning library. Sonarr for what exists, Tautulli for who watched it.")
    all_series = lib.series()
    index = lib.watch_index()
    _warn_if_watcher_unmatched(lib, _friendly_names(index))
    print("  %d series in Sonarr, %d with watch history\n"
          % (len(all_series), len(index)))

    # Cheap pass first: only shows the watcher has plausibly finished are
    # worth a per-episode call. Everything else is not a candidate anyway.
    candidates = []
    for series in all_series:
        users = lib.users_for(series, index, all_series)
        cheap_safe, _ = lib.verdict(series, users, deep=False)
        if cheap_safe:
            candidates.append((series, users))

    safe_list, blocked = [], []
    for series, users in candidates:
        ok, reasons = lib.verdict(series, users)
        (safe_list if ok else blocked).append((series, reasons))

    print("=" * 72)
    print("SAFE TO DELETE")
    print("=" * 72)
    if not safe_list:
        print("  nothing")
    for series, _ in sorted(safe_list,
                            key=lambda x: -x[0]["statistics"]["sizeOnDisk"]):
        print("  %-45s %7.1f GB" % (series["title"][:45],
                                    series["statistics"]["sizeOnDisk"] / 1e9))
    total = sum(s["statistics"]["sizeOnDisk"] for s, _ in safe_list) / 1e9
    print("\n  %d show(s), %.1f GB" % (len(safe_list), total))

    if blocked:
        print()
        print("=" * 72)
        print("LOOKED FINISHED, BLOCKED ON A CLOSER LOOK")
        print("=" * 72)
        print("  These are the ones a count-based rule would get wrong.\n")
        for series, reasons in blocked:
            print("  %s" % series["title"])
            for reason in reasons:
                print("      - %s" % reason)
    print("\nThis scan does not delete anything. Delete through Sonarr by "
         "hand, or flag a candidate in the GUI's Hold Queue "
         "(python -m gui.main) to remove it after a confirmed hold.")


def movie_scan(lib):
    """The movie equivalent of scan(): every Radarr movie through
    MovieLibrary.verdict(), joined to Tautulli history by (title, year).

    No cheap prefilter pass here - unlike per-episode Sonarr calls, the
    Radarr movie list and the Tautulli movie history are each one bulk
    call regardless of how many movies are examined, so there is nothing
    a prefilter would save.
    """
    print("Scanning movie library. Radarr for what exists, Tautulli for "
          "who watched it.")
    movies = lib.movies()
    index = lib.movie_watch_index()
    print("  %d movie(s) in Radarr\n" % len(movies))
    _warn_if_watcher_unmatched(lib, _friendly_names(index), kind="movie")

    safe_list, blocked = [], []
    for movie in movies:
        key = _movie_key(movie)
        users = index.get(key, {}) if key else {}
        ok, reasons = lib.verdict(movie, users)
        (safe_list if ok else blocked).append((movie, reasons))

    print("=" * 72)
    print("SAFE TO DELETE")
    print("=" * 72)
    if not safe_list:
        print("  nothing")
    for movie, _ in sorted(safe_list,
                           key=lambda x: -x[0].get("sizeOnDisk", 0)):
        print("  %-45s %7.1f GB" % (movie["title"][:45],
                                    movie.get("sizeOnDisk", 0) / 1e9))
    total = sum(m.get("sizeOnDisk", 0) for m, _ in safe_list) / 1e9
    print("\n  %d movie(s), %.1f GB" % (len(safe_list), total))

    if blocked:
        print()
        print("=" * 72)
        print("BLOCKED")
        print("=" * 72)
        for movie, reasons in blocked:
            print("  %s" % movie["title"])
            for reason in reasons:
                print("      - %s" % reason)
    print("\nThis scan does not delete anything. Delete through Radarr by "
         "hand, or flag a candidate in the GUI's Hold Queue "
         "(python -m gui.main) to remove it after a confirmed hold.")


def print_sources(cfg):
    """Say where each service's url and key came from (never the values)."""
    sources = cfg.get("_sources", {})
    for service, label in (("sonarr", "Sonarr"), ("radarr", "Radarr"),
                           ("tautulli", "Tautulli")):
        print("       %s: %s" % (label, sources.get(service, "unknown")))


def check(lib, movie_lib=None):
    """Read-only, fast config sanity check: no per-episode calls.

    Confirms Sonarr responds and how many series it sees, confirms Tautulli
    responds and how many distinct friendly names appear in history, and
    states whether the configured watcher matches one of them. This is what
    to run before a first --all - unambiguous about pass or fail on each of
    the three points, never a raw traceback. Also checks Radarr, but only
    when movie_lib is given - i.e. only when radarr_url/radarr_api_key are
    both set in config.json.
    """
    print("Checking config.json against Sonarr and Tautulli.")
    print_sources(lib.cfg)
    print()
    all_ok = True

    try:
        count = len(lib.series())
        print("[OK]   Sonarr responded - %d series" % count)
    except SERVICE_ERRORS as exc:
        print("[FAIL] %s" % exc)
        all_ok = False

    if movie_lib is not None:
        try:
            count = len(movie_lib.movies())
            print("[OK]   Radarr responded - %d movie(s)" % count)
        except SERVICE_ERRORS as exc:
            print("[FAIL] %s" % exc)
            all_ok = False
    else:
        print("[SKIP] Radarr not configured, movies skipped")

    friendly_names = set()
    try:
        friendly_names = _friendly_names(lib.watch_index())
        print("[OK]   Tautulli responded - %d distinct friendly name(s) "
              "in history" % len(friendly_names))
    except SERVICE_ERRORS as exc:
        print("[FAIL] %s" % exc)
        all_ok = False

    if any(lib.matches_watcher(n) for n in friendly_names):
        print("[OK]   watcher %r matches a Tautulli friendly name"
              % lib.watcher)
    else:
        names_desc = (", ".join(sorted(friendly_names)) if friendly_names
                      else "(none seen)")
        print("[FAIL] watcher %r matches none of the friendly name(s) "
              "seen: %s" % (lib.watcher, names_desc))
        all_ok = False

    print()
    print("PASS - config.json looks correct." if all_ok else
          "FAIL - fix the item(s) above before running --all.")
    return all_ok


USAGE = """\
Broomarr - which TV shows and movies are actually safe to delete?

  python src/broomarr.py --all              scan TV, and movies if Radarr is configured
  python src/broomarr.py --movies           scan movies only (needs radarr_url/radarr_api_key)
  python src/broomarr.py "Some Show"        explain one show
  python src/broomarr.py --check            check config.json against every configured service
  python src/broomarr.py --help             show this message
  python src/queue_cli.py --flag "Title"    flag one safe show into the Hold Queue (--flag-movie for movies)
  python src/queue_cli.py --queue           list the Hold Queue and History
  python src/queue_cli.py --cancel <id|title>  cancel a PENDING item

This command-line scan never deletes anything - it only ever prints a list;
you delete through Sonarr or Radarr yourself. Removing something for real
happens through the GUI (python -m gui.main): you press Remove on a safe
row and confirm one dialog, and only then is anything deleted.
"""


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(USAGE)
        return 1
    if argv[0] in ("--help", "-h"):
        print(USAGE)
        return 0

    print(buildinfo.format_line(buildinfo.describe()), file=sys.stderr)
    cfg = load_config()
    lib = Library(cfg)
    movie_lib = MovieLibrary(cfg) if cfg.get("radarr_url") else None

    if argv[0] == "--check":
        return 0 if check(lib, movie_lib) else 1

    try:
        if argv[0] == "--all":
            scan(lib)
            if movie_lib is not None:
                print()
                movie_scan(movie_lib)
            return 0

        if argv[0] == "--movies":
            if movie_lib is None:
                print("[ERROR] Radarr is not configured in config.json - "
                      "set radarr_url and radarr_api_key to use --movies.")
                return 1
            movie_scan(movie_lib)
            return 0

        wanted = " ".join(argv).lower()
        all_series = lib.series()
        matches = [s for s in all_series if wanted in s["title"].lower()]
        if not matches:
            print("No Sonarr series matching %r" % wanted)
            return 1
        index = lib.watch_index({s["title"].lower() for s in matches})
        # Run as a script this module is __main__; stale must share it, not
        # import a second copy with its own exception and join classes.
        sys.modules.setdefault("broomarr", sys.modules[__name__])
        import stale
        for series in matches:
            explain(lib, series, lib.users_for(series, index, all_series))
            print("  " + stale.explain_line(lib, series))
        return 0
    except SERVICE_ERRORS as exc:
        print("[ERROR] %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
