#!/usr/bin/env python3
"""Sort the changes in a unified diff into Skim, Look, and Stop piles.

Usage:
    git add -N . && git diff --no-color --src-prefix=a/ --dst-prefix=b/ HEAD | python3 focused_read.py --text
    python3 focused_read.py path/to.diff --text --task "Migrate reminders to notify"
    python3 focused_read.py path/to.diff --html out.html

Make the diff with the git diff flags shown above. If the script can't
read its input, it says why on stderr and exits with status 1. That
happens for empty input, a diff made without those flags, and a combined
merge diff.

Standard library only. See rules.json for the rules this script applies,
and SKILL.md for how an agent is expected to use the output. Everything
below "N files changed in M places." is deterministic: counting, grouping, and
text-matching against the diff. Nothing here guesses at intent.
"""
import sys

if sys.version_info < (3, 8):
    print("focused-read requires Python 3.8 or newer.", file=sys.stderr)
    sys.exit(1)

import argparse
import ast
import bisect
import copy
import html
import json
import os
import re
import stat
import string
import textwrap
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path


# ============================================================================
# READING THE DIFF
#
# Parses unified diff text into files and hunks. Sorts nothing.
# ============================================================================


PILE_ORDER = {"skim": 0, "look": 1, "stop": 2}


# Terminal color codes. git adds them to a diff when color is on.
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


# git diff flags that give the diff format this script reads.
PATCH_FLAGS = "--no-color --src-prefix=a/ --dst-prefix=b/"


class DiffError(Exception):
    """Raised when the diff can't be read. Its message is shown to the user as is."""


HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class Signal:
    pile: str
    reason: str
    rule: str
    # Every name the reason is about, uncapped (the reason text may say "and N more").
    names: list = field(default_factory=list)
    # What a matching rule found, so the reason can say what was matched rather
    # than what the code is for: {"name", "line", "where"}, where is "added" or
    # "removed" (a changed line; line counts on that side of the diff),
    # "enclosing" (the definition the change sits in), "definition" (a
    # definition the hunk adds) or "file" (the file's name; line is None).
    matched: list = field(default_factory=list)


@dataclass
class Hunk:
    header: str
    start_line: int
    end_line: int
    added: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    # Every body line in order, as (kind, text) with kind " ", "+" or "-".
    body: list = field(default_factory=list)
    # Indexes into body of lines inside a triple-quoted string (docstrings and other prose).
    prose: set = field(default_factory=set)
    # A Python file: # starts a comment and // is an operator.
    python: bool = False
    # The new file's lines, read from disk, when the file there matches every
    # new-side line of this hunk (see attach_new_files); else None.
    new_file: list = field(default=None, repr=False, compare=False)
    # Python only: (first line, last line, name) of each def and class in new_file.
    new_file_defs: list = field(default=None, repr=False, compare=False)
    _views: dict = field(default_factory=dict, repr=False, compare=False)

    def code_view(self, side):
        """The code on one side of the hunk: the old side ("-", unchanged and
        removed lines) or the new one ("+", unchanged and added lines).

        This is the one place that decides what is code. Returns (index into
        body, code) pairs in order, with docstrings, comment lines and
        comments inside lines left out. A /* ... */ block is followed across
        lines. Every rule that reads names or statements reads this.

        Example: [" /* note", " oldName */", "-x = 1"] on the old side -> [(2, "x = 1")].
        """
        if side not in self._views:
            self._views[side] = _code_lines(
                [(i, t) for i, (k, t) in enumerate(self.body) if k in (" ", side) and i not in self.prose], self.python
            )
        return self._views[side]

    def line_number(self, index):
        """The line number of body[index]: in the new file for an added or
        unchanged line, in the old file for a removed one.

        Example: in "@@ -10,3 +12,3 @@", body [" a", "-b", "+c"] -> 12, 11, 13.
        """
        m = HUNK_HEADER_RE.match(self.header)
        old, new = (int(m.group(1)), int(m.group(3))) if m else (self.start_line, self.start_line)
        for kind, _ in self.body[:index]:
            if kind in (" ", "-"):
                old += 1
            if kind in (" ", "+"):
                new += 1
        return old if self.body[index][0] == "-" else new

    def changed_lines(self):
        """Return the first and last line this hunk changes, leaving out git's context lines.

        If the hunk adds lines, returns ("new", first, last), counted in the new file.
        If it only removes lines, returns ("old", first, last), counted in the old file.
        If it changes no lines, returns None.

        Example: "@@ -10,5 +10,5 @@" with edits on lines 13 and 17 -> ("new", 13, 17).
        """
        m = HUNK_HEADER_RE.match(self.header)
        old, new = (int(m.group(1)), int(m.group(3))) if m else (self.start_line, self.start_line)
        first_added = last_added = first_removed = last_removed = None
        for kind, _ in self.body:
            if kind == "+":
                if first_added is None:
                    first_added = new
                last_added = new
            elif kind == "-":
                if first_removed is None:
                    first_removed = old
                last_removed = old
            if kind in (" ", "-"):
                old += 1
            if kind in (" ", "+"):
                new += 1
        if first_added is not None:
            return ("new", first_added, last_added)
        if first_removed is not None:
            return ("old", first_removed, last_removed)
        return None

    def changed_code(self):
        """(index into body, code) for every changed code line: the added lines,
        then the removed ones (see code_view)."""
        added = [(i, code) for i, code in self.code_view("+") if self.body[i][0] == "+"]
        removed = [(i, code) for i, code in self.code_view("-") if self.body[i][0] == "-"]
        return added + removed

    def match_at(self, name, index):
        """A Signal.matched entry for a name found on body[index]."""
        where = "removed" if self.body[index][0] == "-" else "added"
        return {"name": name, "line": self.line_number(index), "where": where}

    def side_code(self, side):
        """The code lines of one side, unchanged lines included (see code_view)."""
        return [code for _, code in self.code_view(side)]

    @property
    def added_code(self):
        """Added lines that are code (see code_view)."""
        return [code for i, code in self.code_view("+") if self.body[i][0] == "+"]

    @property
    def removed_code(self):
        """Removed lines that are code (see code_view)."""
        return [code for i, code in self.code_view("-") if self.body[i][0] == "-"]


@dataclass
class FileDiff:
    old_path: str
    new_path: str
    status: str = "modified"
    is_binary: bool = False
    hunks: list = field(default_factory=list)
    old_mode: str = None
    new_mode: str = None
    # True when the section has a mode, rename, copy, new file, deleted file or binary line.
    has_metadata: bool = False
    # True when the section has --- and +++ lines.
    has_text_header: bool = False

    @property
    def path(self):
        return self.new_path or self.old_path


# The escape letters git uses inside a quoted path, and the byte each one stands for.
GIT_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _unquote_git_path(text):
    """Turn a path that git put in quotes back into the real path.

    git quotes a path that has unusual characters in it, and writes those
    characters as backslash escapes. A path without quotes comes back as is.

    Example: '"caf\\303\\251.py"' -> 'café.py'.
    """
    if len(text) < 2 or not (text.startswith('"') and text.endswith('"')):
        return text
    inner, out, i = text[1:-1], bytearray(), 0
    while i < len(inner):
        ch = inner[i]
        octal = re.match(r"[0-7]{1,3}", inner[i + 1:]) if ch == "\\" else None
        if octal:
            out.append(int(octal.group(0), 8) & 0xFF)
            i += 1 + len(octal.group(0))
        elif ch == "\\" and i + 1 < len(inner) and inner[i + 1] in GIT_ESCAPES:
            out.append(GIT_ESCAPES[inner[i + 1]])
            i += 2
        else:
            out.extend(ch.encode("utf-8"))
            i += 1
    return out.decode("utf-8", errors="replace")


def _strip_prefix(path, prefix):
    """Remove prefix from the start of path. Returns None if path doesn't start with it."""
    return path[len(prefix):] if path.startswith(prefix) else None


def _parse_git_header(rest):
    """Get the old and new paths from a "diff --git" line.

    Takes the text after "diff --git " and returns (old, new) without the a/
    and b/ prefixes. Returns None if either path is missing its prefix.

    A path with " b/" in it is split correctly when both paths are the same.
    Otherwise the split is a guess, and the rename or ---/+++ lines that come
    next set the right paths.

    Example: "a/a b/b c.py b/a b/b c.py" -> ("a b/b c.py", "a b/b c.py").
    """
    if rest.startswith('"'):
        i = 1
        while i < len(rest) and rest[i] != '"':
            i += 2 if rest[i] == "\\" else 1
        if i >= len(rest) or rest[i + 1:i + 2] != " ":
            return None
        left, right = rest[:i + 1], rest[i + 2:]
    elif ' "' in rest:
        left, right = rest.split(' "', 1)
        right = '"' + right
    else:
        n = (len(rest) - 5) // 2
        if n > 0 and rest[:2] == "a/" and rest[2 + n:5 + n] == " b/" and rest[2:2 + n] == rest[5 + n:]:
            return rest[2:2 + n], rest[5 + n:]
        at = rest.find(" b/")
        if at < 0:
            return None
        left, right = rest[:at], rest[at + 1:]
    old, new = _strip_prefix(_unquote_git_path(left), "a/"), _strip_prefix(_unquote_git_path(right), "b/")
    return None if old is None or new is None else (old, new)


def _unsupported_section(line):
    """Build the error for a "diff --git" line this script can't read."""
    shown = line if len(line) <= 80 else line[:77] + "..."
    return DiffError(
        f'Can\'t read this diff line: "{shown}". Make the diff again with: git diff {PATCH_FLAGS}'
    )


def _check_sections(lines):
    """Check the whole input first, and raise DiffError if any file in it can't be read.

    That is the case for a combined merge diff ("diff --cc" or "diff --combined"),
    and for a "diff --git" line with color codes or without the a/ and b/
    prefixes. git writes those lines when diff.noprefix, diff.mnemonicPrefix
    or color is set.

    Example: ["diff --git app.py app.py"] raises DiffError.
    """
    for raw in lines:
        line = ANSI_RE.sub("", raw)
        if line.startswith("diff --cc ") or line.startswith("diff --combined "):
            raise DiffError(
                "Can't read a combined merge diff (diff --cc or diff --combined). "
                f"Diff against one parent instead, for example: git diff {PATCH_FLAGS} HEAD"
            )
        if line.startswith("diff --git ") and (raw != line or _parse_git_header(raw[len("diff --git "):]) is None):
            raise _unsupported_section(raw)


def _path_from_line(rest, prefix, line):
    """Get the path from a --- or +++ line, without its a/ or b/ prefix.

    Returns None for /dev/null, which git writes for the missing side of a new
    or deleted file. Raises DiffError if the prefix is missing.

    Example: ("a/a b/b c.py\t", "a/", ...) -> "a b/b c.py".
    """
    if rest.endswith("\t"):
        rest = rest[:-1]
    if rest == "/dev/null":
        return None
    path = _strip_prefix(_unquote_git_path(rest), prefix)
    if path is None:
        raise _unsupported_section(line)
    return path


def _split_patch_lines(text):
    """Split the diff into lines at newline characters only.

    str.splitlines() would also split at characters such as U+2028 and form
    feed, which can appear inside a changed line. If the diff has Windows line
    endings (CRLF), the CR is removed from the end of every line.

    Example: "+a\u2028b\n" -> ["+a\u2028b"].
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    first = next((l for l in lines if l.startswith("diff --git ")), "")
    if first.endswith("\r"):
        lines = [l[:-1] if l.endswith("\r") else l for l in lines]
    return lines


def _finish_file(f):
    """Check one file's part of the diff once it is read, and return the file.

    Raises DiffError if that part shows no change: no hunk, not binary, and no
    mode, rename, copy, new file or deleted file line. Also raises it if there
    are --- and +++ lines but no hunk after them, which means the diff was cut
    short.
    """
    if f.hunks or f.is_binary:
        return f
    if f.has_text_header or not f.has_metadata:
        raise DiffError(
            f"The diff for {f.path} shows no change. It may be cut short. "
            f"Make the diff again with: git diff {PATCH_FLAGS}"
        )
    return f


def parse_diff(text):
    """Read a git diff into a list of files, each with its hunks.

    Make the diff with PATCH_FLAGS. Text before the first "diff --git" line is
    skipped. Raises DiffError for anything it can't read, so no file is
    dropped without a message.

    Example: "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n" -> one file, one hunk.
    """
    lines = _split_patch_lines(text)
    _check_sections(lines)
    files = []
    current = None
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line.startswith("diff --git "):
            if current:
                files.append(_finish_file(current))
            old, new = _parse_git_header(line[len("diff --git "):])
            current = FileDiff(old_path=old, new_path=new)
            i += 1
            continue
        if current is None:
            i += 1
            continue
        if line.startswith("new file mode"):
            current.status = "added"
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("deleted file mode"):
            current.status = "deleted"
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("old mode "):
            current.old_mode = line[len("old mode "):].strip()
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("new mode "):
            current.new_mode = line[len("new mode "):].strip()
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("rename from "):
            current.old_path = _unquote_git_path(line[len("rename from "):])
            current.status = "renamed"
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("copy from "):
            current.old_path = _unquote_git_path(line[len("copy from "):])
            current.status = "copied"
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("copy to "):
            current.new_path = _unquote_git_path(line[len("copy to "):])
            current.status = "copied"
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("rename to "):
            current.new_path = _unquote_git_path(line[len("rename to "):])
            current.status = "renamed"
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("similarity index") or line.startswith("index "):
            i += 1
            continue
        if line.startswith("Binary files") or line.startswith("GIT binary patch"):
            current.is_binary = True
            current.has_metadata = True
            i += 1
            continue
        if line.startswith("--- "):
            old = _path_from_line(line[4:], "a/", line)
            current.old_path = old if old is not None else current.old_path
            current.has_text_header = True
            i += 1
            continue
        if line.startswith("+++ "):
            new = _path_from_line(line[4:], "b/", line)
            current.new_path = new if new is not None else current.new_path
            current.has_text_header = True
            i += 1
            continue
        hm = HUNK_HEADER_RE.match(line)
        if hm:
            new_start = int(hm.group(3))
            new_count = int(hm.group(4)) if hm.group(4) is not None else 1
            i += 1
            added, removed, body = [], [], []
            while i < n and not lines[i].startswith("@@") and not lines[i].startswith("diff "):
                bline = lines[i]
                if bline.startswith("+"):
                    added.append(bline[1:])
                    body.append(("+", bline[1:]))
                elif bline.startswith("-"):
                    removed.append(bline[1:])
                    body.append(("-", bline[1:]))
                elif bline.startswith(" "):
                    body.append((" ", bline[1:]))
                i += 1
            if not added and not removed:
                raise DiffError(
                    f'The change at "{line[:80]}" in {current.path} has no added or removed lines. '
                    f"The diff may be cut short. Make it again with: git diff {PATCH_FLAGS}"
                )
            end_line = new_start + max(new_count - 1, 0)
            python = bool(PYTHON_FILE_RE.search(current.path))
            current.hunks.append(
                Hunk(
                    header=line, start_line=new_start, end_line=end_line, added=added, removed=removed, body=body,
                    prose=_prose_lines(body) if python else set(), python=python,
                )
            )
            continue
        if line.startswith("@@"):
            raise DiffError(
                f'Can\'t read the line "{line[:80]}" in {current.path}. '
                f"Make the diff again with: git diff {PATCH_FLAGS}"
            )
        i += 1
    if current:
        files.append(_finish_file(current))
    return files


TRIPLE_QUOTE_RE = re.compile(r'"""|\'\'\'')


# A line that is surely code: a keyword start, an assignment or comparison, or a method call.
STRONG_CODE_RE = re.compile(
    r"^(def|class|async|await|return|if|elif|else|for|while|try|except|finally|with|import|from|raise|yield"
    r"|assert|del|pass|break|continue|global|nonlocal|lambda|@)\b"
    r"|\s=\s|\s[=!]=\s|\w\.\w+\("
)


# A line that reads as code: surely code, or ending in punctuation code ends with.
CODE_SHAPE_RE = re.compile(STRONG_CODE_RE.pattern + r"|[:,(\[{})\];]$")


PROSE_WORDS_RE = re.compile(r"[A-Za-z][a-z']+")


PYTHON_FILE_RE = re.compile(r"\.pyi?$")


def _looks_like_prose(text):
    s = text.strip()
    return len(PROSE_WORDS_RE.findall(s)) >= 3 and not CODE_SHAPE_RE.search(s)


def _prose_for_side(body, side, inside):
    prose = set()
    for i, (kind, text) in enumerate(body):
        if kind not in (" ", side):
            continue
        quotes = len(TRIPLE_QUOTE_RE.findall(text))
        opens_bare = re.match(r'^\s*[rRbBuUfF]?("""|\'\'\')', text) is not None
        if inside or (quotes and opens_bare):
            prose.add(i)
        if quotes % 2:
            inside = not inside
    return prose


def _starts_inside_string(body, side):
    """True or False when the side's first triple quote is known to open or
    close a string; None when it can't tell.

    The line before it settles it first: a def line or an open bracket means
    the quote opens a string, prose means it closes one. Otherwise the quote's
    own line does: text after the quote and none before it (a docstring's
    first line) opens a string; text before it and nothing but a closing
    bracket after (a docstring's last line, or Doc(...)'s) closes one.

    Example: a side whose first quoted line is a triple quote followed by
    "Read the items." starts outside a string.
    """
    lines = [text for kind, text in body if kind in (" ", side) and text.strip()]
    prev = None
    for n, text in enumerate(lines):
        m = TRIPLE_QUOTE_RE.search(text)
        if m:
            if prev is not None:
                p = prev.strip()
                if re.search(r"[:(,=\[]$", p) or re.match(r"(def|class|async)\b", p):
                    return False
                if _looks_like_prose(p):
                    return True
            before, after = _around_quote(text, m)
            closes = re.fullmatch(r"[)\]},;]*", after) is not None
            if re.search(r"([:(,=\[]|\breturn)$", before) or (not before and not closes):
                return False
            if (before or after) and closes and len(TRIPLE_QUOTE_RE.findall(text)) == 1:
                return True
            if not before and not after:
                return _bare_quote_closes(lines[n + 1:])
            return None
        prev = text
    return None


def _around_quote(text, m):
    """The text before a triple quote (a string prefix such as r or f left out) and after it."""
    return re.sub(r"^\s*[rRbBuUfF]?$", "", text[: m.start()]).strip(), text[m.end():].strip()


def _bare_quote_closes(rest):
    """For a line that is only a triple quote: whether it closes a string,
    judged by the next triple quote on the same side. A def or class line in
    between, or a next quote that plainly opens a string (x = followed by a
    triple quote), means this one closed a string. Otherwise the next quote
    closes what this one opened. None when no other quote is in sight.
    """
    for text in rest:
        if re.match(r"\s*(async\s+)?(def|class)\b", text):
            return True
        m = TRIPLE_QUOTE_RE.search(text)
        if m:
            before, _ = _around_quote(text, m)
            return bool(re.search(r"([:(,=\[]|\breturn)$", before))
    return None


def _prose_lines(body):
    """Python only: indexes of body lines inside a triple-quoted string (a docstring, or a Doc(\"\"\"...\"\"\") text).

    The old side (context and removed lines) and the new side (context and
    added lines) are walked separately. A line that opens a string with
    nothing before the quotes is prose; so is every line until the string
    closes. A hunk can start in the middle of a long docstring, so each side
    is read both ways (starting outside a string, and inside one) and the
    reading that puts fewer prose-looking lines in code, and fewer
    code-looking lines in prose, wins. A tie reads it as starting outside.
    With no triple quote on the side at all, it is read as inside a string
    only when none of its lines is surely code (STRONG_CODE_RE): misreading
    code as prose would hide it.
    When the line before the first triple quote settles it (a def line or an
    open bracket before an opening quote; prose before a closing one), that
    wins instead: docstrings often hold code samples, which the count would
    misread.
    """
    if not any(TRIPLE_QUOTE_RE.search(t) for _, t in body) and not any(_looks_like_prose(t) for _, t in body):
        return set()
    prose = set()
    for side in ("-", "+"):
        known = _starts_inside_string(body, side)
        if known is not None:
            prose |= _prose_for_side(body, side, known)
            continue
        quoted = any(kind in (" ", side) and TRIPLE_QUOTE_RE.search(text) for kind, text in body)
        best = None
        for inside in (False, True):
            marked = _prose_for_side(body, side, inside)
            if inside and not quoted and any(
                i in marked and STRONG_CODE_RE.search(t.strip()) for i, (k, t) in enumerate(body) if k in (" ", side)
            ):
                # No quote in sight: the side is docstring text only if no line of it looks like code.
                continue
            cost = 0
            for i, (kind, text) in enumerate(body):
                if kind not in (" ", side) or not text.strip() or _is_comment_line(text):
                    continue
                if i in marked and CODE_SHAPE_RE.search(text.strip()) and not TRIPLE_QUOTE_RE.search(text):
                    cost += 1
                elif i not in marked and _looks_like_prose(text):
                    cost += 1
            if best is None or cost < best[0]:
                best = (cost, marked)
        prose |= best[1]
    return prose


def load_rules(path=None):
    """Read rules.json. Its sections each hold a list of named rules.

    Returns {"by_name": every rule by name, "test_path_re": the tests.path
    pattern, compiled, "path_rules": the rules that match a file path, "content_rules": the rules that match changed lines}. Both
    lists follow the file's precedence list.
    """
    if path is None:
        path = Path(__file__).parent / "rules.json"
    raw = json.loads(Path(path).read_text())
    by_name = {}
    sections = {}
    for key, section in raw.items():
        if isinstance(section, dict) and "rules" in section:
            sections[key] = section
            for r in section["rules"]:
                by_name[r["name"]] = r
    ordered = [by_name[name] for name in raw["precedence"]]
    return {
        "by_name": by_name,
        # Compiled once here. Every check for a test file uses this pattern.
        "test_path_re": re.compile(by_name["tests"]["path"]),
        "sections": sections,
        "path_rules": [r for r in ordered if "path" in r],
        "content_rules": [r for r in ordered if "content" in r],
    }


def rule(rules, name):
    """One rule's settings from rules.json, by name."""
    return rules["by_name"][name]


# Outcomes added after people already had their own rules files. A rules
# file without one of these uses the pile and reason below. A rules file
# that sets one keeps its own.
DEFAULT_OUTCOMES = {
    "test_data": {
        "new_test_data": ("look", "New test case."),
    },
    "tests": {
        "new_assertion": ("look", "New assertions added."),
        "new_test_file": ("look", "New file in tests."),
    },
}


def outcome(rules, rule_name, result, names=None, matched=None):
    """A Signal for one of a rule's outcomes in rules.json, with its pile and
    reason. With matched, the reason says what was matched (see matched_reason)."""
    outcomes = rule(rules, rule_name)["outcomes"]
    # An older rules file may not have this outcome. Use the default then.
    pile, reason = outcomes[result] if result in outcomes else DEFAULT_OUTCOMES[rule_name][result]
    return Signal(pile, matched_reason(reason, matched), result, list(names or []), list(matched or []))


# How many matches a reason lists before it says "and N more".
MATCHES_PER_REASON = 3


def _describe_match(m):
    """One match in the code as words: "`accessToken` on line 42"."""
    if m["where"] == "removed":
        return f"`{m['name']}` on removed line {m['line']}"
    if m["where"] == "enclosing":
        return f"`{m['name']}`, the definition the change is in"
    return f"`{m['name']}` on line {m['line']}"


# Matches found in the code itself; the others are names of a new definition or of the file.
CODE_MATCHES = ("added", "removed", "enclosing")


def matched_reason(label, matched):
    """A rule's label followed by what it matched, or the label alone when
    there is no match to name. Says where the text was found, never what the
    code does with it. Matches in the code come first, then the names of new
    definitions and of the file that also matched. A name that is both (a new
    definition whose own name is the match) is said once, as a definition.

    Example: ("Uses credential names.", [accessToken on line 42])
    -> "Uses credential names: matched `accessToken` on line 42."
    """
    matched = matched or []
    definitions = [m for m in matched if m["where"] == "definition"]
    files = [m for m in matched if m["where"] == "file"]
    named = {(m["name"], m["line"]) for m in definitions}
    in_code = [m for m in matched if m["where"] in CODE_MATCHES and (m["name"], m["line"]) not in named]
    parts = []
    if in_code:
        parts.append(_join_names([_describe_match(m) for m in in_code], limit=MATCHES_PER_REASON))
    if definitions:
        noun = "new definition" if len(definitions) == 1 else "new definitions"
        listed = _join_names([f"`{m['name']}` on line {m['line']}" for m in definitions], limit=MATCHES_PER_REASON)
        parts.append(f"{noun} {listed}")
    if files:
        parts.append(f"file name `{files[0]['name']}`")
    if not parts:
        return label
    return f"{label.rstrip('.')}: matched {'; '.join(parts)}."


# ============================================================================
# SHARED HELPERS
#
# What every rule below needs: which lines are code, comments or imports, the
# words in a name, and what kind of file a path is (code, test, docs or example).
# ============================================================================


COMMENT_LINE_RE = re.compile(r"^(//|/\*|\*|\*/|#(?!\s*(include|define|if|ifdef|ifndef|else|elif|endif|pragma|import)\b)|<!--|-->)")


# Comments that tools act on. A hunk that touches one is not comment-only.
DIRECTIVE_COMMENT_RE = re.compile(
    r"eslint|@ts-|tslint|prettier-ignore|istanbul|c8 ignore|noqa|type:\s*ignore|pylint|pyright|mypy"
    r"|nolint|rubocop|go:|#!|-\*-|@flow|@jsx|biome-ignore",
    re.IGNORECASE,
)


def _is_comment_line(line):
    return bool(COMMENT_LINE_RE.match(line.strip()))


def _is_plain_comment_line(line):
    return _is_comment_line(line) and not DIRECTIVE_COMMENT_RE.search(line)


IMPORT_LINE_RES = [
    re.compile(r"^import\s+[\w.*]+(\s+as\s+\w+)?$"),
    re.compile(r"^from\s+[\w.]+\s+import\s+.+$"),
    re.compile(r"^import\s+.+\s+from\s+['\"].+['\"];?$"),
    re.compile(r"^import\s*\{[^}]*\}\s*from\s*['\"].+['\"];?$"),
    re.compile(r"^const\s+.+=\s*require\(['\"].+['\"]\);?$"),
    re.compile(r"^import\s+['\"].+['\"];?$"),
]


def _is_import_line(line):
    s = line.strip()
    if not s:
        return True
    return any(pat.match(s) for pat in IMPORT_LINE_RES)


def _strip_comments(line, python=False, in_block=False):
    """The line without its comments, and whether a /* block is still open at its end.

    In Python a comment is # to the end of the line; // is floor division.
    Elsewhere it is a /* ... */ block, which may have opened on an earlier
    line (in_block), and a trailing // or whitespace-# comment. Comment
    markers inside strings are text.

    Example: "retry(req); /* why" -> ("retry(req); ", True).
    """
    if in_block:
        end = line.find("*/")
        if end < 0:
            return "", True
        line = " " * (end + 2) + line[end + 2:]
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'`":
            quote = c
        elif python:
            if c == "#":
                return line[:i], False
        elif line.startswith("/*", i):
            end = line.find("*/", i + 2)
            if end < 0:
                return line[:i], True
            line = line[:i] + " " + line[end + 2:]
            continue
        elif line.startswith("//", i) or (c == "#" and (i == 0 or line[i - 1].isspace())):
            return line[:i], False
        i += 1
    return line, False


def _string_spans(text):
    """Find the string literals in text, which is lines of code joined with
    newlines. Return (start, end) for each: start is just after the opening
    quote, end is at the closing quote, or at the end of the text if the
    string never closes. A string in ' or " ends at the end of its line. A
    string in backticks or triple quotes can run over several lines.

    Example: 'run("DELETE FROM t")' -> [(5, 18)].
    """
    spans = []
    i = 0
    while i < len(text):
        c = text[i]
        if c in "\"'`":
            quote = c * 3 if text.startswith(c * 3, i) else c
            multiline = len(quote) == 3 or c == "`"
            start = i + len(quote)
            end = start
            while end < len(text) and not text.startswith(quote, end) and (multiline or text[end] != "\n"):
                end += 2 if text[end] == "\\" else 1
            end = min(end, len(text))
            spans.append((start, end))
            i = end + (len(quote) if text.startswith(quote, end) else 0)
        else:
            i += 1
    return spans


def _blank_strings(text):
    """Return text with the inside of every string literal replaced by
    spaces, so a pattern matched against it only sees code. Newlines stay,
    so positions and line numbers are the same as in text."""
    out = list(text)
    for start, end in _string_spans(text):
        for i in range(start, end):
            if out[i] != "\n":
                out[i] = " "
    return "".join(out)


def _statement_starts(text):
    """List the positions in text where SQL inside code can start: the start
    of each line that is not inside a string, and just after each string's
    opening quote. text is lines of code joined with newlines.

    A semicolon or quote in the middle of a sentence is not a start. Neither
    is the second line of a string that runs over several lines."""
    spans = _string_spans(text)
    # The strings come in order and don't overlap, so only the last one that
    # starts at or before i can contain i.
    span_starts = [start for start, _ in spans]

    def inside(i):
        k = bisect.bisect_right(span_starts, i) - 1
        return k >= 0 and i < spans[k][1]

    lines = [0] + [i + 1 for i, c in enumerate(text) if c == "\n" and not inside(i + 1)]
    return sorted(set(lines + [start for start, _ in spans]))


def _code_lines(numbered, python=False):
    """(index, line) pairs that are code, comments stripped (see _strip_comments).
    Blank lines and plain comment lines are left out; a comment a tool acts on
    (eslint-disable, noqa) is kept as it is."""
    out = []
    in_block = False
    for i, l in numbered:
        if not in_block and _is_comment_line(l) and not l.strip().startswith("/*"):
            if not _is_plain_comment_line(l):
                out.append((i, l.strip()))
            continue
        code, in_block = _strip_comments(l, python, in_block)
        if not code.strip() and not in_block and _is_comment_line(l) and not _is_plain_comment_line(l):
            out.append((i, l.strip()))
        elif code.strip():
            out.append((i, code.strip()))
    return out


CODE_FILE_RE = re.compile(r"\.(py|js|jsx|mjs|cjs|ts|tsx|go|rb|java|kt|cs|php|rs|swift)$")


def _is_test_path(path, rules):
    """True when path is a test file, by the tests.path pattern in rules.

    With the default rules, a test file is in a tests/, test/, __tests__/ or
    spec/ folder, or is named like test_x, x_test, x-test, x.test, x.spec, xTest
    or xSpec. A name that starts with test- or spec-, such as spec-parser.ts or
    test-mode.ts, is product code.
    """
    return bool(rules["test_path_re"].search(path))


# Documentation and example code: docs/, docs_src/, examples/, samples/.
EXAMPLE_PATH_RE = re.compile(r"(^|/)(docs?|docs_src|documentation|examples?|samples?)/")


def _is_example_path(path):
    return bool(EXAMPLE_PATH_RE.search(path))


def _is_docs_path(path, rules):
    """Return True for a documentation file: one the docs rule's path
    matches (.md, .mdx, .rst, .adoc, and .txt under docs/ or named like
    README or CHANGELOG). Return False if there is no docs rule. A file
    is not docs just because it sits in an examples/ folder, so a .sql file
    there still counts as SQL.
    """
    docs = rules["by_name"].get("docs")
    return bool(docs and re.search(docs["path"], path))


def _is_test_data_path(path, rules):
    """True for test data: a fixture, expected output or sample diff in a
    test or eval folder, by the test_data rule's path in rules. False when
    the rules have no test_data rule.

    Example: evals/cases/03-x/change.diff and tests/fixtures/user.json are
    test data; tests/test_user.py and tests/schema.sql are not.
    """
    r = rules["by_name"].get("test_data")
    return bool(r and re.search(r["path"], path))


def _is_product_code(path, rules):
    """Code that ships: a code file that is not a test, a doc or an example."""
    return bool(CODE_FILE_RE.search(path)) and not _is_test_path(path, rules) and not _is_example_path(path)


def _is_code_not_example(path):
    """A code file outside docs and examples. Tests count."""
    return bool(CODE_FILE_RE.search(path)) and not _is_example_path(path)


def _name_words(name):
    """Lowercase words in a camelCase, PascalCase, snake_case or kebab-case name."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", spaced)
    return [w.lower() for w in re.split(r"[^A-Za-z0-9]+", spaced) if w]


def _words_match(words, cfg_words, cfg_pairs, adjacent=False):
    """True when the words hold one of cfg_words, or a word from each list of a pair.

    With adjacent, the pair's words must come next to each other in that
    order: accessToken and signIn match, tokenId and inLog don't.
    """
    ws = set(words)
    if ws.intersection(cfg_words):
        return True
    if adjacent:
        return any(a in first and b in second for a, b in zip(words, words[1:]) for first, second in cfg_pairs)
    return any(ws.intersection(a) and ws.intersection(b) for a, b in cfg_pairs)


IDENT_RE = re.compile(r"[A-Za-z_$][\w$]*")




TOKEN_RE = re.compile(r"[A-Za-z_$][\w$]*|\d+(?:\.\d+)?|\S")


STRING_RE = re.compile(r"\"(?:[^\"\\\\]|\\\\.)*\"|'(?:[^'\\\\]|\\\\.)*'|`[^`]*`")


KEYWORDS = frozenset(
    """
    abstract and as async await break case catch class const continue def default del do elif else enum
    except export extends false False finally for from func function if implements import in instanceof
    interface is lambda let new nil None not null of or pass private protected public raise readonly
    return self static super switch this throw true True try type typeof undefined var void while with
    yield
    """.split()
)


JSX_ATTR_RE = re.compile(r"(?<=\s)[\w$-]+=(?=[{\"'])")


def _identifiers(lines):
    seen = {}  # a dict keeps first-seen order and checks membership in constant time
    for line in lines:
        # Strings and JSX attribute names (enabled={...}, id="...") are not names the code uses.
        for ident in IDENT_RE.findall(JSX_ATTR_RE.sub("", STRING_RE.sub('""', line))):
            if ident not in KEYWORDS:
                seen[ident] = None
    return list(seen)


def _identifier_changes(removed, added):
    """The names the new code starts using and stops using, each side scanned once.

    Example: removed ["x(a, b)"], added ["x(a, c)"] -> (["c"], ["b"]).
    """
    added_names = _identifiers(added)
    removed_names = _identifiers(removed)
    added_set = set(added_names)
    removed_set = set(removed_names)
    starts = [i for i in added_names if i not in removed_set]
    stops = [i for i in removed_names if i not in added_set]
    return starts, stops


# A string literal's text that is one word or key, no spaces: "Authorization", "set-cookie".
ONE_WORD_STRING_RE = re.compile(r"^[\w$.:/-]+$")


# Where the code uses a string as a key: headers["k"], {"k": v}, or the first
# argument of a lookup such as get("k"), set("k", v), setHeader("k", v).
KEY_BEFORE_RE = re.compile(r"\[\s*$|(?:^|[^\w$])(\w*(?:get|set|has|delete|remove|append|header|headers|cookie|cookies)\w*)\s*\(\s*$", re.I)
KEY_AFTER_RE = re.compile(r"^\s*(?:\]|:(?!:))")


def _line_names(line):
    """The names a code line uses: its identifiers, and the text of a string
    the code uses as a key (a subscript, a mapping key, or the first argument
    of a get, set or header call) when it is one word. Ignores every other
    string, so log("login") and log("token expired") give only log.

    Example: headers["Authorization"] = log("login") -> headers, Authorization, log.
    """
    names = []
    for m in STRING_RE.finditer(line):
        text = m.group(0)[1:-1].strip()
        keyed = KEY_BEFORE_RE.search(line[: m.start()]) or KEY_AFTER_RE.match(line[m.end():])
        if keyed and ONE_WORD_STRING_RE.match(text):
            names.extend(IDENT_RE.findall(text))
    names.extend(IDENT_RE.findall(STRING_RE.sub('""', line)))
    return names


# A line that starts a named definition. Used to say which function or class
# a hunk changes. Top-level const/let/var only (no indent), so a local
# variable inside a function is not mistaken for the thing being changed.
DEFINITION_RES = [
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)"),
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(\w+)"),
    re.compile(r"^(?:export\s+)?(?:const|let|var)\s+(\w+)\s*[:=]"),
    re.compile(r"^\s*(?:async\s+)?def\s+(\w+)"),
    re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)"),
    re.compile(r"^type\s+(\w+)\s+(?:struct|interface)\b"),
    # Rust: fn, struct, enum, trait and impl blocks.
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(\w+)"),
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+(\w+)"),
    re.compile(r"^impl\b(?:<[^>]*>)?\s+(?:[\w:]+(?:<[^>]*>)?\s+for\s+)?(\w+)"),
]


def _definition_name(line):
    for pat in DEFINITION_RES:
        m = pat.match(line)
        if m:
            return m.group(1)
    return None


def enclosing_definition(hunk):
    """The function or class the hunk's first code change sits in, or None.

    Walks the hunk in order and remembers the last definition line it passed.
    When the hunk shows none before the change, falls back to the function
    name git puts after the @@ header, except in Python: there git often picks
    a code sample from a docstring above the hunk, and drops its indent, so
    the header cannot be told from a real definition. In Python, when the
    file on disk matches the hunk, its parsed definitions decide instead,
    before any def line the hunk shows (see _file_definition), and a change
    no definition in the file holds has no enclosing definition. Comment,
    blank and docstring lines are skipped when looking for the first change.

    Example: a hunk whose context shows "def total(items):" above the change -> total.
    """
    last = None
    for i, (kind, text) in enumerate(hunk.body):
        name = None if i in hunk.prose else _definition_name(text)
        if kind == " ":
            last = name or last
            continue
        if not text.strip() or _is_comment_line(text) or i in hunk.prose:
            continue
        if name:
            return name
        # A def line shown above the change may belong to a function that
        # ended before it; the file's own definitions say for sure, and
        # None from them means the change is at the top level.
        if hunk.new_file_defs:
            return _file_definition(hunk, i)
        return last or _header_definition(hunk, i)
    return None


def _header_definition(hunk, index=None):
    """The definition named after the hunk's @@ header, or None (see enclosing_definition).

    In Python the header is not used. The enclosing def or class is read
    from the new file on disk instead, when the hunk matches it (see
    _file_definition); otherwise None.
    """
    if hunk.python:
        return _file_definition(hunk, index)
    return _definition_name(hunk.header.split("@@", 2)[-1].strip())


def _file_definition(hunk, index):
    """Python only: the innermost def or class that holds body[index], from
    the definitions Python's own parser found in the new file (see
    attach_new_files), or None when the file was not read, did not parse or
    no definition holds the line.

    Example: "    return token" at line 40, with "def refresh(self):" at
    line 31 above it in the file and its body running past line 40 -> refresh.
    """
    defs = hunk.new_file_defs
    if not defs or index is None:
        return None
    m = HUNK_HEADER_RE.match(hunk.header)
    if not m:
        return None
    body = hunk.body
    if body[index][0] == "-":
        # A removed line has no line in the new file. When the same run of
        # changes adds lines, it was replaced: take the first added line.
        end = index
        while end < len(body) and body[end][0] != " ":
            end += 1
        index = next((k for k in range(index, end) if body[k][0] == "+"), index)
    # Where body[index] sits in the new file. "+N,0" (nothing on the new
    # side) means after line N, so the next new line is N + 1.
    first = int(m.group(3)) + (0 if m.group(4) != "0" else 1)
    line_no = first + sum(1 for k, _ in body[:index] if k in (" ", "+"))
    if body[index][0] == "+":
        wanted = [line_no]
    else:
        # Only removed: the lines sat between new lines line_no - 1 and
        # line_no, so the definition must hold both (one, at the end of the file).
        wanted = [line_no - 1] + ([line_no] if line_no <= len(hunk.new_file or []) else [])
    holding = [(start, name) for start, end, name in defs if all(start <= n <= end for n in wanted)]
    return max(holding)[1] if holding else None


# Definitions other than functions, classes and types that a change can
# name: names given a value at the top level (Python and shell constants, Go
# const and var).
MORE_DEFINITION_RES = [
    re.compile(r"^(?:const|var)\s+(\w+)\b"),
    re.compile(r"^([A-Za-z_]\w*)\s*(?::\s*[^=]+)?=(?!=)"),
]


# A Go const ( or var ( list: each name in it is a top-level name.
GO_NAME_LIST_RE = re.compile(r"^(?:const|var)\s*\($")
GO_LISTED_NAME_RE = re.compile(r"^\s+([A-Za-z_]\w*)\b[^=]*=(?!=)")


def _changed_definitions(hunk):
    """The definitions on the hunk's changed code lines, as (name, state,
    index into body of its first line) in order: functions, classes, types
    and top-level names. state is "added" for a name only the new side
    defines, "removed" for one only the old side defines, else "changed".

    Example: "+class OrderEvent(db.Model):" -> [("OrderEvent", "added", 4)].
    """
    header = hunk.header.split("@@", 2)[-1].strip()
    in_list = bool(GO_NAME_LIST_RE.match(header))
    sides = {}
    order = []
    for i, line in hunk.changed_code():
        if _is_import_line(line):
            continue
        # Read the line as written: a top-level name starts at column 0.
        raw = hunk.body[i][1]
        name = _definition_name(raw)
        if not name:
            m = next((p.match(raw) for p in MORE_DEFINITION_RES if p.match(raw)), None)
            if not m and in_list:
                m = GO_LISTED_NAME_RE.match(raw)
            name = m.group(1) if m else None
        if not name or name in KEYWORDS:
            continue
        if name not in sides:
            order.append((name, i))
        sides.setdefault(name, set()).add(hunk.body[i][0])
    states = {frozenset("+"): "added", frozenset("-"): "removed"}
    return [(n, states.get(frozenset(sides[n]), "changed"), i) for n, i in order]


def _join_names(names, limit=4):
    if len(names) > limit:
        names = names[:limit] + [f"{len(names) - limit} more"]
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def classify_file_path(path, rules):
    """The first path rule in rules.json (in precedence order) that matches the
    file's path, as a Signal, or None. A rule with "skip_tests_under" does
    not apply to a test file in a folder that pattern matches: a test under
    build/ is a test, not build output.

    Example: .github/workflows/ci.yml matches ci_config (Stop).
    """
    for r in rules["path_rules"]:
        if r.get("skip_tests_under") and re.search(r["skip_tests_under"], path) and _is_test_path(path, rules):
            continue
        if re.search(r["path"], path):
            return Signal(r["pile"], r["reason"], r["name"])
    return None


def _statements_at_starts(pattern, text):
    """Find the SQL pattern where a statement can start (see
    _statement_starts), after any spaces or line breaks. So "DELETE" and
    "FROM" can be on separate lines of one string. The same words in the
    middle of a sentence don't match. Each match starts at the first
    keyword. text is lines of code joined with newlines.

    Example: 'run("DELETE FROM t")' matches; '"clean up; delete from a cart"' does not.
    """
    lead = re.compile(r"\s*(?P<stmt>" + pattern + ")", re.IGNORECASE)
    keyword = re.compile(pattern, re.IGNORECASE)
    found = []
    for start in _statement_starts(text):
        m = lead.match(text, start)
        if m:
            found.append(keyword.match(text, m.start("stmt")))
    return found


def classify_hunk_content(hunk, rules, path=""):
    """A Signal for every content rule in rules.json whose pattern matches the
    hunk's changed code (target: added, removed or both; see Hunk.code_view),
    so a pattern in a comment or docstring does not count. The reason names
    the text the pattern matched and its line.

    A rule can also have these keys. A rule without them works as before.
    - "skip_docs": true skips the rule in documentation files (.md, .rst,
      .txt).
    - "outside_strings": true ignores text inside strings when matching
      "content", so a sentence in a string doesn't count.
    - "statement" is an SQL pattern that must start a line or a string
      (see _statements_at_starts).
    - "path_content" is a list of {"path", "content"} pairs. For a file
      whose path matches, that pattern is tried too. The earliest match
      wins.
    - "skip_test_strings": true treats text inside strings in a test file
      as test input: "statement" is not matched there, and "path_content"
      is matched with strings blanked out (SQL quoted inside a test .sql
      file).
    An "added" rule with "outside_strings" or "statement" reads the unchanged
    lines too, to see where strings open and close. It still only reports a
    match that touches an added line.

    Example: an added "except:" on line 9 matches broad_except (Look):
    "A broad exception handler was added: matched `except:` on line 9."
    """
    signals = []
    changed = hunk.changed_code()
    kinds = {"added": "+", "removed": "-", "both": "+-"}
    in_docs = _is_docs_path(path, rules)
    in_test = bool(path) and _is_test_path(path, rules)
    for r in rules["content_rules"]:
        if r.get("skip_docs") and in_docs:
            continue
        target = r.get("target", "added")
        if target == "added" and (r.get("statement") or r.get("outside_strings")):
            # Read the unchanged lines too, in case a string opens on one.
            # A match must still touch an added line.
            lines = hunk.code_view("+")
        else:
            lines = [(i, code) for i, code in changed if hunk.body[i][0] in kinds[target]]
        text = "\n".join(code for _, code in lines)
        # With "outside_strings", match against the code with strings blanked out.
        code_text = _blank_strings(text) if r.get("outside_strings") else text
        test_strings = in_test and r.get("skip_test_strings")
        path_text = _blank_strings(text) if test_strings else text
        found = [m for m in re.finditer(r["content"], code_text, re.MULTILINE)]
        for e in r.get("path_content", []):
            if re.search(e["path"], path):
                found += re.finditer(e["content"], path_text, re.MULTILINE)
        if r.get("statement") and not test_strings:
            found += _statements_at_starts(r["statement"], text)
        hits = [(m, _touched_lines(hunk, lines, text, m, kinds[target])) for m in found]
        hits = [(m, touched) for m, touched in hits if touched]
        if hits:
            m, touched = min(hits, key=lambda h: h[0].start())
            matched = [hunk.match_at(" ".join(text[m.start():m.end()].split()), touched[0])]
            signals.append(Signal(r["pile"], matched_reason(r["reason"], matched), r["name"], [], matched))
    return signals


def _touched_lines(hunk, lines, text, m, kinds):
    """Return the body index of each line the match covers whose kind ("+"
    or "-") is in kinds. text is the code of lines, joined with newlines.

    Example: a match across an unchanged "DELETE" and an added "FROM users"
    -> the index of the added line.
    """
    first = text.count("\n", 0, m.start())
    last = text.count("\n", 0, max(m.end() - 1, m.start()))
    return [lines[k][0] for k in range(first, last + 1) if hunk.body[lines[k][0]][0] in kinds]


# ============================================================================
# SECRETS AND CREDENTIALS -> Stop
#
# A credential in a diff is leaked as soon as it is pushed. A value that is
# plainly a test value goes to Look instead.
# ============================================================================


# A value that stands for another value rather than being one: ${VAR}, $VAR, $(command), {{ var }},
# <your-key>, %(var)s.
SECRET_REFERENCE_RE = re.compile(r"^(\$[{(]?\w|\$\(|\{\{|<|%\(|process\.env|os\.environ)")


# The whole quoted literal, and it must be the whole value: "abc".trim() or "abc" + x is not a literal.
SECRET_QUOTED_VALUE = (
    r"""["']?\s*[:=]\s*(?P<quote>["'`])(?P<value>(?:\\.|(?!(?P=quote))[^\\])*)(?P=quote)"""
    r"""(?=\s*(?:[,;)}\]]|$|#|//|/\*))"""
)


SHELL_FILE_RE = re.compile(r"(?i)\.(sh|bash|zsh)$|(^|/)\.env(\..+)?$|\.env$")


SECRET_UNQUOTED_VALUE = r"""["']?\s*[:=]\s*(?P<value>[^\s"'`#,;]+)"""


PREFIX_BOUNDARY = r"(?<![A-Za-z0-9_\-])"


def _is_fake_value(value, cfg):
    """A value holding a fake marker, or far shorter than a real key with its prefix."""
    low = value.lower()
    if any(marker in low for marker in cfg["fake_markers"]):
        return True
    for prefix in cfg["known_prefixes"]:
        m = re.match(prefix["pattern"], value)
        if m and len(m.group(0)) < prefix["real_min_length"]:
            return True
    return False


# A value made of words, with numbers or versions between them:
# "old-access", "fake token", "test_key_2", "old-fixture-v20261220".
WORDY_VALUE_RE = re.compile(r"^[A-Za-z]+(?:[-_. :/]+(?:[A-Za-z]+|[A-Za-z]{0,2}\d+))*[-_.]?$")


# Four of one character in a row: "xxxx", "0000".
REPEATED_RUN_RE = re.compile(r"(.)\1{3}")


def _has_sequence(value, length=4):
    """True when value holds length letters or digits in a row that count
    up or down by one: "0123", "abcd", "DCBA", "9876"."""
    low = value.lower()
    for i in range(len(low) - length + 1):
        part = low[i:i + length]
        if not (part.isdigit() or part.isalpha()):
            continue
        steps = {ord(b) - ord(a) for a, b in zip(part, part[1:])}
        if steps in ({1}, {-1}):
            return True
    return False


def _looks_random(value):
    """A value shaped like a real secret: at least 16 characters with no
    spaces, mixing letters with digits or symbols, with no run of a
    character class that reads as a word list, at least one distinct
    character in three, no four of one character in a row and no four
    counting up or down ("0123", "abcd"). Used in test files and test data,
    where most values are made up, and made up to look made up.

    Example: "9f8a7c6b5d4e3f2a1b0c" is random; "old-refresh", "fake-token",
    and a GitHub token made of x's or of "Ab1" over and over are not.
    """
    if len(value) < 16 or " " in value or WORDY_VALUE_RE.match(value):
        return False
    if REPEATED_RUN_RE.search(value) or _has_sequence(value):
        return False
    classes = sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z\d]"))
    return classes >= 2 and len(set(value)) >= len(value) // 3


def _key_body(key, prefix):
    """The part of a key after its known prefix, which is all a real key
    draws at random. Example: "AKIA" and 16 more characters -> those 16."""
    m = re.match(r"[A-Za-z]+[_-](?:[A-Za-z]+[_-])?|AKIA", key)
    return key[m.end():] if m and len(key) - m.end() >= 16 else key


# The pile and reason for a test credential when the rules file has no
# test_secret_value outcome. Rules files made before that outcome existed don't have one.
DEFAULT_TEST_SECRET = ("look", "Test credential values.")


def detect_secret(hunk, path, rules):
    """Stop on a credential value that was added; Look when the value looks like a test value.

    A named value (api_key = ..., "token": ...) counts only when it is a quoted
    string literal, or unquoted in a config/data file. A function call or bare
    identifier never counts. Known key prefixes (sk-ant-, ghp_, AKIA, ...)
    count anywhere, quoted or not. Judged by the value alone: a value holding
    a fake marker (test, example, ...) or far shorter than a real key of its
    prefix is a test value. In a test file most values are made up, so only
    a key with a known prefix that also looks random, or a long
    random-looking named value (see _looks_random), counts; words, fakes
    ("old-access", "fake-token") and low-entropy keys (a GitHub token of x's)
    are nothing there. Test data (see _is_test_data_path) is read the same
    way, but only for key shapes: a named value in a fixture is test input.
    A private key header has no value to judge, so it counts everywhere.
    Unlike every other rule, this reads the raw added
    lines, comments and docstrings included: a key in a comment is leaked all
    the same. In a docs file a test value is nothing, since docs quote
    made-up keys as examples; a real-looking key there still Stops.

    Example: password = "correct horse battery staple" is a Stop;
    password = settings.DB_PASSWORD is nothing; "sk-ant-x" is a test value.
    """
    cfg = rule(rules, "secret_value")
    test_data = _is_test_data_path(path, rules)
    in_test = test_data or _is_test_path(path, rules)
    is_config = bool(re.search(cfg["config_file_pattern"], path))
    named = [] if test_data else [re.compile(cfg["name_pattern"] + SECRET_QUOTED_VALUE)]
    if is_config and not test_data:
        named.append(re.compile(cfg["name_pattern"] + SECRET_UNQUOTED_VALUE))
    # Each found value is recorded by its prefix label, or "" when it has no known prefix.
    real, fake = [], []
    for line in hunk.added:
        for pat in named:
            for m in pat.finditer(line):
                value = m.group("value")
                if m.groupdict().get("quote") == "`" and SHELL_FILE_RE.search(path):
                    continue  # `command` in a shell script is command substitution.
                if len(value) < cfg["min_value_length"] or SECRET_REFERENCE_RE.match(value) or "${" in value:
                    continue
                if in_test:
                    if _looks_random(value) and not _is_fake_value(value, cfg):
                        real.append("")
                    continue
                (fake if _is_fake_value(value, cfg) else real).append("")
        for prefix in cfg["known_prefixes"]:
            for m in re.finditer(PREFIX_BOUNDARY + prefix["pattern"], line):
                if _is_fake_value(m.group(0), cfg):
                    if not in_test:
                        fake.append(prefix["label"])
                elif in_test and prefix["real_min_length"] and not _looks_random(_key_body(m.group(0), prefix)):
                    continue  # A made-up key, made up to look made up.
                else:
                    real.append(prefix["label"])
    if real:
        reason = cfg["reason"]
        labels = [l for l in real if l]
        if labels:
            reason = f"{reason.rstrip('.')} ({labels[0]} key)."
        return Signal(cfg["pile"], reason, "secret_value")
    if fake and not _is_docs_path(path, rules):
        pile, reason = cfg.get("outcomes", {}).get("test_secret_value", DEFAULT_TEST_SECRET)
        return Signal(pile, reason, "test_secret_value")
    return None


# ============================================================================
# AUTHENTICATION AND CREDENTIALS -> Stop or Look
#
# Code that authenticates decides who or what gets in; a mistake locks people
# out or lets the wrong caller in. Matched on what the changed code names
# (passwords, tokens, cookies, auth headers, API keys), which cannot tell
# signing a user in from calling an API with a key, so the reasons say what
# was matched and nothing more. An authentication word in the name of the
# file or of a new definition only raises a match from Look to Stop; a name
# alone is nothing.
# ============================================================================


AUTH_DEFINITION_RES = [
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\s*\*?|def)\s+(\w+)\s*[<(]"),
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?(?:class|interface)\s+(\w+)\s*(?:[<({:]|extends\b|implements\b|$)"),
    re.compile(r"^\s*(?:export\s+)?type\s+(\w+)\s*(?:<[^>]*>)?\s*="),
    re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)\s*\("),
    # const name = function ..., const name = (args) => ..., const name = arg => ...
    re.compile(
        r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*(?:async\s+)?"
        r"(?:function\b|\([^)]*\)\s*(?::[^=]+)?=>|\w+\s*=>)"
    ),
]


def credential_matches(hunk, rules):
    """Where changed code names a credential: passwords, tokens, cookies,
    auth headers, API keys. A list of Signal.matched entries, one per name,
    first occurrence first; empty when there is none.

    Reads names (identifiers, and one-word strings such as a header name) on
    changed code lines, and the name of an existing function the change sits
    in: a change inside is_authorized() changes who is authorized. (A function
    the hunk adds is a name, not content.) A definition the hunk deletes
    whole is skipped: code that is gone cannot run, and every caller it had
    changes too, in a hunk of its own. Ignores comments, docstrings, imports and prose in
    strings, so log("login failed") is not a match. A bare "token"
    is not enough (a cancellation token, a count of model tokens); it needs a
    qualifier such as access, refresh, id or session.

    Example: line 42, headers["Authorization"] = f"Bearer {accessToken}"
    -> Authorization and accessToken, both on line 42.
    """
    cfg = rule(rules, "sign_in")
    words, pairs = set(cfg["content_words"]), cfg["content_pairs"]
    added_definitions = {_definition_name(t) for i, (k, t) in enumerate(hunk.body) if k == "+" and i not in hunk.prose}
    deleted = _deleted_definition_lines(hunk)
    found, seen = [], set()
    for i, line in hunk.changed_code():
        if _is_import_line(line) or i in deleted:
            continue
        for name in _line_names(line):
            if name in seen:
                continue
            seen.add(name)
            if name not in added_definitions and _words_match(_name_words(name), words, pairs, adjacent=True):
                found.append(hunk.match_at(name, i))
    enclosing = enclosing_definition(hunk)
    deleted_definitions = {_definition_name(hunk.body[i][1]) for i in deleted}
    if enclosing and enclosing not in added_definitions | deleted_definitions and enclosing not in seen:
        if _words_match(_name_words(enclosing), words, pairs, adjacent=True):
            found.append({"name": enclosing, "line": None, "where": "enclosing"})
    return found


CLOSING_LINE_RE = re.compile(r"^\s*[)}\]]+[;,]?\s*$")


def _indent(line):
    return len(line) - len(line.lstrip())


def _new_side_end(hunk):
    """The last new-file line the hunk covers: "+N,0" (nothing on the new side) covers up to line N."""
    m = HUNK_HEADER_RE.match(hunk.header)
    start, count = int(m.group(3)), int(m.group(4) if m.group(4) is not None else 1)
    return start + count - 1 if count else start


def _deleted_definition_lines(hunk):
    """Indexes into hunk.body of every definition the hunk deletes whole:
    the definition line, any decorators right above it, and its body.

    Reads the old side only (unchanged and removed lines), so added lines
    never end or split an old definition. The body is every old line after
    the definition that is blank or indented deeper, up to the last such
    line that is not blank, plus a closing bracket line at the
    definition's own indent. A definition counts only when all of those
    lines are removed, and the hunk shows where the body ends: an old line
    back at the definition's indent, or the end of the file. The hunk
    reaches the end of the file when it shows fewer unchanged lines after
    its last change than before its first, since git shows as many as
    there are, up to its context size. A hunk that starts at the top of the
    file says nothing of the context size, so there its own line counts
    decide: it reaches the end only when the new file on disk ends where
    the hunk's new side ends. Without the file it does not, so a partial
    delete made with -U0 is never read as a whole one. A definition the
    hunk defines again on an added line is replaced, not deleted, so its
    removed lines still count as changed code.

    Example: "-def f():", "-    return token", " ", " def g():" -> {0, 1}.
    """
    body = hunk.body
    redefined = {_definition_name(t) for i, (k, t) in enumerate(body) if k == "+" and i not in hunk.prose}
    old = [k for k, (kind, _) in enumerate(body) if kind in (" ", "-")]
    changed = [k for k, (kind, _) in enumerate(body) if kind != " "]
    leading = changed[0] if changed else 0
    trailing = len(body) - 1 - changed[-1] if changed else 0
    m = HUNK_HEADER_RE.match(hunk.header)
    if m and int(m.group(1)) <= 1:
        # The hunk shows every line above its first change, so its leading
        # context says nothing of git's context size.
        at_end_of_file = hunk.new_file is not None and len(hunk.new_file) == _new_side_end(hunk)
    else:
        at_end_of_file = trailing < leading
    deleted = set()
    pos = 0
    while pos < len(old):
        i = old[pos]
        kind, text = body[i]
        if kind != "-" or i in hunk.prose or not _definition_name(text):
            pos += 1
            continue
        start = pos
        while start > 0 and body[old[start - 1]][0] == "-" and body[old[start - 1]][1].strip().startswith("@") and _indent(body[old[start - 1]][1]) == _indent(text):
            start -= 1
        level = _indent(text)
        # end is one past the definition's last non-blank old line; blank lines after it don't count.
        end = scan = pos + 1
        ended = False
        while scan < len(old):
            line = body[old[scan]][1]
            if line.strip() and _indent(line) <= level:
                if CLOSING_LINE_RE.match(line) and _indent(line) == level:
                    end = scan + 1
                ended = True
                break
            if line.strip():
                end = scan + 1
            scan += 1
        lines = [old[k] for k in range(start, end)]
        if (ended or at_end_of_file) and all(body[k][0] == "-" for k in lines) and _definition_name(text) not in redefined:
            deleted.update(lines)
        pos = max(end, pos + 1)
    return deleted


def _sign_in_definitions(hunk, cfg):
    """Definitions the hunk adds whose names have an authentication word, as
    (name, index into body) pairs."""
    found = []
    for i, (kind, line) in enumerate(hunk.body):
        if kind != "+" or i in hunk.prose:
            continue
        m = next((pat.match(line) for pat in AUTH_DEFINITION_RES if pat.match(line)), None)
        if m and m.group(1) not in [n for n, _ in found] and _words_match(_name_words(m.group(1)), cfg["name_words"], cfg["name_pairs"], adjacent=True):
            found.append((m.group(1), i))
    return found


def detect_sign_in(hunk, path, rules):
    """Authentication by what the changed code names; names of files and
    definitions are only a hint.

    Matches changed code that names a credential (see credential_matches).
    In product code that also has an authentication word in a name, it is a
    Stop: a new definition named with one (auth_definition, "Authentication
    logic", names kept in the signal), or a file named with one (auth_module,
    "Authentication module"). Otherwise it is a Look (auth_content,
    "Uses credential names"). Every reason names what it matched and where.
    Ignores docs and examples, test files unless a real-looking secret was
    added to them (see detect_secret), and an authentication word in a name with nothing matched in the code: a
    chat session or an agent session is not a match.

    Example: line 12 of src/auth/session.ts, "+  res.setHeader('Set-Cookie', token)"
    -> Stop, "Authentication module: matched `Cookie` on line 12; file name
    `session.ts`." The same line in src/util/http.ts -> Look, "Uses
    credential names: matched `Cookie` on line 12."
    """
    if not _is_code_not_example(path):
        return None
    if _is_test_path(path, rules):
        # Tests that use auth helpers are just tests. A real-looking secret
        # in one is the secret rule's Stop; the auth match then adds the names.
        secret = detect_secret(hunk, path, rules)
        if not secret or secret.rule != "secret_value":
            return None
    matched = credential_matches(hunk, rules)
    if not matched:
        return None
    cfg = rule(rules, "sign_in")
    if _is_product_code(path, rules):
        definitions = _sign_in_definitions(hunk, cfg)
        if definitions:
            names = [n for n, _ in definitions]
            entries = [{"name": n, "line": hunk.line_number(i), "where": "definition"} for n, i in definitions]
            return outcome(rules, "sign_in", "auth_definition", names, matched + entries)
        file_name = Path(path).name
        if _words_match(_name_words(file_name.split(".")[0]), cfg["name_words"], cfg["name_pairs"], adjacent=True):
            return outcome(rules, "sign_in", "auth_module", matched=matched + [{"name": file_name, "line": None, "where": "file"}])
    return outcome(rules, "sign_in", "auth_content", matched=matched)


# ============================================================================
# DATA AND MIGRATIONS -> Stop
#
# Schema changes and bulk deletes are hard or impossible to undo. (Migration
# files, bulk deletes and payment code are path and content rules in
# rules.json; dropped columns are found here.)
# ============================================================================


# DROP COLUMN followed by a column name, optionally after ALTER TABLE and a
# table name. It is matched only where a statement can start (see
# _statement_starts), so a sentence about dropping a column doesn't match.
# The table name can be quoted, with escaped quotes inside a string, or a
# placeholder such as {table}, ${t} or %s. The column name is read from
# where the "kw" group starts.
DROP_COLUMN_TRIGGER_RE = re.compile(
    r"""(?i)\s*(?:alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?(?:[^\s;"'`\[\\]*(?:\\?"[^"\n\\]+\\?"|\\?`[^`\n\\]+\\?`|\[[^\]\n]+\]))*[^\s;"'`\[\\]*\s+)?(?P<kw>drop\s+column)\s+[`"\[]?\w"""
)


# A migration call that removes a column. Matched anywhere in code, but not
# inside a string.
DROP_COLUMN_CALL_RE = re.compile(
    r"(?i)(?P<kw2>removefield\s*\()|(?P<kw3>remove_column)[\s(]|(?P<kw4>removecolumn\s*\()"
)


# In a .sql file every line is SQL, so DROP COLUMN counts anywhere on a line.
DROP_COLUMN_SQL_FILE_RE = re.compile(r"""(?i)(?P<kw>drop\s+column)\s+[`"\[]?\w""")


DROP_COLUMN_NAME_RES = [
    re.compile(r"(?i)drop\s+column\s+[`\"\[]?(\w+)"),
    re.compile(r"(?i)removefield\([^)]*\bname\s*=\s*[\"'](\w+)[\"']", re.DOTALL),
    re.compile(r"(?i)remove_column[\s(]+:?\w+\s*,\s*:?(\w+)"),
    re.compile(r"(?i)removecolumn\([^,]+,\s*[\"'](\w+)[\"']", re.DOTALL),
]


def detect_drop_column(hunk, path, rules):
    """Stop when added code drops a database column: SQL DROP COLUMN, Django
    RemoveField, Rails remove_column, Knex/TypeORM removeColumn. Reads
    Hunk.code_view, so a comment or docstring is not a Stop. SQL in a string
    counts only when the string or the line starts with it, so a sentence
    that says "drop column" doesn't. Documentation files are skipped. In a
    test file, SQL in a string is test input, so it does not count there.
    In a .sql file, DROP COLUMN counts anywhere outside a string, and
    inside one too outside test files. The column name comes from the
    statement or call that matched, not from other text in the hunk.

    Example: run("ALTER TABLE orders DROP COLUMN legacy_sku") -> "Drops column legacy_sku."
    """
    if _is_docs_path(path, rules):
        return None
    # Read the unchanged lines too, in case a string opens on one. A
    # statement or call must still touch an added line.
    lines = hunk.code_view("+")
    added_text = "\n".join(code for _, code in lines)
    found = []
    in_test = _is_test_path(path, rules)
    for st in [] if in_test else _statement_starts(added_text):
        m = DROP_COLUMN_TRIGGER_RE.match(added_text, st)
        if m:
            found.append((m, "kw"))
    # A call quoted inside a string is an example, not a call.
    found += [(m, m.lastgroup) for m in DROP_COLUMN_CALL_RE.finditer(_blank_strings(added_text))]
    if path.lower().endswith(".sql"):
        # In a test file, SQL quoted inside SQL is test input too.
        sql_text = _blank_strings(added_text) if in_test else added_text
        found += [(m, "kw") for m in DROP_COLUMN_SQL_FILE_RE.finditer(sql_text)]
    hits = [m.start(g) for m, g in found if _touched_lines(hunk, lines, added_text, m, "+")]
    if not hits:
        return None
    start = min(hits)
    for pat in DROP_COLUMN_NAME_RES:
        n = pat.match(added_text, start)
        if n:
            return Signal("stop", f"Drops column {n.group(1)}.", "drop_column")
    return Signal("stop", "Drops a column.", "drop_column")


# ============================================================================
# LIMITS AND PROTECTIONS -> Stop
#
# Code that decides a security boundary: request limits, sandbox and access
# rules, and how processes and hosts talk to each other. A mistake there lets
# one caller exhaust a server, lets code reach what it should not, or opens a
# new way in. Matched on names in code that decides something, so code that
# only passes a setting along stays a Look.
# ============================================================================


BOUNDARY_RULES = ("request_limits", "access_rules", "transport")


def detect_boundary(hunk, path, rules):
    """Stop when product code changes a security boundary: the first of
    request_limits, access_rules and transport in rules.json that matches.

    Each is a vocabulary matched against the names on changed code lines
    (see _line_names), on a line that does something. Request limits and
    access rules need the line to decide something: a condition, comparison,
    return, raise or throw, or a number assigned to the limit. Transport
    needs a call or a construction: opening, binding or connecting. So
    passing a setting along, or a field's type, is not a Stop. Ignores
    comments, docstrings, imports, strings that are not keys
    (log("socket")), and tests, docs and examples. The names that matched
    are kept in the signal, and the reason says which and on what line: a
    vocabulary match, not a reading of what the code enforces.

    Example: line 12, "+    if len(body) > max_body_size:"
    -> Stop, "Request limits: matched `max_body_size` on line 12."
    """
    if not _is_product_code(path, rules):
        return None
    section = rules["sections"]["limits_and_protections"]
    needs = {"decision": re.compile(section["decision_pattern"]), "call": re.compile(section["call_pattern"])}
    lines = [(i, l) for i, l in hunk.changed_code() if not _is_import_line(l)]
    for rule_name in BOUNDARY_RULES:
        r = rule(rules, rule_name)
        unless = set(r.get("unless_words", []))
        names, matched = [], []
        for i, line in lines:
            if not needs[r["needs"]].search(STRING_RE.sub('""', line)):
                continue
            for ident in _line_names(line):
                words = _name_words(ident)
                if unless.intersection(words) or ident in names:
                    continue
                if _words_match(words, r["words"], r["pairs"]):
                    names.append(ident)
                    matched.append(hunk.match_at(ident, i))
        if names:
            return Signal(r["pile"], matched_reason(r["reason"], matched), r["name"], names, matched)
    return None


# ============================================================================
# TESTS -> Stop, Look or Skim
#
# A test that asserts less, or is deleted, can hide a bug: Stop. A new test
# shows what the change claims: Look. Other test edits are routine: Skim.
# ============================================================================


# Brackets, counted outside strings, to tell where a statement that spans lines ends.
BRACKET_DEPTH = {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}


# The most lines one assertion statement is read across.
MAX_STATEMENT_LINES = 20


def _collapse_outside_strings(text):
    """Whitespace collapsed to single spaces, except inside string literals."""
    parts, last = [], 0
    for m in STRING_RE.finditer(text):
        parts += [" ".join(text[last:m.start()].split()), m.group(0)]
        last = m.end()
    parts.append(" ".join(text[last:].split()))
    return " ".join(p for p in parts if p)


def _assertion_statements(lines, pattern):
    """The assertion statements in code lines, each joined into one line.

    A statement starts on a line where the pattern matches outside string
    literals, and runs on while a bracket is open, or while the next line
    goes on with a method call (.toBe(...)). Whitespace is collapsed outside
    literals only, so a changed space inside an expected string is a change.

    Example: ["expect(total)", "  .toBe(80);", "render();"] -> ["expect(total) .toBe(80);"].
    log.info("expect(x)") is not an assertion.
    """
    statements = []
    k = 0
    while k < len(lines):
        if not re.search(pattern, STRING_RE.sub('""', lines[k])):
            k += 1
            continue
        parts, depth = [], 0
        while k < len(lines) and len(parts) < MAX_STATEMENT_LINES:
            parts.append(lines[k])
            depth += sum(BRACKET_DEPTH.get(c, 0) for c in STRING_RE.sub('""', lines[k]))
            k += 1
            if depth <= 0 and not (k < len(lines) and lines[k].startswith(".")):
                break
        statements.append(_collapse_outside_strings(" ".join(parts)))
    return statements


def detect_removed_assertion(hunk, rules, path=""):
    """Stop when a test file loses or changes an assertion.

    Compares the assertion statements of the hunk's old side with its new
    side, unchanged lines included, so a changed line in the middle of a
    statement that spans lines counts. An assertion that comes back unchanged
    (re-indented, or moved inside the hunk) is not a change. Ignores comments
    and docstrings, and files that are not tests: an assert in product code
    is a runtime check, and expect() or .not. mean other things there.

    Example: in tests/test_cart.py, "-    assert total == 80" "+    assert total" -> Stop.
    """
    if not _is_test_path(path, rules):
        return None
    pattern = rule(rules, "tests")["assert_pattern"]
    new = Counter(_assertion_statements(hunk.side_code("+"), pattern))
    old = Counter(_assertion_statements(hunk.side_code("-"), pattern))
    if old - new:
        return outcome(rules, "tests", "removed_assertion")
    return None


def detect_removed_test_function(hunk, rules, path=""):
    """Stop when a hunk in a test file removes a test function and adds none back.

    Ignores comments, docstrings, and files that are not tests.

    Example: a removed "def test_refund():" with no new test in its place.
    """
    if not _is_test_path(path, rules):
        return None
    pattern = rule(rules, "tests")["function_pattern"]
    removed_defs = [l for l in hunk.removed_code if re.search(pattern, l)]
    added_defs = [l for l in hunk.added_code if re.search(pattern, l)]
    if removed_defs and not added_defs:
        return outcome(rules, "tests", "removed_test_function")
    return None


def detect_new_test_function(hunk, rules, path=""):
    """Look when a hunk adds a test function. Ignores comments and docstrings.

    Example: an added "it('refunds twice', ...)".
    """
    pattern = rule(rules, "tests")["function_pattern"]
    if any(re.search(pattern, l) for l in hunk.added_code):
        return outcome(rules, "tests", "new_test_function")
    return None


def _rust_test_attributes(hunk, path, pattern):
    """Return the added Rust test attributes, such as #[test] or
    #[tokio::test]. Return [] for a file that is not Rust. The code view
    drops these lines, because # starts a comment in other languages, so
    this reads the raw lines. It skips docstrings and /* ... */ comments.

    Example: "+#[tokio::test]" in a .rs file -> that line.
    """
    if not path.endswith(".rs"):
        return []
    found = []
    in_block = False
    for i, (kind, text) in enumerate(hunk.body):
        if kind == "-" or i in hunk.prose:
            continue
        if kind == "+" and not in_block and text.lstrip().startswith("#[") and re.search(pattern, text):
            found.append(text)
        in_block = _strip_comments(text, False, in_block)[1]
    return found


def detect_new_test_file(hunk, rules, path=""):
    """Label a hunk of a new file in tests by what it adds, as a Look:
    - new_test_function if a line matches the tests rule's function pattern,
      or is a Rust test attribute;
    - otherwise new_assertion if it adds an assertion;
    - otherwise new_test_file, for a fixture, helper or test data.
    Docstrings and comments don't count.

    Example: a new tests/fixtures/user.json -> "New file in tests."; a new
    file whose only change is "assert add(1, 2) == 3" -> "New assertions added."
    """
    r = rule(rules, "tests")
    pattern = r["function_pattern"]
    if any(re.search(pattern, l) for l in hunk.added_code) or _rust_test_attributes(hunk, path, pattern):
        return outcome(rules, "tests", "new_test_function")
    if _assertion_statements(hunk.added_code, r["assert_pattern"]):
        return outcome(rules, "tests", "new_assertion")
    return outcome(rules, "tests", "new_test_file")


def detect_deleted_test_file(file_diff, hunk, rules):
    """Stop when a test file with tests or assertions in it is deleted.

    Ignores a deleted file outside the tests, and one with no test or
    assertion in it (a fixture, a helper).

    Example: deleting test/e2e/connect/index.test.ts, which held it(...) blocks.
    """
    if file_diff.status != "deleted" or not _is_test_path(file_diff.path, rules):
        return None
    r = rule(rules, "tests")
    if any(re.search(r["function_pattern"], l) or re.search(r["assert_pattern"], l) for l in hunk.removed_code):
        return outcome(rules, "tests", "deleted_test_file")
    return None


# ============================================================================
# CODE WORTH A LOOK -> Look
#
# Ordinary code changes. New functions are named; anything else gets a
# one-line description from its text alone. (Dependency manifests and
# broad exception handlers are path and content rules in rules.json.)
# ============================================================================


NEW_FUNCTION_NAME_RES = [
    re.compile(r"^\s*(?:async\s+)?def\s+(?!test_)(\w+)\s*\("),
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)\s*[<(]"),
    re.compile(r"^\s*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\("),
    re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)\s*[\[(]"),
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(\w+)\s*[<(]"),
]


NEW_FUNCTION_FALLBACK_RES = [
    re.compile(r"^\s*(?:export\s+)?(?:let|var)\s+\w+\s*=\s*(?:async\s*)?\(.*\)\s*=>"),
    re.compile(r"^\s*\w+\s*:\s*(?:async\s*)?function\s*\("),
]


def detect_new_function(hunk):
    """Look when added lines define a function that the removed lines did not.
    Names every new function. Ignores a definition that was only edited, and
    any text inside a docstring.

    Example: "+def apply_discount(total):" -> "New function apply_discount() added."
    """
    removed_names = {_new_function_name(l) for l in hunk.removed_code} - {None}
    names = []
    added = hunk.added_code
    for line in added:
        name = _new_function_name(line)
        if name and name not in removed_names and name not in names:
            names.append(name)
    if names:
        listed = _join_names([f"{n}()" for n in names])
        noun = "function" if len(names) == 1 else "functions"
        return Signal("look", f"New {noun} {listed} added.", "new_function", names)
    for line in added:
        for pat in NEW_FUNCTION_FALLBACK_RES:
            if pat.match(line):
                return Signal("look", "New function or logic added.", "new_function")
    return None


def _new_function_name(line):
    for pat in NEW_FUNCTION_NAME_RES:
        m = pat.match(line)
        if m:
            return m.group(1)
    return None


LOCAL_DECL_RE = re.compile(r"^(?:const|let|var)\s+(\[[^\]]*\]|\{[^}]*\}|[\w$]+)\s*(?::[^=]+)?=\s*(?:await\s+)?(.*)$")


CALL_RE = re.compile(r"^([\w$.]+)\s*\(")


COND_PREFIX_RE = re.compile(r"^\{?\s*(!?[\w$.]+(?:\(\))?)\s*&&\s*")


WRAP_OPEN_RES = [
    re.compile(r"^\{?\s*(!?[\w$.]+(?:\(\))?)\s*&&\s*\(?$"),
    re.compile(r"^(?:\}\s*else\s+)?if\s*\(\s*(.+?)\s*\)\s*\{?$"),
    re.compile(r"^(?:el)?if\s+(.+?)\s*:$"),
]


WRAP_CLOSE_RE = re.compile(r"^[)}\]]+;?\}?$|^\}\s*else\s*\{$|^else\s*:$")


def _subject(name):
    return name if name else "The code"


def describe_identifier_swap(name, removed, added):
    """Every changed line pairs up with one that differs by a single identifier.

    Example: "-  return a and b" "+  return a or b" in is_authorized ->
    "is_authorized now uses or instead of and."
    """
    if not removed or len(removed) != len(added):
        return None
    swaps = []
    for old, new in zip(removed, added):
        if old == new:
            continue
        a, b = TOKEN_RE.findall(old), TOKEN_RE.findall(new)
        if len(a) != len(b):
            return None
        diffs = [k for k in range(len(a)) if a[k] != b[k]]
        if len(diffs) != 1:
            return None
        k = diffs[0]
        if not (IDENT_RE.fullmatch(a[k]) and IDENT_RE.fullmatch(b[k])):
            return None
        is_call = k + 1 < len(b) and b[k + 1] == "("
        swap = (a[k], b[k], is_call)
        if swap not in swaps:
            swaps.append(swap)
    if not swaps:
        return None
    parts = [f"{'calls' if call else 'uses'} {new} instead of {old}" for old, new, call in swaps]
    return f"{_subject(name)} now {'; '.join(parts)}."


def describe_wrapped_in_condition(name, removed, added):
    """Every removed line comes back unchanged, but inside a new condition.

    Example: "-  send(msg);" "+  if (enabled) {" "+  send(msg);" "+  }" ->
    "Puts existing code behind `enabled`."
    """
    if not removed:
        return None
    remaining = list(added)
    conditions = []
    for line in removed:
        if line in remaining:
            remaining.remove(line)
            continue
        host = next((a for a in remaining if line in a), None)
        if host is None:
            return None
        m = COND_PREFIX_RE.match(host)
        if not m or not host.startswith(m.group(0) + line) and host[len(m.group(0)):].rstrip("}") != line:
            return None
        conditions.append(m.group(1))
        remaining.remove(host)
    for line in remaining:
        if WRAP_CLOSE_RE.match(line):
            continue
        m = next((pat.match(line) for pat in WRAP_OPEN_RES if pat.match(line)), None)
        if not m:
            return None
        conditions.append(m.group(1))
    if not conditions:
        return None
    unique = []
    for c in conditions:
        if c not in unique:
            unique.append(c)
    if not name:
        return f"Puts existing code behind {_join_names([f'`{c}`' for c in unique])}."
    return f"{name} puts existing code behind {_join_names(unique)}."


def describe_return_changed(name, removed, added):
    """The only code change is to return lines.

    Example: "-  return total;" "+  return total - discount;" in price ->
    "price's return value changes; now uses discount."
    """
    if not removed or not added:
        return None
    if not all(re.match(r"^return\b", l) for l in removed + added):
        return None
    reason = f"{_subject(name)}'s return value changes"
    starts, stops = _identifier_changes(removed, added)
    if starts:
        reason += f"; now uses {_join_names(starts)}"
    if stops:
        reason += f"; no longer uses {_join_names(stops)}"
    return reason + "."


def describe_added_locals(name, removed, added):
    """Only new local variables were added.

    Example: "+  const id = readId();" in POST -> "POST adds id, from readId()."
    """
    if removed or not added:
        return None
    parts = []
    for line in added:
        m = LOCAL_DECL_RE.match(line.rstrip(";"))
        if not m:
            return None
        if name in IDENT_RE.findall(m.group(1)):
            # The added name is also the enclosing name, which would read "x adds x". Skip it.
            return None
        call = CALL_RE.match(m.group(2))
        parts.append(f"{m.group(1)}, from {call.group(1)}()" if call else m.group(1))
    return f"{_subject(name)} adds {'; '.join(parts)}."


def describe_identifiers(name, removed, added):
    """Fallback: which names the changed code starts and stops using.

    Example: "-  x(a);" "+  x(a, extra);" in alpha -> "Changes alpha; starts using extra."
    The enclosing name is left out of both lists.
    """
    starts, stops = _identifier_changes(removed, added)
    starts = [i for i in starts if i != name]
    stops = [i for i in stops if i != name]
    if not starts and not stops:
        return None
    where = f"Changes {name}" if name else "Changes code"
    if len(starts) + len(stops) > MAX_LISTED_IDENTIFIERS:
        # That many new names is prose (JSX text, prompt strings), not code.
        return f"{where}." if name else None
    reason = where
    if starts:
        reason += f"; starts using {_join_names(starts)}"
    if stops:
        reason += f"; stops using {_join_names(stops)}"
    return reason + "."


MAX_LISTED_IDENTIFIERS = 6


# Files whose lines are data, not code: the describers would read values as names.
DATA_FILE_RE = re.compile(r"\.(json|ya?ml|toml|csv|tsv|xml|ini|lock|snap|svg)$", re.IGNORECASE)

# The format each DATA_FILE_RE extension names, for reasons like "changes JSON values".
DATA_FORMATS = {
    "json": "JSON",
    "yml": "YAML",
    "yaml": "YAML",
    "toml": "TOML",
    "csv": "CSV",
    "tsv": "TSV",
    "xml": "XML",
    "ini": "INI",
    "lock": "lockfile",
    "snap": "snapshot",
    "svg": "SVG",
}


def data_change_reason(path):
    """The reason for an edit to a data file, named for its format, or None for other files.

    Example: "config/app.yaml" -> "changes YAML values".
    """
    match = DATA_FILE_RE.search(path)
    if not match:
        return None
    return f"changes {DATA_FORMATS[match.group(1).lower()]} values"


CHANGE_DESCRIBERS = [
    ("identifier_swap", describe_identifier_swap),
    ("wrapped_in_condition", describe_wrapped_in_condition),
    ("return_changed", describe_return_changed),
    ("added_locals", describe_added_locals),
    ("changed_identifiers", describe_identifiers),
]


DESCRIBER_RULES = frozenset(rule for rule, _ in CHANGE_DESCRIBERS)


def describe_change(hunk, path=""):
    """A Look signal saying what a hunk no other rule matched does, from its text alone.

    Each describer only answers when it accounts for every changed code line;
    the first that answers wins. Comments are ignored throughout. Data
    files (JSON, YAML, ...) get no description.

    Example: an edited line in config.json -> "Changes JSON values."
    """
    data_reason = data_change_reason(path)
    if data_reason:
        return Signal("look", data_reason[0].upper() + data_reason[1:] + ".", "default")
    deleted = _deleted_definition_lines(hunk)
    # Definitions the hunk deletes whole and does not define again.
    redefined = {_definition_name(line) for kind, line in hunk.body if kind == "+"}
    gone_at = [(n, i) for n, i in ((_definition_name(hunk.body[i][1]), i) for i in sorted(deleted)) if n and n not in redefined]
    gone = [n for n, _ in gone_at]
    if gone and all(i in deleted for i, _ in hunk.changed_code()):
        return Signal("look", f"Removes {_join_names(gone)}.", "removed_definition", gone)
    definitions = [d for d in _changed_definitions(hunk) if d[0] not in gone]
    gone_at += [(n, i) for n, state, i in definitions if state == "removed"]
    gone = [n for n, _ in gone_at]
    name = enclosing_definition(hunk)
    if name in gone:
        name = None
    if not name:
        # The first definition the change edits; one it only adds is listed as added.
        name = next((n for n, state, _ in definitions if state == "changed"), None)
    # For the row: every name the change is about, as matched "definition"
    # entries the ones it adds, and as "removed" entries the ones it removes.
    names = ([name] if name else []) + [n for n, state, _ in definitions if n != name and state == "changed"]
    new_definitions = [
        {"name": n, "line": hunk.line_number(i), "where": "definition"}
        for n, state, i in definitions
        if state == "added" and n != name
    ] + [{"name": n, "line": hunk.line_number(i), "where": "removed"} for n, i in gone_at]
    removed, added = hunk.removed_code, hunk.added_code
    for rule, describer in CHANGE_DESCRIBERS:
        reason = describer(name, removed, added)
        if reason:
            return Signal("look", reason, rule, names, new_definitions)
    return Signal("look", f"Changes {name}." if name else "Changes code.", "default", names, new_definitions)


# ============================================================================
# SKIM
#
# Changes a reviewer can skip: imports, comments, formatting, renames, and
# files a tool wrote. (Lockfiles, generated paths, docs and test files are
# path rules in rules.json.)
# ============================================================================


def detect_import_only(hunk):
    """Skim when every changed line is an import (or blank). Reads raw lines:
    it asks whether anything other than imports changed.

    Example: "-import os" "+import os, sys".
    """
    changed = [(i, line) for i, (kind, line) in enumerate(hunk.body) if kind != " "]
    if not any(line.strip() for _, line in changed):
        return None
    in_block = _import_block_lines(hunk)
    if all(i in in_block or _is_import_line(line) for i, line in changed):
        return Signal("skim", "Only import statements changed.", "import_only")
    return None


# The line that opens a bracketed import list: Python's "from x import (" and Go's "import (".
IMPORT_BLOCK_OPEN_RE = re.compile(r"^\s*(?:from\s+[\w.]+\s+)?import\s*\($")


def _import_block_lines(hunk):
    """Indexes into hunk.body of the lines of bracketed import lists, the
    brackets included. The list ends at the first ")", alone or after the
    last name ("    b)"). A list is followed on each side of the diff, so an
    import that grows into a list ("-from a import b, c" "+from a import (")
    counts too, and so does a list that runs past the end of the hunk.

    Example: Go's 'import (' '+  "io"' ')' -> the indexes of all three lines.
    """
    found = set()
    for side in ("-", "+"):
        open_at = None
        for i, (kind, line) in enumerate(hunk.body):
            if kind not in (" ", side):
                continue
            if open_at is None and IMPORT_BLOCK_OPEN_RE.match(line):
                open_at = i
            elif open_at is not None and ")" in line.split("#", 1)[0].split("//", 1)[0]:
                # The closing line is an import line only when nothing runs after the ")".
                after = line.split(")", 1)[1].split("#", 1)[0].split("//", 1)[0].strip()
                end = i + 1 if not after else i
                found.update(j for j in range(open_at, end) if hunk.body[j][0] in (" ", side))
                open_at = None
        if open_at is not None:
            # The list runs past the end of the hunk.
            found.update(j for j in range(open_at, len(hunk.body)) if hunk.body[j][0] in (" ", side))
    return found


def detect_comment_only(hunk):
    """Skim when every changed line is a plain comment or docstring text. A
    comment a tool acts on (eslint-disable, noqa, type: ignore) is not plain.

    Example: "- # Old wording." "+ # New wording."
    """
    changed = [(i, t) for i, (k, t) in enumerate(hunk.body) if k != " " and t.strip()]
    if changed and all(i in hunk.prose or _is_plain_comment_line(t) for i, t in changed):
        return Signal("skim", "Only comments or docstrings changed.", "comment_only")
    return None


def detect_formatting_only(hunk):
    """Skim when the old and new versions of the hunk have the same lines in
    the same order once whitespace is stripped, unchanged lines included.
    Order matters: git shows two swapped lines as "-a / b / +a", and that is
    not formatting. The hunk must add and remove lines. Comments count as
    text here, so changing a comment is not formatting.

    Example: a block re-indented from 2 spaces to 4.
    """
    if not hunk.added or not hunk.removed:
        return None
    old = [t.strip() for k, t in hunk.body if k in (" ", "-")]
    new = [t.strip() for k, t in hunk.body if k in (" ", "+")]
    if old == new:
        return Signal("skim", "Formatting only; lines are identical once whitespace is stripped.", "formatting_only")
    return None


def detect_pure_rename(file_diff):
    """Skim a file that was renamed with no change to its content.

    Example: git's "similarity index 100%" with no hunks.
    """
    if file_diff.status == "renamed" and not file_diff.hunks:
        return Signal("skim", "File renamed, no content change.", "pure_rename")
    return None


def detect_no_hunks(file_diff):
    """Make a Look row for a file that changed but has no hunks, saying what changed.

    Returns None if the file has hunks.

    Example: "old mode 100644" and "new mode 100755" with no hunks -> mode_change.
    """
    if file_diff.hunks:
        return None
    if file_diff.old_mode and file_diff.new_mode and file_diff.old_mode != file_diff.new_mode:
        return Signal("look", f"File mode changed from {file_diff.old_mode} to {file_diff.new_mode}.", "mode_change")
    if file_diff.status == "added":
        return Signal("look", "New empty file.", "empty_file")
    if file_diff.status == "deleted":
        return Signal("look", "Empty file deleted.", "empty_file")
    return Signal("look", "File changed, but the diff shows no changed lines.", "no_hunks")


# A file a tool wrote is Skim whatever its lines say. Only a committed credential outranks that.
GENERATED_RULES = frozenset({"lockfile", "generated"})


def detect_generated_marker(file_diff, rules):
    """Skim every hunk of a file that says, in a comment in its first lines,
    that it was generated: the generated rule's marker in rules.json. Read
    once per file, from whichever hunk shows the top of the file. Ignores
    the marker in code, and further down the file.

    Example: "// Code generated by protoc-gen-go. DO NOT EDIT." on line 1.
    """
    r = rule(rules, "generated")
    for hunk in file_diff.hunks:
        if hunk.start_line > 5:
            continue
        head = [t for k, t in hunk.body[:8] if k != "-"]
        if any(_is_comment_line(t) and re.search(r["marker"], t) for t in head):
            return Signal(r["pile"], r["reason"], r["name"])
    return None


# ============================================================================
# SORTING EACH HUNK
#
# Runs every detector on a hunk; the highest pile any of them gives wins.
# ============================================================================


def classify_hunk(file_diff, hunk, rules):
    """Run every detector on one hunk. Returns the signal with the highest pile
    (the first one on a tie) and the full list of signals. In a lockfile or
    generated file only a committed credential outranks the file's Skim.

    Example: a hunk with a new function and a broad except -> two Look
    signals; the first one is the hunk's reason.
    """
    signals = []
    path = file_diff.path
    # Test data is input for the tests: what its lines say is not a change to
    # the code, apart from a key that looks real.
    test_data = _is_test_data_path(path, rules)
    drop = None if test_data else detect_drop_column(hunk, path, rules)
    if drop:
        signals.append(drop)
    # Before the content rules, so a test-value Look outranks a content-word Look.
    # In test data only a random-looking key counts (see detect_secret).
    for s in (detect_secret(hunk, path, rules),) if test_data else (
        detect_secret(hunk, path, rules),
        detect_sign_in(hunk, path, rules),
        detect_boundary(hunk, path, rules),
    ):
        if s:
            signals.append(s)
    if not test_data:
        signals.extend(classify_hunk_content(hunk, rules, path))
    deleted_test = detect_deleted_test_file(file_diff, hunk, rules)
    if deleted_test:
        signals.append(deleted_test)
    elif test_data:
        pass  # Data has no tests or assertions to read.
    elif file_diff.status == "added" and _is_test_path(path, rules):
        signals.append(detect_new_test_file(hunk, rules, path))
    else:
        for detector in (detect_removed_assertion, detect_removed_test_function, detect_new_test_function):
            s = detector(hunk, rules, path)
            if s:
                signals.append(s)
    # A function in a docs file is a code sample, and one in test data is data.
    new_fn = None if test_data or _is_docs_path(path, rules) else detect_new_function(hunk)
    if new_fn:
        signals.append(new_fn)
    path_signal = classify_file_path(path, rules) or detect_generated_marker(file_diff, rules)
    if path_signal and path_signal.rule == "test_data" and file_diff.status == "added":
        path_signal = outcome(rules, "test_data", "new_test_data")
    if path_signal:
        signals.append(path_signal)
    if path_signal and path_signal.rule in GENERATED_RULES:
        # A lockfile or generated file is Skim whatever its lines say; only a committed key outranks that.
        signals = [s for s in signals if s.rule == "secret_value" and s.pile == "stop"] + [path_signal]
    fmt = detect_formatting_only(hunk)
    if fmt:
        signals.append(fmt)
    imp = detect_import_only(hunk)
    if imp:
        signals.append(imp)
    comment = detect_comment_only(hunk)
    if comment:
        signals.append(comment)
    if not signals:
        signals.append(describe_change(hunk, path))
    best = max(signals, key=lambda s: PILE_ORDER[s.pile])
    return best, signals


# Files larger than this are not read from disk.
NEW_FILE_MAX_BYTES = 2_000_000


def _repo_root():
    """The nearest folder at or above the current one that holds .git, else the current folder."""
    here = Path.cwd()
    for folder in (here, *here.parents):
        if (folder / ".git").exists():
            return folder
    return here


def _git_lines(text):
    """Split file text into lines where git does, at "\n" only (a form feed
    or a Unicode line separator does not end a line), dropping a "\r" before it."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def _read_new_file(root, rel_path):
    """The lines of root/rel_path, or None. Reads only a regular file that
    resolves to a place inside root (a symlink out of the repository is not
    followed) and holds at most NEW_FILE_MAX_BYTES."""
    try:
        real_root = os.path.realpath(str(root))
        real = os.path.realpath(os.path.join(real_root, rel_path))
        if os.path.commonpath([real_root, real]) != real_root or not stat.S_ISREG(os.stat(real).st_mode):
            return None
        fd = os.open(real, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return None
            data = handle.read(NEW_FILE_MAX_BYTES + 1)
    except (OSError, ValueError):
        return None
    if len(data) > NEW_FILE_MAX_BYTES:
        return None
    return _git_lines(data.decode("utf-8", "replace"))


def _python_definitions(lines):
    """(first line, last line, name) of every def and class in a Python
    file, from Python's own parser; [] when the file does not parse."""
    try:
        tree = ast.parse("\n".join(lines) + "\n")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    return [
        (node.lineno, getattr(node, "end_lineno", node.lineno), node.name)
        for node in ast.walk(tree)
        if isinstance(node, kinds)
    ]


def attach_new_files(files):
    """Read each changed file from disk and give it to every hunk of the
    file whose new-side lines (unchanged and added) are the file's lines at
    those line numbers. The script runs in the repository under review, so
    for a diff of the working tree or the checked-out branch the file on
    disk is the new side. A diff of anything else won't match, and its
    hunks get nothing. A deleted file's hunks get an empty file: nothing is
    left after them. Python hunks also get the file's definitions.
    """
    root = None
    for f in files:
        if not f.hunks:
            continue
        if f.status == "deleted":
            for h in f.hunks:
                h.new_file = []
            continue
        root = root or _repo_root()
        lines = _read_new_file(root, f.new_path)
        if lines is None:
            continue
        defs = None
        for h in f.hunks:
            m = HUNK_HEADER_RE.match(h.header)
            if not m:
                continue
            n = int(m.group(3))
            ok = _new_side_end(h) <= len(lines)
            for kind, text in h.body:
                if not ok:
                    break
                if kind in (" ", "+"):
                    ok = n - 1 < len(lines) and lines[n - 1] == text.rstrip("\r")
                    n += 1
            if ok:
                h.new_file = lines
                if h.python:
                    defs = _python_definitions(lines) if defs is None else defs
                    h.new_file_defs = defs


def triage(diff_text, rules):
    """Sort every hunk of a diff: one item per hunk with its pile, reason, rule
    and every signal that fired.
    """
    results = []
    files = parse_diff(diff_text)
    attach_new_files(files)
    for f in files:
        is_test = _is_test_path(f.path, rules)
        rename_signal = detect_pure_rename(f)
        if rename_signal:
            results.append(
                {
                    "file": f.path,
                    "lines": None,
                    "lines_side": None,
                    "pile": rename_signal.pile,
                    "reason": rename_signal.reason,
                    "rule": rename_signal.rule,
                    "signals": [vars(rename_signal)],
                    "status": f.status,
                    "_is_test": is_test,
                    "_hunk": None,
                }
            )
            continue
        if f.is_binary and not f.hunks:
            binary_signal = classify_file_path(f.path, rules)
            if not binary_signal or binary_signal.rule not in GENERATED_RULES:
                # A binary lockfile (bun.lockb) is still a lockfile.
                binary_signal = Signal("look", "Binary file changed; contents cannot be inspected as text.", "binary_file")
            results.append(
                {
                    "file": f.path,
                    "lines": None,
                    "lines_side": None,
                    "pile": binary_signal.pile,
                    "reason": binary_signal.reason,
                    "rule": binary_signal.rule,
                    "signals": [vars(binary_signal)],
                    "status": f.status,
                    "_is_test": is_test,
                    "_hunk": None,
                }
            )
            continue
        no_hunks_signal = detect_no_hunks(f)
        if no_hunks_signal:
            results.append(
                {
                    "file": f.path,
                    "lines": None,
                    "pile": no_hunks_signal.pile,
                    "reason": no_hunks_signal.reason,
                    "rule": no_hunks_signal.rule,
                    "signals": [vars(no_hunks_signal)],
                    "status": f.status,
                    "_hunk": None,
                }
            )
            continue
        for h in f.hunks:
            best, signals = classify_hunk(f, h, rules)
            # A deleted file has no lines left to point at.
            changed = None if f.status == "deleted" else h.changed_lines()
            results.append(
                {
                    "file": f.path,
                    "lines": f"{changed[1]}-{changed[2]}" if changed else None,
                    "lines_side": changed[0] if changed else None,
                    "pile": best.pile,
                    "reason": best.reason,
                    "rule": best.rule,
                    "signals": [vars(s) for s in signals],
                    "status": f.status,
                    "_is_test": is_test,
                    "_hunk": h,
                }
            )
    return results


def summarize(items):
    counts = {"stop": 0, "look": 0, "skim": 0}
    for item in items:
        counts[item["pile"]] += 1
    return counts


# ============================================================================
# READING ORDER AND ROWS
#
# Turns sorted hunks into one row per file, in the order to read them, and
# suggests how to split a large change.
# ============================================================================


MAX_SPLIT_GROUPS = 4


def _group_dir(file_path):
    parent = str(Path(file_path).parent)
    return "" if parent == "." else parent.replace(os.sep, "/")


def _common_dir(a, b):
    """The deepest folder two folders share, or "" when they share none."""
    common = []
    for x, y in zip(a.split("/"), b.split("/")):
        if x != y:
            break
        common.append(x)
    return "/".join(common)


def _dir_label(dir_path):
    return dir_path + "/"


def _merge_groups(groups, a, b):
    """Merge the groups in folders a and b into one in the folder they
    share, with every other group inside that folder."""
    common = _common_dir(a, b)
    files = set()
    for g in [g for g in groups if g in (a, b) or _contains(common, g)]:
        files |= groups.pop(g)
    groups[common] = files


def _contains(folder, other):
    """True when other is folder or sits inside it."""
    return other == folder or other.startswith(folder + "/")


def _closest_group(groups, d):
    """The other group whose folder shares the deepest folder with d: on a
    tie the smaller group, then the first by folder. None when no other
    group shares a folder with d, or when the shared folder holds a third
    group of two or more files: "internal/" next to "internal/config/"
    reads as if one held the other. (Lone files there join the merge.)"""
    best = None
    for other in sorted(groups):
        if other == d:
            continue
        common = _common_dir(d, other)
        if not common or any(_contains(common, g) and len(groups[g]) > 1 for g in groups if g not in (d, other)):
            continue
        key = (-common.count("/") - 1, len(groups[other]))
        if best is None or key < best[0]:
            best = (key, other)
    return best[1] if best else None


def _coarsen_groups(file_paths):
    """Group files by folder. Returns (groups, others): groups maps a folder
    to its files, and others lists the files in no group.

    Files at the top of the repository are others. A folder's group takes
    in the files of folders inside it (src/ and src/sub/ make one src/
    group). Then a folder with one file
    merges with the group that shares the deepest folder with it (a lone
    .github/pull_request_template.md joins .github/workflows/ as .github/);
    when no group shares a folder with it, or the shared folder holds a
    third group of two or more files, its file is one of the others. Then, while there are more
    than MAX_SPLIT_GROUPS groups, the two that share the deepest folder
    merge, taking in any group inside that folder; when no two share one,
    the smallest groups' files become others. So no merge makes a group
    whose folder holds another group.
    """
    groups, others = {}, []
    for f in sorted(file_paths):
        d = _group_dir(f)
        if d:
            groups.setdefault(d, set()).add(f)
        else:
            others.append(f)

    # A folder's group takes in the groups of folders inside it.
    for d in sorted(groups, key=len):
        if d in groups:
            for inner in [g for g in groups if g != d and _contains(d, g)]:
                groups[d] |= groups.pop(inner)

    while True:
        lone = next((d for d in sorted(groups) if len(groups[d]) < 2), None)
        if lone is None:
            break
        other = _closest_group(groups, lone)
        if other is None:
            others.extend(groups.pop(lone))
        else:
            _merge_groups(groups, lone, other)

    while len(groups) > MAX_SPLIT_GROUPS:
        pairs = [(a, b) for a in sorted(groups) for b in sorted(groups) if a < b and _common_dir(a, b)]
        if pairs:
            a, b = max(pairs, key=lambda p: _common_dir(*p).count("/"))
            _merge_groups(groups, a, b)
        else:
            smallest = min(sorted(groups), key=lambda d: len(groups[d]))
            others.extend(groups.pop(smallest))

    return groups, sorted(others)


def _split_groups(items, rows):
    """The suggested split: (groups, others). groups is a list of (label,
    file count) in reading order: the group whose file comes first in READ IN
    THIS ORDER comes first, and groups with no file there come last. others
    lists every file in no group, so each file is counted once.
    """
    files = {i["file"] for i in items}
    groups, others = _coarsen_groups(files)
    rank = {row_file: k for k, row_file in enumerate(_files_in_read_order(rows))}
    def first(d):
        return min((rank.get(f, len(rank)) for f in groups[d]), default=len(rank)), d
    return [(_dir_label(d), len(groups[d])) for d in sorted(groups, key=first)], others


def _files_in_read_order(rows):
    """Files in the order READ IN THIS ORDER first shows them, each once."""
    order = []
    for row in rows:
        for f in row["files"]:
            if f not in order:
                order.append(f)
    return order


# How many files in no group the split names before it says "and N more".
OTHER_FILES_LISTED = 5


# The "plus N other files" line wraps to at most this many lines, naming fewer files to fit.
OTHERS_MAX_LINES = 2


def _others_lines(other_files):
    """The split's printed lines for the files in no group (see
    _others_line), wrapped at TEXT_WIDTH to at most OTHERS_MAX_LINES lines:
    fewer paths are named when more would not fit.
    """
    for listed in range(min(len(other_files), OTHER_FILES_LISTED), -1, -1):
        wrapped = textwrap.wrap(
            _others_line(other_files, listed), TEXT_WIDTH, initial_indent="  ", subsequent_indent="    ", break_on_hyphens=False
        )
        if len(wrapped) <= OTHERS_MAX_LINES:
            break
    return wrapped


def _others_line(other_files, listed=OTHER_FILES_LISTED):
    """The split's line for the files in no group: their count, then up to
    `listed` paths. "top-level" only when every one of them is.

    Example: ["CHANGELOG.md", "README.md"] -> "plus 2 top-level files:
    CHANGELOG.md, README.md"; ["CHANGELOG.md", "docs/about.md"] -> "plus 2
    other files: CHANGELOG.md, docs/about.md".
    """
    n = len(other_files)
    word = "file" if n == 1 else "files"
    kind = "top-level" if all("/" not in f for f in other_files) else "other"
    if not listed:
        return f"plus {n} {kind} {word}"
    paths = ", ".join(other_files[:listed])
    more = f" and {n - listed} more" if n > listed else ""
    return f"plus {n} {kind} {word}: {paths}{more}"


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


# Matches the new_function reason, with one name or a list:
# "New function a() added." or "New functions a(), b() and c() added."
NEW_FUNCTION_REASON_RE = re.compile(r"^New (functions?) (.+\)(?: and \d+ more)?) added\.$")


# Describer reasons start with the name of the code they describe, which keeps
# its case. Only these English openings are lowercased mid-sentence.
LOWERCASE_OPENINGS = ("The code ", "Changes ", "Puts ")


RULE_TO_PHRASE = {
    "removed_assertion": "assertions removed or changed",
    "new_test_function": "new tests",
    "new_assertion": "new assertions",
    "new_test_file": "new file in tests",
    "dependency_manifest": "new dependency",
    "broad_except": "broad exception handler added",
}


# The first word of a text: letters, digits and the characters names use.
FIRST_WORD_RE = re.compile(r"[\w.'-]*")


def lower_first(text):
    """Lowercase a reason's first letter so it can follow another in a row.

    A first word that is an acronym or has another capital after its first
    letter keeps its case.

    Example: "Changes Page" -> "changes Page"; "CI or deployment
    configuration" and "JSON values" stay as they are.
    """
    word = FIRST_WORD_RE.match(text).group(0)
    if any(c.isupper() for c in word[1:]):
        return text
    return text[:1].lower() + text[1:]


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
            return f"new {m.group(1)} {m.group(2)} added"
        return "new functions added"
    phrase = RULE_TO_PHRASE.get(rule)
    if phrase:
        return phrase
    reason = item["reason"].rstrip(".")
    if not reason:
        return None
    if rule in DESCRIBER_RULES and not reason.startswith(LOWERCASE_OPENINGS):
        return reason
    return lower_first(reason)


# A reason from matched_reason: the rule's label, then what it matched.
MATCHED_REASON_RE = re.compile(r"^(.+?): matched ")


def _matched_names(item):
    """The names the item's rule matched in the code, from its signal."""
    for sig in item.get("signals", []):
        if sig["rule"] == item["rule"]:
            matched = sig.get("matched", [])
            # A new definition matched by its own name is not listed: the row does not list new definitions.
            named = {(m["name"], m["line"]) for m in matched if m["where"] == "definition"}
            return [m["name"] for m in matched if m["where"] in CODE_MATCHES and (m["name"], m["line"]) not in named]
    return []


class _NamesPhrase:
    """A phrase that lists names, such as "changes a, b, c and 4 more". A row
    can list fewer of them to stay within MAX_ROW_LINES.

    With limit 0 it gives only the count: "adds 2 functions".

    With more set, the noun follows the count: "and 1 more function".

    Example: _NamesPhrase("adds ", ["a()", "b()", "c()"], more=True, noun="function").text(1)
    -> "adds a() and 2 more functions".
    """

    def __init__(self, prefix, names, more=False, noun="name"):
        self.prefix = prefix
        self.names = list(names)
        self.more = more
        self.noun = noun

    def copy(self):
        twin = copy.copy(self)
        twin.names = list(self.names)
        return twin

    def text(self, limit):
        if limit == 0:
            n = len(self.names)
            return f"{self.prefix}{n} {self.noun}{'' if n == 1 else 's'}"
        listed = _join_names(self.names, limit=limit)
        extra = len(self.names) - limit
        if not self.more or extra <= 0:
            return self.prefix + listed
        return f"{self.prefix}{listed} {self.noun}{'' if extra == 1 else 's'}"


class _Detail(str):
    """A specific describer phrase ("want_bytes now uses replace instead of
    strict"). A row can leave it out to fit; its subject then joins the
    row's "changes ..." list.
    """

    def __new__(cls, text, subject):
        obj = super().__new__(cls, text)
        obj.subject = subject
        return obj


# How many matched names a row gives. Past that it gives none: a list of
# identifiers tells a stranger little, and a count tells them less.
MATCHED_NAMES_SHOWN = 2


# Sign-in labels and how a row says what they matched.
CREDENTIAL_NAMES = "uses credential names"


class _MatchedPhrase(_NamesPhrase):
    """A rule's label and up to MATCHED_NAMES_SHOWN of the names it
    matched, in plain words. More names than that, or limit 0, gives the
    label alone.

    Example: ("data deletion statement", ["DELETE FROM"]) -> "data deletion
    statement (DELETE FROM)"; ("uses credential names", ["AuthConfig"]) ->
    "uses credential names such as AuthConfig".
    """

    def __init__(self, label, names, such_as):
        super().__init__(label, names)
        self.such_as = such_as

    def text(self, limit):
        if not self.names or len(self.names) > min(limit, MATCHED_NAMES_SHOWN):
            return self.prefix
        listed = _join_names(self.names, limit=len(self.names))
        return f"{self.prefix} such as {listed}" if self.such_as else f"{self.prefix} ({listed})"


def _matched_phrase(label, names):
    """A row's phrase for a rule that matched names: its label, lowercased,
    and the names merged across the file's hunks, without line numbers (the
    row gives the lines). A sign-in Stop label says which credential names
    it saw too.

    Example: ("Uses credential names", ["accessToken"]) -> a phrase that
    reads "uses credential names such as accessToken"; ("Authentication
    logic", ["password"]) -> "authentication logic, uses credential names
    such as password".
    """
    label = lower_first(label)
    if label == CREDENTIAL_NAMES:
        return _MatchedPhrase(label, names, such_as=True)
    if label in ("authentication logic", "authentication module"):
        return _MatchedPhrase(f"{label}, {CREDENTIAL_NAMES}", names, such_as=True)
    return _MatchedPhrase(label, names, such_as=False)


# "Changes NAME; ..." or "Changes NAME." from describe_identifiers / the default.
CHANGES_NAME_RE = re.compile(r"^Changes (?!code\b)([\w$.]+)[;.]")


SPECIFIC_DESCRIBER_RULES = frozenset({"identifier_swap", "wrapped_in_condition", "return_changed", "added_locals"})


# How many names of one kind a row lists before it says "and N more".
NAMES_PER_PHRASE = 3


def _signal(item):
    """The signal that gave the item its rule, as a dict; {} when there is none."""
    return next((s for s in item.get("signals", []) if s["rule"] == item["rule"]), {})


def _new_function_names(items):
    names = []
    for it in sorted(items, key=_item_start):
        for sig in it.get("signals", []):
            if sig["rule"] != "new_function":
                continue
            for name in sig.get("names", []):
                if name not in names:
                    names.append(name)
    return names


def _specific_subject(phrase):
    """The name a specific describer phrase is about, or None for one about
    "the code" or "existing code".

    Example: "price's return value changes" -> "price".
    """
    if phrase.startswith(("the code ", "puts ")):
        return None
    return re.sub(r"'s$", "", phrase.split(" ", 1)[0])


def _specific_operation(phrase):
    """What a specific phrase says, without the name it is about.

    Example: "render_text now calls _hunk_count instead of len" -> "now calls _hunk_count instead of len".
    """
    subject = _specific_subject(phrase)
    if subject is None:
        return re.sub(r"^(the code|puts existing code) ", "", phrase)
    return phrase.split(" ", 1)[1] if " " in phrase else ""


def _file_group_reason(file_items, file_status):
    """One pile and the phrases of one short reason for every hunk in a file.

    The file is STOP if any hunk is STOP. The reason has at most one phrase of
    each kind, in this order: rule phrases (assertions removed, new dependency,
    ...), a specific describer phrase (identifier swapped, wrapped in a
    condition, ...), new functions, the functions or constants changed, new
    tests. Names are merged across hunks; the row caps how many it shows. A
    specific phrase is kept only when it is the file's one: several of them
    read alike ("a now calls x instead of y", "b now calls x instead of y"),
    so their names join the "changes" list instead. A test file's helper
    functions are not listed when it has new tests; "new tests" covers them. A file with nothing to
    say falls back to "changes code" (or
    "changes JSON values" and the like for a data file).

    Returns (pile, phrases): each phrase is a string or a _NamesPhrase.
    """
    stop_items = [i for i in file_items if i["pile"] == "stop"]
    look_items = [i for i in file_items if i["pile"] == "look"]
    file_pile = "stop" if stop_items else "look"
    primary_items = stop_items if file_pile == "stop" else look_items
    path = file_items[0]["file"]
    is_test = file_items[0].get("_is_test", False)

    rule_phrases, specific, new_tests = [], [], False
    # Definitions hunks remove whole, and classes and other names they add.
    removed_names, added_definitions = [], []
    # Names from "changes NAME" reasons and from specific phrases, in line order.
    changed, changes_names, specific_names = [], set(), set()
    # Rules whose reasons name what they matched: one phrase per label, names merged.
    matched_by_label = {}
    for it in sorted(primary_items, key=_item_start):
        rule = it["rule"]
        if rule == "new_test_function":
            new_tests = True
        elif rule == "new_function":
            # Other names the hunk adds or changes alongside its new functions.
            functions = set(_signal(it).get("names", []))
            hunk = it.get("_hunk")
            deleted = _deleted_definition_lines(hunk) if hunk else set()
            gone = {_definition_name(hunk.body[i][1]) for i in deleted} if hunk else set()
            for n, state, _ in _changed_definitions(hunk) if hunk else []:
                if n in functions:
                    continue
                kept = {"added": added_definitions, "changed": changed}.get(state, removed_names)
                if n in gone:
                    kept = removed_names
                if n not in kept:
                    kept.append(n)
                if kept is changed:
                    changes_names.add(n)
        elif rule in SPECIFIC_DESCRIBER_RULES:
            phrase = it["reason"].rstrip(".")
            if phrase.startswith(LOWERCASE_OPENINGS):
                phrase = lower_first(phrase)
            if phrase not in specific:
                specific.append(phrase)
                subject = _specific_subject(phrase)
                if subject:
                    specific_names.add(subject)
                    if subject not in changed:
                        changed.append(subject)
        elif rule == "removed_definition":
            removed_names.extend(n for n in _signal(it).get("names", []) if n not in removed_names)
        elif rule in DESCRIBER_RULES or rule == "default":
            sig = _signal(it)
            m = CHANGES_NAME_RE.match(it["reason"])
            for name in sig.get("names") or ([m.group(1)] if m else []):
                changes_names.add(name)
                if name not in changed:
                    changed.append(name)
            for d in sig.get("matched", []):
                kept = added_definitions if d["where"] == "definition" else removed_names
                if d["name"] not in kept:
                    kept.append(d["name"])
        elif rule not in RULE_TO_PHRASE and MATCHED_REASON_RE.match(it["reason"]):
            label = MATCHED_REASON_RE.match(it["reason"]).group(1)
            if label not in matched_by_label:
                matched_by_label[label] = []
                rule_phrases.append(("matched", label))
            names = matched_by_label[label]
            names.extend(n for n in _matched_names(it) if n not in names)
        else:
            phrase = _canonical_phrase(it, file_status)
            if phrase and phrase not in rule_phrases:
                rule_phrases.append(phrase)
    rule_phrases = [_matched_phrase(p[1], matched_by_label[p[1]]) if isinstance(p, tuple) else p for p in rule_phrases]
    if file_pile == "look":
        new_tests = new_tests or any(i["rule"] == "new_test_function" for i in look_items)

    # Phrases that say the same thing about different names ("a now calls x
    # instead of y", "b now calls x instead of y") fold into the "changes"
    # list. A phrase about NAME says the same as "changes NAME" at greater
    # length, so it is dropped when the row will also say "changes NAME".
    operations = Counter(_specific_operation(ph) for ph in specific)
    folded = {_specific_subject(ph) for ph in specific if operations[_specific_operation(ph)] > 1}
    specific = [
        _Detail(ph, _specific_subject(ph))
        for ph in specific
        if operations[_specific_operation(ph)] == 1 and _specific_subject(ph) not in changes_names
    ]
    kept_subjects = {ph.subject for ph in specific}
    named = [n for n in changed if n in changes_names or (n in folded and n not in kept_subjects)]
    if len(specific) + len(named) > NAMES_PER_PHRASE:
        # A row names at most three changed definitions: past that, the
        # specific phrases' names join the "changes" list too.
        folded |= kept_subjects
        specific = []
        named = [n for n in changed if n in changes_names or n in folded]
    changed = named
    phrases = list(rule_phrases) + specific
    # In a test file, "new tests" covers the helpers it adds; without new tests the helpers are named.
    skip_new = is_test and any(
        s["rule"] in ("new_test_function", "new_test_file") for it in file_items for s in it.get("signals", [])
    )
    new_names = [] if skip_new else [f"{n}()" for n in _new_function_names(file_items)]
    new_names += [] if skip_new else [n for n in added_definitions if f"{n}()" not in new_names]
    # "authentication logic" already covers the definitions it matched; their names stay out of the reason.
    sign_in_names = {n for it in file_items for sig in it.get("signals", []) if sig["rule"] == "auth_definition" for n in sig.get("names", [])}
    defines_functions = bool(new_names)
    new_names = [n for n in new_names if (n[:-2] if n.endswith("()") else n) not in sign_in_names]
    # "and 2 more functions" when every new name is a function, else "and 2 more definitions".
    new_noun = "function" if all(n.endswith("()") for n in new_names) else "definition"
    if file_status == "deleted":
        if not phrases:
            phrases.append("deleted file")
    elif file_status == "added":
        if defines_functions and file_pile == "stop":
            # The Stop reason already says what matters; the new names are in the file.
            phrases.append("new file")
        elif new_names:
            phrases.append(_NamesPhrase("new file with ", new_names, more=True, noun=new_noun))
        elif not phrases and not new_tests:
            phrases.append("new file")
    elif new_names:
        verb = "also adds " if file_pile == "stop" else "adds "
        phrases.append(_NamesPhrase(verb, new_names, more=True, noun=new_noun))
    changed = [n for n in changed if f"{n}()" not in new_names and n not in new_names and n not in removed_names]
    if changed and file_status != "added":
        phrases.append(_NamesPhrase("changes ", changed, noun="definition"))
    if removed_names and file_status != "deleted":
        phrases.append(_NamesPhrase("removes ", removed_names, noun="definition"))
    if new_tests and "new tests" not in phrases:
        phrases.append("new tests")

    if not phrases and file_pile == "look":
        # Nothing more specific to say, so give the general reason the file is in Look.
        phrases.append(data_change_reason(path) or "changes code")
    return file_pile, phrases


def _line_range_text(lines):
    """Say a "start-end" range in words: "lines 1-112", or "line 12" when it is one line."""
    start, _, end = lines.partition("-")
    return f"line {start}" if start == end else f"lines {lines}"


def _single_line_ref(lines):
    """A "start-end" range for a file:line reference: "12" when it is one line, else unchanged."""
    if not lines:
        return lines
    start, _, end = lines.partition("-")
    return start if start == end else lines


# How many line numbers a row gives before it says "+N more".
LINES_PER_ROW = 5


def _lines_clause(file_items, limit=LINES_PER_ROW):
    """Say where a file's changes are, for its row in the report.

    Each side of the diff with one hunk gives that hunk's range: "lines
    10-14" or "line 12", and "removed lines 11-12" or "removed line 12" for
    a hunk that only removes lines. A side with several hunks gives the line
    each one starts on. New-file lines come first, then removed lines. At
    most `limit` numbers are given; "+N more" counts the hunks left out.
    Example: "lines 8, 30; removed line 41", or "lines 8, 30, 52, 77, 90 +3 more".
    """
    lined = [i for i in file_items if i["lines"]]
    sides = []
    for side, label in (("new", ""), ("old", "removed ")):
        side_items = sorted((i for i in lined if (i.get("lines_side") or "new") == side), key=_item_start)
        if len(side_items) == 1:
            sides.append((label, [_line_range_text(side_items[0]["lines"])], True))
        elif side_items:
            sides.append((label, [str(_item_start(i)) for i in side_items], False))
    parts, shown, hidden = [], 0, 0
    for label, numbers, is_range in sides:
        room = max(limit - shown, 0)
        hidden += max(len(numbers) - room, 0)
        numbers = numbers[:room]
        shown += len(numbers)
        if not numbers:
            continue
        parts.append(label + (numbers[0] if is_range else "lines " + ", ".join(numbers)))
    text = "; ".join(parts)
    return f"{text} +{hidden} more" if hidden else text


# Where a file sits in the reading order, within its pile: the code that
# ships, then config and data, then docs and examples, then tests.
ROLE_ORDER = ("code", "config", "docs", "tests")


def file_role(path, is_test=False):
    """Return where a file goes in the reading order: code, config, docs or tests.

    is_test comes from triage, which checks the path against the rules in use.
    """
    if is_test:
        return "tests"
    if _is_example_path(path) or re.search(r"\.(md|rst|txt)$", path):
        return "docs"
    if CODE_FILE_RE.search(path):
        return "code"
    return "config"


# Names too common to say one file uses another's code.
COMMON_NAMES = frozenset({"__init__", "__call__", "main", "run", "get", "set", "new", "default", "init", "test", "setup"})


def _defined_names(file_items):
    """Functions, classes and constants the file's hunks define or change."""
    names = set()
    for it in file_items:
        hunk = it.get("_hunk")
        if hunk is None:
            continue
        for sig in it.get("signals", []):
            names.update(sig.get("names", []) if sig["rule"] in ("new_function", "auth_definition") else [])
        for i, (kind, text) in enumerate(hunk.body):
            if kind == "+" and i not in hunk.prose:
                name = _definition_name(text)
                if name:
                    names.add(name)
        enclosing = enclosing_definition(hunk)
        if enclosing:
            names.add(enclosing)
    return {n for n in names if len(n) >= 4 and n not in COMMON_NAMES}


def _used_names(file_items):
    used = set()
    for it in file_items:
        hunk = it.get("_hunk")
        if hunk is not None:
            used.update(_identifiers(hunk.added_code + hunk.removed_code))
    return used


def _changed_line_count(file_items):
    return sum(len(it["_hunk"].added) + len(it["_hunk"].removed) for it in file_items if it.get("_hunk") is not None)


# A row of the report is at most this many lines.
MAX_ROW_LINES = 4


def _reason_units(phrases, limits, lines_text):
    """The pieces a row's reason wraps by: one per phrase, ending in its separator, then the lines.

    Example: (["new tests"], [None], "lines 1-5") -> ["new tests,", "lines 1-5"].
    """
    texts = [p.text(limit) if isinstance(p, _NamesPhrase) else p for p, limit in zip(phrases, limits)]
    if lines_text:
        texts.append(lines_text)
    return [t + (";" if i < len(phrases) - 1 else ",") if i < len(texts) - 1 else t for i, t in enumerate(texts)]


def _drop_detail(phrases, limits):
    """Leave out the last _Detail phrase; its subject joins the "changes" list."""
    k = max(k for k, p in enumerate(phrases) if isinstance(p, _Detail))
    subject = phrases.pop(k).subject
    limits.pop(k)
    if not subject:
        return
    changes = next((p for p in phrases if isinstance(p, _NamesPhrase) and p.prefix == "changes "), None)
    if changes is None:
        at = next((k for k, p in enumerate(phrases) if p == "new tests"), len(phrases))
        phrases.insert(at, _NamesPhrase("changes ", [subject], noun="definition"))
        limits.insert(at, NAMES_PER_PHRASE)
    elif subject not in changes.names:
        changes.names.insert(0, subject)


def _fit_reason(phrases, file_items, width, max_lines=MAX_ROW_LINES):
    """The pieces of a row's reason, shortened until it wraps at width to at
    most max_lines lines. Specific phrases go first, the last first. Then name
    lists shrink, the last list in the row first, down to one name each;
    then the row gives fewer line numbers; then phrases after the first are
    left out; then name lists give only their count. A row that is still too
    long is cut at max_lines lines, ending in "...".
    """
    phrases = [p.copy() if isinstance(p, _NamesPhrase) else p for p in phrases]
    limits = [NAMES_PER_PHRASE if isinstance(p, _NamesPhrase) else None for p in phrases]
    line_limit = LINES_PER_ROW
    while True:
        units = _reason_units(phrases, limits, _lines_clause(file_items, line_limit))
        wrapped = _wrap_units(units, width)
        if _fits(wrapped, width, max_lines):
            return units
        shrinkable = [k for k, p in enumerate(phrases) if limits[k] and min(limits[k], len(p.names)) > 1]
        if any(isinstance(p, _Detail) for p in phrases):
            _drop_detail(phrases, limits)
        elif shrinkable:
            k = shrinkable[-1]
            limits[k] = min(limits[k], len(phrases[k].names)) - 1
        elif line_limit > 1:
            line_limit = max(line_limit - 2, 1)
        elif len(phrases) > 1:
            phrases.pop()
            limits.pop()
        elif limits and limits[0]:
            limits[0] = 0
        else:
            return _hard_cut(units, width, max_lines)


def _fits(wrapped, width, max_lines):
    return len(wrapped) <= max_lines and all(len(line) <= width for line in wrapped)


def _hard_cut(units, width, max_lines):
    """A reason cut to fit: wrapped at width, breaking a name longer than a
    line, and cut at max_lines lines ending in "..." when it is longer."""
    wrapped = textwrap.wrap(" ".join(units), width, break_on_hyphens=False)
    if len(wrapped) <= max_lines:
        return wrapped
    last = textwrap.shorten(wrapped[max_lines - 1], width - 4, placeholder="") if width > 4 else ""
    return wrapped[: max_lines - 1] + [last + " ..."]


def _row_from_file(file_path, file_items):
    file_status = file_items[0].get("status", "modified")
    file_pile, phrases = _file_group_reason(file_items, file_status)

    return {
        "pile": file_pile,
        "location": file_path,
        "files": [file_path],
        # Fitted to the row's width by _fit_rows.
        "reason_lines": None,
        "_phrases": phrases,
        "sort_key": (file_path, 0),
        "role": file_role(file_path, file_items[0].get("_is_test", False)),
        "size": _changed_line_count(file_items),
        "_items": file_items,
    }


def _file_rows(remaining_items):
    by_file = {}
    for it in remaining_items:
        by_file.setdefault(it["file"], []).append(it)
    return [_row_from_file(file_path, file_items) for file_path, file_items in sorted(by_file.items())]


# The longest line of code a row quotes before it cuts the line short.
MAX_QUOTED_CHARS = 40


def _shorten(code, limit=MAX_QUOTED_CHARS):
    """A line of code short enough to quote in a row: cut at limit, ending in "...".

    Example: a 60-character line -> its first 37 characters and "...".
    """
    return code if len(code) <= limit else code[: limit - 3] + "..."


def _group_reason(chosen_items, quoted_chars=MAX_QUOTED_CHARS):
    """A collapsed group's two sentences, quoting lines cut at quoted_chars."""
    hunk = chosen_items[0]["_hunk"]
    removed_line = _shorten(_normalized_nonblank(hunk.removed)[0], quoted_chars)
    added_line = _shorten(_normalized_nonblank(hunk.added)[0], quoted_chars)
    repr_item, spot_items = chosen_items[0], chosen_items[1:3]
    first, second, third = _group_file_names([i["file"] for i in chosen_items])[:3]
    line1 = f"Same change in each: {removed_line} removed, {added_line} added."
    line2 = f"Read {first}:{_single_line_ref(repr_item['lines'])}; spot-check {second} and {third}."
    return [line1, line2]


def _group_file_names(paths):
    """Short names for every file in a collapsed group: each file's name,
    or, when any two files in the group share a name, each path below the
    folder the row shows (see _group_folder).

    Example: ["api/a/handler.py", "api/b/handler.py"] -> ["a/handler.py", "b/handler.py"].
    """
    names = [Path(p).name for p in paths]
    if len(set(names)) == len(names):
        return names
    folder = _group_folder(paths)
    return [p if folder in ("", ".") else os.path.relpath(p, folder).replace(os.sep, "/") for p in paths]


def _group_folder(paths):
    """The folder every file in a collapsed group sits in, "" or "." for the root."""
    return os.path.commonpath([str(Path(p).parent) for p in paths])


def _row_from_group(chosen_items):
    files = [i["file"] for i in chosen_items]
    common_dir = _group_folder(files)
    label = "(root)" if common_dir in ("", ".") else common_dir.replace(os.sep, "/") + "/"

    location = f"{label} ({len(files)} files)"
    return {
        "pile": "look",
        "location": location,
        "files": files,
        "reason_lines": _group_reason(chosen_items),
        "sort_key": (label, 0),
        "role": file_role(files[0], chosen_items[0].get("_is_test", False)),
        "size": _changed_line_count(chosen_items),
        "_items": chosen_items,
    }


def build_rows(items):
    stops = [i for i in items if i["pile"] == "stop"]
    looks = [i for i in items if i["pile"] == "look"]
    collapsed_groups, _ = find_collapse_groups(looks)

    def order(r):
        return (ROLE_ORDER.index(r["role"]), not r["used_elsewhere"], -r["size"], r["sort_key"])

    while True:
        used_ids = {id(i) for g in collapsed_groups for i in g}
        remaining = [i for i in (stops + looks) if id(i) not in used_ids]
        rows = _file_rows(remaining)
        rows.extend(_row_from_group(g) for g in collapsed_groups)
        _mark_used_elsewhere(rows)
        stop_rows = sorted((r for r in rows if r["pile"] == "stop"), key=order)
        look_rows = sorted((r for r in rows if r["pile"] == "look"), key=order)
        rows = stop_rows + look_rows
        unfit = _fit_rows(rows)
        if not unfit:
            break
        # A group whose file names do not fit its row goes back to a row per file.
        collapsed_groups = [g for g in collapsed_groups if not any(g is u for u in unfit)]
    for r in rows:
        r.pop("_items", None)
        r.pop("_phrases", None)
    return rows


# No printed line of a row is wider than TEXT_WIDTH. A long path moves the
# reason column right, but no further than MAX_REASON_COLUMN; a longer path
# gets a line of its own, with the reason under it, starting where the path
# starts.
TEXT_WIDTH = 100
MAX_REASON_COLUMN = 50


def _row_layout(rows):
    """(prefix width, location width, reason column) for a list of rows.

    The prefix is "  12. LOOK  ". Locations up to the location width share
    their first line with the reason; longer ones get a line of their own.
    """
    num_width = len(str(len(rows))) if rows else 1
    prefix = 2 + num_width + 1 + 1 + 4 + 2
    longest = max((len(r["location"]) for r in rows), default=0)
    column = min(prefix + longest + 3, MAX_REASON_COLUMN)
    return prefix, column - prefix - 3, column


def _reason_column(r, layout):
    """Where a row's reason starts: the reason column, or under the path
    when the path has a line of its own."""
    prefix, loc_width, column = layout
    return column if len(r["location"]) <= loc_width else prefix


def _fit_rows(rows):
    """Fit every row's reason to the width right of where it starts, in at
    most MAX_ROW_LINES printed lines, its own path line included. Returns
    the items of each collapsed group that does not fit even with its
    quoted lines cut short, since cutting it further would cut the names of
    the files to read.
    """
    unfit = []
    layout = _row_layout(rows)
    for r in rows:
        width = TEXT_WIDTH - _reason_column(r, layout)
        max_lines = MAX_ROW_LINES - (len(r["location"]) > layout[1])
        if r.get("_phrases") is not None:
            r["reason_lines"] = _fit_reason(r["_phrases"], r["_items"], width, max_lines)
            continue
        for chars in (MAX_QUOTED_CHARS, 30, 20, 10):
            r["reason_lines"] = _group_reason(r["_items"], chars)
            if _fits(_wrap_units(r["reason_lines"], width), width, max_lines):
                break
        else:
            unfit.append(r["_items"])
    return unfit


def _mark_used_elsewhere(rows):
    """A row is used elsewhere when another changed file's code names something this row's file defines or changes."""
    used = [_used_names(r["_items"]) for r in rows]
    for i, r in enumerate(rows):
        defined = _defined_names(r["_items"])
        r["used_elsewhere"] = bool(defined) and any(defined & u for j, u in enumerate(used) if j != i)


# ============================================================================
# OUTPUT
#
# Text, HTML and JSON reports, and the command line.
# ============================================================================


SKIM_CATEGORY_ORDER = ["imports", "comments", "formatting", "generated", "lockfile", "docs", "renames", "other"]


SKIM_RULE_TO_CATEGORY = {
    "import_only": "imports",
    "comment_only": "comments",
    "formatting_only": "formatting",
    "generated": "generated",
    "lockfile": "lockfile",
    "docs": "docs",
    "pure_rename": "renames",
}


def skim_category(item):
    return SKIM_RULE_TO_CATEGORY.get(item.get("rule"), "other")


# "and 6 more", "and 6 more functions" and "+6 more": a row does not break a line inside them.
MORE_RE = re.compile(r"(?:\band |\+)\d+ more(?: functions?| definitions?)?")
NO_BREAK = "\u00a0"


def _wrap_units(units, width):
    """Wrap a row's reason to width. A piece that fits on the current line
    goes there; otherwise it starts a new line, so a clause is not split
    across lines unless it is longer than a line by itself.

    "and 6 more" and "+6 more" stay on one line.

    Example: ["assertions removed or changed,", "lines 162, 218, 663"] at 40
    -> ["assertions removed or changed,", "lines 162, 218, 663"].
    """
    lines, current = [], ""
    for unit in units:
        unit = MORE_RE.sub(lambda m: m.group(0).replace(" ", NO_BREAK), unit)
        if current and len(current) + 1 + len(unit) <= width:
            current += " " + unit
            continue
        if current:
            lines.append(current)
        parts = textwrap.wrap(unit, width=width, break_long_words=False, break_on_hyphens=False) or [""]
        lines.extend(parts[:-1])
        current = parts[-1]
    if current:
        lines.append(current)
    return [line.replace(NO_BREAK, " ") for line in lines]


def render_rows(rows):
    """The rows as printed lines, none wider than TEXT_WIDTH (see _row_layout)."""
    layout = _row_layout(rows)
    prefix_width, loc_width, _ = layout
    num_width = prefix_width - 10
    lines = []
    for idx, r in enumerate(rows, start=1):
        prefix = f"  {idx:>{num_width}}. {r['pile'].upper().ljust(4)}  "
        column = _reason_column(r, layout)
        indent = " " * column
        wrapped = _wrap_units(r["reason_lines"], TEXT_WIDTH - column) or [""]
        location = r["location"]
        if len(location) <= loc_width:
            lines.append(f"{prefix}{location.ljust(loc_width)}   {wrapped[0]}")
            wrapped = wrapped[1:]
        else:
            room = TEXT_WIDTH - prefix_width
            if len(location) > room:
                location = "..." + location[len(location) - room + 3 :]
            lines.append(f"{prefix}{location}")
        lines.extend(f"{indent}{extra}" for extra in wrapped)
    return lines


# How each kind of Skim change reads on the Skim line, in the order it is listed.
SKIM_KIND_WORDS = {
    "imports": "imports",
    "comments": "comments",
    "docs": "docs",
    "formatting": "formatting",
    "generated": "generated files",
    "lockfile": "lockfiles",
    "renames": "renames",
    "other": "other changes",
}


# The Skim line wraps at this width, to at most SKIM_MAX_LINES lines.
SKIM_WRAP_WIDTH = 100
SKIM_MAX_LINES = 2


def _skim_files_by_kind(skims):
    """[(kind words, files)] in SKIM_KIND_WORDS order. Kinds that cover the
    same files share one entry: ("comments and docs", [...]).
    """
    by_kind = {}
    for item in skims:
        files = by_kind.setdefault(skim_category(item), [])
        if item["file"] not in files:
            files.append(item["file"])
    merged = []
    for kind in SKIM_KIND_WORDS:
        if kind not in by_kind:
            continue
        files = sorted(by_kind[kind])
        same = next((m for m in merged if m[1] == files), None)
        if same:
            same[0].append(SKIM_KIND_WORDS[kind])
        else:
            merged.append(([SKIM_KIND_WORDS[kind]], files))
    return [(_join_names(words, limit=len(words)), files) for words, files in merged]


def _file_names(paths, all_paths):
    """A file's name, or its path when another file in all_paths has the same name."""
    names = Counter(Path(p).name for p in all_paths)
    return [Path(p).name if names[Path(p).name] == 1 else p for p in paths]


def _skim_line(skims):
    """One sentence that says what can be skimmed, by kind, naming the files:
    "Skim: imports in main.py and db.py, docs in README.md." Up to three
    files per kind, then "and N more files"; fewer, down to just a count
    ("docs in 1 file"), when the line would wrap past SKIM_MAX_LINES lines.
    None when nothing is Skim.

    Example: imports in 2 files and docs in 20 -> "Skim: imports in a.py
    and b.py, docs in CHANGELOG.md, README.md, about.md and 17 more files."
    """
    kinds = _skim_files_by_kind(skims)
    if not kinds:
        return None
    all_files = sorted({i["file"] for i in skims})
    for limit in (3, 2, 1, 0):
        parts = []
        for words, files in kinds:
            names = _file_names(files, all_files)
            if limit == 0:
                listed = f"{len(names)} {'file' if len(names) == 1 else 'files'}"
            elif len(names) > max(limit, 1):
                more = len(names) - max(limit, 1)
                listed = f"{', '.join(names[:max(limit, 1)])} and {more} more {'file' if more == 1 else 'files'}"
            else:
                listed = _join_names(names, limit=len(names))
            parts.append(f"{words} in {listed}")
        text = re.sub(r"and \d+ more files?", lambda m: m.group(0).replace(" ", NO_BREAK), f"Skim: {', '.join(parts)}.")
        wrapped = textwrap.wrap(text, width=SKIM_WRAP_WIDTH, subsequent_indent="  ", break_long_words=False, break_on_hyphens=False)
        if len(wrapped) <= SKIM_MAX_LINES:
            break
    return "\n".join(wrapped).replace(NO_BREAK, " ")


def _task_line(task):
    return f"Task: {task}" if task else "Task: (not provided; pass --task to include it)"


def _hunk_count(items):
    """Count the rows that are hunks.

    A row for a file with no hunks (a rename, a mode change, a binary file)
    doesn't count.

    Example: one text hunk and one binary row -> 1.
    """
    return sum(1 for i in items if i.get("_hunk") is not None)


def _files_hunks_header(n_files, n_hunks, show_groups):
    """The report's first count: "17 files changed in 111 places.", or "1 file changed." when no place shows lines."""
    file_word = "file" if n_files == 1 else "files"
    place_word = "place" if n_hunks == 1 else "places"
    header = f"{n_files} {file_word} changed in {n_hunks} {place_word}." if n_hunks else f"{n_files} {file_word} changed."
    if show_groups:
        header += " Consider splitting it:"
    return header


def _should_show_groups(n_files, n_hunks, groups_counts):
    return (n_files >= 12 or n_hunks >= 20) and len(groups_counts) >= 2


def render_text(items, task=None):
    n_files = len({i["file"] for i in items})
    n_hunks = _hunk_count(items)
    rows = build_rows(items)
    groups, other_files = _split_groups(items, rows)
    show_groups = _should_show_groups(n_files, n_hunks, groups)

    lines = [_task_line(task), "", _files_hunks_header(n_files, n_hunks, show_groups)]
    if show_groups:
        for letter, (label, count) in zip(_group_letters(len(groups)), groups):
            lines.append(f"  {letter}. {label} ({count} files)")
        if other_files:
            lines.extend(_others_lines(other_files))

    if rows:
        lines.append("")
        lines.append("READ IN THIS ORDER")
        lines.extend(render_rows(rows))

    skim = _skim_line([i for i in items if i["pile"] == "skim"])
    if skim:
        lines.extend(["", skim])
    return "\n".join(lines)


def render_html(items, task=None):
    n_files = len({i["file"] for i in items})
    n_hunks = _hunk_count(items)
    rows = build_rows(items)
    groups, other_files = _split_groups(items, rows)
    show_groups = _should_show_groups(n_files, n_hunks, groups)
    header = _files_hunks_header(n_files, n_hunks, show_groups)

    if show_groups:
        li = "".join(f"<li><code>{html.escape(label)}</code> ({count} files)</li>" for label, count in groups)
        others = f"<p>{html.escape(_others_line(other_files))}</p>" if other_files else ""
        groups_html = f"<p>{html.escape(header)}</p><ol type=\"a\">{li}</ol>{others}"
    else:
        groups_html = f"<p>{html.escape(header)}</p>"

    rows_html = ""
    if rows:
        li = "".join(
            f'<li><strong>{html.escape(r["pile"].upper())}</strong> '
            f'<code>{html.escape(r["location"])}</code>: '
            f'{html.escape(" ".join(r["reason_lines"]))}</li>'
            for r in rows
        )
        rows_html = f"<h2>Read in this order</h2><ol>{li}</ol>"

    skim = _skim_line([i for i in items if i["pile"] == "skim"])
    skim_html = f"<p>{html.escape(' '.join(skim.split()))}</p>" if skim else ""

    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<title>focused-read report</title></head>"
        '<body style="font-family:sans-serif;max-width:60em;margin:2em auto;line-height:1.5;">'
        "<h1>focused-read report</h1>"
        f"<p>{html.escape(_task_line(task))}</p>"
        f"{groups_html}"
        f"{rows_html}"
        f"{skim_html}"
        "</body></html>"
    )


def _json_items(items):
    return [{k: v for k, v in i.items() if not k.startswith("_")} for i in items]


def to_json_obj(items, task=None):
    n_files = len({i["file"] for i in items})
    n_hunks = _hunk_count(items)
    rows = build_rows(items)
    split, _ = _split_groups(items, rows)
    show_groups = _should_show_groups(n_files, n_hunks, split)
    groups = [{"label": label, "files": count} for label, count in split] if show_groups else []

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
        # Kept for scripts that read it; the report no longer has a note.
        "note": None,
    }


NO_DIFF_MESSAGE = "No diff found in the input."


def decode_input(data):
    """Turn the input bytes into text, and say whether any bytes were bad.

    Bytes that aren't valid UTF-8 become U+FFFD. Returns (text, replaced).

    Example: b"caf\\xe9" -> ("caf\\ufffd", True).
    """
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace"), True


def _write_stdout(text):
    """Print text as UTF-8, whatever encoding the terminal uses."""
    out = getattr(sys.stdout, "buffer", None)
    if out is None:
        print(text)
        return
    out.write((text + "\n").encode("utf-8"))
    out.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diff_path", nargs="?", default=None, help="path to a diff file; omit to read from stdin")
    parser.add_argument("--text", action="store_true", help="print a plain-text summary instead of JSON")
    parser.add_argument("--html", metavar="OUT.html", help="write a static, self-contained HTML report to OUT.html; prints nothing else unless --text is given")
    parser.add_argument("--rules", default=None, help="path to rules.json (defaults to the one next to this script)")
    parser.add_argument("--task", default=None, help="one-line description of the task this diff is for")
    args = parser.parse_args(argv)

    try:
        data = Path(args.diff_path).read_bytes() if args.diff_path else getattr(sys.stdin, "buffer", sys.stdin).read()
    except OSError as e:
        print(f"Cannot read {args.diff_path}: {e.strerror or e}", file=sys.stderr)
        return 1
    diff_text, replaced = decode_input(data if isinstance(data, bytes) else data.encode("utf-8"))
    if replaced:
        print("Warning: some bytes in the input aren't valid UTF-8. They were replaced, and the review goes on.", file=sys.stderr)

    rules = load_rules(args.rules)
    try:
        items = triage(diff_text, rules)
    except DiffError as e:
        print(str(e), file=sys.stderr)
        return 1
    if not items:
        print(NO_DIFF_MESSAGE, file=sys.stderr)
        return 1

    if args.html:
        Path(args.html).write_text(render_html(items, args.task), encoding="utf-8")

    if args.text:
        _write_stdout(render_text(items, args.task))
    elif not args.html:
        _write_stdout(json.dumps(to_json_obj(items, args.task), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
