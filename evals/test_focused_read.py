"""Tests for the deterministic focused-read script against evals/cases/."""
import importlib.util
import json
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
    assert "Drops column legacy_sku." in out


def test_new_function_reason_captures_function_name():
    diff_text = (CASES_DIR / "03-look-new-discount-function" / "change.diff").read_text()
    items = triage_diff(diff_text)
    out = focused_read.render_text(items, "add discount helper")
    assert "New function apply_percentage_discount() added." in out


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
    assert "New test functions added." in out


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
    assert "plus 1 other file: 0142_reminders.py" in out
    assert all(g["files"] >= 2 for g in obj["groups"])
    assert len(obj["groups"]) == 2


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
    assert "plus 1 other file: s1.json" in out


def test_strays_become_footnote_not_root_group():
    """engine/src (many files), engine/src/prompts (2 files), and two
    unrelated strays (a cli test and a changelog) must produce two coherent
    lettered groups and a "plus N other files" footnote -- never a "(root)"
    group, and never a stray shown as its own single-file group.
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
    # ...they land in the footnote instead, sorted and named by basename.
    assert "plus 2 other files: CHANGELOG.md, test_cli.py" in out

    first = focused_read.render_text(items, "ship the cli")
    second = focused_read.render_text(items, "ship the cli")
    assert first == second, "the footnote must render byte-identical text every time"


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
