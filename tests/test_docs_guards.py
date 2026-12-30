"""WS-145: docs link and naming guards. Every relative markdown link points at
a file that exists, docs/ has the layout the repo documents, and the UI design
entry exists and is UI-only."""
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*\.md$")
TOP_ALLOWED = {"ALTERNATIVES.md", "DESIGN.md"}


def md_files(root=REPO):
    out = subprocess.run(["git", "ls-files", "--cached", "--others",
                          "--exclude-standard", "*.md"], cwd=root,
                         capture_output=True, text=True).stdout
    return sorted(p for p in out.splitlines() if (root / p).is_file())


def broken_links(root=REPO, files=None):
    bad = []
    for rel in (files if files is not None else md_files(root)):
        fenced = False
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        for n, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            if fenced:
                continue
            for target in LINK.findall(line):
                target = target.split("#")[0].split("?")[0]
                if (not target or "://" in target
                        or target.startswith(("mailto:", "data:"))
                        or any(c in target for c in "<>{}*")):
                    continue
                base = root if target.startswith("/") else (root / rel).parent
                if not (base / target.lstrip("/")).resolve().exists():
                    bad.append("%s:%d: %s" % (rel, n, target))
    return bad


def bad_doc_names(docs):
    bad = []
    for p in sorted(docs.iterdir()):
        if p.is_file() and p.name not in TOP_ALLOWED:
            bad.append("docs/%s: top level holds only %s" % (
                p.name, ", ".join(sorted(TOP_ALLOWED))))
    for f in sorted(p for d in docs.iterdir() if d.is_dir()
                    for p in d.rglob("*.md")):
        if not NAME.match(f.name):
            bad.append("%s: letters, digits and hyphens only" % f.name)
    return bad


def test_every_relative_markdown_link_resolves():
    assert broken_links() == []


def test_the_link_check_catches_a_broken_link(tmp_path):
    (tmp_path / "a.md").write_text("[ok](a.md) [gone](nope.md) [web](https://x.org)")
    assert broken_links(tmp_path, ["a.md"]) == ["a.md:1: nope.md"]


def test_readme_headings_name_achievements_not_trouble():
    """A heading like "What makes this difficult" reads as a list of issues."""
    headings = [line for line in (REPO / "README.md").read_text(
        encoding="utf-8").splitlines() if line.startswith("#")]
    assert not [h for h in headings if re.search(
        r"(?i)difficult|\bhard\b|problems?$|issues|struggle", h)]
    assert "## Challenges overcome" in headings


def test_readme_shows_the_program_icon_and_a_screenshot():
    """What Sonarr-style READMEs lead with: the icon in the title, then the app."""
    lines = (REPO / "README.md").read_text(encoding="utf-8").splitlines()
    assert 'src="assets/icon.svg"' in lines[0]
    assert any("](assets/screenshot.png)" in line for line in lines[:12])
    assert (REPO / "assets/screenshot.png").is_file()


def test_the_readme_icon_is_the_one_the_app_serves():
    from gui import favicon
    assert (REPO / "assets/icon.svg").read_text(
        encoding="utf-8").strip() == favicon.svg()


def test_docs_layout_and_names():
    assert bad_doc_names(REPO / "docs") == []


def test_the_name_check_catches_bad_names(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "stray.md").write_text("x")
    (tmp_path / "sub" / "Bad_Name.md").write_text("x")
    assert len(bad_doc_names(tmp_path)) == 2


def test_backend_design_docs_live_in_references():
    assert (REPO / "docs/References/reclaim-backend-design.md").is_file()
    assert (REPO / "docs/References/build-brief.md").is_file()
    assert not (REPO / "docs/design/reclaim-backend-design.md").exists()
    assert not (REPO / "docs/design/build-brief.md").exists()


def test_design_entry_is_ui_only_and_points_at_the_spec():
    text = (REPO / "docs/DESIGN.md").read_text(encoding="utf-8")
    assert "docs/design/gui-design.md" in text
    assert "gui/tokens.py" in text
    assert "://" not in text
