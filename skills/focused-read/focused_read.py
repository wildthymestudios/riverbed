#!/usr/bin/env python3
"""Sort the hunks of a unified diff into Skim, Look, and Stop piles.

Usage:
    git diff | python focused_read.py
    python focused_read.py path/to.diff --text --task "Migrate reminders to notify"
    python focused_read.py path/to.diff --html out.html

Standard library only. See rules.json for the rules this script applies,
and SKILL.md for how an agent is expected to use the output. Everything
below "N files, M hunks." is deterministic: counting, grouping, and
text-matching against the diff. Nothing here guesses at intent.
"""
import sys

if sys.version_info < (3, 8):
    print("focused-read requires Python 3.8 or newer.", file=sys.stderr)
    sys.exit(1)

import argparse
import html
import json
import os
import re
import string
import textwrap
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

PILE_ORDER = {"skim": 0, "look": 1, "stop": 2}

REASON_WRAP_WIDTH = 60

SKIM_CATEGORY_ORDER = ["imports", "formatting", "generated", "lockfile", "docs", "renames", "other"]

SKIM_RULE_TO_CATEGORY = {
    "import_only": "imports",
    "formatting_only": "formatting",
    "generated_path": "generated",
    "lockfile": "lockfile",
    "docs": "docs",
    "pure_rename": "renames",
}

DIFF_HEADER_RE = re.compile(r"^diff --git a/(.*) b/(.*)$")
HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

DROP_COLUMN_TRIGGER_RE = re.compile(r"(?i)drop\s+column|removefield|remove_column|removecolumn")
DROP_COLUMN_NAME_RES = [
    re.compile(r"(?i)drop\s+column\s+[`\"\[]?(\w+)"),
    re.compile(r"(?i)removefield\([^)]*\bname\s*=\s*[\"'](\w+)[\"']", re.DOTALL),
    re.compile(r"(?i)remove_column[\s(]+:?\w+\s*,\s*:?(\w+)"),
    re.compile(r"(?i)removecolumn\([^,]+,\s*[\"'](\w+)[\"']", re.DOTALL),
]

NEW_FUNCTION_NAME_RES = [
    re.compile(r"^\s*(?:async\s+)?def\s+(?!test_)(\w+)\s*\("),
    re.compile(r"^\s*function\s+(\w+)\s*\("),
    re.compile(r"^\s*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\("),
]
NEW_FUNCTION_FALLBACK_RES = [
    re.compile(r"^\s*(?:export\s+)?(?:let|var)\s+\w+\s*=\s*(?:async\s*)?\(.*\)\s*=>"),
    re.compile(r"^\s*\w+\s*:\s*(?:async\s*)?function\s*\("),
]

IMPORT_LINE_RES = [
    re.compile(r"^import\s+[\w.*]+(\s+as\s+\w+)?$"),
    re.compile(r"^from\s+[\w.]+\s+import\s+.+$"),
    re.compile(r"^import\s+.+\s+from\s+['\"].+['\"];?$"),
    re.compile(r"^import\s*\{[^}]*\}\s*from\s*['\"].+['\"];?$"),
    re.compile(r"^const\s+.+=\s*require\(['\"].+['\"]\);?$"),
    re.compile(r"^import\s+['\"].+['\"];?$"),
]


@dataclass
class Signal:
    pile: str
    reason: str
    rule: str


@dataclass
class Hunk:
    header: str
    start_line: int
    end_line: int
    added: list = field(default_factory=list)
    removed: list = field(default_factory=list)


@dataclass
class FileDiff:
    old_path: str
    new_path: str
    status: str = "modified"
    is_binary: bool = False
    hunks: list = field(default_factory=list)

    @property
    def path(self):
        return self.new_path or self.old_path


def parse_diff(text):
    lines = text.splitlines()
    files = []
    current = None
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        m = DIFF_HEADER_RE.match(line)
        if m:
            if current:
                files.append(current)
            current = FileDiff(old_path=m.group(1), new_path=m.group(2))
            i += 1
            continue
        if current is None:
            i += 1
            continue
        if line.startswith("new file mode"):
            current.status = "added"
            i += 1
            continue
        if line.startswith("deleted file mode"):
            current.status = "deleted"
            i += 1
            continue
        if line.startswith("rename from "):
            current.old_path = line[len("rename from "):]
            current.status = "renamed"
            i += 1
            continue
        if line.startswith("rename to "):
            current.new_path = line[len("rename to "):]
            current.status = "renamed"
            i += 1
            continue
        if line.startswith("similarity index") or line.startswith("index "):
            i += 1
            continue
        if line.startswith("Binary files"):
            current.is_binary = True
            i += 1
            continue
        if line.startswith("--- ") or line.startswith("+++ "):
            i += 1
            continue
        hm = HUNK_HEADER_RE.match(line)
        if hm:
            new_start = int(hm.group(3))
            new_count = int(hm.group(4)) if hm.group(4) is not None else 1
            i += 1
            added, removed = [], []
            while i < n and not lines[i].startswith("@@") and not lines[i].startswith("diff --git"):
                bline = lines[i]
                if bline.startswith("+") and not bline.startswith("+++"):
                    added.append(bline[1:])
                elif bline.startswith("-") and not bline.startswith("---"):
                    removed.append(bline[1:])
                elif bline.startswith("\\ No newline"):
                    pass
                i += 1
            end_line = new_start + max(new_count - 1, 0)
            current.hunks.append(Hunk(header=line, start_line=new_start, end_line=end_line, added=added, removed=removed))
            continue
        i += 1
    if current:
        files.append(current)
    return files


def load_rules(path=None):
    if path is None:
        path = Path(__file__).parent / "rules.json"
    return json.loads(Path(path).read_text())


def classify_file_path(path, rules):
    for rule in rules["path_rules"]:
        if re.search(rule["pattern"], path):
            return Signal(rule["pile"], rule["reason"], rule["name"])
    return None


def classify_hunk_content(hunk, rules):
    signals = []
    added_text = "\n".join(hunk.added)
    removed_text = "\n".join(hunk.removed)
    texts = {"added": added_text, "removed": removed_text, "both": added_text + "\n" + removed_text}
    for rule in rules["content_rules"]:
        text = texts[rule.get("target", "added")]
        if re.search(rule["pattern"], text, re.MULTILINE):
            signals.append(Signal(rule["pile"], rule["reason"], rule["name"]))
    return signals


def detect_drop_column(hunk):
    added_text = "\n".join(hunk.added)
    if not DROP_COLUMN_TRIGGER_RE.search(added_text):
        return None
    for pat in DROP_COLUMN_NAME_RES:
        m = pat.search(added_text)
        if m:
            return Signal("stop", f"Drops column {m.group(1)}.", "drop_column")
    return Signal("stop", "Drops a column.", "drop_column")


def detect_removed_assertion(hunk, rules):
    pattern = rules["special"]["assert_pattern"]
    if any(re.search(pattern, l) for l in hunk.removed):
        return Signal("stop", "An assertion was removed or changed.", "removed_assertion")
    return None


def detect_removed_test_function(hunk, rules):
    pattern = rules["special"]["test_function_pattern"]
    removed_defs = [l for l in hunk.removed if re.search(pattern, l)]
    added_defs = [l for l in hunk.added if re.search(pattern, l)]
    if removed_defs and not added_defs:
        return Signal("stop", "A test function was deleted.", "removed_test_function")
    return None


def detect_new_test_function(hunk, rules):
    pattern = rules["special"]["test_function_pattern"]
    if any(re.search(pattern, l) for l in hunk.added):
        return Signal("look", "New test functions added.", "new_test_function")
    return None


def detect_new_function(hunk):
    for line in hunk.added:
        for pat in NEW_FUNCTION_NAME_RES:
            m = pat.match(line)
            if m:
                return Signal("look", f"New function {m.group(1)}() added.", "new_function")
    for line in hunk.added:
        for pat in NEW_FUNCTION_FALLBACK_RES:
            if pat.match(line):
                return Signal("look", "New function or logic added.", "new_function")
    return None


def _is_import_line(line):
    s = line.strip()
    if not s:
        return True
    return any(pat.match(s) for pat in IMPORT_LINE_RES)


def detect_import_only(hunk):
    changed = hunk.added + hunk.removed
    if not any(l.strip() for l in changed):
        return None
    if all(_is_import_line(l) for l in changed):
        return Signal("skim", "Only import statements changed.", "import_only")
    return None


def detect_formatting_only(hunk):
    if not hunk.added or not hunk.removed:
        return None
    added_stripped = sorted(l.strip() for l in hunk.added)
    removed_stripped = sorted(l.strip() for l in hunk.removed)
    if added_stripped == removed_stripped:
        return Signal("skim", "Formatting only; lines are identical once whitespace is stripped.", "formatting_only")
    return None


def detect_pure_rename(file_diff):
    if file_diff.status == "renamed" and not file_diff.hunks:
        return Signal("skim", "File renamed, no content change.", "pure_rename")
    return None


def classify_hunk(file_diff, hunk, rules):
    signals = []
    drop = detect_drop_column(hunk)
    if drop:
        signals.append(drop)
    signals.extend(classify_hunk_content(hunk, rules))
    for detector in (detect_removed_assertion, detect_removed_test_function, detect_new_test_function):
        s = detector(hunk, rules)
        if s:
            signals.append(s)
    new_fn = detect_new_function(hunk)
    if new_fn:
        signals.append(new_fn)
    path_signal = classify_file_path(file_diff.path, rules)
    if path_signal:
        signals.append(path_signal)
    fmt = detect_formatting_only(hunk)
    if fmt:
        signals.append(fmt)
    imp = detect_import_only(hunk)
    if imp:
        signals.append(imp)
    if not signals:
        signals.append(Signal("look", "No rule matched -- read to be safe.", "default"))
    best = max(signals, key=lambda s: PILE_ORDER[s.pile])
    return best, signals


def triage(diff_text, rules):
    results = []
    for f in parse_diff(diff_text):
        rename_signal = detect_pure_rename(f)
        if rename_signal:
            results.append(
                {
                    "file": f.path,
                    "lines": None,
                    "pile": rename_signal.pile,
                    "reason": rename_signal.reason,
                    "rule": rename_signal.rule,
                    "signals": [vars(rename_signal)],
                    "status": f.status,
                    "_hunk": None,
                }
            )
            continue
        if f.is_binary and not f.hunks:
            binary_signal = Signal("look", "Binary file changed; contents cannot be inspected as text.", "binary_file")
            results.append(
                {
                    "file": f.path,
                    "lines": None,
                    "pile": binary_signal.pile,
                    "reason": binary_signal.reason,
                    "rule": binary_signal.rule,
                    "signals": [vars(binary_signal)],
                    "status": f.status,
                    "_hunk": None,
                }
            )
            continue
        for h in f.hunks:
            best, signals = classify_hunk(f, h, rules)
            results.append(
                {
                    "file": f.path,
                    "lines": f"{h.start_line}-{h.end_line}",
                    "pile": best.pile,
                    "reason": best.reason,
                    "rule": best.rule,
                    "signals": [vars(s) for s in signals],
                    "status": f.status,
                    "_hunk": h,
                }
            )
    return results


def summarize(items):
    counts = {"stop": 0, "look": 0, "skim": 0}
    for item in items:
        counts[item["pile"]] += 1
    return counts


def skim_category(item):
    return SKIM_RULE_TO_CATEGORY.get(item.get("rule"), "other")


MAX_SPLIT_GROUPS = 4


def _group_dir(file_path):
    parent = str(Path(file_path).parent)
    return "" if parent == "." else parent


def _parent_dir(dir_path):
    if dir_path == "":
        return None
    parent = str(Path(dir_path).parent)
    return "" if parent == "." else parent


def _dir_label(dir_path):
    return "(root)" if dir_path == "" else dir_path.replace(os.sep, "/") + "/"


def _coarsen_groups(file_paths):
    """Group files by directory, merging lone files up into their parent
    directory until every group has 2+ files (or can't merge further), then
    rolling up to shallower prefixes if more than MAX_SPLIT_GROUPS remain.
    """
    groups = {}
    for f in sorted(file_paths):
        groups.setdefault(_group_dir(f), set()).add(f)

    merged = True
    while merged:
        merged = False
        for d in list(groups.keys()):
            if len(groups[d]) < 2:
                parent = _parent_dir(d)
                if parent is None:
                    continue
                files = groups.pop(d)
                groups.setdefault(parent, set()).update(files)
                merged = True
                break

    while len(groups) > MAX_SPLIT_GROUPS:
        promoted = {}
        any_promoted = False
        for d, files in groups.items():
            parent = _parent_dir(d)
            if parent is None:
                promoted.setdefault(d, set()).update(files)
            else:
                promoted.setdefault(parent, set()).update(files)
                any_promoted = True
        groups = promoted
        if not any_promoted:
            break

    return groups


def _split_groups(items):
    """Coherent, multi-file areas (never the repo root) plus the leftover
    files that only ever coarsen down to the root -- those aren't a real
    area, so they're reported separately rather than as a "(root)" group.
    """
    files = {i["file"] for i in items}
    groups = _coarsen_groups(files)
    coherent = {_dir_label(d): len(fs) for d, fs in groups.items() if d != "" and len(fs) >= 2}
    strays = sorted(groups.get("", set()))
    return coherent, strays


def _file_groups(items):
    coherent, _ = _split_groups(items)
    return coherent


def _files_in_read_order(items):
    """Every file that has at least one Stop or Look hunk ends up shown
    somewhere in READ IN THIS ORDER -- either its own row, or folded into a
    cross-file identical-change row. Only Skim-only files are absent.
    """
    return {i["file"] for i in items if i["pile"] in ("stop", "look")}


def _strays_line(stray_files):
    n = len(stray_files)
    word = "file" if n == 1 else "files"
    names = ", ".join(sorted(Path(f).name for f in stray_files))
    return f"plus {n} other {word}: {names}"


def _group_letters(n):
    if n <= 26:
        return list(string.ascii_lowercase[:n])
    return [str(i + 1) for i in range(n)]


def _normalized_nonblank(lines):
    return [l.strip() for l in lines if l.strip()]


def find_collapse_groups(looks, min_files=4):
    by_body = {}
    for item in looks:
        hunk = item.get("_hunk")
        if hunk is None:
            continue
        removed_nb = _normalized_nonblank(hunk.removed)
        added_nb = _normalized_nonblank(hunk.added)
        if len(removed_nb) != 1 or len(added_nb) != 1:
            continue
        body = (tuple(removed_nb), tuple(added_nb))
        file_map = by_body.setdefault(body, {})
        file_map.setdefault(item["file"], item)

    groups = []
    used_ids = set()
    for file_map in by_body.values():
        if len(file_map) >= min_files:
            chosen = [file_map[f] for f in sorted(file_map)]
            groups.append(chosen)
            used_ids.update(id(i) for i in chosen)
    return groups, used_ids


NEW_FUNCTION_REASON_RE = re.compile(r"^New function (\w+)\(\) added\.$")

RULE_TO_PHRASE = {
    "removed_assertion": "assertions removed or changed",
    "new_test_function": "new tests",
    "dependency_manifest": "new dependency",
    "broad_except": "broad exception handler added",
}


def _item_start(item):
    return int(item["lines"].split("-")[0]) if item["lines"] else 0


def _canonical_phrase(item, file_status):
    rule = item["rule"]
    if rule == "default":
        return None
    if rule == "new_function":
        if file_status == "added":
            return "new file, new functions"
        m = NEW_FUNCTION_REASON_RE.match(item["reason"])
        if m:
            return f"new function {m.group(1)}() added"
        return "new functions added"
    phrase = RULE_TO_PHRASE.get(rule)
    if phrase:
        return phrase
    reason = item["reason"].rstrip(".")
    if not reason:
        return None
    return reason[0].lower() + reason[1:]


def _find_new_function_name(file_items):
    for it in sorted(file_items, key=_item_start):
        for sig in it.get("signals", []):
            if sig["rule"] == "new_function":
                m = NEW_FUNCTION_REASON_RE.match(sig["reason"])
                if m:
                    return m.group(1)
    return None


def _file_group_reason(file_items, file_status):
    """One pile and one reason phrase for every hunk in a file: the file is
    STOP if any hunk is STOP, repeated identical reasons collapse into one,
    and a file with no specific signal falls back to a bare hunk count (or
    nothing at all for a single unclassified hunk) -- never filler text.
    """
    stop_items = [i for i in file_items if i["pile"] == "stop"]
    look_items = [i for i in file_items if i["pile"] == "look"]
    file_pile = "stop" if stop_items else "look"
    primary_items = stop_items if file_pile == "stop" else look_items

    phrases = []
    for it in sorted(primary_items, key=_item_start):
        phrase = _canonical_phrase(it, file_status)
        if phrase and phrase not in phrases:
            phrases.append(phrase)

    if phrases:
        reason_text = "; ".join(phrases)
    elif file_pile == "look" and len(file_items) > 1:
        reason_text = f"{len(file_items)} hunks"
    else:
        reason_text = None

    if file_pile == "stop":
        extra_name = _find_new_function_name(file_items)
        if extra_name:
            clause = f"also adds {extra_name}()"
            reason_text = f"{reason_text}; {clause}" if reason_text else clause

    return file_pile, reason_text


def _lines_clause(file_items):
    lined = [i for i in file_items if i["lines"]]
    if not lined:
        return ""
    if len(lined) == 1:
        return f"lines {lined[0]['lines']}"
    starts = sorted(_item_start(i) for i in lined)
    return "lines " + ", ".join(str(s) for s in starts)


def _row_from_file(file_path, file_items):
    file_status = file_items[0].get("status", "modified")
    file_pile, reason_text = _file_group_reason(file_items, file_status)
    lines_text = _lines_clause(file_items)

    if reason_text and lines_text:
        composed = f"{reason_text} — {lines_text}"
    else:
        composed = reason_text or lines_text

    return {
        "pile": file_pile,
        "location": file_path,
        "reason_lines": [composed] if composed else [],
        "sort_key": (file_path, 0),
    }


def _file_rows(remaining_items):
    by_file = {}
    for it in remaining_items:
        by_file.setdefault(it["file"], []).append(it)
    return [_row_from_file(file_path, file_items) for file_path, file_items in sorted(by_file.items())]


def _row_from_group(chosen_items):
    files = [i["file"] for i in chosen_items]
    hunks = [i["_hunk"] for i in chosen_items]
    removed_line = _normalized_nonblank(hunks[0].removed)[0]
    added_line = _normalized_nonblank(hunks[0].added)[0]

    parents = {str(Path(f).parent) for f in files}
    if len(parents) == 1:
        common_dir = parents.pop()
    else:
        common_dir = os.path.commonpath([str(Path(f).parent) for f in files])
    label = "(root)" if common_dir in ("", ".") else common_dir.replace(os.sep, "/") + "/"

    repr_item = chosen_items[0]
    spot_items = chosen_items[1:3]

    location = f"{label} ({len(files)} files)"
    line1 = f"Same change in each: {removed_line} removed, {added_line} added."
    line2 = (
        f"Read {Path(repr_item['file']).name}:{repr_item['lines']}; "
        f"spot-check {Path(spot_items[0]['file']).name} and {Path(spot_items[1]['file']).name}."
    )
    return {
        "pile": "look",
        "location": location,
        "reason_lines": [line1, line2],
        "sort_key": (label, 0),
    }


def build_rows(items):
    stops = [i for i in items if i["pile"] == "stop"]
    looks = [i for i in items if i["pile"] == "look"]
    collapsed_groups, used_ids = find_collapse_groups(looks)
    remaining = [i for i in (stops + looks) if id(i) not in used_ids]

    rows = _file_rows(remaining)
    rows.extend(_row_from_group(g) for g in collapsed_groups)

    stop_rows = sorted((r for r in rows if r["pile"] == "stop"), key=lambda r: r["sort_key"])
    look_rows = sorted((r for r in rows if r["pile"] == "look"), key=lambda r: r["sort_key"])
    return stop_rows + look_rows


def render_rows(rows):
    n = len(rows)
    num_width = len(str(n)) if n else 1
    loc_width = max((len(r["location"]) for r in rows), default=0)
    lines = []
    for idx, r in enumerate(rows, start=1):
        num_field = f"{idx:>{num_width}}."
        pile_field = r["pile"].upper().ljust(4)
        loc_field = r["location"].ljust(loc_width)
        prefix = f"  {num_field} {pile_field}  "
        reason_text = " ".join(r["reason_lines"])
        wrapped = textwrap.wrap(reason_text, width=REASON_WRAP_WIDTH) or [""]
        indent = " " * (len(prefix) + loc_width + 3)
        lines.append(f"{prefix}{loc_field}   {wrapped[0]}")
        for extra in wrapped[1:]:
            lines.append(f"{indent}{extra}")
    return lines


def _skim_line(skims):
    n = len(skims)
    hunk_word = "hunk" if n == 1 else "hunks"
    if not skims:
        return f"SKIM: 0 {hunk_word}"
    cats = Counter(skim_category(i) for i in skims)
    parts = [f"{cat} {cats[cat]}" for cat in SKIM_CATEGORY_ORDER if cats.get(cat)]
    return f"SKIM: {n} {hunk_word} ({', '.join(parts)})"


def _task_line(task):
    return f"Task: {task}" if task else "Task: (not provided -- pass --task to include it)"


def _files_hunks_header(n_files, n_hunks, show_groups):
    file_word = "file" if n_files == 1 else "files"
    hunk_word = "hunk" if n_hunks == 1 else "hunks"
    header = f"{n_files} {file_word}, {n_hunks} {hunk_word}."
    if show_groups:
        header += " Consider splitting it:"
    return header


def _should_show_groups(n_files, n_hunks, groups_counts):
    return (n_files >= 12 or n_hunks >= 20) and len(groups_counts) >= 2


def render_text(items, task=None):
    n_files = len({i["file"] for i in items})
    n_hunks = len(items)
    groups_counts, stray_files = _split_groups(items)
    show_groups = _should_show_groups(n_files, n_hunks, groups_counts)

    lines = [_task_line(task), "", _files_hunks_header(n_files, n_hunks, show_groups)]
    if show_groups:
        letters = _group_letters(len(groups_counts))
        for letter, (label, count) in zip(letters, sorted(groups_counts.items())):
            file_word = "file" if count == 1 else "files"
            lines.append(f"  {letter}. {label} ({count} {file_word})")
        read_order_files = _files_in_read_order(items)
        footnote_files = [f for f in stray_files if f not in read_order_files]
        if footnote_files:
            lines.append(f"  {_strays_line(footnote_files)}")

    rows = build_rows(items)
    if rows:
        lines.append("")
        lines.append("READ IN THIS ORDER")
        lines.extend(render_rows(rows))

    skims = [i for i in items if i["pile"] == "skim"]
    lines.append("")
    lines.append(_skim_line(skims))
    return "\n".join(lines)


def render_html(items, task=None):
    n_files = len({i["file"] for i in items})
    n_hunks = len(items)
    groups_counts = _file_groups(items)
    show_groups = _should_show_groups(n_files, n_hunks, groups_counts)
    header = _files_hunks_header(n_files, n_hunks, show_groups)

    if show_groups:
        letters = _group_letters(len(groups_counts))
        li = "".join(
            f"<li><code>{html.escape(label)}</code> ({count} {'file' if count == 1 else 'files'})</li>"
            for letter, (label, count) in zip(letters, sorted(groups_counts.items()))
        )
        groups_html = f"<p>{html.escape(header)}</p><ol>{li}</ol>"
    else:
        groups_html = f"<p>{html.escape(header)}</p>"

    rows = build_rows(items)
    rows_html = ""
    if rows:
        li = "".join(
            f'<li><strong>{html.escape(r["pile"].upper())}</strong> '
            f'<code>{html.escape(r["location"])}</code> &mdash; '
            f'{html.escape(" ".join(r["reason_lines"]))}</li>'
            for r in rows
        )
        rows_html = f"<h2>Read in this order</h2><ol>{li}</ol>"

    skims = [i for i in items if i["pile"] == "skim"]
    skim_text = _skim_line(skims)

    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<title>focused-read report</title></head>"
        '<body style="font-family:sans-serif;max-width:60em;margin:2em auto;line-height:1.5;">'
        "<h1>focused-read report</h1>"
        f"<p>{html.escape(_task_line(task))}</p>"
        f"{groups_html}"
        f"{rows_html}"
        f"<p>{html.escape(skim_text)}</p>"
        "</body></html>"
    )


def _json_items(items):
    return [{k: v for k, v in i.items() if k != "_hunk"} for i in items]


def to_json_obj(items, task=None):
    n_files = len({i["file"] for i in items})
    n_hunks = len(items)
    groups_counts = _file_groups(items)
    show_groups = _should_show_groups(n_files, n_hunks, groups_counts)
    groups = [{"label": label, "files": count} for label, count in sorted(groups_counts.items())] if show_groups else []

    rows = build_rows(items)
    read_order = [
        {"pile": r["pile"], "location": r["location"], "reason": " ".join(r["reason_lines"])}
        for r in rows
    ]

    skims = [i for i in items if i["pile"] == "skim"]
    cats = Counter(skim_category(i) for i in skims)
    skim_categories = {cat: cats[cat] for cat in SKIM_CATEGORY_ORDER if cats.get(cat)}

    return {
        "task": task,
        "summary": summarize(items),
        "items": _json_items(items),
        "groups": groups,
        "read_order": read_order,
        "skim_categories": skim_categories,
        "note": None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diff_path", nargs="?", default=None, help="path to a diff file; omit to read from stdin")
    parser.add_argument("--text", action="store_true", help="print a plain-text summary instead of JSON")
    parser.add_argument("--html", metavar="OUT.html", help="write a static, self-contained HTML report")
    parser.add_argument("--rules", default=None, help="path to rules.json (defaults to the one next to this script)")
    parser.add_argument("--task", default=None, help="one-line description of the task this diff is for")
    args = parser.parse_args(argv)

    diff_text = Path(args.diff_path).read_text() if args.diff_path else sys.stdin.read()
    rules = load_rules(args.rules)
    items = triage(diff_text, rules)

    if args.html:
        Path(args.html).write_text(render_html(items, args.task))

    if args.text:
        print(render_text(items, args.task))
    else:
        print(json.dumps(to_json_obj(items, args.task), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
