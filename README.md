# <img width="28" src="assets/icon.svg" alt=""> Broomarr

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/G2G31WKOCN)

**Free disk space without deleting something somebody was halfway through.** Broomarr reads Sonarr, Radarr and Tautulli, and shows which TV Shows and movies the watcher has actually finished.

![A show's checks before removal, on demo data](assets/screenshot.png)

## Features

- **Safe list:** only titles fully watched with nothing left to air.
- **Media drive space:** the Dashboard shows how much room is free on the drive behind your libraries, turning amber at 85% used and red at 95%.
- **You delete, never a timer:** press Remove, read the checks, confirm. Everything is re-checked live first.
- **Unwatched list:** what nobody watched. The TV Shows and Movies tabs each switch between Watched (the safe list) and Unwatched. A TV show is Unwatched when nobody ever played it 60+ days after it arrived, or when at most one episode was played and that was 90+ days ago. A movie is Unwatched when nobody ever played it 60+ days after it arrived, or when every play of it stopped in the first 15% of the film, the plays add up to under 15 minutes, and the last one was 90+ days ago. Each card says how long it has sat unwatched, counted from the last play or from arrival if never played; the popup shows the arrival date, last play and who. The Unwatched button's tooltip states the same days in short plain words, and warns that offline viewing may not be recorded. The list opens with the longest unwatched first. Same confirm, re-checked live by the same rules.
- **Search:** one box for every TV show and movie in Sonarr and Radarr (up to 50 matches). Each result shows the year and says Watched, Unwatched, Protected, or Not on a list with the reason. Watched and Unwatched open the same popup as the review tabs. A title on no list, with files on disk, can be removed only after you tick "I watched this elsewhere" in a popup that lists who played it and when, partial plays and their progress included; the same live checks run again before anything is deleted, and any new play since the popup opened stops it. No removal is offered when the history cannot be trusted: another title with the same name, a movie with no year, or a history that is empty or longer than one read. Protected titles are never removable from Search.
- **Clears Seerr too (optional):** a removed title stops showing as available there, so it can be requested again. This works with Seerr's CSRF protection on too. History's details show the result beside the file status: cleared, not tracked there, or not cleared (clear it in Seerr by hand). Requested titles also link to their Seerr page, to check before and after. If that link lands on Seerr's home page, Seerr's CSRF protection is withholding your login from a click that came from another site: open Broomarr on the same host name as Seerr, or paste the address into the address bar.
- **Checks the space really came back:** after a removal, says if the files are still on disk or only in a recycle bin.
- **Clear several at once:** press Select, tick posters (Shift-click for a whole range), check one summary, confirm once. It lists what went and what was skipped.
- **Protect:** keep a favourite for good, tagged `keep` in Sonarr or Radarr so you can see it there.
- **Explains itself:** every blocked title says why, and every change is logged with who made it (`data/logs/actions.log`).
- **A link per title:** opening a title puts its own address in the browser bar, so pasting it or reloading opens that tab with the title's popup showing.
- **Web interface and command line.** `--demo` tries it on invented data.

## What it checks

A show is safe only when all of these hold:

| # | Condition | It blocks when |
|---|---|---|
| 1 | The watcher has history for the show | they never started it |
| 2 | Every episode on disk is fully watched by them | any is unwatched or partly watched |
| 3 | Every aired episode is on disk | a season was never fetched |
| 4 | No episodes are still to be broadcast | more are coming |
| 5 | Sonarr says the series has finished | it is still running |
| 6 | The last view is dated | there is no date |

A movie needs a file, a released status and a dated, finished view. There is no waiting period.

The Unwatched view has its own rules and never loosens these. Anything unreadable, a title that cannot be told apart from another, a title older than the Tautulli history, or a cut-short history keeps it off the list.

`keep` tags, protected titles or genres, and Protect always block. A `parents` tag makes the parents' history decide. Details: [docs/References/reference.md](docs/References/reference.md#what-blocks).

## Quick start

Python 3.8 or newer. The command line needs nothing else; the web interface needs `pip install -r gui/requirements.txt`.

```
git clone https://github.com/DavoDC/Broomarr.git
cd Broomarr
copy config\config.example.json config\config.json
```

Fill in `config/config.json` (gitignored; [every field](docs/References/reference.md#configuration)), then:

```
python src/broomarr.py --check     confirms the services answer and the watcher exists
python src/broomarr.py --all       scan
python -m gui.main                 web interface at http://localhost:8472
```

On Windows use `scripts\run.bat` or `scripts\run-gui.bat`. More commands: [usage](docs/References/reference.md#command-line).

## Challenges overcome

**An unknown value blocks.** Many rule engines skip a condition they cannot evaluate, which silently switches a safety check off. Here a missing history, timestamp or service means do not delete.

**No decision comes from a count.** Episodes are compared one by one. Sonarr's `episodeCount` and `episodeFileCount` both exclude unmonitored episodes, so they can agree while a whole season is missing.

**The media server cannot know what is missing.** Plex, Jellyfin and Emby only see downloaded episodes, so a half-fetched series looks fully watched. Broomarr asks Sonarr. The [full argument](docs/References/DevContext.md) includes why [Maintainerr](https://github.com/jorenn92/Maintainerr) was replaced.

**Titles are not identities.** Remakes share a name, so same-titled shows are joined by tvdb, tmdb or imdb id, and block if that fails.

**Deleting has to be right every time.** The decision engine (`src/broomarr.py`) cannot delete. The separate removal path (`src/reclaim.py`) refuses stale scans, aborts when over its caps, deletes smallest first and verifies it before continuing, and records each removal immediately with the build that made it.

## Tests

```
python -m pytest tests -q
```

Mostly deletions that must not happen.

To find failures in the app's own logs without waiting for a report, run `python scripts/check_logs.py` (add `--since` with an ISO time to look at recent runs only). It lists failed actions, tracebacks and removals that never reached Seerr, and exits 1 when it finds any.

## Status

**Active development.** [MIT licence](LICENSE).
