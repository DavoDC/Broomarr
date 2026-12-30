"""The one spelling rule for the two library names: 'Movie(s)' and
'TV Show(s)'."""
import re

_NAMES = re.compile(r"\b(?:tv[ -]shows?|movies?)\b", re.IGNORECASE)
_RIGHT = {"Movie", "Movies", "TV Show", "TV Shows"}
_HIDDEN = re.compile(r"<(script|style|i)\b.*?</\1>|<[^>]*>", re.IGNORECASE | re.DOTALL)


def problems(text):
    """The wrongly cased names in a piece of text, in order."""
    return [found for found in _NAMES.findall(text) if found not in _RIGHT]


def page_problems(html):
    """The same for what a saved page shows: markup, scripts and icon names
    left out."""
    return problems(_HIDDEN.sub(" ", html))
