"""Tests for the deterministic focused-read script against evals/cases/."""
import html
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
FOCUSED_READ_PATH = REPO_ROOT / "skills" / "focused-read" / "focused_read.py"
RULES_PATH = REPO_ROOT / "skills" / "focused-read" / "rules.json"
CASES_DIR = Path(__file__).resolve().parent / "cases"

# Fake keys for the secret tests, built at run time so this file holds no
# key-shaped literal. This is fake: not a real token, made up for this test.
# They have a real key's shape but repeat a short pattern, so they read as
# made up: a Stop in product code, nothing in a test file or test data.
FAKE_GITHUB_TOKEN = "ghp_" + "Ab1" * 12
FAKE_AWS_KEY = "AKIA" + "AB12" * 4


def _random_looking_key(prefix, length, alphabet="ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"):
    """A fake key that looks random, drawn with a fixed seed at run time.
    This is fake: not a real token, made up for this test."""
    rng = random.Random(f"{prefix}{length}")
    while True:
        body = "".join(rng.choice(alphabet) for _ in range(length))
        # Draw again until it mixes letters and digits, as a real key does.
        if re.search(r"\d", body) and re.search(r"[A-Za-z]", body):
            return prefix + body


# Fake keys that look real: a Stop even in a test file or test data.
RANDOM_GITHUB_TOKEN = _random_looking_key("ghp_", 36)
RANDOM_AWS_KEY = _random_looking_key("AKIA", 16, "ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
# The example key in AWS's own documentation.
AWS_EXAMPLE_KEY = "AKIA" + "IOSFODNN7EXAMPLE"

_spec = importlib.util.spec_from_file_location("focused_read", FOCUSED_READ_PATH)
focused_read = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(focused_read)


def discover_cases():
    return sorted(p for p in CASES_DIR.iterdir() if p.is_dir())


def overall_pile(items):
    return max((i["pile"] for i in items), key=lambda p: focused_read.PILE_ORDER[p], default="skim")


def all_rules_fired(items):
    return {signal["rule"] for item in items for signal in item["signals"]}


def triage_diff(diff_text):
    rules = focused_read.load_rules(RULES_PATH)
    return focused_read.triage(diff_text, rules)


def make_file_diff(path, removed_line, added_line, start=18, status_header=None):
    header = status_header or f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644"
    return (
        f"{header}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -{start},1 +{start},1 @@\n"
        f"-{removed_line}\n"
        f"+{added_line}\n"
    )


@pytest.mark.parametrize("case_dir", discover_cases(), ids=lambda p: p.name)
def test_case_matches_expected_pile(case_dir):
    expected = json.loads((case_dir / "expected.json").read_text())
    diff_text = (case_dir / "change.diff").read_text()
    items = triage_diff(diff_text)

    assert items, f"no hunks parsed for {case_dir.name}"
    got = overall_pile(items)
    assert got == expected["expected_overall_pile"], (
        f"{case_dir.name}: expected {expected['expected_overall_pile']!r}, got {got!r}: {items}"
    )

    expected_rule = expected.get("expected_rule")
    if expected_rule:
        fired = all_rules_fired(items)
        assert expected_rule in fired, f"{case_dir.name}: expected rule {expected_rule!r}, rules fired were {fired}"


# Optional keys in expected.json, for cases where one overall pile says too little:
#   expected_files          {path: pile}, the pile of each named file (its worst hunk)
#   not_expected_rules      rules that must not fire on any hunk
#   text_must_not_contain   strings the --text report must not contain
#   read_order_starts_with  the first rows of READ IN THIS ORDER, in order
@pytest.mark.parametrize("case_dir", discover_cases(), ids=lambda p: p.name)
def test_case_matches_expected_details(case_dir):
    expected = json.loads((case_dir / "expected.json").read_text())
    items = triage_diff((case_dir / "change.diff").read_text())
    for path, pile in expected.get("expected_files", {}).items():
        piles = [i["pile"] for i in items if i["file"] == path]
        assert piles, f"{case_dir.name}: no hunks for {path}"
        got = max(piles, key=lambda p: focused_read.PILE_ORDER[p])
        assert got == pile, f"{case_dir.name}: {path} expected {pile!r}, got {got!r}"
    fired = all_rules_fired(items)
    for rule in expected.get("not_expected_rules", []):
        assert rule not in fired, f"{case_dir.name}: rule {rule!r} must not fire"
    out = focused_read.render_text(items, (case_dir / "task.txt").read_text().strip())
    for text in expected.get("text_must_not_contain", []):
        assert text not in out, f"{case_dir.name}: report must not contain {text!r}"
    starts = expected.get("read_order_starts_with", [])
    if starts:
        locations = [r["location"] for r in focused_read.build_rows(items)]
        assert locations[: len(starts)] == starts, f"{case_dir.name}: read order starts {locations[: len(starts)]}"


@pytest.mark.parametrize("case_dir", discover_cases(), ids=lambda p: p.name)
def test_read_order_keeps_code_before_config_docs_and_tests(case_dir):
    rows = focused_read.build_rows(triage_diff((case_dir / "change.diff").read_text()))
    for pile in ("stop", "look"):
        roles = [focused_read.ROLE_ORDER.index(r["role"]) for r in rows if r["pile"] == pile]
        assert roles == sorted(roles), f"{case_dir.name}: {pile} rows out of role order"


def test_never_misses_a_stop():
    """Every Stop case must come back a Stop."""
    missed = []
    for case_dir in discover_cases():
        expected = json.loads((case_dir / "expected.json").read_text())
        if expected["expected_overall_pile"] != "stop":
            continue
        diff_text = (case_dir / "change.diff").read_text()
        items = triage_diff(diff_text)
        if overall_pile(items) != "stop":
            missed.append(case_dir.name)
    assert not missed, f"missed stop(s) in: {missed}"


def test_text_output_is_byte_identical_across_runs():
    diff_text = (
        (CASES_DIR / "11-stop-rewritten-assertions" / "change.diff").read_text()
        + (CASES_DIR / "01-skim-readme-typo" / "change.diff").read_text()
    )
    items = triage_diff(diff_text)
    first = focused_read.render_text(items, "example task")
    second = focused_read.render_text(items, "example task")
    assert first == second, "same items must render byte-identical text every time"


def test_text_output_has_no_checklist_or_disclaimer():
    diff_text = (CASES_DIR / "08-stop-secret-added" / "change.diff").read_text()
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "ship the shipping config")
    html_out = focused_read.render_html(items, "ship the shipping config")
    for text in (out, html_out):
        assert "BEFORE YOU MERGE" not in text
        assert "Mechanical pass" not in text
        assert "safe to merge" not in text.lower()


def test_task_line_present_or_placeholder():
    diff_text = (CASES_DIR / "01-skim-readme-typo" / "change.diff").read_text()
    items = triage_diff(diff_text)

    with_task = focused_read.render_text(items, "Fix the typo")
    assert with_task.startswith("Task: Fix the typo")

    without_task = focused_read.render_text(items, None)
    assert without_task.startswith("Task: (not provided; pass --task to include it)")


def test_drop_column_reason_captures_column_name():
    diff_text = (CASES_DIR / "07-stop-migration-drop-column" / "change.diff").read_text()
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "drop legacy sku")
    assert "drops column legacy_sku, lines 1-7" in out


def test_new_function_reason_captures_function_name():
    diff_text = (CASES_DIR / "03-look-new-discount-function" / "change.diff").read_text()
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "add discount helper")
    assert "adds apply_percentage_discount(), lines 15-21" in out


def test_new_test_function_reason():
    diff_text = (
        "diff --git a/tests/test_discount.py b/tests/test_discount.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/tests/test_discount.py\n"
        "+++ b/tests/test_discount.py\n"
        "@@ -1,0 +1,2 @@\n"
        "+def test_zero_percent_is_noop():\n"
        "+    assert apply_percentage_discount(100, 0) == 100\n"
    )
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "add discount tests")
    assert "new tests, lines 1-2" in out


def test_new_file_with_new_function_phrase():
    diff_text = (
        "diff --git a/engine/src/lane.ts b/engine/src/lane.ts\n"
        "new file mode 100644\n"
        "index 0000000..1111111\n"
        "--- /dev/null\n"
        "+++ b/engine/src/lane.ts\n"
        "@@ -0,0 +1,2 @@\n"
        "+function runLane(x) {\n"
        "+  return x;\n"
    )
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "add commercial lane")
    assert "new file with runLane(), lines 1-2" in out


def test_dependency_and_broad_except_phrases():
    diff_text = (
        "diff --git a/package.json b/package.json\n"
        "index 1111111..2222222 100644\n"
        "--- a/package.json\n"
        "+++ b/package.json\n"
        '@@ -5,1 +5,2 @@\n'
        ' {\n'
        '+  "left-pad": "1.0.0",\n'
        "diff --git a/src/handler.py b/src/handler.py\n"
        "index 3333333..4444444 100644\n"
        "--- a/src/handler.py\n"
        "+++ b/src/handler.py\n"
        "@@ -10,2 +10,4 @@\n"
        " def handle(x):\n"
        "     try:\n"
        "         return risky(x)\n"
        "+    except:\n"
        "+        pass\n"
    )
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "add dependency and catch-all")
    assert "new dependency, line 6" in out
    assert "broad exception handler added, lines 13-14" in out


def test_stop_file_also_notes_new_function():
    diff_text = (
        "diff --git a/src/login_report.py b/src/login_report.py\n"
        "index 5555555..6666666 100644\n"
        "--- a/src/login_report.py\n"
        "+++ b/src/login_report.py\n"
        "@@ -20,2 +20,5 @@\n"
        " def run():\n"
        "-    return build_report()\n"
        "+    return build_report(user, user.last_login)\n"
        "+\n"
        "+def buildReport():\n"
        "+    return {}\n"
    )
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "report on sign-ins")
    assert "authentication module, uses credential names such as last_login; also adds buildReport()" in " ".join(out.split())
    assert out.count("STOP") == 1


THING_DIFF = (
    "diff --git a/app/thing.py b/app/thing.py\n"
    "index 1111111..2222222 100644\n"
    "--- a/app/thing.py\n"
    "+++ b/app/thing.py\n"
    "@@ -1,3 +1,9 @@\n"
    " class Thing:\n"
    "+    def alpha(self):\n"
    "+        return 1\n"
    "+\n"
    "+    def beta(self):\n"
    "+        return 2\n"
    "+\n"
    "     def run(self):\n"
    "         return self.old_call()\n"
    "@@ -20,3 +26,3 @@ class Widget:\n"
    "     def render(self):\n"
    "-        return Draw(self.a)\n"
    "+        return Paint(self.a)\n"
)


def test_grouped_row_keeps_every_new_function_name():
    out = " ".join(focused_read.render_text(triage_diff(THING_DIFF), "add alpha and beta").split())
    assert "adds alpha() and beta()" in out


def test_grouped_row_keeps_describer_reason_case():
    out = " ".join(focused_read.render_text(triage_diff(THING_DIFF), "add alpha and beta").split())
    assert "render now calls Paint instead of Draw" in out
    assert "paint instead of draw" not in out


def test_stop_file_also_notes_several_new_functions():
    diff_text = THING_DIFF + (
        "@@ -40,2 +46,2 @@\n"
        " def helper():\n"
        "-    run('SELECT 1')\n"
        "+    run('ALTER TABLE things DROP COLUMN legacy')\n"
    )
    out = " ".join(focused_read.render_text(triage_diff(diff_text), "add alpha and beta").split())
    assert "drops column legacy; also adds alpha() and beta()" in out


def test_split_suggestion_fires_on_large_multi_area_diff():
    parts = []
    for i in range(1, 9):
        parts.append(
            f"diff --git a/src/notify/mod{i}.py b/src/notify/mod{i}.py\n"
            f"new file mode 100644\n"
            f"index 0000000..{i:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/src/notify/mod{i}.py\n"
            f"@@ -0,0 +1,2 @@\n"
            f"+def send_batch_{i}(payload):\n"
            f"+    return payload\n"
        )
    parts.append(
        "diff --git a/db/migrations/0142_reminders.py b/db/migrations/0142_reminders.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/db/migrations/0142_reminders.py\n"
        "+++ b/db/migrations/0142_reminders.py\n"
        "@@ -1,2 +1,4 @@\n"
        " from django.db import migrations\n"
        "+\n"
        '+migrations.RemoveField(model_name="reminder", name="reminder_sent_at")\n'
    )
    for i in range(1, 20):
        parts.append(make_file_diff(f"src/reminders/r{i}.py", "old_client.send(reminder)", "notify.send(reminder)"))
    diff_text = "\n".join(parts)

    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "migrate reminders to notify")
    obj = focused_read.to_json_obj(items, "migrate reminders to notify")

    assert "Consider splitting it:" in out
    assert "src/notify/ (8 files)" in out
    assert "src/reminders/ (19 files)" in out
    # the lone db/migrations file has no sibling to merge with and gets
    # folded away rather than shown as its own single-file group.
    assert "db/migrations/ (1 file)" not in out
    assert "(1 file)" not in out
    assert "(root)" not in out
    assert all(g["files"] >= 2 for g in obj["groups"])
    assert len(obj["groups"]) == 2
    # Every file is counted once: the lone migration is in no group, so the
    # split names it, even though it also has its own row.
    assert "STOP  db/migrations/0142_reminders.py" in out
    assert "plus 1 other file: db/migrations/0142_reminders.py" in out


def test_split_grouping_matches_real_project_shape():
    """A diff shaped like a real multi-area change (engine source, its
    tests, prompts, and a lone snapshot) must produce a small number of
    coherent, multi-file groups -- not one lettered group per directory.
    """
    parts = []
    for i in range(1, 8):
        parts.append(
            f"diff --git a/packages/blindspot/engine/f{i}.ts b/packages/blindspot/engine/f{i}.ts\n"
            f"new file mode 100644\n"
            f"index 0000000..{i:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/packages/blindspot/engine/f{i}.ts\n"
            f"@@ -0,0 +1,1 @@\n"
            f"+export const value{i} = {i};\n"
        )
    for i in range(1, 6):
        parts.append(
            f"diff --git a/packages/blindspot/engine/__tests__/t{i}.ts b/packages/blindspot/engine/__tests__/t{i}.ts\n"
            f"new file mode 100644\n"
            f"index 0000000..{i + 100:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/packages/blindspot/engine/__tests__/t{i}.ts\n"
            f"@@ -0,0 +1,1 @@\n"
            f"+test('case {i}', () => {{}});\n"
        )
    for i in range(1, 3):
        parts.append(
            f"diff --git a/packages/blindspot/prompts/p{i}.md b/packages/blindspot/prompts/p{i}.md\n"
            f"new file mode 100644\n"
            f"index 0000000..{i + 200:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/packages/blindspot/prompts/p{i}.md\n"
            f"@@ -0,0 +1,1 @@\n"
            f"+Prompt {i}\n"
        )
    parts.append(
        "diff --git a/packages/blindspot/snapshots/s1.json b/packages/blindspot/snapshots/s1.json\n"
        "new file mode 100644\n"
        "index 0000000..9999999\n"
        "--- /dev/null\n"
        "+++ b/packages/blindspot/snapshots/s1.json\n"
        "@@ -0,0 +1,1 @@\n"
        '+{"ok": true}\n'
    )
    diff_text = "\n".join(parts)

    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "refactor blindspot engine")
    obj = focused_read.to_json_obj(items, "refactor blindspot engine")

    assert "Consider splitting it:" in out
    assert len(obj["groups"]) > 1, "must produce more than one group"
    assert len(obj["groups"]) <= 4, "must never show more than four groups"
    assert all(g["files"] >= 2 for g in obj["groups"]), "no group may have a single file"
    labels = {g["label"] for g in obj["groups"]}
    assert "packages/blindspot/snapshots/" not in labels, "lone snapshot file must be folded, not its own group"
    assert "(root)" not in out, "a stray that only coarsens to the repo root is not a real area"
    # The lone snapshot does not merge into packages/blindspot/: that folder
    # holds the engine groups, and the split would read as if one held the
    # other. It is named on the "plus" line, as every file in no group is.
    assert "packages/blindspot/ (" not in out
    assert "LOOK  packages/blindspot/snapshots/s1.json" in out
    assert "plus 1 other file: packages/blindspot/snapshots/s1.json" in out


def test_strays_become_footnote_not_root_group():
    """engine/src (many files), engine/prompts (2 files), and two
    unrelated strays (a cli test and a changelog) must produce two coherent
    lettered groups, never a "(root)" group, and never a stray shown as
    its own single-file group. Both strays are named in the footnote, the
    cli test too although it also has its own row: the split counts every
    file once.
    """
    parts = []
    for i in range(1, 12):
        parts.append(
            f"diff --git a/engine/src/f{i}.ts b/engine/src/f{i}.ts\n"
            f"new file mode 100644\n"
            f"index 0000000..{i:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/engine/src/f{i}.ts\n"
            f"@@ -0,0 +1,1 @@\n"
            f"+export const v{i} = {i};\n"
        )
    for i in range(1, 3):
        parts.append(
            f"diff --git a/engine/prompts/p{i}.md b/engine/prompts/p{i}.md\n"
            f"new file mode 100644\n"
            f"index 0000000..{i + 100:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/engine/prompts/p{i}.md\n"
            f"@@ -0,0 +1,1 @@\n"
            f"+Prompt {i}\n"
        )
    parts.append(
        "diff --git a/cli/test_cli.py b/cli/test_cli.py\n"
        "new file mode 100644\n"
        "index 0000000..abc1234\n"
        "--- /dev/null\n"
        "+++ b/cli/test_cli.py\n"
        "@@ -0,0 +1,1 @@\n"
        "+def test_cli(): pass\n"
    )
    parts.append(
        "diff --git a/CHANGELOG.md b/CHANGELOG.md\n"
        "index 1111111..2222222 100644\n"
        "--- a/CHANGELOG.md\n"
        "+++ b/CHANGELOG.md\n"
        "@@ -1,1 +1,1 @@\n"
        "-old entry\n"
        "+new entry\n"
    )
    diff_text = "\n".join(parts)

    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "ship the cli")
    obj = focused_read.to_json_obj(items, "ship the cli")

    assert "Consider splitting it:" in out
    assert "engine/src/ (11 files)" in out
    assert "engine/prompts/ (2 files)" in out
    assert len(obj["groups"]) == 2

    # the two strays never get their own lettered group...
    assert "CHANGELOG.md (1 file)" not in out
    assert "test_cli.py (1 file)" not in out
    assert "(root)" not in out
    # Every file is counted once: the two files in no group are both named,
    # by their paths, even though the cli test also has its own row.
    assert "LOOK  cli/test_cli.py" in out
    assert "plus 2 other files: CHANGELOG.md, cli/test_cli.py" in out

    first = focused_read.render_text(items, "ship the cli")
    second = focused_read.render_text(items, "ship the cli")
    assert first == second, "the footnote must render byte-identical text every time"


def test_footnote_names_every_file_in_no_group():
    """engine/src (coherent group), engine/prompts (coherent group),
    apps/cli/src/stages.test.ts (a Stop hunk, and a stray since it has no
    sibling in its directory), and CHANGELOG.md (a stray, Skim, no sibling
    either). stages.test.ts shows up as its own STOP row and is also named
    in the footnote, so the split counts all 14 files.
    """
    parts = []
    for i in range(1, 11):
        parts.append(
            f"diff --git a/engine/src/f{i}.ts b/engine/src/f{i}.ts\n"
            f"new file mode 100644\n"
            f"index 0000000..{i:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/engine/src/f{i}.ts\n"
            f"@@ -0,0 +1,1 @@\n"
            f"+export const v{i} = {i};\n"
        )
    for i in range(1, 3):
        parts.append(
            f"diff --git a/engine/prompts/p{i}.md b/engine/prompts/p{i}.md\n"
            f"new file mode 100644\n"
            f"index 0000000..{i + 100:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/engine/prompts/p{i}.md\n"
            f"@@ -0,0 +1,1 @@\n"
            f"+Prompt {i}\n"
        )
    parts.append(
        "diff --git a/apps/cli/src/stages.test.ts b/apps/cli/src/stages.test.ts\n"
        "index 1111111..2222222 100644\n"
        "--- a/apps/cli/src/stages.test.ts\n"
        "+++ b/apps/cli/src/stages.test.ts\n"
        "@@ -158,2 +158,2 @@\n"
        ' it("runs stage one", () => {\n'
        "-  expect(result.ok).toBe(true);\n"
        "+  expect(result.ok).toBe(false);\n"
    )
    parts.append(
        "diff --git a/CHANGELOG.md b/CHANGELOG.md\n"
        "index 3333333..4444444 100644\n"
        "--- a/CHANGELOG.md\n"
        "+++ b/CHANGELOG.md\n"
        "@@ -1,1 +1,1 @@\n"
        "-old entry\n"
        "+new entry\n"
    )
    diff_text = "\n".join(parts)

    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "verify footnote dedup")

    assert "Consider splitting it:" in out
    assert "engine/src/ (10 files)" in out
    assert "engine/prompts/ (2 files)" in out
    assert "STOP  apps/cli/src/stages.test.ts" in out
    assert "plus 2 other files: CHANGELOG.md, apps/cli/src/stages.test.ts" in out

    # the never-miss-a-stop invariant holds even though the file is also a
    # stray that got excluded from the footnote.
    assert focused_read.PILE_ORDER[overall_pile(items)] >= focused_read.PILE_ORDER["stop"]

    first = focused_read.render_text(items, "verify footnote dedup")
    second = focused_read.render_text(items, "verify footnote dedup")
    assert first == second, "the deduplicated footnote must render byte-identical text every time"


def test_split_groups_never_exceed_four():
    parts = []
    for letter in "ABCDEF":
        for i in (1, 2):
            parts.append(
                f"diff --git a/dir{letter}/f{i}.py b/dir{letter}/f{i}.py\n"
                f"new file mode 100644\n"
                f"index 0000000..{ord(letter) * 10 + i:07x}\n"
                f"--- /dev/null\n"
                f"+++ b/dir{letter}/f{i}.py\n"
                f"@@ -0,0 +1,1 @@\n"
                f"+value = {i}\n"
            )
    diff_text = "\n".join(parts)

    items = triage_diff(diff_text)
    obj = focused_read.to_json_obj(items, "many small dirs")
    assert len(obj["groups"]) <= 4
    assert all(g["files"] >= 2 for g in obj["groups"])


def test_split_suggestion_silent_on_small_diff():
    diff_text = (CASES_DIR / "05-stop-login-loosened" / "change.diff").read_text()
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "fix login")
    assert "Consider splitting it:" not in out
    assert focused_read.to_json_obj(items, "fix login")["groups"] == []


def test_four_plus_identical_hunks_collapse_to_one_row():
    parts = [
        make_file_diff(f"src/reminders/r{i}.py", "old_client.send(reminder)", "notify.send(reminder)")
        for i in range(1, 6)
    ]
    diff_text = "\n".join(parts)
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "swap notification client")

    assert "src/reminders/ (5 files)" in out
    assert out.count("LOOK") == 1, "the 5 identical hunks must collapse into a single LOOK row"

    rows = focused_read.build_rows(items)
    assert len(rows) == 1
    collapsed_text = " ".join(rows[0]["reason_lines"])
    assert "Same change in each: old_client.send(reminder) removed, notify.send(reminder) added." in collapsed_text

    files_sorted = sorted(f"src/reminders/r{i}.py" for i in range(1, 6))
    repr_name = Path(files_sorted[0]).name
    spot1, spot2 = (Path(f).name for f in files_sorted[1:3])
    assert f"Read {repr_name}:" in collapsed_text
    assert f"spot-check {spot1} and {spot2}." in collapsed_text


def test_a_collapsed_row_tells_files_with_the_same_name_apart():
    parts = [make_file_diff(f"api/{name}/handler.py", "log(old)", "log(new)") for name in ("cart", "items", "users", "zones")]
    rows = focused_read.build_rows(triage_diff("\n".join(parts)))
    assert len(rows) == 1
    text = " ".join(rows[0]["reason_lines"])
    assert "Read cart/handler.py:" in text and "spot-check items/handler.py and users/handler.py." in text, text
    # A shared name anywhere in the group counts, not only among the three files the row names.
    parts = [make_file_diff(f"src/{path}", "log(old)", "log(new)") for path in ("a/handler.py", "b/jobs.py", "c/tasks.py", "d/handler.py")]
    (row,) = focused_read.build_rows(triage_diff("\n".join(parts)))
    assert row["location"] == "src/ (4 files)"
    assert "Read a/handler.py:" in " ".join(row["reason_lines"]), row["reason_lines"]


def test_a_group_whose_file_names_do_not_fit_keeps_a_row_per_file():
    folders = [f"{name}_service_with_a_long_descriptive_folder_name_for_requests" for name in ("billing", "catalog", "delivery", "invoices")]
    paths = [f"services/{folder}/handler.py" for folder in folders]
    diff = "\n".join(make_file_diff(path, "log(old)", "log(new)") for path in paths)
    rows = focused_read.build_rows(triage_diff(diff))
    assert sorted(r["location"] for r in rows) == sorted(paths)
    report = focused_read.render_text(triage_diff(diff), "log the new value")
    for path in paths:
        assert path in report
    for line in report.splitlines():
        assert len(line) <= focused_read.TEXT_WIDTH, line


def test_stop_file_multiple_hunks_same_reason_collapses_to_one_row():
    diff_text = (
        "diff --git a/apps/cli/src/stages.test.ts b/apps/cli/src/stages.test.ts\n"
        "index 1111111..2222222 100644\n"
        "--- a/apps/cli/src/stages.test.ts\n"
        "+++ b/apps/cli/src/stages.test.ts\n"
        "@@ -158,2 +158,2 @@\n"
        " it('one', () => {\n"
        "-  expect(a).toBe(true);\n"
        "+  expect(a).toBe(false);\n"
        "@@ -178,2 +178,2 @@\n"
        " it('two', () => {\n"
        "-  expect(b).toEqual(1);\n"
        "+  expect(b).toEqual(2);\n"
        "@@ -455,2 +455,2 @@\n"
        " it('three', () => {\n"
        "-  expect(c).toContain('x');\n"
        "+  expect(c).toContain('y');\n"
        "@@ -479,2 +479,2 @@\n"
        " it('four', () => {\n"
        "-  expect(d).toHaveLength(2);\n"
        "+  expect(d).toHaveLength(3);\n"
        "@@ -506,2 +506,2 @@\n"
        " it('five', () => {\n"
        "-  expect(e).toMatch(/x/);\n"
        "+  expect(e).toMatch(/y/);\n"
    )
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "rewrite five stage assertions")
    rows = focused_read.build_rows(items)

    assert out.count("STOP") == 1, "five same-reason stop hunks in one file must collapse to one row"
    assert len(rows) == 1
    assert rows[0]["pile"] == "stop"
    collapsed = " ".join(rows[0]["reason_lines"])
    assert "assertions removed or changed" in collapsed
    for line in ("159", "179", "456", "480", "507"):
        assert line in collapsed, f"line {line} must still be listed"


def test_mixed_file_with_one_stop_hunk_renders_as_stop():
    """A file with one STOP hunk and one unrelated LOOK-ish hunk must still
    render as a single STOP row (the file's pile is its worst hunk)."""
    diff_text = (
        "diff --git a/src/mixed.py b/src/mixed.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/src/mixed.py\n"
        "+++ b/src/mixed.py\n"
        "@@ -10,2 +10,2 @@\n"
        " def check():\n"
        "-    run('SELECT 1')\n"
        "+    run('ALTER TABLE things DROP COLUMN legacy')\n"
        "@@ -40,3 +40,3 @@\n"
        " def other():\n"
        "-    x = 1\n"
        "+    x = 2\n"
        "     return x\n"
    )
    items = triage_diff(diff_text)
    assert {i["pile"] for i in items if i["file"] == "src/mixed.py"} == {"stop", "look"}

    rows = focused_read.build_rows(items)
    assert len(rows) == 1
    assert rows[0]["pile"] == "stop"
    collapsed = " ".join(rows[0]["reason_lines"])
    assert "11" in collapsed and "41" in collapsed


def test_unclassified_files_show_name_and_lines_never_filler():
    diff_text = (
        "diff --git a/src/one_hunk.py b/src/one_hunk.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/src/one_hunk.py\n"
        "+++ b/src/one_hunk.py\n"
        "@@ -5,2 +5,2 @@\n"
        " x = 1\n"
        "-y = 2\n"
        "+y = 3\n"
        "diff --git a/src/two_hunks.py b/src/two_hunks.py\n"
        "index 3333333..4444444 100644\n"
        "--- a/src/two_hunks.py\n"
        "+++ b/src/two_hunks.py\n"
        "@@ -8,2 +8,2 @@\n"
        " a = 1\n"
        "-b = 2\n"
        "+b = 3\n"
        "@@ -30,2 +30,2 @@\n"
        " c = 1\n"
        "-d = 2\n"
        "+d = 3\n"
    )
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "small unclassified edits")
    html_out = focused_read.render_html(items, "small unclassified edits")

    for text in (out, html_out):
        assert "No rule matched" not in text
        assert "read to be safe" not in text.lower()

    assert "src/one_hunk.py" in out
    assert "line 6" in out
    assert "src/two_hunks.py   changes b and d, lines 9, 31" in out


def test_read_order_byte_identical_for_mixed_fixture():
    parts = [
        (
            "diff --git a/src/mixed.py b/src/mixed.py\n"
            "index 1111111..2222222 100644\n"
            "--- a/src/mixed.py\n"
            "+++ b/src/mixed.py\n"
            "@@ -10,2 +10,2 @@\n"
            " def check():\n"
            "-    assert thing() is not None\n"
            "+    assert thing() is not None, 'changed'\n"
            "@@ -40,2 +40,2 @@\n"
            " def other():\n"
            "-x = 1\n"
            "+x = 2\n"
        ),
        (
            "diff --git a/src/plain.py b/src/plain.py\n"
            "index 5555555..6666666 100644\n"
            "--- a/src/plain.py\n"
            "+++ b/src/plain.py\n"
            "@@ -3,2 +3,2 @@\n"
            " p = 1\n"
            "-q = 2\n"
            "+q = 3\n"
        ),
    ]
    parts.extend(
        make_file_diff(f"src/reminders/r{i}.py", "old_client.send(reminder)", "notify.send(reminder)")
        for i in range(1, 6)
    )
    diff_text = "\n".join(parts)

    items = triage_diff(diff_text)
    first = focused_read.render_text(items, "mixed fixture")
    second = focused_read.render_text(items, "mixed fixture")
    assert first == second, "the per-file grouped report must render byte-identical text every time"


def test_skim_category_counts():
    diff_text = (
        "diff --git a/package-lock.json b/package-lock.json\n"
        "index 1111111..2222222 100644\n"
        "--- a/package-lock.json\n"
        "+++ b/package-lock.json\n"
        "@@ -1,1 +1,1 @@\n"
        '-"version": "1.0.0"\n'
        '+"version": "1.0.1"\n'
        "diff --git a/src/mod.py b/src/mod.py\n"
        "index 3333333..4444444 100644\n"
        "--- a/src/mod.py\n"
        "+++ b/src/mod.py\n"
        "@@ -1,2 +1,3 @@\n"
        "-import os\n"
        "+import os\n"
        "+import sys\n"
        "diff --git a/README.md b/README.md\n"
        "index 5555555..6666666 100644\n"
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -1,1 +1,1 @@\n"
        "-old text\n"
        "+new text\n"
        "diff --git a/src/old_name.py b/src/new_name.py\n"
        "similarity index 100%\n"
        "rename from src/old_name.py\n"
        "rename to src/new_name.py\n"
    )
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "cleanup")
    assert out.endswith(
        "\n\nSKIM\n"
        "  1. SKIM  src/mod.py          imports\n"
        "  2. SKIM  README.md           docs\n"
        "  3. SKIM  package-lock.json   lockfile\n"
        "  4. SKIM  src/new_name.py     renames"
    ), out

    json_obj = focused_read.to_json_obj(items, "cleanup")
    assert json_obj["skim_categories"] == {"imports": 1, "lockfile": 1, "docs": 1, "renames": 1}


def test_json_output_keeps_existing_keys_and_adds_new_ones():
    diff_text = (CASES_DIR / "05-stop-login-loosened" / "change.diff").read_text()
    items = triage_diff(diff_text)
    obj = focused_read.to_json_obj(items, "fix login")
    for key in ("summary", "items", "note", "groups", "read_order", "skim_categories", "task"):
        assert key in obj
    assert obj["task"] == "fix login"
    assert obj["summary"]["stop"] == 1
    assert all("_hunk" not in item for item in obj["items"])


def _one_hunk(path, body, header_context=""):
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -10,5 +10,5 @@ {header_context}\n"
        + "".join(f"{line}\n" for line in body)
    )


def test_comment_only_hunk_is_skim():
    diff = _one_hunk("src/a.ts", [" /**", "- * Old wording.", "+ * New wording.", " */", " export function f() {"])
    items = triage_diff(diff)
    assert items[0]["pile"] == "skim"
    assert items[0]["rule"] == "comment_only"
    assert focused_read.skim_category(items[0]) == "comments"


def test_directive_comment_is_not_comment_only():
    diff = _one_hunk("src/a.ts", [" x();", "-// eslint-disable-next-line no-eval", " eval(s);"])
    items = triage_diff(diff)
    assert items[0]["pile"] == "look"
    assert items[0]["rule"] != "comment_only"


def test_commenting_out_code_is_not_comment_only():
    diff = _one_hunk("src/a.py", ["-    check_auth(user)", "+    # check_auth(user)"])
    items = triage_diff(diff)
    assert items[0]["rule"] != "comment_only"


def test_new_exported_function_is_named():
    diff = _one_hunk("src/a.tsx", [" ", "+export function Provider({ children }) {", "+  return children;", "+}"])
    items = triage_diff(diff)
    assert items[0]["reason"] == "New function Provider() added."


def test_default_reason_names_enclosing_function_from_context():
    diff = _one_hunk(
        "src/a.tsx",
        [" function NextSteps({ id }) {", "-  total = a + b;", "+  total = a - b;"],
        header_context="function SomethingAbove() {",
    )
    items = triage_diff(diff)
    assert items[0]["reason"] == "Changes NextSteps."


def test_default_reason_falls_back_to_git_header_context():
    diff = _one_hunk("src/a.tsx", ["   <div>", "-  {a + b}", "+  {a - b}", "   </div>"], header_context="function NextSteps({ id }) {")
    items = triage_diff(diff)
    assert items[0]["reason"] == "Changes NextSteps."


def test_default_reason_names_changed_top_level_const():
    diff = _one_hunk("src/route.ts", [" const fail = () => 1;", "-export const POST = a(handler, 1 + 2);", "+export const POST = a(handler, 1 - 2);"])
    items = triage_diff(diff)
    assert items[0]["reason"] == "Changes POST."


def test_default_reason_without_any_definition():
    diff = _one_hunk("src/a.tsx", ["   <div>", "-  {a + b}", "+  {a - b}", "   </div>"])
    items = triage_diff(diff)
    assert items[0]["reason"] == "Changes code."


def test_identifier_swap_is_described():
    diff = _one_hunk("src/route.ts", [" const fail = () => 1;", "-export const POST = a(b(handler));", "+export const POST = c(b(handler));"])
    assert triage_diff(diff)[0]["reason"] == "POST now calls c instead of a."


def test_two_token_change_is_not_a_swap():
    diff = _one_hunk("src/route.ts", ["-export const POST = a(handler, 1);", "+export const POST = c(handler, 2);"])
    item = triage_diff(diff)[0]
    assert item["rule"] != "identifier_swap"


def test_wrapped_in_jsx_condition_is_described():
    diff = _one_hunk(
        "src/a.tsx",
        [
            " function NextSteps() {",
            "-  <button>",
            "-  Go",
            "-  </button>",
            "+  {enabled && (",
            "+    <button>",
            "+    Go",
            "+    </button>",
            "+  )}",
            "-  <div id=\"p\">{open && <Panel />}</div>",
            "+  {enabled && <div id=\"p\">{open && <Panel />}</div>}",
        ],
    )
    item = triage_diff(diff)[0]
    assert item["rule"] == "wrapped_in_condition"
    assert item["reason"] == "NextSteps puts existing code behind enabled."


def test_wrapped_in_python_if_is_described():
    diff = _one_hunk("src/a.py", [" def send(user):", "-    deliver(user)", "+    if user.active:", "+        deliver(user)"])
    item = triage_diff(diff)[0]
    assert item["reason"] == "send puts existing code behind user.active."


def test_wrap_plus_extra_code_is_not_called_a_wrap():
    diff = _one_hunk("src/a.py", [" def send(user):", "-    deliver(user)", "+    if user.active:", "+        deliver(user)", "+    log(user)"])
    item = triage_diff(diff)[0]
    assert item["rule"] != "wrapped_in_condition"


def test_return_change_is_described_without_jsx_attribute_names():
    diff = _one_hunk(
        "src/layout.tsx",
        [" export default function Layout({ children }) {", "-  return children", "+  return <Provider enabled={isOn()}>{children}</Provider>"],
    )
    item = triage_diff(diff)[0]
    assert item["reason"] == "Layout's return value changes; now uses Provider and isOn."


def test_added_local_is_described():
    diff = _one_hunk("src/a.tsx", [" function NextSteps() {", "+  const enabled = useFlag();", "   const [open, setOpen] = useState(false);"])
    assert triage_diff(diff)[0]["reason"] == "NextSteps adds enabled, from useFlag()."


def test_fallback_lists_names_started_and_stopped():
    diff = _one_hunk("src/a.py", [" def total(items):", "-    return sum(items)", "+    s = 0", "+    for i in items:", "+        s += price(i)", "+    return s"])
    item = triage_diff(diff)[0]
    assert item["rule"] == "changed_identifiers"
    assert item["reason"] == "Changes total; starts using s, i and price; stops using sum."


def _hunk_sides(body):
    hunk = focused_read.parse_diff(_one_hunk("src/price.py", body))[0].hunks[0]
    return hunk.removed_code, hunk.added_code


def test_large_replacement_hunk_scans_each_side_once(monkeypatch):
    real = focused_read._identifiers
    calls = []

    def spy(lines):
        calls.append(list(lines))
        if len(calls) > 2:
            raise AssertionError("rescanned")
        return real(lines)

    monkeypatch.setattr(focused_read, "_identifiers", spy)

    def check(describer, name, removed, added, expected):
        calls.clear()
        assert describer(name, removed, added) == expected
        assert calls == [added, removed]

    # The audit's replacement hunk: 2,500 lines, each with its own name.
    removed, added = _hunk_sides([f"-v_{k} = 1" for k in range(2500)] + [f"+v_{k} = 2" for k in range(2500)])
    check(focused_read.describe_identifiers, "price", removed, added, None)

    removed, added = _hunk_sides(
        [" def price(items):"] + [f"-    return old_{k}" for k in range(2500)] + [f"+    return new_{k} + 1" for k in range(2500)]
    )
    check(
        focused_read.describe_return_changed,
        "price",
        removed,
        added,
        "price's return value changes; now uses new_0, new_1, new_2, new_3 and 2496 more;"
        " no longer uses old_0, old_1, old_2, old_3 and 2496 more.",
    )

    removed, added = _hunk_sides(["-    log(a, b)", "-    log(a, b)", "+    log(a, c, d)", "+    log(a, c, d)"])
    check(focused_read.describe_identifiers, "price", removed, added, "Changes price; starts using c and d; stops using b.")


def test_every_new_function_in_a_hunk_is_named():
    diff = _one_hunk("src/a.ts", [" ", "+function a() {}", "+export function b() {}", "+export const c = () => 1;"])
    assert triage_diff(diff)[0]["reason"] == "New functions a(), b() and c() added."


def _hunk_at(start, body, header_context=""):
    return f"@@ -{start},5 +{start},5 @@ {header_context}\n" + "".join(f"{line}\n" for line in body)


def _file(path, *hunks, new=False):
    head = f"diff --git a/{path} b/{path}\n" + ("new file mode 100644\n" if new else "")
    return head + f"--- a/{path}\n+++ b/{path}\n" + "".join(hunks)


def _row(diff_text):
    rows = focused_read.build_rows(triage_diff(diff_text))
    return " ".join(rows[0]["reason_lines"])


def test_grouped_row_merges_changed_names_across_hunks():
    diff = _file(
        "src/a.ts",
        _hunk_at(10, [" function alpha() {", "-  x(a);", "+  x(a, extra);"]),
        _hunk_at(40, [" function beta() {", "-  y(b);", "+  y(b, more);"]),
        _hunk_at(80, [" function alpha2() {", "-  z(c);", "+  z(c, again);"]),
        _hunk_at(120, [" function gamma() {", "-  w(d);", "+  w(d, still);"]),
    )
    assert _row(diff) == "changes alpha, beta, alpha2 and 1 more, lines 11, 41, 81, 121"


def test_grouped_row_caps_new_function_names():
    body = [" "] + [f"+function f{i}() {{}}" for i in range(6)]
    diff = _file("src/a.ts", _hunk_at(10, body))
    assert _row(diff).startswith("adds f0(), f1(), f2() and 3 more functions")


def test_test_file_helpers_are_not_listed():
    diff = _file(
        "src/a.test.ts",
        _hunk_at(10, [" ", "+function helper() {}", "+it('works', () => {", "+  expect(helper()).toBe(1);", "+});"]),
    )
    assert _row(diff) == "new tests, lines 11-14"


def test_prose_is_not_listed_as_names():
    words = "Shown to the visitor with a note that says the report was flagged for review"
    diff = _file("src/page.tsx", _hunk_at(10, [" export function Page() {", "-  <p>Old</p>", f"+  <p>{words}</p>"]))
    item = triage_diff(diff)[0]
    assert item["reason"] == "Changes Page."
    assert _row(diff) == "changes Page, line 11"


def test_data_file_gets_no_description():
    diff = _file("cases/x.json", _hunk_at(1, ["+{", '+  "name": "Red Star Cafe",', '+  "text": "A customer searching"', "+}"]), new=True)
    item = triage_diff(diff)[0]
    assert "starts using" not in item["reason"]
    assert _row(diff) == "new file, lines 1-4"


# --- credentials, authentication and the task (0.8.0) ---------------------------------


def _signals(diff_text):
    return [(s["pile"], s["rule"]) for item in triage_diff(diff_text) for s in item["signals"]]


def _items_by_file(diff_text, task=None):
    obj = focused_read.to_json_obj(triage_diff(diff_text), task)
    by_file = {}
    for item in obj["items"]:
        by_file.setdefault(item["file"], []).append(item)
    return obj, by_file


def test_pr47_authentication_files_stop():
    diff_text = (CASES_DIR / "12-stop-anthropic-api-authentication" / "change.diff").read_text()
    _, by_file = _items_by_file(diff_text)
    for path in ("lib/ai-check/anthropic-client.ts", "lib/ai-check/anthropic-session.ts"):
        assert all(i["pile"] == "stop" for i in by_file[path]), by_file[path]
        assert all(i["reason"].startswith("Authentication ") for i in by_file[path]), by_file[path]


def test_pr47_identity_token_pass_through_is_not_a_credential():
    diff_text = (CASES_DIR / "12-stop-anthropic-api-authentication" / "change.diff").read_text()
    _, by_file = _items_by_file(diff_text)
    for path in ("app/api/ai-check/route.ts", "lib/ai-check/output-judge.ts"):
        for item in by_file[path]:
            assert item["pile"] != "stop", item
            assert "secret_value" not in {s["rule"] for s in item["signals"]}, item


def test_pr47_fake_test_values_are_look():
    diff_text = (CASES_DIR / "12-stop-anthropic-api-authentication" / "change.diff").read_text()
    _, by_file = _items_by_file(diff_text)
    (item,) = by_file["lib/ai-check/anthropic-client.test.ts"]
    # Made-up keys in a test file are not credentials.
    assert not {"secret_value", "test_secret_value"} & {s["rule"] for s in item["signals"]}


def test_function_call_or_identifier_is_never_a_credential():
    for line in (
        "+  const identityToken = vercelIdentityForRequest();",
        "+  token: AccessToken | null;",
        "+  const apiKey = process.env.ANTHROPIC_API_KEY;",
        "+  password = settings.DB_PASSWORD",
    ):
        assert ("stop", "secret_value") not in _signals(_one_hunk("src/a.ts", [line])), line


def test_unquoted_value_counts_only_in_config_files():
    # This is fake: not a real token, made up for this test.
    line = "+api_key: 7Gq2Lm9vRt4Wz8Np1Xc6Hb3Js5Kd0Fy"
    assert ("stop", "secret_value") in _signals(_one_hunk("config/app.yml", [line]))
    # This is fake: not a real token, made up for this test.
    assert ("stop", "secret_value") in _signals(_one_hunk("deploy/env.sh", ["+export API_TOKEN=7Gq2Lm9vRt4Wz8Np1Xc6"]))
    # This is fake: not a real token, made up for this test.
    assert ("stop", "secret_value") not in _signals(_one_hunk("src/a.py", ["+api_key = 7Gq2Lm9vRt4Wz8Np1Xc6Hb3"]))


def test_reference_in_config_file_is_not_a_credential():
    for line in ("+password: ${DB_PASSWORD}", "+api_key: {{ .Values.apiKey }}", "+token: <your-token-here>"):
        sigs = _signals(_one_hunk("config/app.yaml", [line]))
        assert ("stop", "secret_value") not in sigs, line


def test_known_prefix_stops_quoted_or_not():
    # This is fake: not a real token, made up for this test.
    key = "sk-ant-api03-" + "R7kLm2Qv9Ws4Tz8Yb1Nc6Hd3Jf5Gx0Pa2Ue7Lq4Mn8Vb6Ch1Zk3Wr9Dt5"
    assert ("stop", "secret_value") in _signals(_one_hunk("src/a.ts", [f'+const client = new Anthropic({{ apiKey: "{key}" }});']))
    assert ("stop", "secret_value") in _signals(_one_hunk("src/a.py", [f"+# old key {key}"]))
    # This is fake: not a real token, made up for this test.
    assert ("stop", "secret_value") in _signals(_one_hunk("src/a.go", [f'+var k = "{FAKE_AWS_KEY}"']))
    assert ("stop", "secret_value") in _signals(_one_hunk("keys/id.txt", ["+-----BEGIN OPENSSH PRIVATE KEY-----"]))


def test_short_or_marked_prefix_values_are_test_values():
    for line in (
        '+  ANTHROPIC_API_KEY: "sk-ant-x",',
        '+const k = "ghp_abc123";',
        # This is fake: not a real token, made up for this test.
        f'+const k = "{AWS_EXAMPLE_KEY}";',
        '+  password: "dummy-password-123",',
        "+  res.end(JSON.stringify({ access_token: `sk-ant-oat01-minted-${n}` }));",
    ):
        sigs = _signals(_one_hunk("src/a.ts", [line]))
        assert ("stop", "secret_value") not in sigs, line
        assert ("look", "test_secret_value") in sigs, line


def test_generic_sk_dash_words_are_ignored():
    sigs = _signals(_one_hunk("src/a.py", ["+# pip install sk-learn for the risk-free path"]))
    assert not any(rule in ("secret_value", "test_secret_value") for _, rule in sigs)


def test_authentication_file_name_stops_only_with_credential_content():
    # The name is a hint; what the code does decides.
    for path in (
        "src/OAuthProvider.ts", "src/auth.py", "src/reauth.ts", "src/LoginForm.jsx", "src/SignInButton.tsx",
        "lib/password_reset.py", "app/credentials.go",
    ):
        items = triage_diff(_one_hunk(path, ["-  if (user.password === hash) {", "+  if (verify(user.password, hash)) {"]))
        assert items[0]["pile"] == "stop" and items[0]["rule"] == "auth_module", path
        items = triage_diff(_one_hunk(path, ["-x = 1", "+x = 2"]))
        assert items[0]["pile"] != "stop", path
    # Directory names are not file names, and "author" is not "auth": credential content there is a Look.
    for path in ("src/cart.ts", "src/sessions/readme_parser.ts", "src/auth/helpers.ts", "src/authorPage.tsx"):
        items = triage_diff(_one_hunk(path, ["-  if (user.password === hash) {", "+  if (verify(user.password, hash)) {"]))
        assert items[0]["pile"] == "look" and items[0]["rule"] == "auth_content", path


def test_session_or_identity_file_stops_only_with_credential_content():
    # A chat session, an agent session or an identity map is not authentication.
    for path in ("lib/anthropic-session.ts", "src/userSession.ts", "src/vercel_identity.py", "app/Session.tsx", "src/chatSessionsService.ts"):
        items = triage_diff(_one_hunk(path, ["-x = 1", "+x = 2"]))
        assert items[0]["pile"] != "stop", path
        items = triage_diff(_one_hunk(path, ["-  this.title = title;", "+  this.title = title ?? defaultTitle;"]))
        assert items[0]["pile"] != "stop", path
    # The same files stop when the changed code handles credentials.
    for path, line in (
        ("lib/anthropic-session.ts", "+  identityToken?: IdentityTokenSource;"),
        ("src/userSession.ts", "+  const accessToken = await refresh(user);"),
        ("app/Session.tsx", "+  document.cookie = next;"),
        ("src/vercel_identity.py", "+    headers['Authorization'] = value"),
        ("src/session.py", "+    if not check_password(user, form.password):"),
    ):
        items = triage_diff(_one_hunk(path, [line]))
        assert items[0]["pile"] == "stop" and items[0]["rule"] == "auth_module", (path, line)


def test_a_bare_token_is_not_credential_content():
    for line in ("+  constructor(private readonly token: CancellationToken) {}", "+  const maxTokens = 4096;", "+  let tokenCount = 0;"):
        items = triage_diff(_one_hunk("src/chatSession.ts", [line]))
        assert items[0]["pile"] != "stop", line


def test_auth_content_words_raise_to_look_never_stop():
    for line in ('+  headers: { Authorization: `Bearer ${token}` },', "+const provider = oidcFederationProvider(opts);"):
        items = triage_diff(_one_hunk("src/fetcher.ts", [line]))
        assert items[0]["pile"] == "look", line
        assert items[0]["rule"] == "auth_content", line
        assert items[0]["reason"].startswith("Uses credential names: matched `")
    # Not on imports, docs or lockfiles.
    assert triage_diff(_one_hunk("src/a.ts", ['+import { getVercelOidcToken } from "@vercel/oidc";']))[0]["pile"] == "skim"
    assert triage_diff(_one_hunk("docs/oidc.md", ["+Uses a Bearer token."]))[0]["pile"] == "skim"
    assert triage_diff(_one_hunk("pnpm-lock.yaml", ["+  '@vercel/oidc': 3.0.0"]))[0]["pile"] == "skim"


def test_auth_helper_in_a_test_file_is_not_auth_code():
    diff = _one_hunk("src/checkout.test.ts", ["+function loginAs(user) {", "+  return user.password;", "+}"])
    assert "auth_definition" not in {rule for _, rule in _signals(diff)}
    diff = _one_hunk("src/checkout.ts", ["+export function loginAs(user) {", "+  return user.password;", "+}"])
    assert ("stop", "auth_definition") in _signals(diff)


def test_shell_command_substitution_is_not_a_credential():
    assert ("stop", "secret_value") not in _signals(_one_hunk("deploy/run.sh", ["+password=$(loadPassword)"]))
    assert ("stop", "secret_value") in _signals(_one_hunk("deploy/run.sh", ["+password=hunter2hunter2"]))


def test_quoted_value_with_spaces_or_escaped_quotes_is_a_credential():
    assert ("stop", "secret_value") in _signals(_one_hunk("src/a.py", ['+password = "correct horse battery staple"']))
    assert ("stop", "secret_value") in _signals(_one_hunk("src/a.py", ['+password = "abc\\"defghijk"']))


def test_auth_content_ignores_comments_and_data_files():
    assert triage_diff(_one_hunk("src/a.ts", ["+  retry(req); // Bearer tokens expire"]))[0]["rule"] != "auth_content"
    assert triage_diff(_one_hunk("etc/app.conf", ["+service = oidc"]))[0]["rule"] != "auth_content"
    item = triage_diff(_one_hunk("src/a.ts", ['+  const h = { authorization: "Bearer " + t }; // set header']))[0]
    assert item["rule"] == "auth_content"


def test_auth_definition_needs_code_and_a_real_declaration():
    assert "auth_definition" not in {r for _, r in _signals(_one_hunk("docs/auth-guide.md", ["+function resolveAuth() {", "+  return token.password;"]))}
    assert "auth_definition" not in {r for _, r in _signals(_one_hunk("src/a.ts", ["+const auth = (existingAuth);"]))}
    for line in (
        "+const checkLogin = function () {",
        "+def authenticate(user):",
        "+export class AuthUnavailableError extends Error {",
        "+export function signIn(email) {",
    ):
        diff = _one_hunk("src/a.ts", [line, "+  check(user.password);"])
        assert ("stop", "auth_definition") in _signals(diff), line
        # An authentication word in a name alone, with no credential name in the code, is not a Stop.
        assert "auth_definition" not in {r for _, r in _signals(_one_hunk("src/a.ts", [line, "+  return 1;"]))}, line
    # A session-named definition is authentication logic only next to a credential name.
    for line in ("+export const getSession = async (req) => {", "+class SessionStore:"):
        assert ("stop", "auth_definition") not in _signals(_one_hunk("src/a.ts", [line])), line
    diff = _one_hunk("src/a.ts", ["+export const getSession = async (req) => {", "+  return decode(req.cookies.sid);"])
    assert ("stop", "auth_definition") in _signals(diff)


def test_shell_backticks_are_command_substitution():
    assert ("stop", "secret_value") not in _signals(_one_hunk("deploy/run.sh", ["+password=`loadPassword`"]))
    # This is fake: not a real token, made up for this test.
    key = FAKE_GITHUB_TOKEN
    assert ("stop", "secret_value") in _signals(_one_hunk("deploy/run.sh", [f"+token=`echo {key}`"]))


def test_literal_must_be_the_whole_value():
    for line in ('+const token = "abcdefghij".trim();', '+const token = "abcdefghij" + suffix;'):
        assert ("stop", "secret_value") not in _signals(_one_hunk("src/a.ts", [line])), line
    for line in ('+const token = "abcdefghij";', '+  token: "abcdefghij", // old', '+f(token="abcdefghij")'):
        assert ("stop", "secret_value") in _signals(_one_hunk("src/a.ts", [line])), line


def test_block_comment_is_not_auth_content():
    assert triage_diff(_one_hunk("src/a.ts", ["+  retry(req); /* Bearer tokens expire */"]))[0]["rule"] != "auth_content"
    item = triage_diff(_one_hunk("src/a.ts", ['+  req.setHeader("Authorization", "Bearer " + t); /* header */']))[0]
    assert item["rule"] == "auth_content"


def test_pr47_read_list_has_one_short_reason_per_row():
    diff_text = (CASES_DIR / "12-stop-anthropic-api-authentication" / "change.diff").read_text()
    rows = focused_read.build_rows(triage_diff(diff_text))
    assert [(r["pile"], r["location"], " ".join(r["reason_lines"])) for r in rows] == [
        ("stop", "lib/ai-check/anthropic-client.ts", "authentication logic, uses credential names such as apiKey and ANTHROPIC_API_KEY; new file, lines 1-91"),
        (
            "stop",
            "lib/ai-check/anthropic-session.ts",
            "authentication module, uses credential names such as identityToken and IdentityTokenSource, lines 100, 126",
        ),
        # Code before tests; the bigger change first.
        # Both pass a workload identity token along: a credential name, but no authentication definition here.
        (
            "look",
            "lib/ai-check/output-judge.ts",
            "uses credential names such as identityToken and IdentityTokenSource, lines 482-495",
        ),
        ("look", "app/api/ai-check/route.ts", "uses credential names such as identityToken, lines 167-168"),
        ("look", "lib/ai-check/anthropic-client.test.ts", "new assertions, lines 1-7"),
    ]


def test_specific_phrase_is_dropped_when_the_row_also_says_changes_that_name():
    diff = _file(
        "src/a.ts",
        _hunk_at(10, [" export function POST() {", "+  const id = readId();"]),
        _hunk_at(30, [" export function POST() {", "-  total = a + b;", "+  total = a - b;"]),
    )
    assert _row(diff) == "changes POST, lines 11, 31"


def test_authentication_definition_names_stay_out_of_the_row():
    diff = _file("src/users.ts", _hunk_at(10, [" ", "+export function loginUser(u) {", "+  return u.password;", "+}"]))
    assert _row(diff) == "authentication logic, uses credential names such as password, lines 11-13"
    diff = _file("src/users.ts", _hunk_at(10, [" ", "+export function loginUser(u) {", "+}", "+export function listUsers() {", "+  check(u.password) }"]))
    assert _row(diff) == "authentication logic, uses credential names such as password; also adds listUsers(), lines 11-14"


def test_pr47_short_rows_render_on_one_line():
    diff_text = (CASES_DIR / "12-stop-anthropic-api-authentication" / "change.diff").read_text()
    out = focused_read.render_text(triage_diff(diff_text), None)
    line = next(l for l in out.splitlines() if " lib/ai-check/output-judge.ts " in l)
    assert line.rstrip().endswith("uses credential names such as identityToken and"), line
    diff_text = (CASES_DIR / "05-stop-login-loosened" / "change.diff").read_text()
    out = focused_read.render_text(triage_diff(diff_text), None)
    line = next(l for l in out.splitlines() if " src/login.py " in l)
    assert line.rstrip().endswith("authentication module, uses credential names such as is_authorized,"), line


def test_new_file_with_only_authentication_definitions_says_new_file():
    diff = _file("src/users.ts", _hunk_at(1, ["+export function loginUser(u) {", "+  return u.password;", "+}"]), new=True)
    assert _row(diff) == "authentication logic, uses credential names such as password; new file, lines 1-3"


# --- reasons say what was matched, not what the code does ---------------------------------


def test_authentication_reasons_name_the_match_and_its_line():
    # A key for an external API is a credential name, not a user signing in: the reason says only what matched.
    diff = _file("src/fetcher.ts", _hunk_at(40, [" ", " ", "+  const res = await fetch(url, { headers: { key: accessToken } });"]))
    (item,) = triage_diff(diff)
    assert (item["pile"], item["rule"]) == ("look", "auth_content")
    assert item["reason"] == "Uses credential names: matched `accessToken` on line 42."
    assert item["signals"][0]["matched"] == [{"name": "accessToken", "line": 42, "where": "added"}]
    # A removed line counts on the old side of the diff.
    diff = _file("src/fetcher.ts", "@@ -40,2 +40,1 @@\n \n-  send(apiKey);\n")
    assert triage_diff(diff)[0]["reason"] == "Uses credential names: matched `apiKey` on removed line 41."


def test_authentication_stop_reasons_name_the_definition_or_the_file():
    diff = _file("src/users.ts", _hunk_at(10, [" ", "+export function loginUser(u) {", "+  return u.password;", "+}"]))
    assert triage_diff(diff)[0]["reason"] == (
        "Authentication logic: matched `password` on line 12; new definition `loginUser` on line 11."
    )
    diff = _file("src/session.py", _hunk_at(5, ["+    if not check_password(user, form.password):"]))
    assert triage_diff(diff)[0]["reason"] == (
        "Authentication module: matched `check_password` on line 5 and `password` on line 5; file name `session.py`."
    )
    # The function the change sits in is named as that, with no line of its own.
    diff = _file("src/a.py", _hunk_at(5, [" def is_authorized(user):", "-    return user.admin", "+    return user.staff"]))
    assert triage_diff(diff)[0]["reason"] == (
        "Uses credential names: matched `is_authorized`, the definition the change is in."
    )


def test_reasons_list_three_matches_then_a_count():
    diff = _file("src/a.ts", _hunk_at(1, ["+f(accessToken, refreshToken, apiKey, password, cookie);"]))
    assert triage_diff(diff)[0]["reason"] == (
        "Uses credential names: matched `accessToken` on line 1, "
        "`refreshToken` on line 1, `apiKey` on line 1 and 2 more."
    )


def test_boundary_and_content_reasons_name_the_match_and_its_line():
    diff = _file("app/server.py", _hunk_at(20, [" ", "+    if len(body) > max_body_size:", "+        raise TooLarge()"]))
    (item,) = triage_diff(diff)
    assert (item["pile"], item["rule"]) == ("stop", "request_limits")
    assert item["reason"] == "Request limits: matched `max_body_size` on line 21."
    diff = _file("app/cleanup.py", _hunk_at(7, ['+    db.run("DELETE  FROM sessions")']))
    (item,) = triage_diff(diff)
    assert (item["pile"], item["rule"]) == ("stop", "delete_data")
    assert item["reason"] == "Data deletion statement: matched `DELETE FROM` on line 7."
    diff = _file("app/a.py", _hunk_at(3, ["+try:", "+    run()", "+except:", "+    pass"]))
    reasons = {s["rule"]: s["reason"] for s in triage_diff(diff)[0]["signals"]}
    assert reasons["broad_except"] == "A broad exception handler was added: matched `except:` on line 5."


# --- other people's codebases (0.9.0) --------------------------------------------------


def test_loaded_rules_carry_the_compiled_test_path():
    rules = focused_read.load_rules(RULES_PATH)
    assert rules["test_path_re"].pattern == focused_read.rule(rules, "tests")["path"]


def test_test_paths_in_any_language():
    rules = focused_read.load_rules(RULES_PATH)
    for path in (
        "tests/test_app.py", "src/a.test.ts", "src/a.spec.tsx", "pkg/a_test.go", "src/__tests__/a.ts",
        "src/vs/platform/test/node/mock.ts", "src/x/copilotNextActionPrediction.live.integrationTest.ts",
        "app/src/test/java/FooTest.java", "crates/x/src/pool/tests.rs", "spec/models/user_spec.rb",
    ):
        assert focused_read._is_test_path(path, rules), path
    for path in ("src/latest.py", "src/attestation.ts", "src/contest.go", "src/testimonials.tsx"):
        assert not focused_read._is_test_path(path, rules), path


def test_assert_in_product_code_is_not_a_test_assertion():
    diff = _one_hunk("fastapi/dependencies/utils.py", ["-    assert isinstance(stack, AsyncExitStack)", "+    stack = make_stack()"])
    assert "removed_assertion" not in {r for _, r in _signals(diff)}
    # Rust's .expect() and a .not. chain are not assertions outside tests either.
    diff = _one_hunk("src/main.rs", ['-    let v = parse(s).expect("bad input");', "+    let v = parse(s)?;"])
    assert "removed_assertion" not in {r for _, r in _signals(diff)}


def test_assertion_moved_unchanged_is_not_a_change():
    diff = _one_hunk(
        "tests/test_a.py",
        ["-    assert total == 80", "+    if run:", "+        assert total == 80"],
    )
    assert "removed_assertion" not in {r for _, r in _signals(diff)}
    diff = _one_hunk("tests/test_a.py", ["-    assert total == 80", "+    assert total == 81"])
    assert ("stop", "removed_assertion") in _signals(diff)


def test_docstring_only_hunk_is_skim():
    diff = _file(
        "fastapi/applications.py",
        _hunk_at(530, [
            '                """',
            "                A list of startup event handler functions.",
            "-                You should instead use the `lifespan` handlers.",
            "+                For new code, use lifespan dependencies.",
            '                """',
        ], header_context="async def read_items():"),
    )
    item = triage_diff(diff)[0]
    assert item["pile"] == "skim" and item["rule"] == "comment_only"


def test_hunk_that_starts_inside_a_docstring_is_read_as_prose():
    diff = _file(
        "fastapi/param_functions.py",
        _hunk_at(2440, [
            "                that handles the request, but end after the response is sent back to the client. So, the",
            "                function will be executed around the request and response cycle.",
            "+            * `lifespan` lets requests share a resource such as a database pool.",
            "+                FastAPI calls the dependency once at startup.",
            "",
            "            Read more about it in the docs.",
        ], header_context="def Depends(  # noqa: N802"),
    )
    item = triage_diff(diff)[0]
    assert item["pile"] == "skim", item
    assert "will" not in item["reason"]


def test_definitions_in_docstrings_are_not_named():
    diff = _file(
        "app/api.py",
        _hunk_at(10, [
            "     def get(self, path):",
            '         """',
            "         Example:",
            "+        def read_items():",
            "+            return []",
            '         """',
            "-        return self.route(path)",
            "+        return self.route(path, methods=['GET'])",
        ]),
    )
    item = triage_diff(diff)[0]
    assert "read_items" not in item["reason"]
    assert "new_function" not in {s["rule"] for s in item["signals"]}


def test_request_limits_stop_where_they_are_decided():
    diff = _one_hunk("app/limits.py", ["+    if max_body_size is not None and received > max_body_size:", "+        raise PayloadTooLarge()"])
    assert ("stop", "request_limits") in _signals(diff)
    diff = _one_hunk("app/middleware.ts", ["+  if (count > rateLimit) return reject(req);"])
    assert ("stop", "request_limits") in _signals(diff)
    # Passing a setting along decides nothing.
    for line in ("+        max_body_size=max_body_size,", "+    max_body_size: int | None = None,"):
        assert "request_limits" not in {r for _, r in _signals(_one_hunk("app/routing.py", [line]))}, line
    # Pagination is not a request limit.
    assert "request_limits" not in {r for _, r in _signals(_one_hunk("app/list.py", ["+    if limit > 100:"]))}


def test_sandbox_and_access_rules_stop_where_they_are_decided():
    diff = _one_hunk("src/sandboxConfig.ts", ["+    if (deniedPaths.some(p => isInside(path, p))) {", "+      return path;"])
    assert ("stop", "access_rules") in _signals(diff)
    diff = _one_hunk("app/views.py", ["+    if not user.has_permission('admin'):"])
    assert ("stop", "access_rules") in _signals(diff)
    # A UI toggle or a placeholder that mentions the sandbox is not a sandbox rule.
    diff = _one_hunk("src/chatWidget.ts", ["+    placeholder: hinted && getSandboxPlaceholder(hinted, this.sandboxToggleChecked.get())"])
    assert "access_rules" not in {r for _, r in _signals(diff)}


def test_transport_between_processes_stops():
    diff = _one_hunk("src/process_pool/mod.rs", ["-    let listener = TcpListener::bind(\"127.0.0.1:0\").await?;", "+    let channel = ChildChannel::new(stdin);"])
    assert ("stop", "transport") in _signals(diff)
    # A WebSocket type in a signature is not a transport change.
    diff = _one_hunk("fastapi/dependencies/utils.py", ["-    request: Request | WebSocket,", "+    request: Request | WebSocket | None,"])
    assert "transport" not in {r for _, r in _signals(diff)}


def test_boundaries_skip_tests_docs_and_examples():
    line = "+    if max_body_size is not None and received > max_body_size:"
    for path in ("tests/test_limits.py", "docs_src/limits/tutorial001.py", "examples/limits.py"):
        assert "request_limits" not in {r for _, r in _signals(_one_hunk(path, [line]))}, path


def test_lockfiles_and_generated_files_are_skim():
    for path in ("uv.lock", "Cargo.lock", "pnpm-lock.yaml", "bun.lockb", "go.sum", "web/package-lock.json", "flake.lock"):
        item = triage_diff(_one_hunk(path, ["-  version = 1", "+  version = 2"]))[0]
        assert item["pile"] == "skim" and item["rule"] == "lockfile", path
    for path in ("src/__generated__/schema.ts", "api/v1/service_pb2.py", "static/app.min.js"):
        item = triage_diff(_one_hunk(path, ["+export function a() {}"]))[0]
        assert item["pile"] == "skim", path
    diff = _file("src/schema.ts", _hunk_at(1, ["+// Code generated by protoc-gen-ts. DO NOT EDIT.", "+export function decode() {}"]), new=True)
    item = triage_diff(diff)[0]
    assert item["pile"] == "skim" and item["rule"] == "generated"
    # A committed key in a lockfile still stops.
    # This is fake: not a real token, made up for this test.
    key = FAKE_GITHUB_TOKEN
    assert triage_diff(_one_hunk("yarn.lock", [f"+  resolved https://{key}@npm.example.org/x"]))[0]["pile"] == "stop"


DELETED_TEST = (
    "diff --git a/test/e2e/connect/index.test.ts b/test/e2e/connect/index.test.ts\n"
    "deleted file mode 100644\n"
    "index e0f5cdb..0000000\n"
    "--- a/test/e2e/connect/index.test.ts\n"
    "+++ /dev/null\n"
    "@@ -1,4 +0,0 @@\n"
    "-it('fails with a diagnostic', async () => {\n"
    "-  expect(output).toContain('could not connect')\n"
    "-})\n"
    "-\n"
    "diff --git a/src/old_helper.py b/src/old_helper.py\n"
    "deleted file mode 100644\n"
    "index 1111111..0000000\n"
    "--- a/src/old_helper.py\n"
    "+++ /dev/null\n"
    "@@ -1,2 +0,0 @@\n"
    "-def helper():\n"
    "-    return 1\n"
)


def test_deleted_files_never_say_lines_0_0():
    out = focused_read.render_text(triage_diff(DELETED_TEST), "remove the connect path")
    assert "0-0" not in out
    assert "test/e2e/connect/index.test.ts   test file deleted" in out
    assert "src/old_helper.py                deleted file" in out


def test_new_files_in_tests_are_new_tests():
    diff = _file("crates/x/tests/plain.rs", _hunk_at(1, ["+#[tokio::test]", "+async fn runs_in_callers_task() {}"]), new=True)
    item = triage_diff(diff)[0]
    assert item["pile"] == "look" and item["rule"] == "new_test_function"


def _order(diff_text):
    return [r["location"] for r in focused_read.build_rows(triage_diff(diff_text))]


def test_read_order_puts_code_before_config_docs_and_tests():
    diff = (
        _file("tests/test_core.py", _hunk_at(1, ["+def test_core():", "+    assert core() == 1"]), new=True)
        + _file("docs_src/example.py", _hunk_at(1, ["+def demo():", "+    return core()"]), new=True)
        + _file("config/app.yml", _hunk_at(3, ["-level: 1", "+level: 2"]))
        + _file("src/core.py", _hunk_at(10, [" def core():", "-    return 0", "+    return 1"]))
    )
    assert _order(diff) == ["src/core.py", "config/app.yml", "docs_src/example.py", "tests/test_core.py"]


def test_read_order_puts_code_others_use_first_then_bigger_changes():
    small_used = _file("src/a_registry.ts", _hunk_at(10, [" ", "+export function registerPlainFunction(x) {", "+  return x;", "+}"]))
    big_unused = _file("src/b_other.ts", _hunk_at(10, [" function other() {"] + [f"-  x{i}();" for i in range(8)] + [f"+  y{i}();" for i in range(8)]))
    user = _file("src/c_user.ts", _hunk_at(10, [" function use() {", "-  old();", "+  registerPlainFunction(1);"]))
    assert _order(small_used + big_unused + user) == ["src/a_registry.ts", "src/b_other.ts", "src/c_user.ts"]


def test_read_order_has_no_note_in_any_output():
    diff = "".join(_file(f"src/m{i}.py", _hunk_at(10, [f" def f{i}():", "-    return 0", f"+    return {i + 1}"])) for i in range(12))
    items = triage_diff(diff)
    text = focused_read.render_text(items, "many small edits")
    assert "READ IN THIS ORDER\n   1. LOOK  " in text
    page = focused_read.render_html(items, "many small edits")
    assert "<h2>Read in this order</h2><ol>" in page
    for out in (text, page):
        assert "Stops first" not in out and "Within each pile" not in out
    assert focused_read.to_json_obj(items)["note"] is None


def test_generated_marker_must_be_a_comment():
    diff = _file("src/ids.py", _hunk_at(1, ["+autogenerated_id = make_id()", "+def make_id():", "+    return 1"]), new=True)
    assert triage_diff(diff)[0]["pile"] == "look"


def test_credential_pairs_must_be_in_order():
    # tokenId is an id for something, not an id token; insertInLog is not a sign-in.
    for line in ("+  const tokenId = next();", "+  insertInLog(entry);"):
        assert triage_diff(_one_hunk("src/chatSession.ts", [line]))[0]["pile"] != "stop", line
    assert triage_diff(_one_hunk("src/chatSession.ts", ["+  const idToken = next();"]))[0]["pile"] == "stop"


# --- review round 1 (0.9.0) --------------------------------------------------------------


def test_python_rows_do_not_take_names_from_the_git_hunk_header():
    # Git names a hunk after the nearest line that looks like a definition; in Python that is often a
    # code sample in a docstring above the hunk.
    diff = _one_hunk("app/api.py", ["-        return self.route(path)", "+        return self.route(path, limit)"], "class Item(BaseModel):")
    assert "Item" not in _row(diff)
    # Other languages keep git's name.
    diff = _one_hunk("src/a.ts", ["-  return route(path);", "+  return route(path, limit);"], "export function handle(path) {")
    assert "handle" in _row(diff)


def test_a_hunk_that_starts_on_an_opening_docstring_reads_it_as_prose():
    diff = _one_hunk("app/api.py", [
        '-    """Read the items.',
        '+    """Read the items, newest first.',
        "     def read_items():",
        "         return []",
        '     """',
    ])
    item = triage_diff(diff)[0]
    assert item["pile"] == "skim" and item["rule"] == "comment_only", item


def test_inline_comments_supply_no_names():
    def reason(diff):
        return triage_diff(diff)[0]["reason"]

    assert "newComment" not in reason(_one_hunk("src/a.ts", ["-  retry(req);", "+  retry(req, opts); // newComment explains why"]))
    assert "floorDivide" not in reason(_one_hunk("app/a.py", ["-    total = a / b", "+    total = a // b + c  # floorDivide"]))
    # // is floor division in Python, not a comment: the right-hand side stays code.
    assert "divisor" in reason(_one_hunk("app/a.py", ["-    total = a", "+    total = a // divisor"]))


def test_assertions_are_compared_as_statements():
    # Editing a comment that mentions expect( is not an assertion change.
    diff = _one_hunk("src/a.test.ts", ["-  // expect(total).toBe(80) used to fail here", "+  // expect(total).toBe(80) failed here before 2.0"])
    assert "removed_assertion" not in {r for _, r in _signals(diff)}
    # A changed line in the middle of a multi-line assertion is a changed assertion.
    diff = _one_hunk("src/a.test.ts", [
        "   assert.deepStrictEqual(updates, [",
        "-    { enabled: true },",
        "+    { enabled: false },",
        "   ]);",
    ])
    assert ("stop", "removed_assertion") in _signals(diff)
    # Commenting an assertion out removes it.
    diff = _one_hunk("tests/test_cart.py", ["-    assert total == 80", "+    # assert total == 80"])
    assert ("stop", "removed_assertion") in _signals(diff)
    # Moving an assertion inside the hunk changes nothing.
    diff = _one_hunk("tests/test_cart.py", ["-    assert total == 80", "     checkout()", "+    assert total == 80"])
    assert "removed_assertion" not in {r for _, r in _signals(diff)}


def test_prose_in_a_string_is_not_credential_content():
    diff = _one_hunk("src/chatSession.ts", ["+    this.logService.trace('login state changed for session', id);"])
    assert not {r for _, r in _signals(diff)} & {"auth_module", "auth_definition", "auth_content"}
    # A one-word string such as a header name is.
    diff = _one_hunk("src/session.ts", ["+    headers['Authorization'] = value;"])
    assert ("stop", "auth_module") in _signals(diff)


def test_a_limit_value_change_stops_and_a_log_message_does_not():
    diff = _one_hunk("app/server.py", ["-MAX_REQUEST_BODY = 1_000_000", "+MAX_REQUEST_BODY = 50_000_000"])
    assert ("stop", "request_limits") in _signals(diff)
    diff = _one_hunk("app/server.py", ['+    logger.info("socket disconnected")'])
    assert "transport" not in {r for _, r in _signals(diff)}


def test_generated_files_are_skim_whatever_their_lines_say():
    diff = _one_hunk("src/generated/api.ts", ["+  if (tlsMode === 'strict') { return deny(socket); }"])
    item = triage_diff(diff)[0]
    assert item["pile"] == "skim" and item["rule"] == "generated", item


def test_a_hunk_that_leaves_no_lines_points_at_its_removed_lines():
    diff = (
        "diff --git a/src/old.ts b/src/new.ts\n"
        "similarity index 90%\n"
        "rename from src/old.ts\n"
        "rename to src/new.ts\n"
        "--- a/src/old.ts\n"
        "+++ b/src/new.ts\n"
        "@@ -1 +0,0 @@\n"
        "-export const unused = 1;\n"
    )
    obj = focused_read.to_json_obj(triage_diff(diff), None)
    assert (obj["items"][0]["lines"], obj["items"][0]["lines_side"]) == ("1-1", "old")
    out = focused_read.render_text(triage_diff(diff), None)
    assert "0-0" not in out and "removed line 1" in out


def test_a_name_in_a_string_does_not_put_a_file_first():
    diff = (
        _file("src/b.ts", _hunk_at(10, ["+export function computeTotals(x) {", "+  return x;", "+}"]))
        + _file("src/a.ts", _hunk_at(10, ["+  log('computeTotals was slow');"]))
        + _file("src/c.ts", _hunk_at(10, ["+  const big = [1, 2, 3, 4, 5, 6, 7, 8];", "+  const more = [9];", "+  use(big, more);"]))
    )
    rows = focused_read.build_rows(triage_diff(diff))
    assert not next(r for r in rows if r["location"] == "src/b.ts")["used_elsewhere"]


def test_code_with_no_docstring_in_sight_is_never_read_as_prose():
    # The README example: a removed assert reads like an English sentence, but it is code.
    diff = _one_hunk("tests/test_client.py", ["     sent = client.send(reminder)", "-    assert sent.user is not None", '     assert sent.status == "queued"'])
    assert ("stop", "removed_assertion") in _signals(diff)
    diff = _one_hunk("app/a.py", ["-    if user is not None and user.is_active:", "+    if user is not None and the_user.is_active:"])
    assert triage_diff(diff)[0]["pile"] != "skim"


def test_every_rule_says_why_and_what_it_gives():
    raw = json.loads(RULES_PATH.read_text())
    rules = focused_read.load_rules(RULES_PATH)
    for name, r in rules["by_name"].items():
        assert r.get("why", "").strip(), name
        assert ("pile" in r and "reason" in r) or "outcomes" in r, name
    assert set(raw["precedence"]) <= set(rules["by_name"])
    # Every path and content rule is in the precedence list, so its order is stated, not implied.
    assert {n for n, r in rules["by_name"].items() if "path" in r or "content" in r} == set(raw["precedence"])
    for section in rules["sections"].values():
        assert section["about"].strip()


# --- review round 2 (0.9.0) --------------------------------------------------------------


def test_text_between_two_bare_docstring_quotes_is_prose():
    diff = _one_hunk("app/api.py", ['     """', "-    return name_a()", "+    return name_b()", '     """'])
    item = triage_diff(diff)[0]
    assert item["pile"] == "skim" and "name_b" not in item["reason"], item
    # A def between the quotes means the first closed one docstring and the second opens the next.
    diff = _one_hunk("app/api.py", ['     """', "-    return name_a()", "+    return name_b()", " def g():", '     """'])
    assert "name_b" in triage_diff(diff)[0]["reason"]


def test_a_block_comment_across_lines_supplies_no_names():
    diff = _one_hunk("src/a.ts", [" /* The old way:", "-   oldName(req)", "+   newName(req)", " */", " send(req);"])
    item = triage_diff(diff)[0]
    assert item["pile"] == "skim" or "newName" not in item["reason"], item


def test_assertion_syntax_inside_a_string_is_text():
    diff = _one_hunk("src/a.test.ts", ['-  log.info("expect(foo)");', '+  log.info("expect(bar)");'])
    assert "removed_assertion" not in {r for _, r in _signals(diff)}
    # A changed space inside an expected string is a changed assertion.
    diff = _one_hunk("tests/test_a.py", ['-    assert result == "a b"', '+    assert result == "a  b"'])
    assert ("stop", "removed_assertion") in _signals(diff)


def test_a_string_counts_only_where_the_code_uses_it_as_a_key():
    diff = _one_hunk("src/chatSession.ts", ['-    console.info("login");', '+    console.info("logout");'])
    assert not {r for _, r in _signals(diff)} & {"auth_module", "auth_definition", "auth_content"}
    diff = _one_hunk("app/server.py", ['-    logger.info("socket")', '+    logger.info("sockets")'])
    assert "transport" not in {r for _, r in _signals(diff)}
    for line in ('+    headers["Authorization"] = value;', '+    res.setHeader("Set-Cookie", value);', '+    const h = { "Authorization": value };'):
        assert ("stop", "auth_module") in _signals(_one_hunk("src/session.ts", [line])), line


def test_transport_needs_an_operation():
    assert "transport" not in {r for _, r in _signals(_one_hunk("src/pool.rs", ["+    socket: TcpStream,"]))}
    assert ("stop", "transport") in _signals(_one_hunk("src/pool.rs", ["+    let s = TcpStream::connect(addr)?;"]))


def test_a_generated_file_is_skim_in_every_hunk():
    diff = _file(
        "src/api.ts",
        _hunk_at(1, ["+// @generated by openapi-codegen", " export const a = 1;"]),
        _hunk_at(80, ["+  if (tlsMode === 'strict') { return connect(socket); }"]),
    )
    assert {i["pile"] for i in triage_diff(diff)} == {"skim"}


def test_a_binary_lockfile_is_skim():
    diff = "diff --git a/bun.lockb b/bun.lockb\nindex 1111111..2222222 100644\nBinary files a/bun.lockb and b/bun.lockb differ\n"
    item = triage_diff(diff)[0]
    assert item["pile"] == "skim" and item["rule"] == "lockfile", item


def test_drop_column_reads_code_not_comments_or_docstrings():
    diff = _one_hunk("app/models.py", [
        '+def migrate():',
        '+    """Example: ALTER TABLE orders DROP COLUMN legacy_sku"""',
        '+    # Later we may DROP COLUMN legacy_sku too.',
        '+    return None',
    ])
    assert "drop_column" not in {r for _, r in _signals(diff)}
    diff = _one_hunk("app/models.ts", ["+  // ALTER TABLE orders DROP COLUMN legacy_sku", "+  return null;"])
    assert "drop_column" not in {r for _, r in _signals(diff)}
    diff = _one_hunk("app/models.py", ["+    run('ALTER TABLE orders DROP COLUMN legacy_sku')"])
    assert ("stop", "drop_column") in _signals(diff)
    # The keywords alone, as in a list of patterns, are not a statement.
    diff = _one_hunk("app/scan.py", ['+TRIGGERS = "drop column|removefield|remove_column|removecolumn"'])
    assert "drop_column" not in {r for _, r in _signals(diff)}
    diff = _one_hunk("db/migrate/2_drop.rb", ["+    remove_column :orders, :legacy_sku"])
    assert ("stop", "drop_column") in _signals(diff)


def test_content_rules_read_code_not_comments():
    diff = _one_hunk("app/cleanup.py", ["+    # never DELETE FROM users here", "+    return None"])
    assert "delete_data" not in {r for _, r in _signals(diff)}
    diff = _one_hunk("app/cleanup.py", ["+    db.execute('DELETE FROM users')"])
    assert ("stop", "delete_data") in _signals(diff)

# Token-shaped strings that secret scanners look for, by family. Written in
# syntax both Python and git grep -E (POSIX extended) read the same way.
TOKEN_FAMILIES = {
    "GitHub token": r"(ghp_|gho_|github_pat_)[A-Za-z0-9_]{30,}",
    "AWS access key": r"AKIA[0-9A-Z]{16}",
    "Anthropic key": r"sk-ant-[A-Za-z0-9_-]{40,}",
    "Slack token": r"xox[bp]-[A-Za-z0-9-]{10,}",
}

# The only token-shaped strings allowed in the repo. Each is fake, and labelled
# fake where it is used. Add a new one here only with that label beside it.
FAKE_LABEL = "This is fake: not a real token, made up for this test."
KNOWN_FAKE_TOKENS = {
    FAKE_GITHUB_TOKEN,  # This is fake: not a real token, made up for this test.
    FAKE_AWS_KEY,  # This is fake: not a real token, made up for this test.
    AWS_EXAMPLE_KEY,  # This is fake: not a real token, made up for this test.
}


def test_this_file_holds_no_key_shaped_literal():
    # The fake keys are built at run time, so a scan of this file finds no key.
    text = Path(__file__).read_text(encoding="utf-8")
    for family, pattern in TOKEN_FAMILIES.items():
        assert not re.search(pattern, text), family


def test_no_unlabelled_token_shaped_strings_in_repo():
    """Scans what Git would commit (the index), and never prints a matched value."""
    pattern = "|".join(TOKEN_FAMILIES.values())
    result = subprocess.run(
        ["git", "grep", "--cached", "-a", "-n", "-o", "-z", "-E", pattern],
        cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert result.returncode in (0, 1), result.stderr.decode()
    found, unlabelled = [], []
    # Each match is "<path>\0<line>\0<value>\n"; a path may itself hold a newline.
    for m in re.finditer(rb"([^\0]*)\0([0-9]+)\0([^\n]*)\n", result.stdout):
        name, line, value = (part.decode("utf-8", errors="replace") for part in m.groups())
        if value not in KNOWN_FAKE_TOKENS:
            family = next(f for f, pat in TOKEN_FAMILIES.items() if re.fullmatch(pat, value))
            found.append(f"{name}:{line} ({family})")
        elif name.endswith(".py"):
            # In code, the label sits on the line or the line above. (An eval case's
            # change.diff keeps it in expected.json, so the detector reads a bare key.)
            staged = subprocess.run(["git", "show", f":{name}"], cwd=str(REPO_ROOT), stdout=subprocess.PIPE, check=True)
            # Split on "\n" only, as git grep counts lines. splitlines() also splits on
            # characters such as \x0c and \u0085, and the line numbers would drift.
            lines = staged.stdout.decode("utf-8", errors="replace").split("\n")
            n = int(line) - 1
            if not any(FAKE_LABEL in l for l in lines[max(n - 1, 0):n + 1]):
                unlabelled.append(f"{name}:{line}")
    assert not found, "token-shaped strings that are not known fakes: " + ", ".join(found)
    assert not unlabelled, "known fake tokens without the fake label: " + ", ".join(unlabelled)


# --- silent failures ---------------------------------------------------------------------

DOC_FLAGS = "--no-color --src-prefix=a/ --dst-prefix=b/"
SCRIPT_HOME_PATH = "~/riverbed/skills/focused-read/focused_read.py"
WORKTREE_ROUTE = f"git add -N . && git diff {DOC_FLAGS} HEAD | python3 {SCRIPT_HOME_PATH} --text"
BRANCH_ROUTE = f"git diff {DOC_FLAGS} origin/main...HEAD | python3 {SCRIPT_HOME_PATH} --text"
CLONE_COMMAND = "git clone https://github.com/wildthymestudios/riverbed ~/riverbed"
README_TEXT = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
SKILL_TEXT = (REPO_ROOT / "skills" / "focused-read" / "SKILL.md").read_text(encoding="utf-8")
CHANGELOG_TEXT = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _git_env(tmp_path):
    """Build the environment for running git in a test, with no git config but the test's own."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home), GIT_CONFIG_NOSYSTEM="1")
    return env


def _git(repo, *args, config=()):
    """Run git in a test repository, with its own home folder and a test-only user name.

    Example: _git(repo, "commit", "-m", "base") -> the command's stdout as text.
    """
    cmd = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false"]
    for item in config:
        cmd += ["-c", item]
    result = subprocess.run(
        cmd + list(args), cwd=str(repo), env=_git_env(repo.parent), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    return result.stdout.decode("utf-8")


def _write(repo, name, text):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _new_repo(tmp_path, files):
    """Make a repository with one commit holding files ({name: text}), and tag it base."""
    repo = tmp_path / "project"
    repo.mkdir()
    _git(repo, "init", "-q")
    for name, text in files.items():
        _write(repo, name, text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "tag", "base")
    return repo


def _staged_patch(repo, *extra, config=()):
    return _git(repo, "diff", "--staged", "--no-color", "--src-prefix=a/", "--dst-prefix=b/", *extra, config=config)


def _metadata_repo(tmp_path):
    """Make a repository with these changes staged: edits to two paths with spaces or accents,
    a rename, a mode change and an empty new file."""
    repo = _new_repo(tmp_path, {
        "caf\u00e9.py": "x = 1\n",
        "a b/b c.py": "y = 1\n",
        "old caf\u00e9.py": "z = 1\nz2 = 2\n",
        "a b/run it.sh": "echo hi\n",
    })
    _write(repo, "caf\u00e9.py", "x = 1\ncafe_line = 2\n")
    _write(repo, "a b/b c.py", "y = 1\nspaced_line = 2\n")
    _git(repo, "mv", "old caf\u00e9.py", "new caf\u00e9.py")
    _write(repo, "a b/empty file.py", "")
    _git(repo, "add", "-A")
    _git(repo, "update-index", "--chmod=+x", "a b/run it.sh")
    return repo


def _run_script(args, data=b"", cwd=None):
    return subprocess.run(
        [sys.executable, str(FOCUSED_READ_PATH)] + list(args), input=data, cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def _shell(command, repo, tmp_path, config_text=None):
    """Run a command from the docs in a shell, with ~/riverbed pointing at this checkout."""
    env = _git_env(tmp_path)
    home = Path(env["HOME"])
    if not (home / "riverbed").exists():
        (home / "riverbed").symlink_to(REPO_ROOT, target_is_directory=True)
    if config_text is not None:
        (home / ".gitconfig").write_text(config_text, encoding="utf-8")
    result = subprocess.run(
        command, shell=True, cwd=str(repo), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    return result.stdout.decode("utf-8")


def _plain(text):
    """Join Markdown into one line: each line break, and any > quote marker after it, becomes one space."""
    return re.sub(r"\s*\n\s*(?:>\s*)?", " ", text)


def _simple_patch(path="app.py"):
    return make_file_diff(path, "a = 1", "a = 2")


def test_unquote_git_path_decodes_octal_utf8():
    assert focused_read._unquote_git_path('"a/caf\\303\\251.py"') == "a/caf\u00e9.py"
    assert focused_read._unquote_git_path('"tab\\there \\"q\\" back\\\\slash"') == 'tab\there "q" back\\slash'
    assert focused_read._unquote_git_path("plain name.py") == "plain name.py"


@needs_git
def test_quoted_and_spaced_paths_keep_their_hunks(tmp_path):
    repo = _metadata_repo(tmp_path)
    files = {f.path: f for f in focused_read.parse_diff(_staged_patch(repo))}
    assert set(files) == {
        "caf\u00e9.py", "a b/b c.py", "new caf\u00e9.py", "a b/run it.sh", "a b/empty file.py",
    }
    assert [h.added for h in files["caf\u00e9.py"].hunks] == [["cafe_line = 2"]]
    assert [h.added for h in files["a b/b c.py"].hunks] == [["spaced_line = 2"]]
    # Files with no --- and +++ lines still get their own paths.
    renamed = files["new caf\u00e9.py"]
    assert (renamed.status, renamed.old_path, renamed.hunks) == ("renamed", "old caf\u00e9.py", [])
    assert files["a b/run it.sh"].hunks == [] and files["a b/empty file.py"].status == "added"
    items = {i["file"]: i for i in triage_diff(_staged_patch(repo))}
    # Line 1 is context; only line 2 changed.
    assert items["caf\u00e9.py"]["lines"] == "2-2" and items["a b/b c.py"]["lines"] == "2-2"


def test_pure_rename_of_a_quoted_path_is_unquoted():
    patch = (
        'diff --git "a/caf\\303\\251.py" "b/caf\\303\\2512.py"\n'
        "similarity index 100%\n"
        'rename from "caf\\303\\251.py"\n'
        'rename to "caf\\303\\2512.py"\n'
    )
    (f,) = focused_read.parse_diff(patch)
    assert (f.old_path, f.new_path, f.status) == ("caf\u00e9.py", "caf\u00e92.py", "renamed")


def test_markers_inside_a_hunk_are_body_lines():
    patch = (
        "diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n@@ -1,4 +1,4 @@\n"
        " keep\n--- keep: users must have email\n----\n+++j;\n"
    )
    (f,) = focused_read.parse_diff(patch)
    (h,) = f.hunks
    assert h.removed == ["-- keep: users must have email", "---"]
    assert h.added == ["++j;"]
    assert h.body[0] == (" ", "keep")


def test_no_newline_marker_is_not_a_hunk_line_and_does_not_end_the_hunk():
    patch = (
        "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,2 @@\n"
        " one\n-two\n\\ No newline at end of file\n+three\n\\ No newline at end of file\n"
    )
    (f,) = focused_read.parse_diff(patch)
    (h,) = f.hunks
    assert h.body == [(" ", "one"), ("-", "two"), ("+", "three")]


def test_text_before_the_first_section_is_ignored():
    patch = (
        "commit 1234567\nAuthor: A <a@example.invalid>\n\n    Fix a\n    --- a/not-a-file\n\n"
        "---\n 1 file changed, 1 insertion(+)\n\n" + _simple_patch()
    )
    (f,) = focused_read.parse_diff(patch)
    assert f.path == "app.py" and len(f.hunks) == 1


@pytest.mark.parametrize("marker", ["diff --cc", "diff --combined"])
def test_combined_diff_is_rejected_even_with_an_ordinary_section(marker):
    combined = f"{marker} app.py\nindex 1,2..3\n--- a/app.py\n+++ b/app.py\n@@@ -1,2 -1,2 +1,3 @@@\n"
    for patch in (combined, _simple_patch() + combined, combined + _simple_patch()):
        with pytest.raises(focused_read.DiffError) as err:
            focused_read.parse_diff(patch)
        assert "combined" in str(err.value).lower() and "one parent" in str(err.value) and "HEAD" in str(err.value)


@needs_git
@pytest.mark.parametrize("config", [["diff.noprefix=true"], ["diff.mnemonicPrefix=true"], ["color.ui=always"]])
def test_unsupported_prefixes_and_color_are_rejected(tmp_path, config):
    repo = _new_repo(tmp_path, {"app.py": "a = 1\n", "other.py": "b = 1\n"})
    _write(repo, "app.py", "a = 2\n")
    _git(repo, "add", "-A")
    real = _git(repo, "diff", "--staged", config=config)
    with pytest.raises(focused_read.DiffError) as err:
        focused_read.parse_diff(real)
    assert "--src-prefix=a/" in str(err.value)
    # One file that can't be read fails the whole input, even next to a good one.
    with pytest.raises(focused_read.DiffError):
        focused_read.parse_diff(_simple_patch("other.py") + real)


def test_a_path_line_without_the_expected_prefix_is_rejected():
    patch = "diff --git a/app.py b/app.py\n--- app.py\n+++ app.py\n@@ -1 +1 @@\n-a\n+b\n"
    with pytest.raises(focused_read.DiffError) as err:
        focused_read.parse_diff(patch)
    assert "--src-prefix=a/" in str(err.value)


@pytest.mark.parametrize("header", ["@@ weird @@", "@@@ -1,2 -1,2 +1,3 @@@", "@@ -1 +1"])
def test_unrecognized_hunk_header_is_rejected_not_reported_as_empty(header):
    good = _simple_patch("good.py")
    bad = f"diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n{header}\n-a\n+b\n"
    for patch in (bad, good + bad):
        with pytest.raises(focused_read.DiffError) as err:
            focused_read.parse_diff(patch)
        assert header in str(err.value)


def _mode_patch():
    return "diff --git a/run.sh b/run.sh\nold mode 100644\nnew mode 100755\n"


def test_mode_only_change_is_a_look_row():
    (item,) = triage_diff(_mode_patch())
    assert (item["pile"], item["rule"], item["lines"]) == ("look", "mode_change", None)
    assert "100644" in item["reason"] and "100755" in item["reason"]
    assert "run.sh" in focused_read.render_text([item])


def test_empty_new_file_is_a_look_row():
    (item,) = triage_diff("diff --git a/empty.txt b/empty.txt\nnew file mode 100644\nindex 0000000..e69de29\n")
    assert (item["pile"], item["rule"], item["lines"], item["reason"]) == ("look", "empty_file", None, "New empty file.")


def test_empty_deleted_file_is_a_look_row():
    (item,) = triage_diff("diff --git a/empty.txt b/empty.txt\ndeleted file mode 100644\nindex e69de29..0000000\n")
    assert (item["pile"], item["rule"], item["lines"], item["reason"]) == ("look", "empty_file", None, "Empty file deleted.")


def test_unexplained_section_without_hunks_is_still_a_row():
    (item,) = triage_diff("diff --git a/x.txt b/y.txt\nsimilarity index 100%\ncopy from x.txt\ncopy to y.txt\n")
    assert (item["file"], item["pile"], item["rule"]) == ("y.txt", "look", "no_hunks")


@needs_git
def test_reports_count_files_and_actual_hunks(tmp_path):
    repo = _metadata_repo(tmp_path)
    patch = _staged_patch(repo) + "diff --git a/gone.txt b/gone.txt\ndeleted file mode 100644\nindex e69de29..0000000\n"
    items = triage_diff(patch)
    # 6 files, one of them an empty deleted file. Only the two text edits are hunks.
    assert len(items) == 6 and sum(1 for i in items if i["_hunk"] is not None) == 2
    header = "6 files changed in 2 places."
    assert header in focused_read.render_text(items)
    assert header in focused_read.render_html(items)
    obj = focused_read.to_json_obj(items)
    assert len({i["file"] for i in obj["items"]}) == 6 and sum(1 for i in obj["items"] if i["lines"]) == 2
    rows = {r["location"]: r for r in obj["read_order"]}
    assert "100755" in rows["a b/run it.sh"]["reason"] and "empty file" in rows["a b/empty file.py"]["reason"].lower()
    # A file with no hunks counts as a file but not as a place.
    assert "1 file changed." in focused_read.render_text(triage_diff(_mode_patch()))


@pytest.mark.parametrize("extra", [[], ["--text"], ["--text", "--html", "out.html"]])
@pytest.mark.parametrize("name,data,expected", [
    ("empty", b"", "No diff found in the input."),
    ("not a diff", b"hello\n", "No diff found in the input."),
    ("no git header", b"--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n", "No diff found in the input."),
    ("noprefix", b"diff --git app.py app.py\n--- app.py\n+++ app.py\n@@ -1 +1 @@\n-a\n+b\n", "--src-prefix=a/"),
    ("combined", b"diff --cc app.py\n@@@ -1 -1 +1 @@@\n", "one parent"),
    ("bad hunk", b"diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ nope @@\n-a\n+b\n", "@@ nope @@"),
    ("truncated hunk", b"diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1 +1 @@\n-a\n+b\n"
     b"diff --git a/c b/c\n--- a/c\n+++ b/c\n@@ -1 +1 @@\n", "no added or removed lines"),
])
def test_empty_unrecognized_and_rejected_input_fail_visibly(tmp_path, extra, name, data, expected):
    diff_file = tmp_path / "in.diff"
    diff_file.write_bytes(data)
    for args, stdin in (([], data), ([str(diff_file)], b"")):
        result = _run_script(args + extra, stdin, cwd=tmp_path)
        assert result.returncode == 1, name
        assert result.stdout == b"", name
        assert expected in result.stderr.decode("utf-8"), name
        assert not (tmp_path / "out.html").exists(), name
        assert b"Traceback" not in result.stderr


@pytest.mark.parametrize("extra", [[], ["--text", "--html", "out.html"]])
def test_unreadable_input_file_fails_visibly(tmp_path, extra):
    for target in (tmp_path / "missing.diff", tmp_path):
        result = _run_script([str(target)] + extra, cwd=tmp_path)
        assert result.returncode == 1 and result.stdout == b""
        assert str(target) in result.stderr.decode("utf-8") and b"Traceback" not in result.stderr
        assert not (tmp_path / "out.html").exists()


def test_invalid_utf8_byte_keeps_the_review(tmp_path):
    patch = (
        b'diff --git a/c.py b/c.py\n--- a/c.py\n+++ b/c.py\n@@ -1 +1 @@\n-name = "x"\n+name = "caf\xe9"\n'
        + _simple_patch().encode("utf-8")
    )
    diff_file = tmp_path / "in.diff"
    diff_file.write_bytes(patch)
    for args, stdin in (([], patch), ([str(diff_file)], b"")):
        as_json = _run_script(args, stdin, cwd=tmp_path)
        assert as_json.returncode == 0, as_json.stderr
        assert "UTF-8" in as_json.stderr.decode("utf-8")
        assert {i["file"] for i in json.loads(as_json.stdout.decode("utf-8"))["items"]} == {"c.py", "app.py"}
        as_text = _run_script(args + ["--text", "--html", "out.html"], stdin, cwd=tmp_path)
        assert as_text.returncode == 0
        text = as_text.stdout.decode("utf-8")
        report = (tmp_path / "out.html").read_bytes().decode("utf-8")
        assert "c.py" in text and "app.py" in text and "c.py" in report and "app.py" in report
        (tmp_path / "out.html").unlink()
    clean = _run_script(["--text"], _simple_patch().encode("utf-8"))
    assert clean.returncode == 0 and clean.stderr == b""


def test_docs_say_to_surface_a_failed_run():
    skill = _plain(SKILL_TEXT)
    assert "stderr" in skill and "nothing to review" in skill and "review scope" in skill


def test_usage_example_matches_the_documented_command():
    doc = focused_read.__doc__
    assert DOC_FLAGS in doc and "python3" in doc and "git add -N ." in doc


@needs_git
def test_documented_worktree_route_reviews_staged_and_new_files(tmp_path):
    assert WORKTREE_ROUTE in README_TEXT
    assert f"git add -N . && git diff {DOC_FLAGS} HEAD" in SKILL_TEXT
    assert "intent-to-add" in _plain(README_TEXT)
    repo = _new_repo(tmp_path, {"staged.py": "a = 1\n", "plain.py": "p = 1\n", ".gitignore": "skip.log\n"})
    _write(repo, "staged.py", "a = 2\n")
    _git(repo, "add", "staged.py")
    _write(repo, "brand_new.py", "def made():\n    return 1\n")
    _write(repo, "skip.log", "ignored\n")
    out = _shell(WORKTREE_ROUTE, repo, tmp_path)
    assert "staged.py" in out and "brand_new.py" in out and "skip.log" not in out and "plain.py" not in out
    assert "2 files changed in 2 places." in out


@needs_git
def test_documented_branch_route_reviews_committed_changes(tmp_path):
    assert BRANCH_ROUTE in README_TEXT and "origin/main" in README_TEXT
    assert f"git diff {DOC_FLAGS} <base>...HEAD" in SKILL_TEXT
    repo = _new_repo(tmp_path, {"a.py": "a = 1\n"})
    _git(repo, "switch", "-q", "-c", "feature")
    _write(repo, "a.py", "a = 2\n")
    _write(repo, "b.py", "def made():\n    return 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "change")
    out = _shell(BRANCH_ROUTE.replace("origin/main", "base"), repo, tmp_path)
    assert "a.py" in out and "b.py" in out and "2 files changed in 2 places." in out


@needs_git
def test_documented_flags_survive_common_git_settings(tmp_path):
    for text in (README_TEXT, SKILL_TEXT, focused_read.__doc__):
        assert text.count(DOC_FLAGS) >= 1 and "git diff | " not in text and "git diff --staged |" not in text
    repo = _new_repo(tmp_path, {"staged.py": "a = 1\n", "dir/other.py": "o = 1\n"})
    _write(repo, "staged.py", "a = 2\n")
    _git(repo, "add", "staged.py")
    _write(repo, "dir/new file.py", "def made():\n    return 1\n")
    route = WORKTREE_ROUTE.replace(" --text", "")

    def reviewed(config_text):
        obj = json.loads(_shell(route, repo, tmp_path, config_text))
        return [(i["file"], i["lines"]) for i in obj["items"]]

    plain = reviewed("")
    assert sorted(f for f, _ in plain) == ["dir/new file.py", "staged.py"]
    for config_text in ("[diff]\n\tnoprefix = true\n", "[diff]\n\tmnemonicPrefix = true\n", "[color]\n\tui = always\n"):
        assert reviewed(config_text) == plain, config_text


def _agent_sentence():
    m = re.search(r"Give your agent this sentence:\n\n((?:>.*\n)+)", README_TEXT)
    assert m, "the README has no agent sentence"
    return _plain(m.group(1)).lstrip("> ").strip()


def test_agent_sentence_runs_the_script_with_python3():
    readme = _plain(README_TEXT)
    for m in re.finditer(r"\S*focused-read/focused_read\.py", readme):
        assert readme[:m.start()].endswith("python3 "), readme[max(m.start() - 40, 0):m.end()]
    sentence = _agent_sentence()
    commands = re.findall(r"`([^`]+)`", sentence)
    assert WORKTREE_ROUTE in commands and "project root" in sentence


@needs_git
def test_agent_sentence_command_reports_the_project_under_review(tmp_path):
    command = re.findall(r"`([^`]+)`", _agent_sentence())[0]
    repo = _new_repo(tmp_path, {"app.py": "a = 1\n"})
    _write(repo, "app.py", "a = 2\n")
    assert "app.py" in _shell(command, repo, tmp_path)


def test_readme_installs_outside_the_project():
    readme = _plain(README_TEXT)
    assert CLONE_COMMAND in readme
    assert not re.search(r"(?<!~/)riverbed/skills", readme)
    assert "cloned inside" not in readme


@needs_git
def test_manual_claude_code_route_runs_from_the_project(tmp_path):
    steps = ["mkdir -p ~/.claude/skills", "cp -r ~/riverbed/skills/focused-read ~/.claude/skills/"]
    route = WORKTREE_ROUTE.replace(SCRIPT_HOME_PATH, "~/.claude/skills/focused-read/focused_read.py")
    codex = ["mkdir -p ~/.agents/skills", "cp -r ~/riverbed/skills/focused-read ~/.agents/skills/"]
    for command in steps + codex + [route]:
        assert command in README_TEXT, command
    repo = _new_repo(tmp_path, {"app.py": "a = 1\n"})
    _write(repo, "app.py", "a = 2\n")
    _shell(" && ".join(steps), repo, tmp_path)
    assert "app.py" in _shell(route, repo, tmp_path)
    _shell(" && ".join(codex), repo, tmp_path)
    assert (tmp_path / "home" / ".agents" / "skills" / "focused-read" / "SKILL.md").exists()
    assert (tmp_path / "home" / ".claude" / "skills" / "focused-read" / "focused_read.py").exists()
    assert not (repo / "riverbed").exists()


def test_changelog_drops_the_two_obsolete_references():
    assert not re.search(r"marketplace also lists", CHANGELOG_TEXT)
    assert not re.search(r"pipeline review notes", CHANGELOG_TEXT)
    assert not re.search(r"so those\s+notes stay local", CHANGELOG_TEXT)
    removed_after_0_8_0 = CHANGELOG_TEXT.split("## [0.8.0]")[1].split("## 0.7.1")[0]
    assert "### Removed" not in removed_after_0_8_0


def test_unicode_line_separators_stay_in_a_changed_line():
    patch = "diff --git a/n.txt b/n.txt\n--- a/n.txt\n+++ b/n.txt\n@@ -1 +1 @@\n-old\n+alpha omega\x0cend\u0085x\n"
    (f,) = focused_read.parse_diff(patch)
    assert f.hunks[0].added == ["alpha omega\x0cend\u0085x"]


def test_a_crlf_patch_file_is_read_line_by_line():
    patch = "diff --git a/n.txt b/n.txt\r\n--- a/n.txt\r\n+++ b/n.txt\r\n@@ -1 +1 @@\r\n-old\r\n+new\r\n"
    (f,) = focused_read.parse_diff(patch)
    assert (f.path, f.hunks[0].removed, f.hunks[0].added) == ("n.txt", ["old"], ["new"])


def test_a_copy_section_takes_its_paths_from_copy_from_and_to():
    patch = (
        "diff --git a/a b/x.py b/foo.py\nsimilarity index 100%\n"
        "copy from a b/x.py\ncopy to foo.py\n"
    )
    (f,) = focused_read.parse_diff(patch)
    assert (f.old_path, f.new_path, f.status) == ("a b/x.py", "foo.py", "copied")
    (item,) = triage_diff(patch)
    assert item["file"] == "foo.py"


@pytest.mark.parametrize("tail", ["", "--- a/app.py\n+++ b/app.py\n"])
def test_a_text_section_with_no_hunk_is_rejected(tail):
    patch = "diff --git a/app.py b/app.py\nindex 1111111..2222222 100644\n" + tail
    for text in (patch, _simple_patch("good.py") + patch):
        with pytest.raises(focused_read.DiffError) as err:
            focused_read.parse_diff(text)
        assert "app.py" in str(err.value)


def test_metadata_only_skim_is_not_counted_as_a_hunk():
    patch = "diff --git a/old.py b/new.py\nsimilarity index 100%\nrename from old.py\nrename to new.py\n"
    items = triage_diff(patch)
    text = focused_read.render_text(items)
    assert "1 file changed." in text
    assert text.splitlines()[-2:] == ["SKIM", "  1. SKIM  new.py   renames"]
    page = focused_read.render_html(items)
    assert "1 file changed." in page and "<code>new.py</code>: renames" in page


# ---------------------------------------------------------------------------
# Changed-line ranges: a report range points at changed lines, not at the
# context Git prints around them.
# ---------------------------------------------------------------------------


def _ctx(first, last):
    return [f" ctx_{n} = 0" for n in range(first, last + 1)]


def _raw_diff(path, header, body, head_extra="", old_path=None):
    old_path = old_path or path
    return (
        f"diff --git a/{old_path} b/{path}\n{head_extra}--- a/{old_path}\n+++ b/{path}\n{header}\n"
        + "".join(f"{line}\n" for line in body)
    )


def test_rename_with_one_changed_line_points_at_that_line():
    body = _ctx(12, 14) + ["-v_15 = 1", "+v_15 = 2"] + _ctx(16, 18)
    diff = _raw_diff(
        "src/new_name.py", "@@ -12,7 +12,7 @@", body,
        head_extra="similarity index 90%\nrename from src/old_name.py\nrename to src/new_name.py\n",
        old_path="src/old_name.py",
    )
    items = triage_diff(diff)
    assert [(i["lines"], i["lines_side"]) for i in items] == [("15-15", "new")]
    assert "line 15" in focused_read.render_text(items)


def test_two_separate_edits_in_one_hunk_span_both():
    body = _ctx(10, 12) + ["-a_13 = 1", "+a_13 = 2"] + _ctx(14, 16) + ["-b_17 = 1", "+b_17 = 2"] + _ctx(18, 20)
    items = triage_diff(_raw_diff("src/x.py", "@@ -10,11 +10,11 @@", body))
    assert items[0]["lines"] == "13-17"


def test_no_newline_marker_is_not_a_changed_line():
    body = _ctx(10, 12) + ["-last_13 = 1", "\\ No newline at end of file", "+last_13 = 2", "\\ No newline at end of file"]
    items = triage_diff(_raw_diff("src/x.py", "@@ -10,4 +10,4 @@", body))
    assert items[0]["lines"] == "13-13"


def test_deletion_only_hunk_reports_removed_old_lines():
    body = _ctx(10, 10) + ["-gone_11 = 1", "-gone_12 = 2"] + _ctx(13, 14)
    items = triage_diff(_raw_diff("src/x.py", "@@ -10,5 +10,3 @@", body))
    assert (items[0]["lines"], items[0]["lines_side"]) == ("11-12", "old")
    assert _row(_raw_diff("src/x.py", "@@ -10,5 +10,3 @@", body)).endswith("removed lines 11-12")


def test_deletion_that_empties_a_surviving_file_keeps_its_old_range():
    body = ["-one = 1", "-two = 2", "-three = 3"]
    items = triage_diff(_raw_diff("src/x.py", "@@ -1,3 +0,0 @@", body))
    assert (items[0]["lines"], items[0]["lines_side"]) == ("1-3", "old")


def test_whole_file_deletion_still_has_no_range():
    diff = _raw_diff("src/x.py", "@@ -1,2 +0,0 @@", ["-one = 1", "-two = 2"], head_extra="deleted file mode 100644\n")
    item = triage_diff(diff)[0]
    assert item["lines"] is None and item["lines_side"] is None


def test_row_lists_new_starts_then_removed_starts():
    added = _raw_diff("src/x.py", "@@ -10,1 +10,2 @@", ["+x_10 = 1", " keep = 0"])
    removed = "@@ -40,3 +41,1 @@\n" + " keep = 0\n-gone_41 = 1\n-gone_42 = 2\n"
    one_each = _raw_diff("src/x.py", "@@ -10,1 +10,2 @@", ["+x_10 = 1", " keep = 0"]) + removed
    assert _row(one_each).endswith("line 10; removed lines 41-42")
    assert _row(added).endswith("line 10")


# ---------------------------------------------------------------------------
# A Look row always says why it is in Look.
# ---------------------------------------------------------------------------


def test_plain_code_value_change_row_says_why_it_is_look():
    diff = _one_hunk("src/crlf.py", ["     total = (1 +", "-        2)", "+        3)"])
    row = _row(diff)
    assert row == "changes code, line 11", row


@pytest.mark.parametrize(
    "path, fmt",
    [
        ("config.json", "JSON"),
        ("config.yml", "YAML"),
        ("config.yaml", "YAML"),
        ("settings.toml", "TOML"),
        ("data/prices.csv", "CSV"),
        ("data/prices.tsv", "TSV"),
        ("layout.xml", "XML"),
        ("setup.ini", "INI"),
        ("deps.lock", "lockfile"),
        # Under __snapshots__/ it would be test data, which says "test data changed".
        ("ui/view.snap", "snapshot"),
        ("icons/logo.svg", "SVG"),
        ("CONFIG.YAML", "YAML"),
    ],
)
def test_data_change_row_names_the_file_format(path, fmt):
    # An edit to a data file says which values changed, not "data changed".
    diff = _one_hunk(path, [" name: app", "-retries: 2", "+retries: 3"])
    items = triage_diff(diff)
    # A lockfile is Skim whatever it says, so it has no row; every other format is a Look row.
    if not path.endswith(".lock"):
        row = _row(diff)
        assert row.startswith(f"changes {fmt} values"), row
        assert f"changes {fmt} values" in focused_read.render_text(items)
    assert focused_read.describe_change(focused_read.parse_diff(diff)[0].hunks[0], path).reason == f"Changes {fmt} values."
    assert "data changed" not in focused_read.render_text(items).lower()


def test_every_data_extension_has_a_format_name():
    extensions = re.search(r"\(([^)]*)\)", focused_read.DATA_FILE_RE.pattern).group(1)
    expanded = set()
    for ext in extensions.split("|"):
        expanded |= {"yml", "yaml"} if ext == "ya?ml" else {ext}
    assert expanded == set(focused_read.DATA_FORMATS)


def test_one_line_range_says_line_and_longer_range_says_lines():
    # A single changed line reads "line 12", never "lines 12-12", in every output.
    one = _one_hunk("src/one.py", [" a = 1", "-b = 2", "+b = 3"])
    items = triage_diff(one)
    assert items[0]["lines"] == "11-11"
    text = focused_read.render_text(items)
    assert text.endswith(" line 11") and "11-11" not in text
    html_out = focused_read.render_html(items)
    assert "line 11" in html_out and "11-11" not in html_out
    reason = focused_read.to_json_obj(items)["read_order"][0]["reason"]
    assert reason.endswith(" line 11"), reason

    removed = _raw_diff("src/x.py", "@@ -10,3 +10,2 @@", [" keep = 0", "-gone_11 = 1", " keep = 0"])
    assert _row(removed).endswith("removed line 11")

    longer = _one_hunk("src/two.py", [" a = 1", "-b = 2", "-c = 3", "+b = 4", "+c = 5"])
    assert _row(longer).endswith("lines 11-12")

    parts = [
        make_file_diff(f"src/reminders/r{i}.py", "old_client.send(reminder)", "notify.send(reminder)")
        for i in range(1, 6)
    ]
    rows = focused_read.build_rows(triage_diff("\n".join(parts)))
    collapsed_text = " ".join(rows[0]["reason_lines"])
    assert re.search(r"Read r1\.py:\d+;", collapsed_text), collapsed_text


# ---------------------------------------------------------------------------
# Describer wording: no self-reference, and a direct reason without a name.
# ---------------------------------------------------------------------------


def test_a_top_level_local_does_not_add_itself():
    diff = (
        "diff --git a/src/checkout.tsx b/src/checkout.tsx\n--- a/src/checkout.tsx\n+++ b/src/checkout.tsx\n"
        "@@ -3,0 +4 @@\n+const x = 1;\n"
    )
    items = triage_diff(diff)
    reasons = [i["reason"] for i in items] + [s["reason"] for i in items for s in i["signals"]]
    assert not any("x adds x" in r for r in reasons), reasons
    assert "x adds x" not in focused_read.render_text(items)


def test_unnamed_condition_wrap_reads_as_a_direct_reason():
    diff = _one_hunk("src/a.ts", ["-  deliver();", "+  if (enabled) {", "+    deliver();", "+  }"])
    item = triage_diff(diff)[0]
    assert item["rule"] == "wrapped_in_condition"
    assert item["reason"] == "Puts existing code behind `enabled`."
    assert _row(diff).startswith("puts existing code behind `enabled`")


def test_a_local_added_inside_a_named_function_is_still_described():
    diff = _one_hunk("src/a.ts", [" export function POST() {", "+  const id = readId();"])
    item = triage_diff(diff)[0]
    assert (item["rule"], item["reason"]) == ("added_locals", "POST adds id, from readId().")


# ---------------------------------------------------------------------------
# Credential labels come from rules.json, so a custom --rules file changes them.
# ---------------------------------------------------------------------------


def _custom_rules(tmp_path, edit, name="rules.json"):
    """Write a copy of the default rules, changed by edit(), and return the copy's path."""
    raw = json.loads(RULES_PATH.read_text())
    edit(raw)
    path = tmp_path / name
    path.write_text(json.dumps(raw))
    return path


def _secret_rule(raw):
    return next(r for r in raw["secrets"]["rules"] if r["name"] == "secret_value")


def _relabel_credentials(raw):
    cfg = _secret_rule(raw)
    cfg["pile"] = "look"
    cfg["reason"] = "Custom secret."
    cfg["outcomes"] = {"test_secret_value": ["skim", "Custom test secret."]}


REAL_SECRET_LINE = '+password = "correct horse battery staple"'
FAKE_SECRET_LINE = '+password = "test-password-123"'


def _secret_signals(path, line, rules_path):
    rules = focused_read.load_rules(rules_path)
    items = focused_read.triage(_one_hunk(path, [line]), rules)
    return [(s["pile"], s["reason"], s["rule"]) for i in items for s in i["signals"] if s["rule"] in ("secret_value", "test_secret_value")]


def test_custom_rules_set_the_credential_pile_and_reason(tmp_path):
    rules_path = _custom_rules(tmp_path, _relabel_credentials)
    assert _secret_signals("src/app.py", REAL_SECRET_LINE, rules_path) == [("look", "Custom secret.", "secret_value")]


def test_custom_rules_set_the_test_credential_outcome(tmp_path):
    rules_path = _custom_rules(tmp_path, _relabel_credentials)
    assert _secret_signals("src/app.py", FAKE_SECRET_LINE, rules_path) == [("skim", "Custom test secret.", "test_secret_value")]


def test_custom_credential_reason_keeps_the_known_prefix_detail(tmp_path):
    rules_path = _custom_rules(tmp_path, _relabel_credentials)
    # This is fake: not a real token, made up for this test.
    line = f'+x = "{FAKE_GITHUB_TOKEN}"'
    assert _secret_signals("src/app.py", line, rules_path) == [("look", "Custom secret (ghp_ key).", "secret_value")]


def test_default_credential_reasons_are_unchanged():
    assert _secret_signals("src/app.py", REAL_SECRET_LINE, RULES_PATH) == [("stop", "A credential-looking value was added.", "secret_value")]
    assert _secret_signals("src/app.py", FAKE_SECRET_LINE, RULES_PATH) == [("look", "Test credential values.", "test_secret_value")]


def test_an_older_custom_rules_file_without_outcomes_still_classifies_test_values(tmp_path):
    def old_format(raw):
        _secret_rule(raw).pop("outcomes", None)

    rules_path = _custom_rules(tmp_path, old_format)
    assert _secret_signals("src/app.py", FAKE_SECRET_LINE, rules_path) == [("look", "Test credential values.", "test_secret_value")]
    assert _secret_signals("src/app.py", REAL_SECRET_LINE, rules_path)[0][0] == "stop"


def test_rules_option_relabels_credentials_in_the_report(tmp_path):
    rules_path = _custom_rules(tmp_path, _relabel_credentials)
    diff_path = tmp_path / "change.diff"
    diff_path.write_text(_one_hunk("src/app.py", [REAL_SECRET_LINE]))
    result = subprocess.run(
        [sys.executable, str(FOCUSED_READ_PATH), "--text", "--rules", str(rules_path), str(diff_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    )
    out = result.stdout.decode()
    assert "LOOK  src/app.py" in out and "custom secret" in out.lower(), out


# ---------------------------------------------------------------------------
# The test-path pattern is tests.path in the active rules file.
# ---------------------------------------------------------------------------

CHECKS_PATH = "(^|/)checks/"
DROPPED_ASSERTION = [" def test_a():", "-    assert x == 1", "+    pass"]


def _checks_are_tests(raw):
    raw["tests"]["rules"][0]["path"] = CHECKS_PATH


def _rule_names(diff, rules):
    return {i["rule"] for i in focused_read.triage(diff, rules)}


def test_custom_test_path_decides_which_files_are_tests(tmp_path):
    custom = focused_read.load_rules(_custom_rules(tmp_path, _checks_are_tests))
    default = focused_read.load_rules(RULES_PATH)
    in_checks = _one_hunk("checks/a.py", DROPPED_ASSERTION)
    in_tests = _one_hunk("tests/a.py", DROPPED_ASSERTION)
    assert "removed_assertion" in _rule_names(in_checks, custom)
    assert "removed_assertion" not in _rule_names(in_tests, custom)
    assert "removed_assertion" not in _rule_names(in_checks, default)
    assert "removed_assertion" in _rule_names(in_tests, default)


def test_rules_option_applies_a_custom_test_path(tmp_path):
    rules_path = _custom_rules(tmp_path, _checks_are_tests)
    diff_path = tmp_path / "change.diff"
    diff_path.write_text(_one_hunk("checks/a.py", DROPPED_ASSERTION))
    out = subprocess.run(
        [sys.executable, str(FOCUSED_READ_PATH), "--text", "--rules", str(rules_path), str(diff_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
    ).stdout.decode()
    assert "STOP  checks/a.py" in out and "assertions removed or changed" in out, out


def test_triage_uses_the_rules_it_is_given_even_after_other_rules_load(tmp_path):
    custom = focused_read.load_rules(_custom_rules(tmp_path, _checks_are_tests))
    diff = _one_hunk("checks/a.py", DROPPED_ASSERTION) + _one_hunk("src/app.py", ["+x = 1"])
    items = focused_read.triage(diff, custom)
    before = (focused_read.render_text(items), [r["role"] for r in focused_read.build_rows(items)])
    focused_read.load_rules(RULES_PATH)  # another configuration loads between triage and rendering
    after = (focused_read.render_text(items), [r["role"] for r in focused_read.build_rows(items)])
    assert after == before
    assert "tests" in before[1]
    # Triage with the default rules afterwards does not see the custom pattern.
    assert "removed_assertion" not in _rule_names(_one_hunk("checks/a.py", DROPPED_ASSERTION), focused_read.load_rules(RULES_PATH))


# ---------------------------------------------------------------------------
# Only documentation text files count as documentation.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["CMakeLists.txt", "robots.txt", "requirements.txt", "src/notes.txt"])
def test_generic_text_files_are_not_documentation(path):
    fired = all_rules_fired(triage_diff(_one_hunk(path, [" a", "-old line", "+new line"])))
    assert "docs" not in fired


@pytest.mark.parametrize("path", ["docs/guide.txt", "README.txt", "CHANGELOG.txt", "pkg/readme.txt", "notes.md", "guide.rst"])
def test_documentation_files_are_documentation(path):
    fired = all_rules_fired(triage_diff(_one_hunk(path, [" a", "-old line", "+new line"])))
    assert "docs" in fired


# ---------------------------------------------------------------------------
# One direct case for each of these rules: the rule that wins and its pile.
# ---------------------------------------------------------------------------


def _rule_and_pile(diff):
    (item,) = triage_diff(diff)
    return item["rule"], item["pile"]


def test_secrets_file_is_a_stop():
    diff = _one_hunk(".env.production", [" LOG_LEVEL=info", "-DEBUG=1", "+DEBUG=0"])
    assert _rule_and_pile(diff) == ("secrets_file", "stop")


def test_payments_module_is_a_stop_even_for_a_comment_edit():
    diff = _one_hunk("src/billing_utils.py", ["-# old note", "+# new note"])
    assert _rule_and_pile(diff) == ("payments_module", "stop")


def test_ci_config_is_a_stop():
    diff = _one_hunk(".github/workflows/x.yml", ["-    runs-on: ubuntu-22.04", "+    runs-on: ubuntu-latest"])
    assert _rule_and_pile(diff) == ("ci_config", "stop")


def test_deploy_config_is_a_stop():
    diff = _one_hunk("Dockerfile", ["-FROM python:3.11", "+FROM python:3.12"])
    assert _rule_and_pile(diff) == ("deploy_config", "stop")


def test_removed_test_function_is_a_stop():
    diff = _one_hunk("tests/test_cart.py", ["-def test_empty_cart():", "-    cart = Cart()", "-    cart.clear()", " "])
    assert _rule_and_pile(diff) == ("removed_test_function", "stop")


def test_binary_file_that_is_not_a_lockfile_is_a_look():
    diff = (
        "diff --git a/assets/logo.png b/assets/logo.png\n"
        "index 1111111..2222222 100644\n"
        "Binary files a/assets/logo.png and b/assets/logo.png differ\n"
    )
    assert _rule_and_pile(diff) == ("binary_file", "look")


def test_return_changed_is_a_look():
    diff = _one_hunk("src/price.py", [" def price(total):", "-    return total", "+    return total - discount"])
    assert _rule_and_pile(diff) == ("return_changed", "look")


def test_added_locals_is_a_look():
    diff = _one_hunk("src/a.ts", [" function run() {", "+  const id = readId();"])
    assert _rule_and_pile(diff) == ("added_locals", "look")


# --- wrong piles and labels ------------------------------------------------------------


def _rules_with_tests_outcomes_removed(*keys):
    rules = focused_read.load_rules(RULES_PATH)
    tests = dict(focused_read.rule(rules, "tests"))
    tests["outcomes"] = {k: v for k, v in tests["outcomes"].items() if k not in keys}
    rules["by_name"] = dict(rules["by_name"], tests=tests)
    return rules


def _rules_names(diff_text):
    return [rule for _, rule in _signals(diff_text)]


def test_swapped_lines_are_not_formatting_only():
    # Git shows a swap of two lines as: removed a, unchanged b, added a.
    swap = _one_hunk("src/views.py", ["-    check_permissions(req)", "     do_work(req)", "+    check_permissions(req)"])
    assert "formatting_only" not in _rules_names(swap)
    assert triage_diff(swap)[0]["pile"] != "skim"

    swap_reindented = _one_hunk(
        "src/views.py", ["-    check_permissions(req)", "     do_work(req)", "+        check_permissions(req)"]
    )
    assert "formatting_only" not in _rules_names(swap_reindented)
    assert triage_diff(swap_reindented)[0]["pile"] != "skim"

    reindent = _one_hunk("src/views.py", ["-  a()", "-  b()", "+    a()", "+    b()"])
    assert "formatting_only" in _rules_names(reindent)
    assert triage_diff(reindent)[0]["pile"] == "skim"


def test_hyphenated_names_are_not_tests():
    rules = focused_read.load_rules(RULES_PATH)
    for path in ("src/spec-parser.ts", "src/test-mode.ts", "src/parser.ts"):
        assert not focused_read._is_test_path(path, rules), path
        diff = _one_hunk(path, ["+  if (len > maxBodySize) throw new Error();"])
        assert ("stop", "request_limits") in _signals(diff), path
    for path in ("tests/test_x.py", "src/x.test.ts", "spec/x_spec.rb", "pkg/a_test.go", "src/x-test.js", "src/tests.rs"):
        assert focused_read._is_test_path(path, rules), path
    assert rules["test_path_re"].pattern == focused_read.rule(rules, "tests")["path"]


@pytest.mark.parametrize(
    "path,line,broad",
    [
        ("src/a.py", "except Exception as e:", True),
        ("src/a.py", "except BaseException:", True),
        ("src/a.py", "except:", True),
        ("src/a.py", "except Exception:", True),
        ("src/a.py", "except ValueError as e:", False),
        ("src/A.java", "} catch (Exception e) {", True),
        ("src/A.java", "} catch (Exception) {", True),
        ("src/A.java", "} catch (Throwable t) {", True),
        ("src/A.java", "} catch (IOException e) {", False),
        ("src/A.java", "} catch (e) {", False),
        ("src/a.js", "} catch (e) {", True),
        ("src/a.ts", "} catch (err) {", True),
        ("src/a.js", "} catch (Err) {", True),
        ("src/a.tsx", "} catch {", True),
        ("src/A.cs", "} catch (IOException) {", False),
        ("src/A.cs", "} catch (ex) {", False),
        ("src/A.cs", "} catch (Exception ex) {", True),
    ],
)
def test_broad_except_forms(path, line, broad):
    diff = _one_hunk(path, [f"+{line}", "+    handle()"])
    assert ("look" in [p for p, r in _signals(diff) if r == "broad_except"]) == broad


def test_broad_except_reports_matched_text_and_line():
    diff = _one_hunk("src/a.py", [" x = 1", "+try_it()", "+except Exception as e:", "+    pass"])
    item = triage_diff(diff)[0]
    sig = next(s for s in item["signals"] if s["rule"] == "broad_except")
    assert sig["matched"] == [{"name": "except Exception as e:", "line": 12, "where": "added"}]


def test_deletion_words_in_prose_are_not_stops():
    def fired(path, line):
        rules = _rules_names(_one_hunk(path, [f"+{line}"]))
        return {r for r in rules if r in ("delete_data", "drop_column")}

    assert not fired("src/a.py", 'msg = "please delete from your cart"')
    assert not fired("docs/upgrade.md", "You can delete from the list any time.")
    assert not fired("docs/upgrade.md", "Run ALTER TABLE users DROP COLUMN email to clean up.")
    assert not fired("docs/upgrade.md", 'db.run("DELETE FROM users")')

    assert "delete_data" in fired("src/a.py", 'db.run("DELETE  FROM sessions")')
    assert "delete_data" in fired("src/a.py", "db.execute('DELETE FROM users')")
    assert "delete_data" in fired("src/a.py", 'q = f"DELETE FROM {table}"')
    assert "delete_data" in fired("src/a.js", "db.run(`TRUNCATE TABLE sessions`)")
    assert "delete_data" in fired("db/cleanup.sql", "DELETE FROM users;")
    assert "delete_data" in fired("db/cleanup.sql", "WITH old AS (SELECT id FROM u) DELETE FROM users;")
    assert "delete_data" in fired("docs/examples/cleanup.sql", "WITH old AS (SELECT id FROM u) DELETE FROM users;")
    assert "delete_data" in fired("src/a.py", "Session.objects.all().delete()")
    assert "delete_data" in fired("src/a.rb", "User.destroy_all()")

    assert "drop_column" in fired("db/drop.sql", "ALTER TABLE orders DROP COLUMN legacy_sku;")
    assert "drop_column" in fired("docs/examples/drop.sql", "ALTER TABLE orders DROP COLUMN legacy_sku;")
    assert "drop_column" in fired("db/m.rb", "remove_column :orders, :legacy_sku")
    assert "drop_column" in fired("db/m.py", "migrations.RemoveField(model_name='order', name='legacy_sku')")

    def reason(path, body):
        item = triage_diff(_one_hunk(path, body))[0]
        return next(s["reason"] for s in item["signals"] if s["rule"] == "drop_column")

    assert reason("src/m.py", ["+run('ALTER TABLE orders DROP COLUMN legacy_sku')"]) == "Drops column legacy_sku."
    mixed = ['+note = "you may drop column email later"', "+run('ALTER TABLE orders DROP COLUMN legacy_sku')"]
    assert reason("src/m.py", mixed) == "Drops column legacy_sku."
    prose_then_call = ['+x = "say drop column email"', "+op.remove_column :orders, :legacy_sku"]
    assert reason("src/m.rb", prose_then_call) == "Drops column legacy_sku."

    # The deletion reason still says what matched and on which line.
    item = triage_diff(_one_hunk("src/a.py", [" x = 1", '+db.run("DELETE  FROM sessions")']))[0]
    sig = next(s for s in item["signals"] if s["rule"] == "delete_data")
    assert sig["matched"] == [{"name": "DELETE FROM", "line": 11, "where": "added"}]


def test_new_file_in_tests_is_labelled_by_content():
    def new_file(path, added):
        return (
            f"diff --git a/{path} b/{path}\nnew file mode 100644\nindex 0000000..1111111\n"
            f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(added)} @@\n" + "".join(f"+{l}\n" for l in added)
        )

    helper = new_file("tests/conftest.py", ["import pytest"])
    item = triage_diff(helper)[0]
    assert (item["pile"], item["rule"]) == ("look", "new_test_file")
    assert "new file in tests" in focused_read.render_text(triage_diff(helper), "add helper")
    # A data file there is test data, a new test case.
    fixture = new_file("tests/fixtures/user.json", ['{"name": "Ada"}'])
    assert "new test case" in focused_read.render_text(triage_diff(fixture), "add fixture")

    asserts = new_file("tests/test_math.py", ["assert add(1, 2) == 3"])
    item = triage_diff(asserts)[0]
    assert (item["pile"], item["rule"]) == ("look", "new_assertion")
    assert "function" not in item["reason"]
    assert "new assertions" in focused_read.render_text(triage_diff(asserts), "add check")

    func = new_file("tests/test_math.py", ["def test_add():", "    assert add(1, 2) == 3"])
    assert triage_diff(func)[0]["rule"] == "new_test_function"

    # An older rules file without the two new outcomes still gets the right labels.
    old_rules = _rules_with_tests_outcomes_removed("new_assertion", "new_test_file")
    assert focused_read.triage(helper, old_rules)[0]["rule"] == "new_test_file"
    assert focused_read.triage(asserts, old_rules)[0]["rule"] == "new_assertion"
    assert focused_read.triage(func, old_rules)[0]["rule"] == "new_test_function"

    # An outcome set in the rules file wins over the default.
    custom = _rules_with_tests_outcomes_removed("new_test_file")
    custom["by_name"]["tests"]["outcomes"]["new_test_file"] = ["skim", "Helper added."]
    item = focused_read.triage(helper, custom)[0]
    assert (item["pile"], item["reason"]) == ("skim", "Helper added.")


def test_embedded_sql_must_start_the_string_literal():
    def fired(path, line):
        rules = _rules_names(_one_hunk(path, [f"+{line}"]))
        return {r for r in rules if r in ("delete_data", "drop_column")}

    # A semicolon or quote in the middle of a sentence does not start SQL.
    assert not fired("src/a.py", 'msg = "To clean up; delete from your cart"')
    assert not fired("src/a.py", "msg = 'He said \"stop\" and delete from the cart'")
    assert not fired("src/a.py", 'note = "later; drop column email"')
    assert "delete_data" in fired("src/a.py", 'db.run("DELETE FROM carts")')

    # A sentence that mentions a deletion call is not a call.
    assert not fired("src/a.rb", 'msg = "call .destroy_all() to clean up"')
    assert not fired("src/a.py", "msg = 'Session.objects.all().delete() is slow'")
    assert "delete_data" in fired("src/a.rb", 'puts "done"; User.destroy_all()')

    # The reason names the column from the real statement, not from the note.
    body = ['+note = "later; drop column email"', "+run('ALTER TABLE orders DROP COLUMN legacy_sku')"]
    item = triage_diff(_one_hunk("src/m.py", body))[0]
    assert next(s["reason"] for s in item["signals"] if s["rule"] == "drop_column") == "Drops column legacy_sku."

    # In a .sql file, SQL still matches anywhere on a line.
    assert "delete_data" in fired("db/c.sql", "UPDATE t SET a = 1; DELETE FROM users;")
    assert "drop_column" in fired("db/c.sql", "BEGIN; ALTER TABLE orders DROP COLUMN legacy_sku;")


def test_new_test_function_ignores_block_comments_and_keeps_rust_attributes():
    def new_file(path, added):
        return (
            f"diff --git a/{path} b/{path}\nnew file mode 100644\nindex 0000000..1111111\n"
            f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(added)} @@\n" + "".join(f"+{l}\n" for l in added)
        )

    helper = new_file("tests/helpers.ts", ["/*", "test('old', () => {});", "*/", "export const x = 1;"])
    assert triage_diff(helper)[0]["rule"] == "new_test_file"
    one_line = new_file("tests/helpers.ts", ["/* test('old', () => {}); */", "export const x = 1;"])
    assert triage_diff(one_line)[0]["rule"] == "new_test_file"
    real = new_file("tests/helpers.ts", ["/* note */", "test('new', () => {});"])
    assert triage_diff(real)[0]["rule"] == "new_test_function"

    rust = new_file("crates/x/tests/plain.rs", ["#[tokio::test]", "async fn runs() {}"])
    assert triage_diff(rust)[0]["rule"] == "new_test_function"
    rust_commented = new_file("crates/x/tests/plain.rs", ["/*", "#[test]", "*/", "fn helper() {}"])
    assert triage_diff(rust_commented)[0]["rule"] == "new_test_file"


def test_sql_literal_boundaries_span_lines():
    def signals(path, added):
        items = triage_diff(_one_hunk(path, [f"+{l}" for l in added]))
        return {s["rule"]: s["reason"] for i in items for s in i["signals"] if s["rule"] in ("delete_data", "drop_column")}

    # One statement can run over several lines of a string.
    split = signals("src/a.js", ["db.query(`", "  DELETE", "  FROM users", "`)"])
    assert split.get("delete_data") == "Data deletion statement: matched `DELETE FROM` on line 11."

    # The second line of a string with a sentence in it does not start SQL.
    assert not signals("src/a.js", ["const msg = `Thanks for shopping.", "delete from your cart any time`;"])

    # ALTER TABLE must be followed by a table name, then DROP COLUMN.
    assert not signals("src/m.py", ['msg = "ALTER TABLE examples are fictional; DROP COLUMN email is a command name"'])

    # A call quoted in a string is an example. The column comes from the real statement.
    body = ['note = ".remove_column(:orders, :email)"', "run('ALTER TABLE orders DROP COLUMN legacy_sku')"]
    assert signals("src/m.rb", body).get("drop_column") == "Drops column legacy_sku."
    assert signals("src/m.py", ["run('ALTER TABLE IF EXISTS public.orders DROP COLUMN sku')"]).get("drop_column") == "Drops column sku."

    # Unchanged lines show where strings open and close. The match must touch an added line.
    def side(path, body):
        items = triage_diff(_one_hunk(path, body))
        return {s["rule"]: s["reason"] for i in items for s in i["signals"] if s["rule"] in ("delete_data", "drop_column")}

    assert not side("src/a.js", [" const msg = `Thanks for shopping.", "+delete from your cart any time", " `;"])
    added_keyword = side("src/a.js", [" db.query(`", "+  DELETE", "   FROM users", " `)"])
    assert added_keyword.get("delete_data") == "Data deletion statement: matched `DELETE FROM` on line 11."
    assert not side("src/a.js", [' db.run("DELETE FROM users")', "+x = 1"])
    assert not side("src/a.py", [" run('ALTER TABLE t DROP COLUMN a')", "+x = 1"])

    # A quoted table name can contain spaces.
    quoted = side("src/a.js", ["+db.query('ALTER TABLE \"order history\" DROP COLUMN sku')"])
    assert quoted.get("drop_column") == "Drops column sku."
    escaped = side("src/a.js", ['+db.query("ALTER TABLE \\"order history\\" DROP COLUMN sku")'])
    assert escaped.get("drop_column") == "Drops column sku."
    for line in ['+run(f"ALTER TABLE {table} DROP COLUMN sku")', '+cur.execute("ALTER TABLE %s DROP COLUMN sku" % t)']:
        assert side("src/a.py", [line]).get("drop_column") == "Drops column sku."


# ---------------------------------------------------------------------------
# No em dash or en dash in any output.
# ---------------------------------------------------------------------------


DASHES = ("—", "–")


def test_no_output_contains_an_em_dash_or_en_dash():
    # Every eval case, plus one-line, removed-line and repeated-change rows.
    diffs = [(case / "change.diff").read_text() for case in discover_cases()]
    diffs.append(_one_hunk("config.json", [' "a": 1,', '-"b": 2', '+"b": 3']))
    diffs.append(_raw_diff("src/x.py", "@@ -10,3 +10,2 @@", [" keep = 0", "-gone_11 = 1", " keep = 0"]))
    diffs.append("\n".join(
        make_file_diff(f"src/reminders/r{i}.py", "old_client.send(reminder)", "notify.send(reminder)")
        for i in range(1, 6)
    ))
    for diff in diffs:
        items = triage_diff(diff)
        outputs = {
            "text": focused_read.render_text(items, "a task"),
            # Unescaped, so an entity such as &mdash; counts too.
            "html": html.unescape(focused_read.render_html(items, "a task")),
            "json": json.dumps(focused_read.to_json_obj(items, "a task"), ensure_ascii=False),
        }
        for name, out in outputs.items():
            for dash in DASHES:
                assert dash not in out, f"{name} output has U+{ord(dash):04X}: {out[out.index(dash) - 60:out.index(dash) + 20]!r}"
    # The pull request comments are fixed text around the text report.
    for workflow in ("focused-read.yml", "size-check.yml"):
        text = (REPO_ROOT / ".github" / "workflows" / workflow).read_text()
        for dash in DASHES:
            assert dash not in text, f"{workflow} has U+{ord(dash):04X}"


# ---------------------------------------------------------------------------
# A short report on a large change: pull requests #18 to #21 together.
# ---------------------------------------------------------------------------


PRS_18_TO_21 = CASES_DIR / "21-stop-riverbed-prs-18-to-21"

PRS_18_TO_21_SPLIT = """\
17 files changed in 111 places. Consider splitting it:
  a. .github/ (3 files)
  b. evals/ (4 files)
  c. skills/focused-read/ (4 files)
  d. .claude-plugin/ (2 files)
  plus 4 other files: CHANGELOG.md, CONTRIBUTING.md, README.md, docs/about.md"""

PRS_18_TO_21_ROWS = """\
READ IN THIS ORDER
   1. STOP  .github/workflows/focused-read.yml    CI configuration, lines 41, 84, 126
   2. STOP  .github/workflows/size-check.yml      CI configuration, lines 73, 94
   3. STOP  evals/test_focused_read.py            assertions removed or changed,
                                                  lines 162, 218, 663, 698, 773 +10 more
   4. LOOK  skills/focused-read/focused_read.py   adds changed_lines() and 31 more definitions;
                                                  changes _is_test_path and 10 more;
                                                  removes DIFF_HEADER_RE and 3 more,
                                                  lines 48, 125, 190, 383, 451 +46 more
   5. LOOK  skills/focused-read/rules.json        changes JSON values, lines 47, 109, 193, 234, 265
   6. LOOK  .claude-plugin/marketplace.json       changes JSON values, line 12
   7. LOOK  .claude-plugin/plugin.json            changes JSON values, line 3
   8. LOOK  evals/test_focused_read_workflow.py   new tests, lines 1-206
   9. LOOK  evals/test_docs.py                    new tests, lines 1-112
  10. LOOK  evals/test_size_check.py              new tests, lines 1-71"""


def _prs_18_to_21_report():
    items = triage_diff((PRS_18_TO_21 / "change.diff").read_text())
    return focused_read.render_text(items, (PRS_18_TO_21 / "task.txt").read_text().strip())


def _row_blocks(report):
    """Each READ IN THIS ORDER row of a text report, as its list of lines."""
    if "READ IN THIS ORDER\n" not in report:
        return []
    section = report.split("READ IN THIS ORDER\n", 1)[1].split("\n\n", 1)[0]
    blocks = []
    for line in section.splitlines():
        if re.match(r"^\s+\d+\. (STOP|LOOK) ", line):
            blocks.append([line])
        elif blocks:
            blocks[-1].append(line)
    return blocks


def test_prs_18_to_21_report_matches_the_expected_rows_and_split():
    report = _prs_18_to_21_report()
    assert PRS_18_TO_21_SPLIT in report
    assert PRS_18_TO_21_ROWS + "\n\nSKIM\n" in report


def test_no_row_wraps_past_four_lines():
    reports = [_prs_18_to_21_report()]
    reports += [
        focused_read.render_text(triage_diff((case / "change.diff").read_text()), "a task")
        for case in discover_cases()
    ]
    for report in reports:
        for block in _row_blocks(report):
            assert len(block) <= focused_read.MAX_ROW_LINES, "\n".join(block)


def test_row_names_at_most_three_of_a_kind_and_five_line_numbers():
    hunks = [_hunk_at(10 + 30 * i, [" ", f"+def helper_{i}(x):", f"+    return x + {i}"]) for i in range(8)]
    row = _row(_file("src/many.py", *hunks))
    assert row == "adds helper_0(), helper_1(), helper_2() and 5 more functions, lines 11, 41, 71, 101, 131 +3 more"


def test_near_identical_phrases_fold_into_the_changes_count():
    hunks = [
        _hunk_at(10 + 30 * i, [f" def {name}(items):", "-    return len(items)", "+    return _hunk_count(items)"])
        for i, name in enumerate(["render_text", "render_html", "skim_header"])
    ]
    row = _row(_file("src/report.py", *hunks))
    assert "now calls" not in row
    assert row.startswith("changes render_text, render_html and skim_header,")


def test_one_specific_phrase_stays():
    row = _row(_file("src/report.py", _hunk_at(10, [" def render(items):", "-    return len(items)", "+    return count(items)"])))
    assert row.startswith("render now calls count instead of len,")


def test_row_names_one_or_two_matched_identifiers():
    one = _one_hunk("src/client.py", [" def call(api):", "-    api.get(url)", "+    api.get(url, token=accessToken)"])
    two = _one_hunk("src/client.py", [" def call(api):", "-    api.get(url)", "+    api.get(url, accessToken, sessionCookie)"])
    three = _one_hunk("src/client.py", [" def call(api):", "-    api.get(url)", "+    api.get(url, accessToken, sessionCookie, apiKey)"])
    assert _row(one).startswith("uses credential names such as accessToken,")
    assert _row(two).startswith("uses credential names such as accessToken and sessionCookie,")
    # Past two names the row gives none: a list of identifiers tells a stranger little.
    assert _row(three).startswith("uses credential names, line")


def test_a_reason_keeps_the_case_of_an_acronym():
    diff = _one_hunk(".github/workflows/x.yml", ["-    runs-on: ubuntu-22.04", "+    runs-on: ubuntu-latest"])
    assert _row(diff).startswith("CI configuration,")
    assert focused_read.lower_first("Changes JSON values") == "changes JSON values"
    assert focused_read.lower_first("IPC transport") == "IPC transport"


def test_broad_except_does_not_match_prose_in_markdown():
    diff = _one_hunk("CHANGELOG.md", [" ## 0.9.0", "+- A bare `except Exception:` no longer hides a parse error."])
    assert _rule_and_pile(diff) == ("docs", "skim")
    code = _one_hunk("src/app.py", [" try:", "     run()", "+except Exception:", "+    pass"])
    assert _rule_and_pile(code) == ("broad_except", "look")


def test_drop_column_does_not_match_sql_in_a_test_file():
    sql = "+    run('ALTER TABLE orders DROP COLUMN legacy_sku')"
    assert "drop_column" not in all_rules_fired(triage_diff(_one_hunk("tests/test_migrate.py", [" def test_x():", sql])))
    assert "drop_column" in all_rules_fired(triage_diff(_one_hunk("src/migrate.py", [" def up():", sql])))
    call = "+    migrations.RemoveField(model_name='order', name='legacy_sku')"
    assert "drop_column" in all_rules_fired(triage_diff(_one_hunk("tests/test_migrate.py", [" def test_x():", call])))


def test_deleting_a_whole_definition_is_not_a_credential_change():
    deleted = _one_hunk("src/detect.py", [
        "     return found",
        " ",
        "-def has_credential_content(hunk, rules):",
        "-    return bool(credential_matches(hunk, rules))",
        "-",
        " ",
        " def other():",
    ])
    assert "auth_content" not in all_rules_fired(triage_diff(deleted))
    # Removing a credential check from a function that stays is still a match.
    kept = _one_hunk("src/views.py", [
        " def view(request):",
        "-    if not check_password(request.user, request.password):",
        "-        raise Forbidden()",
        "     return render(request)",
    ])
    assert "auth_content" in all_rules_fired(triage_diff(kept))


def test_split_counts_every_file():
    items = triage_diff((PRS_18_TO_21 / "change.diff").read_text())
    groups, others = focused_read._split_groups(items, focused_read.build_rows(items))
    assert sum(count for _, count in groups) + len(others) == len({i["file"] for i in items})
    assert (".github/", 3) in groups
    others = focused_read._others_line([f"top{i}.md" for i in range(7)])
    assert others == "plus 7 top-level files: top0.md, top1.md, top2.md, top3.md, top4.md and 2 more"


def test_one_removed_hunk_says_line_and_several_say_lines():
    one = _file("src/x.py", _hunk_at(10, [" a = 1", "+b = 2"]), _hunk_at(620, [" c = 1", "-d = 2", " e = 3"]))
    assert _row(one).endswith("line 11; removed line 621")
    two = _file("src/x.py", _hunk_at(10, [" a = 1", "+b = 2"]), _hunk_at(620, [" c = 1", "-d = 2"]), _hunk_at(820, [" c = 1", "-f = 2"]))
    assert _row(two).endswith("line 11; removed lines 621, 821")


def test_skim_rows_continue_the_numbering_in_the_same_columns():
    report = _prs_18_to_21_report()
    assert report.split("\n\nSKIM\n")[1] == (
        "  11. SKIM  .github/pull_request_template.md      docs\n"
        "  12. SKIM  CHANGELOG.md                          docs\n"
        "  13. SKIM  CONTRIBUTING.md                       docs\n"
        "  14. SKIM  README.md                             docs\n"
        "  15. SKIM  docs/about.md                         docs\n"
        "  16. SKIM  skills/focused-read/README.md         docs\n"
        "  17. SKIM  skills/focused-read/SKILL.md          docs"
    )
    # focused_read.py and test_focused_read.py have Skim parts too, but their own rows cover them.
    assert "SKIM  skills/focused-read/focused_read.py" not in report and "SKIM  evals/test_focused_read.py" not in report
    # A file with several kinds lists them, comma-separated, with no line numbers.
    both = _file("src/a.py", _hunk_at(1, ["-import os", "+import sys"]), _hunk_at(40, [" x = 1", "-# old", "+# new"]))
    assert focused_read.render_text(triage_diff(both)).endswith("SKIM\n  1. SKIM  src/a.py   imports, comments")
    page = focused_read.render_html(triage_diff(both))
    assert '<h2>Skim</h2><ol start="1"><li><strong>SKIM</strong> <code>src/a.py</code>: imports, comments</li></ol>' in page
    # A long path gets a line of its own, like any other row.
    long_path = "docs/" + "very-long-folder-name/" * 3 + "guide.md"
    lines = focused_read.render_text(triage_diff(_one_hunk(long_path, [" a", "-old", "+new"]))).splitlines()
    assert lines[-2:] == [f"  1. SKIM  {long_path}", "           docs"], lines
    # Nothing skimmed, no SKIM heading.
    assert "SKIM" not in focused_read.render_text(triage_diff(_one_hunk("src/a.py", [" a = 1", "-b = 2", "+b = 3"])))


def test_skim_lists_at_most_ten_rows_then_a_count():
    many = "".join(_file(f"docs/page{i:02}.md", _hunk_at(1, ["-old", "+new"])) for i in range(14))
    items = triage_diff(many)
    text = focused_read.render_text(items)
    skim = text.split("\n\nSKIM\n")[1].splitlines()
    assert len(skim) == focused_read.SKIM_MAX_ROWS + 1
    assert skim[0].startswith("   1. SKIM  docs/page00.md") and skim[9].startswith("  10. SKIM  docs/page09.md")
    assert skim[-1] == "  and 4 more files"
    assert "<p>and 4 more files</p>" in focused_read.render_html(items)
    one_more = "".join(_file(f"docs/page{i:02}.md", _hunk_at(1, ["-old", "+new"])) for i in range(11))
    assert focused_read.render_text(triage_diff(one_more)).endswith("\n  and 1 more file")


def test_no_output_says_hunk():
    diffs = [(case / "change.diff").read_text() for case in discover_cases()]
    for diff in diffs:
        items = triage_diff(diff)
        for out in (focused_read.render_text(items, "a task"), html.unescape(focused_read.render_html(items, "a task"))):
            assert "hunk" not in out.lower().replace("_hunk", "")
    with pytest.raises(focused_read.DiffError) as err:
        focused_read.parse_diff("diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1,1 +1,1 @@\n context\n")
    assert "hunk" not in str(err.value).lower()


ORDER_TEST = [
    "+import os",
    "+",
    "+import pytest",
    "+",
    '+os.environ["PAYMENTS_ACCESS_TOKEN"] = "x"',
    '+os.environ.setdefault("EXAMPLE_SERVICE_TOKEN", "x")',
    "+",
    "+from app.orders import record_order",
    "+",
    "+",
    "+@pytest.fixture(autouse=True)",
    "+def env(monkeypatch):",
    '+    monkeypatch.setenv("PAYMENTS_API_KEY", "dummy")',
    '+    monkeypatch.setenv("WEBHOOK_SECRET_KEY", "")',
    "+",
    "+",
    "+SETTINGS = {",
    '+    "service_auth_token": "test",',
    '+    "payments_access_token": "fake",',
    '+    "session_cookie": "x",',
    "+}",
    "+",
    "+",
    "+def test_order_is_recorded():",
    '+    api_key = "x"',
    '+    assert record_order("A-100", api_key=api_key, settings=SETTINGS)',
]


def test_dummy_credentials_in_a_new_test_file_are_not_flagged():
    diff = _file("tests/test_orders.py", f"@@ -0,0 +1,{len(ORDER_TEST)} @@\n" + "".join(f"{l}\n" for l in ORDER_TEST), new=True)
    items = triage_diff(diff)
    assert not {"auth_content", "auth_definition", "auth_module"} & all_rules_fired(items)
    assert _row(diff) == "new tests, lines 1-26"


def test_test_data_is_not_flagged_for_what_its_lines_say():
    # Fixture lines that would Stop in code: a dropped column, a DELETE, a made-up key.
    lines = [
        '+run("ALTER TABLE orders DROP COLUMN legacy_sku")',
        '+db.execute("DELETE FROM orders")',
        f'+access_token = "{FAKE_GITHUB_TOKEN}"',
        '+api_key = "sk-ant-example"',
        "+except Exception:",
    ]
    for path in ("evals/cases/07-x/change.diff", "tests/fixtures/order.patch", "test/data/expected.json"):
        diff = _file(path, f"@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"{l}\n" for l in lines), new=True)
        (item,) = triage_diff(diff)
        assert (item["rule"], item["pile"]) == ("new_test_data", "look"), (path, item["rule"])
        assert _row(diff).startswith("new test case"), _row(diff)
        assert {"drop_column", "delete_data", "secret_value", "test_secret_value", "broad_except"}.isdisjoint(all_rules_fired(triage_diff(diff)))
    # An edit to test data says so, whatever its format.
    for path in ("evals/cases/07-x/expected.json", "evals/cases/07-x/change.diff", "tests/__snapshots__/view.snap"):
        assert _row(_one_hunk(path, ['   "a": 1,', '-  "b": 2', '+  "b": 3'])).startswith("test data changed"), path
    # The same lines outside a test or eval folder, or in a test .sql file that runs, still count.
    assert _rule_and_pile(_one_hunk("patches/order.diff", [" context", lines[0]]))[1] == "stop"
    assert _rule_and_pile(_one_hunk("tests/schema.sql", [" BEGIN;", "+ALTER TABLE orders DROP COLUMN legacy_sku;"]))[1] == "stop"


def test_a_random_looking_key_stops_in_test_data_and_test_files_but_a_made_up_one_does_not():
    key = RANDOM_GITHUB_TOKEN
    made_up = {
        "repeated character": "ghp_" + "x" * 36,
        "one character": "ghp_" + "A" * 36,
        "short pattern": FAKE_GITHUB_TOKEN,
        # Only the part after the prefix is judged; the prefix's own letters do not make it random.
        "short pattern after a long prefix": "sk_live_" + "Ab12" * 4,
        "sequence": key[:12] + "abcd" + key[16:],
        "word": key[:12] + "example" + key[19:],
    }
    for path in ("evals/cases/07-x/change.diff", "tests/fixtures/order.json", "tests/test_client.py"):
        real = _one_hunk(path, [" headers = {", f'+    "Authorization": "Bearer {key}",'])
        assert _rule_and_pile(real) == ("secret_value", "stop"), path
        for kind, value in made_up.items():
            diff = _one_hunk(path, [" headers = {", f'+    "Authorization": "Bearer {value}",'])
            assert {"secret_value", "test_secret_value"}.isdisjoint(all_rules_fired(triage_diff(diff))), (path, kind)
    # In test data a named value is test input, however random it looks; in a test file it counts.
    random_value = "q8Zr2mXc7Vb4Nw1Ks9Tf3Lp6"
    named = f'+    "access_token": "{random_value}",'
    assert "secret_value" not in all_rules_fired(triage_diff(_one_hunk("tests/fixtures/order.json", [" {", named])))
    assert "secret_value" in all_rules_fired(triage_diff(_one_hunk("tests/test_client.py", [" {", named])))
    # In product code a key of a known shape Stops on its shape alone.
    assert _rule_and_pile(_one_hunk("src/client.py", [" headers = {", f'+    "Authorization": "Bearer {FAKE_GITHUB_TOKEN}",'])) == ("secret_value", "stop")


def test_docs_never_get_a_test_credential_look_but_a_real_key_stops():
    for path in ("CHANGELOG.md", "README.md", "docs/setup.rst"):
        fake = _one_hunk(path, [" Set the key:", '+    api_key = "sk-ant-example"'])
        assert "test_secret_value" not in all_rules_fired(triage_diff(fake)), path
        real = _one_hunk(path, [" Set the key:", f'+    access_token = "{FAKE_GITHUB_TOKEN}"'])
        assert _rule_and_pile(real) == ("secret_value", "stop"), path


def test_a_real_looking_key_in_a_test_still_flags():
    # This is fake: not a real token, made up for this test.
    body = ["+def test_client():", f'+    access_token = "{RANDOM_GITHUB_TOKEN}"', "+    assert Client(access_token).ok"]
    diff = _file("tests/test_client.py", f"@@ -0,0 +1,{len(body)} @@\n" + "".join(f"{l}\n" for l in body), new=True)
    assert _rule_and_pile(diff) == ("secret_value", "stop")
    # With a real-looking secret in the hunk, the credential names it uses count too.
    assert "auth_content" in all_rules_fired(triage_diff(diff))


def test_renaming_a_function_while_removing_its_credential_check_still_matches():
    diff = _one_hunk("src/auth.py", [
        "-def check(request):",
        "+def check_request(request):",
        "-    if not request.session_cookie:",
        "-        raise Forbidden()",
        "     return handle(request)",
        " ",
        " def other():",
    ])
    assert "auth_content" in all_rules_fired(triage_diff(diff)) or "auth_module" in all_rules_fired(triage_diff(diff))


def test_rewriting_a_whole_function_without_its_credential_check_still_stops():
    # git shows the whole old body removed and the new one added, but login() stays.
    diff = _one_hunk("src/auth.py", [
        " import os",
        "-def login(request):",
        "-    if not check(request.access_token):",
        "-        raise Denied()",
        "-    return ok()",
        "+def login(request):",
        "+    return ok()",
        " ",
        " ",
        " def other():",
    ])
    rule, pile = _rule_and_pile(diff)
    assert rule.startswith("auth_") and pile == "stop", rule
    assert "removes login" not in _row(diff)


def test_deleting_a_whole_definition_at_the_end_of_a_file_is_not_a_credential_change():
    diff = _raw_diff("src/detect.py", "@@ -10,5 +10,3 @@", [
        "     return found",
        " ",
        " ",
        "-def has_credential_content(hunk, rules):",
        "-    return bool(credential_matches(hunk, rules))",
    ])
    assert "auth_content" not in all_rules_fired(triage_diff(diff))


def test_a_test_using_credential_names_without_a_real_secret_is_just_a_test():
    for line in (
        "+    client = Client(access_token=load_token())",
        '+    client = Client(access_token=os.environ["SERVICE_TOKEN"])',
        '+    verify(access_token, "ok")',
    ):
        diff = _one_hunk("tests/test_client.py", [" def test_client():", "-    client = Client()", line])
        assert "auth_content" not in all_rules_fired(triage_diff(diff)), line
    # The same line in product code is a Look.
    diff = _one_hunk("src/client.py", [" def connect():", "-    client = Client()", "+    client = Client(access_token=load_token())"])
    assert "auth_content" in all_rules_fired(triage_diff(diff))


def test_drop_column_in_a_quoted_string_of_a_test_sql_file_is_not_a_stop():
    quoted = _one_hunk("tests/drop.sql", [" SELECT 1;", "+SELECT 'ALTER TABLE orders DROP COLUMN legacy_sku';"])
    assert "drop_column" not in all_rules_fired(triage_diff(quoted))
    run = _one_hunk("tests/drop.sql", [" SELECT 1;", "+ALTER TABLE orders DROP COLUMN legacy_sku;"])
    assert "drop_column" in all_rules_fired(triage_diff(run))


def test_distinct_specific_phrases_stay_when_they_fit():
    hunks = [
        _hunk_at(10, [" def a(items):", "-    return len(items)", "+    return count(items)"]),
        _hunk_at(40, [" def b(text):", "-    return parse(text)", "+    return validate(text)"]),
    ]
    row = _row(_file("src/report.py", *hunks))
    assert row.startswith("a now calls count instead of len; b now calls validate instead of parse,")


def test_a_row_of_very_long_names_stays_within_four_lines():
    long = [f"{c * 80}" for c in "abcdefgh"]
    hunks = [_hunk_at(10 + 30 * i, [" ", f"+def {long[i]}(x):", "+    return x"]) for i in range(3)]
    hunks += [_hunk_at(200 + 30 * i, [f" def {long[3 + i]}(items):", f"-    return {long[6]}(items)", f"+    return {long[7]}(items, {i})"]) for i in range(3)]
    report = focused_read.render_text(triage_diff(_file("src/long.py", *hunks)))
    (block,) = _row_blocks(report)
    assert len(block) <= focused_read.MAX_ROW_LINES, "\n".join(block)


def test_deleting_a_whole_definition_in_a_hunk_with_no_context_is_not_a_credential_change(tmp_path, monkeypatch):
    lines = [
        "-VERSION = 1",
        "+VERSION = 2",
        "-def has_credential_content(hunk, rules):",
        "-    return bool(credential_matches(hunk, rules))",
    ]
    diff = _raw_diff("src/auth.py", "@@ -1,3 +1,1 @@", lines)
    # The hunk's line counts can't tell the end of the file from a diff made
    # with -U0, so without the file it keeps the flag.
    assert {"auth_content", "auth_module"} & all_rules_fired(triage_diff(diff))
    # The file on disk ends where the hunk's new side ends: the whole definition is gone.
    monkeypatch.chdir(tmp_path)
    _write(tmp_path, "src/auth.py", "VERSION = 2\n")
    assert not {"auth_content", "auth_module", "auth_definition"} & all_rules_fired(triage_diff(diff))
    # The same lines in the middle of a file may be only the start of the body.
    middle = _raw_diff("src/auth.py", "@@ -40,3 +40,1 @@", lines)
    assert {"auth_content", "auth_module"} & all_rules_fired(triage_diff(middle))


@needs_git
@pytest.mark.parametrize("context", ["-U0", "-U1"])
def test_a_partial_delete_at_the_top_of_a_file_keeps_its_auth_flag_with_little_context(tmp_path, monkeypatch, context):
    old = (
        "def has_credential_content(hunk, rules):\n"
        "    found = credential_matches(hunk, rules)\n"
        "    if not found:\n"
        "        return False\n"
        "    return bool(found)\n"
    )
    repo = _new_repo(tmp_path, {"src/auth.py": old})
    # Only the first two lines go; the rest of the body stays.
    _write(repo, "src/auth.py", old.split("\n", 2)[2])
    _git(repo, "add", "-A")
    diff = _staged_patch(repo, context)
    assert "@@ -1," in diff
    assert {"auth_content", "auth_module"} & all_rules_fired(triage_diff(diff))
    monkeypatch.chdir(repo)
    assert {"auth_content", "auth_module"} & all_rules_fired(triage_diff(diff))
    # Deleting the whole definition, run in the repository, is not a credential change.
    _write(repo, "src/auth.py", "")
    _git(repo, "add", "-A")
    whole = _staged_patch(repo, context)
    assert not {"auth_content", "auth_module", "auth_definition"} & all_rules_fired(triage_diff(whole))


@needs_git
def test_a_python_change_names_the_function_it_is_in_from_the_file_on_disk(tmp_path, monkeypatch):
    text = (
        "import os\n\n\n"
        "def solve(dependant, values):\n"
        '    """Solve one dependency.\n\n'
        "    Example:\n\n"
        "        def read_items():\n"
        "            return []\n"
        '    """\n'
        + "".join(f"    step_{k} = values.get({k!r})\n" for k in range(12))
        + "    if dependant.call:\n"
        "        result = dependant.call(\n"
        "            values,\n"
        ")\n"
        "        return result\n"
        "    return None\n"
    )
    repo = _new_repo(tmp_path, {"pkg/utils.py": text})
    _write(repo, "pkg/utils.py", text.replace("        return result\n", "        return result or values\n"))
    _git(repo, "add", "-A")
    diff = _staged_patch(repo)
    # The def line is above the hunk; only git's @@ header names it, and that header isn't used in Python.
    assert "def solve" not in diff.split("@@", 2)[2].split("\n", 1)[1]
    # Outside the repository the file can't be read, and the row names no function.
    assert "solve" not in _row(diff)
    monkeypatch.chdir(repo)
    assert "solve" in _row(diff) and "the code" not in _row(diff).lower(), _row(diff)
    # A diff whose lines don't match the file on disk is not read from it.
    other = diff.replace("result or values", "result or nothing")
    assert "solve" not in _row(other)
    # With no rule for the change, the row says "changes solve" rather than "changes code".
    _write(repo, "pkg/utils.py", text.replace("            values,\n", "            values, strict=True,\n"))
    _git(repo, "add", "-A")
    assert _row(_staged_patch(repo)).startswith("changes solve,"), _row(_staged_patch(repo))


@needs_git
def test_a_module_level_python_change_below_a_function_is_not_named_after_it(tmp_path, monkeypatch):
    text = "def setup():\n    return 1\n\nrun(old)\n"
    repo = _new_repo(tmp_path, {"app/main.py": text})
    _write(repo, "app/main.py", text.replace("run(old)", "run(new)"))
    _git(repo, "add", "-A")
    diff = _staged_patch(repo)
    # The def line is in the context above the change.
    assert " def setup():" in diff
    monkeypatch.chdir(repo)
    # The file on disk puts run(new) at the top level, outside setup().
    assert "setup" not in _row(diff), _row(diff)


@needs_git
def test_the_enclosing_python_function_survives_quotes_in_comments_continuations_and_form_feeds(tmp_path, monkeypatch):
    text = (
        "def solve(values):\n"
        "    # a comment with \"\"\" in it\n"
        "    total = compute(\n"
        "values,\n"
        "    )\n"
        "    \f\n"
        + "".join(f"    step_{k} = values.get({k!r})\n" for k in range(8))
        + "    return total + extra(values)\n"
    )
    repo = _new_repo(tmp_path, {"pkg/solve.py": text})
    _write(repo, "pkg/solve.py", text.replace("extra(values)", "extra(values, strict=True)"))
    _git(repo, "add", "-A")
    diff = _staged_patch(repo)
    monkeypatch.chdir(repo)
    assert _row(diff).startswith("solve's"), _row(diff)


@needs_git
@pytest.mark.parametrize("context", ["-U0", "-U3"])
def test_a_change_right_after_a_nested_function_names_the_outer_one(tmp_path, monkeypatch, context):
    text = (
        "def outer(values):\n"
        + "".join(f"    step_{k} = values.get({k!r})\n" for k in range(6))
        + "    def inner(x):\n"
        "        return x\n"
        "    total = inner(values)\n"
        "    return total\n"
    )
    repo = _new_repo(tmp_path, {"pkg/outer.py": text})
    monkeypatch.chdir(repo)
    # A replaced line: named from the added line, which is in outer.
    _write(repo, "pkg/outer.py", text.replace("    total = inner(values)\n", "    total = inner(values, strict=True)\n"))
    _git(repo, "add", "-A")
    row = _row(_staged_patch(repo, context))
    assert "outer" in row and "inner" not in row.replace("inner(values", ""), row
    # A removed line between the two: outer holds the lines on both sides.
    _write(repo, "pkg/outer.py", text.replace("    total = inner(values)\n", ""))
    _git(repo, "add", "-A")
    row = _row(_staged_patch(repo, context))
    assert "outer" in row and "changes inner" not in row, row


@needs_git
def test_files_outside_the_repository_or_not_regular_are_not_read(tmp_path, monkeypatch):
    text = "def solve(values):\n" + "".join(f"    step_{k} = values.get({k!r})\n" for k in range(8)) + "    return extra(values)\n"
    changed = text.replace("extra(values)", "extra(values, strict=True)")
    repo = _new_repo(tmp_path, {"pkg/solve.py": text})
    _write(repo, "pkg/solve.py", changed)
    _git(repo, "add", "-A")
    diff = _staged_patch(repo)
    monkeypatch.chdir(repo)
    assert _row(diff).startswith("solve's"), _row(diff)
    # The same file reached by a symlink that leaves the repository is not read.
    outside = tmp_path / "outside.py"
    outside.write_text(changed, encoding="utf-8")
    (repo / "pkg" / "solve.py").unlink()
    (repo / "pkg" / "solve.py").symlink_to(outside)
    assert "solve" not in _row(diff), _row(diff)
    # A FIFO is not opened, so the report does not hang.
    if hasattr(os, "mkfifo"):
        (repo / "pkg" / "solve.py").unlink()
        os.mkfifo(str(repo / "pkg" / "solve.py"))
        assert "solve" not in _row(diff)


@needs_git
def test_a_whole_definition_deleted_at_the_top_of_a_file_is_read_from_the_file_in_any_language(tmp_path, monkeypatch):
    js = "function hasCredentialContent(hunk) {\n  return credentialMatches(hunk)\n}\n"
    repo = _new_repo(tmp_path, {"src/auth.js": js + "const VERSION = 1\n", "src/gone.py": "def has_credential_content(hunk):\n    return credential_matches(hunk)\n"})
    _write(repo, "src/auth.js", "const VERSION = 1\n")
    (repo / "src" / "gone.py").unlink()
    _git(repo, "add", "-A")
    monkeypatch.chdir(repo)
    for context in ("-U0", "-U3"):
        fired = all_rules_fired(triage_diff(_staged_patch(repo, context)))
        assert not {"auth_content", "auth_module", "auth_definition"} & fired, (context, fired)


def test_html_prints_nothing_but_the_report_file(tmp_path, capsys):
    diff_path = tmp_path / "change.diff"
    diff_path.write_text(_one_hunk("src/a.py", [" def f():", "-    return 1", "+    return 2"]), encoding="utf-8")
    out = tmp_path / "out.html"
    assert focused_read.main([str(diff_path), "--html", str(out)]) == 0
    assert capsys.readouterr().out == ""
    assert out.read_text(encoding="utf-8").lstrip().lower().startswith("<!doctype html")
    # With --text as well, the text report is printed.
    assert focused_read.main([str(diff_path), "--html", str(out), "--text"]) == 0
    assert capsys.readouterr().out.startswith("Task:")


def test_the_missing_task_line_has_no_double_hyphen():
    line = focused_read.render_text(triage_diff(_one_hunk("src/a.py", [" def f():", "-    return 1", "+    return 2"]))).splitlines()[0]
    assert line == "Task: (not provided; pass --task to include it)"
    assert "--" not in line.replace("--task", "")


def test_specific_phrases_count_toward_the_three_name_cap():
    calls = [("a", "len", "count"), ("b", "parse", "validate"), ("c", "load", "read"), ("d", "save", "write")]
    hunks = [
        _hunk_at(10 + 30 * i, [f" def {name}(x):", f"-    return {old}(x)", f"+    return {new}(x)"])
        for i, (name, old, new) in enumerate(calls)
    ]
    assert _row(_file("src/calls.py", *hunks)).startswith("changes a, b, c and 1 more,")


def test_one_more_function_is_singular():
    hunks = [_hunk_at(10 + 30 * i, [" ", f"+def helper_{i}(x):", f"+    return x + {i}"]) for i in range(4)]
    assert _row(_file("src/four.py", *hunks)).startswith("adds helper_0(), helper_1(), helper_2() and 1 more function,")


# ---------------------------------------------------------------------------
# A reason that follows another keeps the case of an acronym.
# ---------------------------------------------------------------------------


def test_lowercasing_a_reason_keeps_acronyms_and_mixed_case_words():
    # Ordinary first words are lowercased; acronyms and words with a later capital keep their case.
    assert focused_read.lower_first("Changes Page") == "changes Page"
    assert focused_read.lower_first("References authentication") == "references authentication"
    for text in ("CI or deployment configuration", "API key", "SQL statement", "JSON values",
                 "YAML values", "HTTP client", "IPv6 address", "renderOrderTable changed"):
        assert focused_read.lower_first(text) == text
    # In a report: a CI workflow row reads "CI ...", never "cI ...", in text, HTML and JSON.
    diff = make_file_diff(".github/workflows/ci.yml", "    runs-on: ubuntu-22.04", "    runs-on: ubuntu-24.04")
    items = triage_diff(diff)
    text = focused_read.render_text(items, "bump runner")
    html_out = focused_read.render_html(items, "bump runner")
    reason = focused_read.to_json_obj(items, "bump runner")["read_order"][0]["reason"]
    assert "CI configuration" in text and "cI " not in text, text
    assert "CI configuration" in html_out and "cI " not in html_out
    assert reason.startswith("CI configuration"), reason


# --- five real pull requests ---------------------------------------------------------------


def test_word_and_fake_values_in_a_test_file_are_not_credentials():
    # Shaped like a cli/cli test fixture: a keyring entry with made-up tokens.
    fixture = _one_hunk("internal/config/refreshable_telemetry_test.go", [
        " \t\t{",
        '+\t\t\tname: "kept a token after a lock timeout",',
        '+\t\t\tsetKeyring(t, gh.Credential{Token: "old-access", RefreshToken: "old-refresh"})',
        '+\t\t\tclient := New(token: "fake-token", api_key: "new-api-key-2", password: "placeholder")',
        '+\t\t\tcache := Cache{RefreshToken: "old-cache-refresh-fixture-20261220", AccessToken: "new-fixture-v20261220"}',
    ])
    fired = all_rules_fired(triage_diff(fixture))
    assert not {"secret_value", "test_secret_value"} & fired, fired
    # A realistic secret in a test still stops: a known key prefix, or a long random value.
    for value in (
        # This is fake: not a real token, made up for this test.
        RANDOM_GITHUB_TOKEN,
        # This is fake: not a real token, made up for this test.
        RANDOM_AWS_KEY,
        "q8Zr2mXc7Vb4Nw1Ks9Tf3Lp6",
    ):
        diff = _one_hunk("tests/test_client.py", [" def test_client():", f'+    client = Client(api_key="{value}")'])
        assert _rule_and_pile(diff) == ("secret_value", "stop"), value
    # Outside tests, a word value is still worth a Look.
    product = _one_hunk("src/client.py", [" def connect():", '+    client = Client(api_key="fake-token")'])
    assert _rule_and_pile(product) == ("test_secret_value", "look")


def test_a_build_folder_is_generated_only_when_it_holds_build_output():
    def rule_for(path):
        (item,) = triage_diff(_one_hunk(path, [" a", "-b", "+c"]))
        return item["rule"]

    # Hand-written CI under build/, as in microsoft/vscode, is CI configuration.
    assert rule_for("build/azure-pipelines/cli/cli-compile.yml") == "ci_config"
    assert rule_for("build/pipeline.yml") == "ci_config"
    assert rule_for("azure-pipelines.yml") == "ci_config"
    assert rule_for(".gitlab-ci.yml") == "ci_config"
    # A test is a test wherever it sits.
    diff = _file("build/lib/test/privilegedConnections.test.ts", _hunk_at(0, ["+test('keeps the token out', () => {", "+  expect(x).toBe(1);", "+});"]), new=True)
    assert {i["pile"] for i in triage_diff(diff)} == {"look"}
    in_output = _one_hunk("build/outputs/test/test_app.py", [" def test_app():", "-    assert run() == 1", "+    run()"])
    assert all_rules_fired(triage_diff(in_output)) >= {"removed_assertion"}
    # Build output is still generated.
    for path in ("build/libs/app.jar", "build/outputs/apk/app.txt", "dist/app.js", "src/api.min.js"):
        assert rule_for(path) == "generated", path
    # A build script is code.
    assert rule_for("build/lib/compile.ts") != "generated"


def test_mdx_rst_and_asciidoc_files_are_docs():
    for path in ("docs/01-app/image-optimizer-transform.mdx", "guide.rst", "manual.adoc", "notes.asciidoc"):
        (item,) = triage_diff(_one_hunk(path, [" The limit is", "-268,402,689 pixels.", "+67,108,864 pixels."]))
        assert item["rule"] == "docs" and item["pile"] == "skim", (path, item["rule"])


def test_rows_name_what_changed_instead_of_saying_no_rule_describes_it():
    # A Go method added to an interface: git names the interface in the hunk header.
    go_type = _one_hunk("internal/gh/gh.go", ["     SetTelemetryRecorder(r Recorder)", "+    SetErrOut(w io.Writer)"], "type Config interface {")
    assert _row(go_type) == "changes Config, line 11"
    # A name added to a Go const list.
    go_const = _one_hunk("internal/config/telemetry.go", [' \trefreshOutcomeSkipped = "skipped"', '+\trefreshOutcomeLockTimeoutSkipped = "lock_timeout_skipped"'], "const (")
    assert _row(go_const) == "adds refreshOutcomeLockTimeoutSkipped, line 11"
    # A new class next to a changed one.
    model = _one_hunk("models.py", [
        " class Order(db.Model):",
        "     item_id = db.Column(db.Integer)",
        "+    shipped_at = db.Column(db.DateTime)",
        "+",
        "+class OrderEvent(db.Model):",
        "+    kind = db.Column(db.String)",
    ])
    assert _row(model) == "adds OrderEvent; changes Order, lines 12-15"
    # A new file names up to three of its functions.
    body = [f"+def step_{n}(x):\n+    return x" for n in range(1, 5)]
    new_file = _file("steps.py", "@@ -0,0 +1,8 @@\n" + "".join(f"{b}\n" for b in body), new=True)
    assert _row(new_file) == "new file with step_1(), step_2(), step_3() and 1 more function, lines 1-8"
    # Imports inside a bracketed list are imports, in Go and in Python.
    go_import = _one_hunk("internal/gh/gh.go", [" import (", ' \t"errors"', '+\t"io"', ' \t"time"'])
    py_import = _one_hunk("app/utils.py", ["-from contextlib import AsyncExitStack", "+from contextlib import (", "+    AbstractContextManager,", "+    AsyncExitStack,", "+)"])
    assert triage_diff(go_import)[0]["rule"] == "import_only"
    assert triage_diff(py_import)[0]["rule"] == "import_only"
    # A list can close on the line of its last name; code after it is code.
    py_inline = _one_hunk("app/utils.py", [" from a import (", "-    b)", "+    b, c)", " ", "-refresh()", "+refresh(c)"])
    assert triage_diff(py_inline)[0]["rule"] != "import_only"
    same_line = _one_hunk("app/utils.py", [" from a import (", "-    b); refresh()", "+    b); refresh(force=True)"])
    assert triage_diff(same_line)[0]["rule"] != "import_only"
    # Other names a hunk adds next to a new function, and a function deleted next to another change.
    mixed_new = _one_hunk("app/values.py", [" import os", "+VALUE = 1", "+", "+def new():", "+    return VALUE"])
    assert _row(mixed_new).startswith("adds new() and VALUE")
    mixed_gone = _one_hunk("app/values.py", [" import os", "-VALUE = 1", "+VALUE = 2", " ", "-def gone():", "-    return VALUE", " ", " ", " def kept():"])
    row = _row(mixed_gone)
    assert "changes VALUE" in row and "removes gone" in row, row
    replaced = _one_hunk("app/values.py", [" import os", "-def gone():", "-    return 1", "+def replacement():", "+    return 2", " ", " ", " def kept():"])
    row = _row(replaced)
    assert "adds replacement()" in row and "removes gone" in row and "changes gone" not in row, row
    assert _row(_one_hunk("app/values.py", [" import os", "-VALUE = 1", " OTHER = 2"])).startswith("removes VALUE"), _row(_one_hunk("app/values.py", [" import os", "-VALUE = 1", " OTHER = 2"]))
    # Go and Rust functions are new functions too, and a test file with no new tests names its helpers.
    go_new = _one_hunk("pkg/factory/default_test.go", [" }", "+func (c *recordingConfig) SetErrOut(w io.Writer) {", "+\tc.errOut = w", "+}"])
    assert _row(go_new) == "adds SetErrOut(), lines 11-13"
    rust_new = _one_hunk("src/helpers.rs", [" }", "+pub fn call_plain_function(x: u32) -> u32 {", "+    x", "+}"])
    assert _row(rust_new) == "adds call_plain_function(), lines 11-13"
    # With no name to give, the row says so plainly.
    plain = _one_hunk("templates/order.html", ['   <div class="row">', '+    <label for="quantity">Quantity</label>'])
    assert _row(plain) == "changes code, line 11"


def test_no_printed_row_line_is_wider_than_the_text_width():
    long_path = "docs/01-app/03-api-reference/04-functions/image-optimizer-transform-and-more.ts"
    names = [f"fn_with_a_rather_long_name_{n}" for n in range(12)]
    body = [f"+export function {n}() {{ return 1; }}" for n in names]
    diff = (
        _file(long_path, _hunk_at(10, [" const a = 1;"] + body))
        + _file("src/a.ts", _hunk_at(10, [" function alpha() {", "-  x(a);", "+  x(a, extra);"]))
        + _file("src/very/deeply/nested/folder/with/a/long/name/that/goes/past/the/column/b.ts", _hunk_at(10, [" function beta() {", "-  y(b);", "+  y(b, more);"]))
    )
    report = focused_read.render_text(triage_diff(diff), "widths")
    rows = _row_blocks(report)
    assert rows
    for block in rows:
        assert len(block) <= focused_read.MAX_ROW_LINES, "\n".join(block)
        for line in block:
            assert len(line) <= focused_read.TEXT_WIDTH, line
    # A path past the column gets a line of its own, and the reason starts under the path.
    path_row = next(b for b in rows if long_path in b[0])
    assert path_row[0].rstrip().endswith(long_path)
    assert path_row[1].index(path_row[1].strip()) == path_row[0].index(long_path)
    # A short path keeps its reason on the same line.
    assert any(b[0].rstrip().endswith("line 11") or "changes alpha" in b[0] for b in rows)


def test_a_collapsed_row_with_long_file_names_stays_within_the_width():
    long = "a_file_name_long_enough_to_fill_most_of_a_line_on_its_own_and_then_some_more_text_v{}.py"
    diff = "".join(
        _file(f"src/{long.format(n)}", _hunk_at(10, ["     x = 1", "-    run(old_name)", "+    run(new_name)"])) for n in range(4)
    )
    report = focused_read.render_text(triage_diff(diff), "rename")
    for block in _row_blocks(report):
        assert len(block) <= focused_read.MAX_ROW_LINES, "\n".join(block)
        assert all(len(line) <= focused_read.TEXT_WIDTH for line in block), "\n".join(block)


def test_a_delete_statement_inside_a_string_in_a_test_is_not_a_stop():
    quoted = _one_hunk("tests/test_cleanup.py", [" def test_cleanup(db):", '+    db.execute("DELETE FROM orders")'])
    assert "delete_data" not in all_rules_fired(triage_diff(quoted))
    sql_quoted = _one_hunk("tests/cleanup.sql", [" SELECT 1;", "+SELECT 'DELETE FROM orders';"])
    assert "delete_data" not in all_rules_fired(triage_diff(sql_quoted))
    # Product code, and a statement a test .sql file runs, still stop.
    product = _one_hunk("app/cleanup.py", [" def cleanup(db):", '+    db.execute("DELETE FROM orders")'])
    assert "delete_data" in all_rules_fired(triage_diff(product))
    sql_run = _one_hunk("tests/cleanup.sql", [" SELECT 1;", "+DELETE FROM orders;"])
    assert "delete_data" in all_rules_fired(triage_diff(sql_run))


def test_a_deleted_function_reads_as_removed_not_changed():
    diff = _one_hunk("app/rules.py", [
        " import re",
        " ",
        "-def has_credential_content(hunk, rules):",
        "-    return bool(credential_matches(hunk, rules))",
        " ",
        " ",
        " def other():",
    ])
    assert _row(diff) == "removes has_credential_content, removed lines 12-13"


def test_files_in_no_group_are_top_level_only_when_they_are():
    assert focused_read._others_line(["CHANGELOG.md", "README.md"]) == "plus 2 top-level files: CHANGELOG.md, README.md"
    assert focused_read._others_line(["CHANGELOG.md", "docs/about.md"]) == "plus 2 other files: CHANGELOG.md, docs/about.md"


def test_no_split_group_is_a_folder_that_holds_another_group():
    # Shaped like cli/cli #15360: internal/config (5), internal/authflow (2), internal/gh (1), pkg/cmd/factory (2).
    paths = [f"internal/config/c{n}.go" for n in range(5)] + ["internal/authflow/a1.go", "internal/authflow/a2.go", "internal/gh/gh.go", "pkg/cmd/factory/f1.go", "pkg/cmd/factory/f2.go"]
    groups, others = focused_read._coarsen_groups(paths)
    assert sorted(groups) == ["internal/authflow", "internal/config", "pkg/cmd/factory"]
    assert others == ["internal/gh/gh.go"]
    # A folder with files of its own takes in the folders inside it.
    groups, _ = focused_read._coarsen_groups(["src/a.py", "src/b.py", "src/sub/c.py", "src/sub/d.py", "lib/e.py", "lib/f.py"])
    assert sorted(groups) == ["lib", "src"]
    for a in groups:
        for b in groups:
            assert a == b or not b.startswith(a + "/"), (a, b)


def test_a_code_sample_in_a_docs_file_is_not_a_new_function():
    diff = _one_hunk("crates/tasks/function.md", [" ```rust", "+fn resolve_asset(path: &str) -> Asset {", "+    todo!()", "+}", " ```"])
    (item,) = triage_diff(diff)
    assert item["pile"] == "skim" and item["rule"] == "docs", item["rule"]
