"""Tests for the deterministic focused-read script against evals/cases/."""
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
FOCUSED_READ_PATH = REPO_ROOT / "skills" / "focused-read" / "focused_read.py"
RULES_PATH = REPO_ROOT / "skills" / "focused-read" / "rules.json"
CASES_DIR = Path(__file__).resolve().parent / "cases"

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
    """The key metric from the brief: every case that should be a Stop must come back a Stop."""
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
    assert without_task.startswith("Task: (not provided -- pass --task to include it)")


def test_drop_column_reason_captures_column_name():
    diff_text = (CASES_DIR / "07-stop-migration-drop-column" / "change.diff").read_text()
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "drop legacy sku")
    assert "drops column legacy_sku — lines 1-7" in out


def test_new_function_reason_captures_function_name():
    diff_text = (CASES_DIR / "03-look-new-discount-function" / "change.diff").read_text()
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "add discount helper")
    assert "new function apply_percentage_discount() added — lines 15-23" in out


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
    assert "new tests — lines 1-2" in out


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
    assert "new file, new functions — lines 1-2" in out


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
    assert "new dependency — lines 5-6" in out
    assert "broad exception handler added — lines 10-13" in out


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
    assert "authentication module, matched `last_login`; also adds buildReport()" in " ".join(out.split())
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
    assert "new functions alpha() and beta() added" in out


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
    # the only stray, db/migrations/0142_reminders.py, is itself a Stop
    # hunk, so it already has its own row in READ IN THIS ORDER -- it must
    # not also be repeated in a "plus N other files" footnote, and since
    # it was the only stray, the footnote must be omitted entirely.
    assert "STOP  db/migrations/0142_reminders.py" in out
    assert "plus" not in out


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
    # the lone snapshot is an unclassified Look hunk, so it already gets its
    # own row in READ IN THIS ORDER -- it must not also show up in a "plus
    # N other files" footnote, and since it was the only stray, there is no
    # footnote left to show at all.
    assert "LOOK  packages/blindspot/snapshots/s1.json" in out
    assert "plus" not in out


def test_strays_become_footnote_not_root_group():
    """engine/src (many files), engine/src/prompts (2 files), and two
    unrelated strays (a cli test and a changelog) must produce two coherent
    lettered groups -- never a "(root)" group, and never a stray shown as
    its own single-file group. The cli test is itself a Look hunk (a new
    test function), so it earns its own row in READ IN THIS ORDER and must
    not be repeated in the footnote; only the changelog, which is Skim and
    so never appears in the read list, remains in the footnote.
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
            f"diff --git a/engine/src/prompts/p{i}.md b/engine/src/prompts/p{i}.md\n"
            f"new file mode 100644\n"
            f"index 0000000..{i + 100:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/engine/src/prompts/p{i}.md\n"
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
    assert "engine/src/prompts/ (2 files)" in out
    assert len(obj["groups"]) == 2

    # the two strays never get their own lettered group...
    assert "CHANGELOG.md (1 file)" not in out
    assert "test_cli.py (1 file)" not in out
    assert "(root)" not in out
    # the cli test already has its own row, so it must not also be named in
    # the footnote -- only the changelog (Skim, never in the read list) is
    # left, so "other files" drops to singular and names only CHANGELOG.md.
    assert "LOOK  cli/test_cli.py" in out
    assert "plus 1 other file: CHANGELOG.md" in out

    first = focused_read.render_text(items, "ship the cli")
    second = focused_read.render_text(items, "ship the cli")
    assert first == second, "the footnote must render byte-identical text every time"


def test_footnote_excludes_a_file_already_in_the_read_list():
    """engine/src (coherent group), engine/src/prompts (coherent group),
    apps/cli/src/stages.test.ts (a Stop hunk, and a stray since it has no
    sibling in its directory), and CHANGELOG.md (a genuine stray, Skim, no
    sibling either). stages.test.ts must show up as its own STOP row and
    must NOT also be named in the footnote; CHANGELOG.md, which never
    appears in the read list, is the only file left in the footnote.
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
            f"diff --git a/engine/src/prompts/p{i}.md b/engine/src/prompts/p{i}.md\n"
            f"new file mode 100644\n"
            f"index 0000000..{i + 100:07x}\n"
            f"--- /dev/null\n"
            f"+++ b/engine/src/prompts/p{i}.md\n"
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
    assert "engine/src/prompts/ (2 files)" in out
    assert "STOP  apps/cli/src/stages.test.ts" in out
    # the footnote names only CHANGELOG.md -- if stages.test.ts had leaked
    # back in, this line would instead read "plus 2 other files: ...".
    assert "plus 1 other file: CHANGELOG.md" in out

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
    for line in ("158", "178", "455", "479", "506"):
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
    assert "10" in collapsed and "40" in collapsed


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
    assert "lines 5-6" in out
    assert "src/two_hunks.py   2 hunks — lines 8, 30" in out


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
        "SKIM: 4 hunks\n"
        "  imports   1\n"
        "  lockfile  1\n"
        "  docs      1\n"
        "  renames   1"
    )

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
    assert items[0]["reason"] == "Changes NextSteps; no rule describes the change."


def test_default_reason_falls_back_to_git_header_context():
    diff = _one_hunk("src/a.tsx", ["   <div>", "-  {a + b}", "+  {a - b}", "   </div>"], header_context="function NextSteps({ id }) {")
    items = triage_diff(diff)
    assert items[0]["reason"] == "Changes NextSteps; no rule describes the change."


def test_default_reason_names_changed_top_level_const():
    diff = _one_hunk("src/route.ts", [" const fail = () => 1;", "-export const POST = a(handler, 1 + 2);", "+export const POST = a(handler, 1 - 2);"])
    items = triage_diff(diff)
    assert items[0]["reason"] == "Changes POST; no rule describes the change."


def test_default_reason_without_any_definition():
    diff = _one_hunk("src/a.tsx", ["   <div>", "-  {a + b}", "+  {a - b}", "   </div>"])
    items = triage_diff(diff)
    assert items[0]["reason"] == "Changes code; no rule describes the change."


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
    assert _row(diff) == "changes alpha, beta, alpha2 and 1 more — lines 10, 40, 80, 120"


def test_grouped_row_caps_new_function_names():
    body = [" "] + [f"+function f{i}() {{}}" for i in range(6)]
    diff = _file("src/a.ts", _hunk_at(10, body))
    assert _row(diff).startswith("new functions f0(), f1(), f2() and 3 more added")


def test_test_file_helpers_are_not_listed():
    diff = _file(
        "src/a.test.ts",
        _hunk_at(10, [" ", "+function helper() {}", "+it('works', () => {", "+  expect(helper()).toBe(1);", "+});"]),
    )
    assert _row(diff) == "new tests — lines 10-14"


def test_prose_is_not_listed_as_names():
    words = "Shown to the visitor with a note that says the report was flagged for review"
    diff = _file("src/page.tsx", _hunk_at(10, [" export function Page() {", "-  <p>Old</p>", f"+  <p>{words}</p>"]))
    item = triage_diff(diff)[0]
    assert item["reason"] == "Changes Page."
    assert _row(diff) == "changes Page — lines 10-14"


def test_data_file_gets_no_description():
    diff = _file("cases/x.json", _hunk_at(1, ["+{", '+  "name": "Red Star Cafe",', '+  "text": "A customer searching"', "+}"]), new=True)
    item = triage_diff(diff)[0]
    assert "starts using" not in item["reason"]
    assert _row(diff) == "new file — lines 1-5"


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
    assert item["pile"] == "look"
    assert item["rule"] == "test_secret_value"
    assert item["reason"] == "Test credential values."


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
    assert ("stop", "secret_value") in _signals(_one_hunk("src/a.go", ['+var k = "AKIAJ7QX2LM9VRT4WZ8N"']))
    assert ("stop", "secret_value") in _signals(_one_hunk("keys/id.txt", ["+-----BEGIN OPENSSH PRIVATE KEY-----"]))


def test_short_or_marked_prefix_values_are_test_values():
    for line in (
        '+  ANTHROPIC_API_KEY: "sk-ant-x",',
        '+const k = "ghp_abc123";',
        # This is fake: not a real token, made up for this test.
        '+const k = "AKIAIOSFODNN7EXAMPLE";',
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
        assert items[0]["reason"].startswith("References authentication or credentials: matched `")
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
    key = "ghp_R7kLm2Qv9Ws4Tz8Yb1Nc6Hd3Jf5Gx0Pa2Ue7"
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
        ("stop", "lib/ai-check/anthropic-client.ts", "authentication logic, matched `apiKey` and `ANTHROPIC_API_KEY`; new file — lines 1-91"),
        (
            "stop",
            "lib/ai-check/anthropic-session.ts",
            "authentication module, matched `identityToken` and `IdentityTokenSource` — lines 97, 121",
        ),
        # Code before tests; the bigger change first.
        # Both pass a workload identity token along: a credential name, but no authentication definition here.
        (
            "look",
            "lib/ai-check/output-judge.ts",
            "references authentication or credentials, matched `identityToken` and `IdentityTokenSource` — lines 479-498",
        ),
        ("look", "app/api/ai-check/route.ts", "references authentication or credentials, matched `identityToken` — lines 164-171"),
        ("look", "lib/ai-check/anthropic-client.test.ts", "test credential values — lines 1-7"),
    ]


def test_specific_phrase_is_dropped_when_the_row_also_says_changes_that_name():
    diff = _file(
        "src/a.ts",
        _hunk_at(10, [" export function POST() {", "+  const id = readId();"]),
        _hunk_at(30, [" export function POST() {", "-  total = a + b;", "+  total = a - b;"]),
    )
    assert _row(diff) == "changes POST — lines 10, 30"


def test_authentication_definition_names_stay_out_of_the_row():
    diff = _file("src/users.ts", _hunk_at(10, [" ", "+export function loginUser(u) {", "+  return u.password;", "+}"]))
    assert _row(diff) == "authentication logic, matched `password` — lines 10-14"
    diff = _file("src/users.ts", _hunk_at(10, [" ", "+export function loginUser(u) {", "+}", "+export function listUsers() {", "+  check(u.password) }"]))
    assert _row(diff) == "authentication logic, matched `password`; also adds listUsers() — lines 10-14"


def test_pr47_short_rows_render_on_one_line():
    diff_text = (CASES_DIR / "12-stop-anthropic-api-authentication" / "change.diff").read_text()
    out = focused_read.render_text(triage_diff(diff_text), None)
    for path, reason in (("lib/ai-check/anthropic-client.test.ts", "test credential values — lines 1-7"),):
        line = next(l for l in out.splitlines() if f" {path} " in l)
        assert line.rstrip().endswith(reason), line
    diff_text = (CASES_DIR / "05-stop-login-loosened" / "change.diff").read_text()
    out = focused_read.render_text(triage_diff(diff_text), None)
    line = next(l for l in out.splitlines() if " src/login.py " in l)
    assert line.rstrip().endswith("authentication module, matched `is_authorized` — lines 5-6"), line


def test_new_file_with_only_authentication_definitions_says_new_file():
    diff = _file("src/users.ts", _hunk_at(1, ["+export function loginUser(u) {", "+  return u.password;", "+}"]), new=True)
    assert _row(diff) == "authentication logic, matched `password`; new file — lines 1-5"


# --- reasons say what was matched, not what the code does ---------------------------------


def test_authentication_reasons_name_the_match_and_its_line():
    # A key for an external API is a credential name, not a user signing in: the reason says only what matched.
    diff = _file("src/fetcher.ts", _hunk_at(40, [" ", " ", "+  const res = await fetch(url, { headers: { key: accessToken } });"]))
    (item,) = triage_diff(diff)
    assert (item["pile"], item["rule"]) == ("look", "auth_content")
    assert item["reason"] == "References authentication or credentials: matched `accessToken` on line 42."
    assert item["signals"][0]["matched"] == [{"name": "accessToken", "line": 42, "where": "added"}]
    # A removed line counts on the old side of the diff.
    diff = _file("src/fetcher.ts", "@@ -40,2 +40,1 @@\n \n-  send(apiKey);\n")
    assert triage_diff(diff)[0]["reason"] == "References authentication or credentials: matched `apiKey` on removed line 41."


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
        "References authentication or credentials: matched `is_authorized`, the definition the change is in."
    )


def test_reasons_list_three_matches_then_a_count():
    diff = _file("src/a.ts", _hunk_at(1, ["+f(accessToken, refreshToken, apiKey, password, cookie);"]))
    assert triage_diff(diff)[0]["reason"] == (
        "References authentication or credentials: matched `accessToken` on line 1, "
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


def test_test_path_rule_matches_the_script():
    rules = focused_read.load_rules(RULES_PATH)
    pattern = focused_read.rule(rules, "tests")["path"]
    assert pattern == focused_read.TEST_PATH_RE.pattern


def test_test_paths_in_any_language():
    for path in (
        "tests/test_app.py", "src/a.test.ts", "src/a.spec.tsx", "pkg/a_test.go", "src/__tests__/a.ts",
        "src/vs/platform/test/node/mock.ts", "src/x/copilotNextActionPrediction.live.integrationTest.ts",
        "app/src/test/java/FooTest.java", "crates/x/src/pool/tests.rs", "spec/models/user_spec.rb",
    ):
        assert focused_read._is_test_path(path), path
    for path in ("src/latest.py", "src/attestation.ts", "src/contest.go", "src/testimonials.tsx"):
        assert not focused_read._is_test_path(path), path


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
    key = "ghp_R7kLm2Qv9Ws4Tz8Yb1Nc6Hd3Jf5Gx0Pa2Ue7"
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


def test_long_read_list_explains_its_order():
    diff = "".join(_file(f"src/m{i}.py", _hunk_at(10, [f" def f{i}():", "-    return 0", f"+    return {i + 1}"])) for i in range(6))
    out = focused_read.render_text(triage_diff(diff), "many small edits")
    assert "code, then config, docs and tests" in out
    short = "".join(_file(f"src/m{i}.py", _hunk_at(10, [f" def f{i}():", "-    return 0", "+    return 1"])) for i in range(2))
    assert "code, then config, docs and tests" not in focused_read.render_text(triage_diff(short), "two edits")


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


def test_a_hunk_that_leaves_no_lines_has_no_line_range():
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
    assert obj["items"][0]["lines"] is None
    assert "0-0" not in focused_read.render_text(triage_diff(diff), None)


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
    "ghp_R7kLm2Qv9Ws4Tz8Yb1Nc6Hd3Jf5Gx0Pa2Ue7",  # This is fake: not a real token, made up for this test.
    "AKIAJ7QX2LM9VRT4WZ8N",  # This is fake: not a real token, made up for this test.
    "AKIAIOSFODNN7EXAMPLE",  # This is fake: not a real token, made up for this test.
}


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
            lines = staged.stdout.decode("utf-8", errors="replace").splitlines()
            n = int(line) - 1
            if not any(FAKE_LABEL in l for l in lines[max(n - 1, 0):n + 1]):
                unlabelled.append(f"{name}:{line}")
    assert not found, "token-shaped strings that are not known fakes: " + ", ".join(found)
    assert not unlabelled, "known fake tokens without the fake label: " + ", ".join(unlabelled)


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
        assert not focused_read._is_test_path(path), path
        diff = _one_hunk(path, ["+  if (len > maxBodySize) throw new Error();"])
        assert ("stop", "request_limits") in _signals(diff), path
    for path in ("tests/test_x.py", "src/x.test.ts", "spec/x_spec.rb", "pkg/a_test.go", "src/x-test.js", "src/tests.rs"):
        assert focused_read._is_test_path(path), path
    assert focused_read.TEST_PATH_RE.pattern == focused_read.rule(rules, "tests")["path"]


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

    # The deletion reason keeps its matched text and line.
    item = triage_diff(_one_hunk("src/a.py", [" x = 1", '+db.run("DELETE  FROM sessions")']))[0]
    sig = next(s for s in item["signals"] if s["rule"] == "delete_data")
    assert sig["matched"] == [{"name": "DELETE FROM", "line": 11, "where": "added"}]


def test_new_file_in_tests_is_labelled_by_content():
    def new_file(path, added):
        return (
            f"diff --git a/{path} b/{path}\nnew file mode 100644\nindex 0000000..1111111\n"
            f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(added)} @@\n" + "".join(f"+{l}\n" for l in added)
        )

    fixture = new_file("tests/fixtures/user.json", ['{"name": "Ada"}'])
    item = triage_diff(fixture)[0]
    assert (item["pile"], item["rule"]) == ("look", "new_test_file")
    assert "new file in tests" in focused_read.render_text(triage_diff(fixture), "add fixture")

    asserts = new_file("tests/test_math.py", ["assert add(1, 2) == 3"])
    item = triage_diff(asserts)[0]
    assert (item["pile"], item["rule"]) == ("look", "new_assertion")
    assert "function" not in item["reason"]
    assert "new assertions" in focused_read.render_text(triage_diff(asserts), "add check")

    func = new_file("tests/test_math.py", ["def test_add():", "    assert add(1, 2) == 3"])
    assert triage_diff(func)[0]["rule"] == "new_test_function"

    # A rules file written before the two outcomes existed still labels by content.
    old_rules = _rules_with_tests_outcomes_removed("new_assertion", "new_test_file")
    assert focused_read.triage(fixture, old_rules)[0]["rule"] == "new_test_file"
    assert focused_read.triage(asserts, old_rules)[0]["rule"] == "new_assertion"
    assert focused_read.triage(func, old_rules)[0]["rule"] == "new_test_function"

    # A custom outcome wins over the default.
    custom = _rules_with_tests_outcomes_removed("new_test_file")
    custom["by_name"]["tests"]["outcomes"]["new_test_file"] = ["skim", "Fixture added."]
    item = focused_read.triage(fixture, custom)[0]
    assert (item["pile"], item["reason"]) == ("skim", "Fixture added.")


def test_embedded_sql_must_start_the_string_literal():
    def fired(path, line):
        rules = _rules_names(_one_hunk(path, [f"+{line}"]))
        return {r for r in rules if r in ("delete_data", "drop_column")}

    # A semicolon or quote in the middle of prose does not start a statement.
    assert not fired("src/a.py", 'msg = "To clean up; delete from your cart"')
    assert not fired("src/a.py", "msg = 'He said \"stop\" and delete from the cart'")
    assert not fired("src/a.py", 'note = "later; drop column email"')
    assert "delete_data" in fired("src/a.py", 'db.run("DELETE FROM carts")')

    # Prose that mentions a deletion call is not a deletion call.
    assert not fired("src/a.rb", 'msg = "call .destroy_all() to clean up"')
    assert not fired("src/a.py", "msg = 'Session.objects.all().delete() is slow'")
    assert "delete_data" in fired("src/a.rb", 'puts "done"; User.destroy_all()')

    # The column named is the one in the real statement, not the one in the note.
    body = ['+note = "later; drop column email"', "+run('ALTER TABLE orders DROP COLUMN legacy_sku')"]
    item = triage_diff(_one_hunk("src/m.py", body))[0]
    assert next(s["reason"] for s in item["signals"] if s["rule"] == "drop_column") == "Drops column legacy_sku."

    # SQL files still match anywhere on a line.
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

    # One statement may span lines of a multi-line literal.
    split = signals("src/a.js", ["db.query(`", "  DELETE", "  FROM users", "`)"])
    assert split.get("delete_data") == "Data deletion statement: matched `DELETE FROM` on line 11."

    # The second line of a prose literal does not start a statement.
    assert not signals("src/a.js", ["const msg = `Thanks for shopping.", "delete from your cart any time`;"])

    # ALTER TABLE must be followed by a table name and the DROP COLUMN itself.
    assert not signals("src/m.py", ['msg = "ALTER TABLE examples are fictional; DROP COLUMN email is a command name"'])

    # A call quoted in a string is an example; the column comes from the real statement.
    body = ['note = ".remove_column(:orders, :email)"', "run('ALTER TABLE orders DROP COLUMN legacy_sku')"]
    assert signals("src/m.rb", body).get("drop_column") == "Drops column legacy_sku."
    assert signals("src/m.py", ["run('ALTER TABLE IF EXISTS public.orders DROP COLUMN sku')"]).get("drop_column") == "Drops column sku."

    # Unchanged lines set the literal boundaries; the match must touch an added line.
    def side(path, body):
        items = triage_diff(_one_hunk(path, body))
        return {s["rule"]: s["reason"] for i in items for s in i["signals"] if s["rule"] in ("delete_data", "drop_column")}

    assert not side("src/a.js", [" const msg = `Thanks for shopping.", "+delete from your cart any time", " `;"])
    added_keyword = side("src/a.js", [" db.query(`", "+  DELETE", "   FROM users", " `)"])
    assert added_keyword.get("delete_data") == "Data deletion statement: matched `DELETE FROM` on line 11."
    assert not side("src/a.js", [' db.run("DELETE FROM users")', "+x = 1"])
    assert not side("src/a.py", [" run('ALTER TABLE t DROP COLUMN a')", "+x = 1"])

    # A quoted table name may hold spaces.
    quoted = side("src/a.js", ["+db.query('ALTER TABLE \"order history\" DROP COLUMN sku')"])
    assert quoted.get("drop_column") == "Drops column sku."
    escaped = side("src/a.js", ['+db.query("ALTER TABLE \\"order history\\" DROP COLUMN sku")'])
    assert escaped.get("drop_column") == "Drops column sku."
    for line in ['+run(f"ALTER TABLE {table} DROP COLUMN sku")', '+cur.execute("ALTER TABLE %s DROP COLUMN sku" % t)']:
        assert side("src/a.py", [line]).get("drop_column") == "Drops column sku."
