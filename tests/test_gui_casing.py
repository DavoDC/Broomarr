"""'Movie(s)' and 'TV Show(s)' are always capitalised wherever a person reads
them. Two nets: every sentence in the GUI source (covers toasts and dialogs a
screenshot never opens), and the text of each captured page (scripts/capture.py
calls the same rule)."""
import ast
import pathlib

from gui import casing

GUI = pathlib.Path(__file__).resolve().parent.parent / "gui"


def test_the_rule_flags_wrong_case_only():
    assert casing.problems("443 movies in Radarr") == ["movies"]
    assert casing.problems("Review movie") == ["movie"]
    assert casing.problems("a TV show and tv " + "shows") == ["TV show", "tv " + "shows"]
    assert casing.problems("Movies and TV Shows. A window shows why.") == []


def test_page_text_ignores_markup_and_scripts():
    html = '<i class="q-icon">movie</i><script>"movies"</script><div class="movies">2 movies<b>x</b></div>'
    assert casing.page_problems(html) == ["movies"]


def _sentences(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(n.value) for n in ast.walk(tree)
                  if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and " " in node.value and id(node) not in docstrings):
            yield node.lineno, node.value


def test_no_sentence_in_the_gui_source_has_them_in_lower_case():
    bad = ["%s:%d %r" % (path.name, line, text)
           for path in sorted(GUI.glob("*.py")) if path.name != "casing.py"
           for line, text in _sentences(path) if casing.problems(text)]
    assert not bad, "\n".join(bad)


def test_counted_words_are_capitalised():
    """plural(n, "movie") is one word, so the sentence scan never sees it."""
    bad = ["%s:%d" % (path.name, node.lineno)
           for path in sorted(GUI.glob("*.py"))
           for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
           if isinstance(node, ast.Call)
           and getattr(node.func, "id", getattr(node.func, "attr", "")) == "plural"
           for arg in node.args[1:]
           if isinstance(arg, ast.Constant) and casing.problems(str(arg.value))]
    assert not bad, bad
