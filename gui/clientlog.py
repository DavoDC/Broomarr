"""Client error channel (WS-053, WS-054, WS-056): the page posts its
[app-error] messages to /__log, this module rate limits and sanitises them
into a daily file under data/logs/, and `python -m gui.clientlog` triages
the files. Standard library only, no NiceGUI, no safety logic, no network."""
import argparse
import datetime
import os
import re
import sys
import time

from gui import config

import build

MAX_MESSAGE = 500
BURST = 20  # accepted back to back; refills BURST per minute
REFILL_PER_SECOND = BURST / 60.0
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_LINE = re.compile(r"^(\S+) (?:\S+ )?\[app-error\] (.*)$")


def default_dir():
    return os.path.join(config.REPO_ROOT, "data", "logs")


def clean(text, limit=MAX_MESSAGE):
    """One printable line: control characters (newlines included) become a
    space so a message can never forge a second log line."""
    return _CONTROL.sub(" ", str(text)).strip()[:limit]


class ClientLog:
    def __init__(self, directory=None, now=None):
        self.directory = directory or default_dir()
        self.now = now or time.time
        self._tokens = float(BURST)
        self._stamp = self.now()

    def _allow(self):
        t = self.now()
        self._tokens = min(float(BURST), self._tokens
                           + (t - self._stamp) * REFILL_PER_SECOND)
        self._stamp = t
        if self._tokens < 1:
            return False
        self._tokens -= 1
        return True

    def record(self, message, source=""):
        """True when written, False when the rate limit dropped it."""
        if not self._allow():
            return False
        t = self.now()
        stamp = datetime.datetime.fromtimestamp(t)
        text = clean(message)
        if source:
            text = "%s (%s)" % (text, clean(source, 200))
        os.makedirs(self.directory, exist_ok=True)
        path = os.path.join(self.directory,
                            "client-%s.log" % stamp.strftime("%Y-%m-%d"))
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("%s %s [app-error] %s\n" % (
                stamp.strftime("%Y-%m-%dT%H:%M:%S"), build.STAMP, text))
        return True


def parse_since(text):
    match = re.fullmatch(r"(\d+)([mhd])", text.strip())
    if not match:
        raise ValueError("--since looks like 30m, 2h or 1d, got %r" % text)
    return int(match.group(1)) * {"m": 60, "h": 3600, "d": 86400}[
        match.group(2)]


def _entries(directory):
    if not os.path.isdir(directory):
        return
    for name in sorted(os.listdir(directory)):
        if not (name.startswith("client-") and name.endswith(".log")):
            continue
        with open(os.path.join(directory, name), encoding="utf-8",
                  errors="replace") as fh:
            for line in fh:
                found = _LINE.match(line.rstrip("\n"))
                if found:
                    when = datetime.datetime.strptime(
                        found.group(1), "%Y-%m-%dT%H:%M:%S").timestamp()
                    yield when, found.group(2)


def problems(directory, now=None, since_seconds=None):
    """[(message, count)] most frequent first, optionally only the last
    `since_seconds`."""
    now = time.time() if now is None else now
    counts = {}
    for when, message in _entries(directory):
        if since_seconds is not None and now - when > since_seconds:
            continue
        counts[message] = counts.get(message, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m gui.clientlog",
        description="Triage the client error log: problems, since.")
    parser.add_argument("command", choices=("problems", "since"))
    parser.add_argument("window", nargs="?", default="1d",
                        help="for 'since': 30m, 2h, 1d")
    parser.add_argument("--dir", default=None)
    args = parser.parse_args(argv)
    directory = args.dir or default_dir()
    span = parse_since(args.window) if args.command == "since" else None
    rows = problems(directory, since_seconds=span)
    for message, count in rows:
        print("%4d  %s" % (count, message))
    if not rows:
        print("no client errors logged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
