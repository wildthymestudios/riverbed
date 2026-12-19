"""Check that the docs say only what the tools do.

Each test reads a doc as text and checks one claim or one style rule.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "skills" / "focused-read" / "README.md"
RULES = ROOT / "skills" / "focused-read" / "rules.json"
PROSE = [
    ROOT / "README.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "docs" / "about.md",
    ROOT / "skills" / "focused-read" / "SKILL.md",
    GUIDE,
]


def read(path):
    return path.read_text(encoding="utf-8")


def prose(path):
    """Return a doc's text without its fenced code blocks, which hold real output."""
    return re.sub(r"^```.*?^```", "", read(path), flags=re.S | re.M)


def rules_with_path(node):
    """Yield every rule in rules.json that matches on the file path."""
    if isinstance(node, dict):
        if "name" in node and "path" in node:
            yield node
        for value in node.values():
            yield from rules_with_path(value)
    elif isinstance(node, list):
        for value in node:
            yield from rules_with_path(value)


# Claims


def test_guide_lists_every_path_rule_that_stops():
    """The guide names one bullet per path rule whose pile is Stop."""
    path_stops = [r for r in rules_with_path(json.loads(read(RULES))) if r.get("pile") == "stop"]
    text = prose(GUIDE)
    assert "Stop on their own" in text, "the guide does not say some Stops come from the path"
    section = text.split("Stop on their own", 1)[1].split("The rest come from", 1)[0]
    bullets = [ln for ln in section.splitlines() if ln.startswith("- ")]
    assert len(bullets) == len(path_stops), (bullets, [r["name"] for r in path_stops])


def test_no_doc_calls_a_pile_safe():
    """The rules cannot know a hunk is safe, so no doc says Skim is safe."""
    for path in PROSE:
        text = prose(path).lower()
        for phrase in ("safe to skip", "safe to ship"):
            assert phrase not in text, f"{path.name}: {phrase}"


def test_contributing_names_the_size_check_as_github_lists_it():
    """GitHub lists the job as `size`, so CONTRIBUTING does not call it `size-check`."""
    assert "`size-check` check" not in read(ROOT / "CONTRIBUTING.md")


# Style


def test_prose_has_no_em_or_en_dashes():
    """Docs use a colon, comma or new sentence instead of a dash."""
    for path in PROSE:
        for n, line in enumerate(prose(path).splitlines(), 1):
            assert not re.search("[–—]| -- ", line), f"{path.name}:{n}: {line}"


def test_docs_state_what_the_tools_do_without_flourish():
    """Narrative lines that were rewritten stay out of the docs and manifests."""
    flourish = [
        "finds its way without you steering",
        "That's subtraction",
        "That's one mode, not the whole idea",
        "Riverbed grows alongside",
        "shouldn't burn you out",
        "the call stays yours",
    ]
    files = PROSE + [ROOT / ".claude-plugin" / "plugin.json", ROOT / ".claude-plugin" / "marketplace.json"]
    for path in files:
        text = read(path)
        for phrase in flourish:
            assert phrase not in text, f"{path.name}: {phrase}"


def test_public_tests_name_no_private_documents():
    """Test docstrings describe the check, not a planning document outside the repo."""
    assert "from the brief" not in read(ROOT / "evals" / "test_focused_read.py")


def test_changelog_version_headings_resolve():
    """A bracketed version heading has a link definition, so the brackets do not render as text."""
    text = read(ROOT / "CHANGELOG.md")
    defined = set(re.findall(r"^\[([^\]]+)\]: ", text, re.M))
    for version in re.findall(r"^## \[([^\]]+)\]", text, re.M):
        assert version in defined, f"## [{version}] has no link definition"


def test_changelog_lines_are_wrapped():
    """CHANGELOG prose lines wrap at 80 characters, apart from link definitions."""
    for n, line in enumerate(read(ROOT / "CHANGELOG.md").splitlines(), 1):
        if not line.startswith("["):
            assert len(line) <= 80, f"CHANGELOG.md:{n} is {len(line)} characters"
