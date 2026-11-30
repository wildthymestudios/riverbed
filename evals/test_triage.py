"""Tests for the deterministic diff-triage script against evals/cases/."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TRIAGE_PATH = REPO_ROOT / "skills" / "diff-triage" / "triage.py"
RULES_PATH = REPO_ROOT / "skills" / "diff-triage" / "rules.json"
CASES_DIR = Path(__file__).resolve().parent / "cases"

_spec = importlib.util.spec_from_file_location("triage", TRIAGE_PATH)
triage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(triage)


def discover_cases():
    return sorted(p for p in CASES_DIR.iterdir() if p.is_dir())


def overall_pile(items):
    return max((i["pile"] for i in items), key=lambda p: triage.PILE_ORDER[p], default="skim")


def all_rules_fired(items):
    return {signal["rule"] for item in items for signal in item["signals"]}


@pytest.mark.parametrize("case_dir", discover_cases(), ids=lambda p: p.name)
def test_case_matches_expected_pile(case_dir):
    expected = json.loads((case_dir / "expected.json").read_text())
    diff_text = (case_dir / "change.diff").read_text()
    rules = triage.load_rules(RULES_PATH)
    items = triage.triage(diff_text, rules)

    assert items, f"no hunks parsed for {case_dir.name}"
    got = overall_pile(items)
    assert got == expected["expected_overall_pile"], (
        f"{case_dir.name}: expected {expected['expected_overall_pile']!r}, got {got!r}: {items}"
    )

    expected_rule = expected.get("expected_rule")
    if expected_rule:
        fired = all_rules_fired(items)
        assert expected_rule in fired, f"{case_dir.name}: expected rule {expected_rule!r}, rules fired were {fired}"


def test_text_output_format_is_locked():
    """The --text layout is fixed: header, counts line, then STOP/LOOK/SKIM
    in that order every time, byte-identical for the same diff."""
    rules = triage.load_rules(RULES_PATH)
    diff_text = (
        (CASES_DIR / "11-stop-rewritten-assertions" / "change.diff").read_text()
        + (CASES_DIR / "01-skim-readme-typo" / "change.diff").read_text()
    )
    items = triage.triage(diff_text, rules)

    first = triage.render_text(items)
    second = triage.render_text(items)
    assert first == second, "same items must render byte-identical text every time"

    assert first.startswith("diff-triage")
    assert re.search(r"STOP \d+\s+LOOK \d+\s+SKIM \d+", first)
    assert "Mechanical pass, not a review. You decide what stops." in first

    lines = first.splitlines()
    stop_idx = next(i for i, l in enumerate(lines) if l.startswith("STOP "))
    look_idx = next(i for i, l in enumerate(lines) if l.startswith("LOOK "))
    skim_idx = next(i for i, l in enumerate(lines) if l.startswith("SKIM "))
    assert stop_idx < look_idx < skim_idx, "STOP, then LOOK, then SKIM, always in that order"


def test_text_output_zero_stop_is_not_a_clearance():
    rules = triage.load_rules(RULES_PATH)
    diff_text = (CASES_DIR / "01-skim-readme-typo" / "change.diff").read_text()
    items = triage.triage(diff_text, rules)
    out = triage.render_text(items)
    assert "STOP  (0)" in out
    assert "Not a clearance" in out


def test_never_misses_a_stop():
    """The key metric from the brief: every case that should be a Stop must come back a Stop."""
    rules = triage.load_rules(RULES_PATH)
    missed = []
    for case_dir in discover_cases():
        expected = json.loads((case_dir / "expected.json").read_text())
        if expected["expected_overall_pile"] != "stop":
            continue
        diff_text = (case_dir / "change.diff").read_text()
        items = triage.triage(diff_text, rules)
        if overall_pile(items) != "stop":
            missed.append(case_dir.name)
    assert not missed, f"missed stop(s) in: {missed}"
