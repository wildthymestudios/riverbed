#!/usr/bin/env python3
"""Sort the hunks of a unified diff into Skim, Look, and Stop piles.

Usage:
    git diff | python triage.py
    python triage.py path/to.diff --text
    python triage.py path/to.diff --html out.html

Standard library only. See rules.json for the rules this script applies,
and SKILL.md for how an agent is expected to use the output.
"""
import argparse
import html
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

PILE_ORDER = {"skim": 0, "look": 1, "stop": 2}

DIFF_HEADER_RE = re.compile(r"^diff --git a/(.*) b/(.*)$")
HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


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


def detect_removed_assertion(hunk, rules):
    pattern = rules["special"]["assert_pattern"]
    if any(re.search(pattern, l) for l in hunk.removed):
        return Signal("stop", "an assertion was removed or changed", "removed_assertion")
    return None


def detect_removed_test_function(hunk, rules):
    pattern = rules["special"]["test_function_pattern"]
    removed_defs = [l for l in hunk.removed if re.search(pattern, l)]
    added_defs = [l for l in hunk.added if re.search(pattern, l)]
    if removed_defs and not added_defs:
        return Signal("stop", "a test function was deleted", "removed_test_function")
    return None


def detect_formatting_only(hunk):
    if not hunk.added or not hunk.removed:
        return None
    added_stripped = sorted(l.strip() for l in hunk.added)
    removed_stripped = sorted(l.strip() for l in hunk.removed)
    if added_stripped == removed_stripped:
        return Signal("skim", "formatting only; lines are identical once whitespace is stripped", "formatting_only")
    return None


def detect_pure_rename(file_diff):
    if file_diff.status == "renamed" and not file_diff.hunks:
        return Signal("skim", "file renamed, no content change", "pure_rename")
    return None


def classify_hunk(file_diff, hunk, rules):
    signals = []
    path_signal = classify_file_path(file_diff.path, rules)
    if path_signal:
        signals.append(path_signal)
    signals.extend(classify_hunk_content(hunk, rules))
    for detector in (detect_removed_assertion, detect_removed_test_function):
        s = detector(hunk, rules)
        if s:
            signals.append(s)
    fmt = detect_formatting_only(hunk)
    if fmt:
        signals.append(fmt)
    if not signals:
        signals.append(Signal("look", "no rule matched -- read to be safe", "default"))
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
                }
            )
            continue
        if f.is_binary and not f.hunks:
            binary_signal = Signal("look", "binary file changed; contents cannot be inspected as text", "binary_file")
            results.append(
                {
                    "file": f.path,
                    "lines": None,
                    "pile": binary_signal.pile,
                    "reason": binary_signal.reason,
                    "rule": binary_signal.rule,
                    "signals": [vars(binary_signal)],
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
                }
            )
    return results


FRAMING_NOTE = "Mechanical pass, not a review. You decide what stops."

ZERO_STOP_NOTE = "Nothing fired. Not a clearance -- your call."

SKIM_GROUP_LABELS = {
    "docs": "docs",
    "formatting_only": "formatting",
    "lockfile": "lockfile",
    "generated_path": "generated",
    "pure_rename": "renames",
    "test_file": "tests",
}


def summarize(items):
    counts = {"stop": 0, "look": 0, "skim": 0}
    for item in items:
        counts[item["pile"]] += 1
    return counts


def _file_labels(items):
    names = [Path(i["file"]).name for i in items]
    dupe_count = Counter(names)
    labels = []
    for i in items:
        p = Path(i["file"])
        if dupe_count[p.name] > 1 and str(p.parent) not in ("", "."):
            labels.append(f"{p.parent.name}/{p.name}")
        else:
            labels.append(p.name)
    return labels


def _line_no(item):
    return item["lines"].split("-")[0] if item["lines"] else "-"


def _format_rows(items):
    labels = _file_labels(items)
    label_width = max([len(l) for l in labels] + [4]) + 2
    line_width = max([len(_line_no(i)) for i in items] + [1])
    rows = []
    for item, label in zip(items, labels):
        rows.append(f"  {label:<{label_width}}{_line_no(item):>{line_width}}   {item['reason']}")
    return rows


def _skim_summary(skims):
    groups = []
    for i in skims:
        rule = i.get("rule") or "other"
        label = SKIM_GROUP_LABELS.get(rule, rule.replace("_", " "))
        if label not in groups:
            groups.append(label)
    unit = "hunk" if len(skims) == 1 else "hunks"
    return f"{len(skims)} routine {unit} -- {', '.join(groups)}"


def render_text(items):
    stops = [i for i in items if i["pile"] == "stop"]
    looks = [i for i in items if i["pile"] == "look"]
    skims = [i for i in items if i["pile"] == "skim"]
    n_files = len({i["file"] for i in items})
    n_hunks = len(items)
    file_word = "file" if n_files == 1 else "files"
    hunk_word = "hunk" if n_hunks == 1 else "hunks"

    header = f"{'diff-triage':<20}{n_files} {file_word} · {n_hunks} {hunk_word}"
    rule_line = "-" * len(header)
    counts_line = f"STOP {len(stops):<5} LOOK {len(looks):<5} SKIM {len(skims)}"

    lines = [header, rule_line, counts_line, "", FRAMING_NOTE, ""]

    lines.append(f"{'STOP':<6}({len(stops)})")
    if stops:
        lines.extend(_format_rows(stops))
    else:
        lines.append(f"  {ZERO_STOP_NOTE}")
    lines.append("")

    look_header = f"{'LOOK':<6}({len(looks)})"
    lines.append(f"{look_header}   read these" if looks else look_header)
    if looks:
        lines.extend(_format_rows(looks))
    lines.append("")

    lines.append(f"{'SKIM':<6}({len(skims)})")
    lines.append(f"  {_skim_summary(skims)}" if skims else "  none")
    return "\n".join(lines)


def render_html(items):
    stops = [i for i in items if i["pile"] == "stop"]
    looks = [i for i in items if i["pile"] == "look"]
    skims = [i for i in items if i["pile"] == "skim"]

    def section(title, pile_items, color, empty_message="none"):
        if not pile_items:
            rows = f"<li>{html.escape(empty_message)}</li>"
        else:
            rows = "".join(
                f'<li id="{html.escape(str(idx))}">'
                f'<code>{html.escape(str(i["file"]))}:{html.escape(str(i["lines"]))}</code> '
                f'&mdash; {html.escape(i["reason"])}</li>'
                for idx, i in enumerate(pile_items, start=1)
            )
        return (
            f'<section style="border-left:6px solid {color};padding:0.5em 1em;margin-bottom:1em;">'
            f"<h2>{html.escape(title)} ({len(pile_items)})</h2>"
            f'<ul style="list-style:none;padding:0;">{rows}</ul>'
            f"</section>"
        )

    skim_message = _skim_summary(skims) if skims else "none"
    body = (
        section("Stop", stops, "#c0392b", empty_message=ZERO_STOP_NOTE)
        + section("Look", looks, "#e1a100")
        + f'<section style="color:#555;"><p>Skim: {html.escape(skim_message)}</p></section>'
    )
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<title>diff-triage report</title></head>"
        '<body style="font-family:sans-serif;max-width:60em;margin:2em auto;">'
        "<h1>diff-triage report</h1>"
        f"<p>{html.escape(FRAMING_NOTE)}</p>"
        f"{body}"
        "</body></html>"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diff_path", nargs="?", default=None, help="path to a diff file; omit to read from stdin")
    parser.add_argument("--text", action="store_true", help="print a plain-text summary instead of JSON")
    parser.add_argument("--html", metavar="OUT.html", help="write a static, self-contained HTML report")
    parser.add_argument("--rules", default=None, help="path to rules.json (defaults to the one next to this script)")
    args = parser.parse_args(argv)

    diff_text = Path(args.diff_path).read_text() if args.diff_path else sys.stdin.read()
    rules = load_rules(args.rules)
    items = triage(diff_text, rules)

    if args.html:
        Path(args.html).write_text(render_html(items))

    if args.text:
        print(render_text(items))
    else:
        print(json.dumps({"summary": summarize(items), "items": items, "note": FRAMING_NOTE}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
