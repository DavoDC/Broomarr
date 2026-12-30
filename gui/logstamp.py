"""Put the time and the running build on every line the server prints, so
data/logs/gui_<port>.log can say which code wrote what."""
import datetime
import sys

import build


class Stamped:
    """A text stream that prefixes each new line. Everything else is passed
    through to the wrapped stream."""

    def __init__(self, raw):
        self.raw = raw
        self._at_start = True

    def write(self, text):
        for piece in text.splitlines(keepends=True):
            if self._at_start:
                now = datetime.datetime.now().astimezone()
                self.raw.write("%s %s " % (now.isoformat(timespec="seconds"),
                                           build.STAMP))
            self.raw.write(piece)
            self._at_start = piece.endswith(("\n", "\r"))
        return len(text)

    def __getattr__(self, name):
        return getattr(self.raw, name)


def install():
    """Stamp stdout and stderr, unless a person is watching them."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is not None and not stream.isatty():
            setattr(sys, name, Stamped(stream))
