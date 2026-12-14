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


# ============================================================================
# READING THE DIFF
#
# Parses unified diff text into files and hunks. Sorts nothing.
# ============================================================================


PILE_ORDER = {"skim": 0, "look": 1, "stop": 2}


DIFF_HEADER_RE = re.compile(r"^diff --git a/(.*) b/(.*)$")


HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class Signal:
    pile: str
    reason: str
    rule: str
    # Every name the reason is about, uncapped (the reason text may say "and N more").
    names: list = field(default_factory=list)


@dataclass
class Hunk:
    header: str
    start_line: int
    end_line: int
    added: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    # Every body line in order, as (kind, text) with kind " ", "+" or "-".
    body: list = field(default_factory=list)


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
            added, removed, body = [], [], []
            while i < n and not lines[i].startswith("@@") and not lines[i].startswith("diff --git"):
                bline = lines[i]
                if bline.startswith("+") and not bline.startswith("+++"):
                    added.append(bline[1:])
                    body.append(("+", bline[1:]))
                elif bline.startswith("-") and not bline.startswith("---"):
                    removed.append(bline[1:])
                    body.append(("-", bline[1:]))
                elif bline.startswith(" "):
                    body.append((" ", bline[1:]))
                i += 1
            end_line = new_start + max(new_count - 1, 0)
            current.hunks.append(
                Hunk(header=line, start_line=new_start, end_line=end_line, added=added, removed=removed, body=body)
            )
            continue
        i += 1
    if current:
        files.append(current)
    return files


def load_rules(path=None):
    """Read rules.json. Its sections each hold a list of named rules.

    Returns {"by_name": every rule by name, "path_rules": the rules that match
    a file path, "content_rules": the rules that match changed lines}. Both
    lists follow the file's precedence list.
    """
    if path is None:
        path = Path(__file__).parent / "rules.json"
    raw = json.loads(Path(path).read_text())
    by_name = {}
    for key, section in raw.items():
        if isinstance(section, dict) and "rules" in section:
            for r in section["rules"]:
                by_name[r["name"]] = r
    ordered = [by_name[name] for name in raw["precedence"]]
    return {
        "by_name": by_name,
        "path_rules": [r for r in ordered if "path" in r],
        "content_rules": [r for r in ordered if "content" in r],
    }


def rule(rules, name):
    """One rule's settings from rules.json, by name."""
    return rules["by_name"][name]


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


def _strip_inline_comment(line):
    """The line without comments that start outside a string: /* ... */ blocks,
    and a trailing // or whitespace-# comment."""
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
        elif line.startswith("/*", i):
            end = line.find("*/", i + 2)
            if end < 0:
                return line[:i]
            line = line[:i] + " " + line[end + 2:]
            continue
        elif line.startswith("//", i) or (c == "#" and (i == 0 or line[i - 1].isspace())):
            return line[:i]
        i += 1
    return line


def _code_lines(lines):
    """Changed lines that are code: stripped, with blank and plain comment lines left out."""
    return [l.strip() for l in lines if l.strip() and not _is_plain_comment_line(l)]


CODE_FILE_RE = re.compile(r"\.(py|js|jsx|mjs|cjs|ts|tsx|go|rb|java|kt|cs|php|rs|swift)$")


def _is_test_path(path):
    return bool(re.search(r"(^|/)(test_[^/]*\.py|[^/]*_test\.py|[^/]*\.(test|spec)\.[jt]sx?|__tests__/[^/]*)$", path))


def _name_words(name):
    """Lowercase words in a camelCase, PascalCase, snake_case or kebab-case name."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", spaced)
    return [w.lower() for w in re.split(r"[^A-Za-z0-9]+", spaced) if w]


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
    seen = []
    for line in lines:
        # Strings and JSX attribute names (enabled={...}, id="...") are not names the code uses.
        for ident in IDENT_RE.findall(JSX_ATTR_RE.sub("", STRING_RE.sub('""', line))):
            if ident not in KEYWORDS and ident not in seen:
                seen.append(ident)
    return seen


# A line that starts a named definition. Used to say which function or class
# a hunk changes. Top-level const/let/var only (no indent), so a local
# variable inside a function is not mistaken for the thing being changed.
DEFINITION_RES = [
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)"),
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(\w+)"),
    re.compile(r"^(?:export\s+)?(?:const|let|var)\s+(\w+)\s*[:=]"),
    re.compile(r"^\s*(?:async\s+)?def\s+(\w+)"),
    re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)"),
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
    name git puts after the @@ header. Comment and blank lines are skipped
    when looking for the first change.
    """
    last = None
    for kind, text in hunk.body:
        name = _definition_name(text)
        if kind == " ":
            last = name or last
            continue
        if not text.strip() or _is_comment_line(text):
            continue
        return name or last or _definition_name(hunk.header.split("@@")[-1].strip())
    return None


def _join_names(names, limit=4):
    if len(names) > limit:
        names = names[:limit] + [f"{len(names) - limit} more"]
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def classify_file_path(path, rules):
    """The first path rule in rules.json (in precedence order) that matches the
    file's path, as a Signal, or None.

    Example: .github/workflows/ci.yml matches ci_config (Stop).
    """
    for r in rules["path_rules"]:
        if re.search(r["path"], path):
            return Signal(r["pile"], r["reason"], r["name"])
    return None


def classify_hunk_content(hunk, rules, path=""):
    """A Signal for every content rule in rules.json whose pattern matches the
    hunk's changed lines. A code_only rule ignores comments and imports; an
    exclude_path rule skips files its pattern matches.

    Example: an added "except:" line matches broad_except (Look).
    """
    signals = []
    added_text = "\n".join(hunk.added)
    removed_text = "\n".join(hunk.removed)
    texts = {"added": added_text, "removed": removed_text, "both": added_text + "\n" + removed_text}
    for r in rules["content_rules"]:
        if r.get("exclude_path") and re.search(r["exclude_path"], path):
            continue
        text = texts[r.get("target", "added")]
        if r.get("code_only"):
            changed = {"added": hunk.added, "removed": hunk.removed}.get(r.get("target"), hunk.added + hunk.removed)
            text = "\n".join(_strip_inline_comment(l) for l in _code_lines(changed) if not _is_import_line(l))
        if re.search(r["content"], text, re.MULTILINE):
            signals.append(Signal(r["pile"], r["reason"], r["name"]))
    return signals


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


def detect_secret(hunk, path, rules):
    """Stop on a credential value that was added; Look when the value looks like a test value.

    A named value (api_key = ..., "token": ...) counts only when it is a quoted
    string literal, or unquoted in a config/data file. A function call or bare
    identifier never counts. Known key prefixes (sk-ant-, ghp_, AKIA, ...)
    count anywhere, quoted or not. Judged by the value alone: a value holding
    a fake marker (test, example, ...) or far shorter than a real key of its
    prefix is a test value.

    Example: password = "correct horse battery staple" is a Stop;
    password = settings.DB_PASSWORD is nothing; "sk-ant-x" is a test value.
    """
    cfg = rule(rules, "secret_value")
    if not cfg:
        return None
    is_config = bool(re.search(cfg["config_file_pattern"], path))
    named = [re.compile(cfg["name_pattern"] + SECRET_QUOTED_VALUE)]
    if is_config:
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
                (fake if _is_fake_value(value, cfg) else real).append("")
        for prefix in cfg["known_prefixes"]:
            for m in re.finditer(PREFIX_BOUNDARY + prefix["pattern"], line):
                if _is_fake_value(m.group(0), cfg):
                    fake.append(prefix["label"])
                else:
                    real.append(prefix["label"])
    if real:
        labels = [l for l in real if l]
        if labels:
            return Signal("stop", f"A credential-looking value was added ({labels[0]} key).", "secret_value")
        return Signal("stop", "A credential-looking value was added.", "secret_value")
    if fake:
        return Signal("look", "Test credential values.", "test_secret_value")
    return None


# ============================================================================
# SIGN-IN -> Stop
#
# Sign-in code decides who gets in; a mistake locks people out or lets the
# wrong people in.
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


def detect_auth_definition(hunk, path, rules):
    """Stop when added code defines a function, class or type named for sign-in.

    The reason does not list the names; they are in the signal's names.

    Only code files count, and test files are left out: a loginAs() helper in a
    test is not sign-in code.

    Example: "+export function resolveAnthropicAuth(env) {" is sign-in code.
    """
    if _is_test_path(path) or not CODE_FILE_RE.search(path):
        return None
    words = set(rule(rules, "auth_definition")["words"])
    names = []
    for line in hunk.added:
        m = next((pat.match(line) for pat in AUTH_DEFINITION_RES if pat.match(line)), None)
        if m and words.intersection(_name_words(m.group(1))) and m.group(1) not in names:
            names.append(m.group(1))
    if names:
        return Signal("stop", "Sign-in code.", "auth_definition", names)
    return None


# ============================================================================
# DATA AND MIGRATIONS -> Stop
#
# Schema changes and bulk deletes are hard or impossible to undo. (Migration
# files, bulk deletes and payment code are path and content rules in
# rules.json; dropped columns are found here.)
# ============================================================================


DROP_COLUMN_TRIGGER_RE = re.compile(r"(?i)drop\s+column|removefield|remove_column|removecolumn")


DROP_COLUMN_NAME_RES = [
    re.compile(r"(?i)drop\s+column\s+[`\"\[]?(\w+)"),
    re.compile(r"(?i)removefield\([^)]*\bname\s*=\s*[\"'](\w+)[\"']", re.DOTALL),
    re.compile(r"(?i)remove_column[\s(]+:?\w+\s*,\s*:?(\w+)"),
    re.compile(r"(?i)removecolumn\([^,]+,\s*[\"'](\w+)[\"']", re.DOTALL),
]


def detect_drop_column(hunk):
    """Stop when added lines drop a database column: SQL DROP COLUMN, Django
    RemoveField, Rails remove_column, Knex/TypeORM removeColumn. Names the
    column when it can.

    Example: ALTER TABLE orders DROP COLUMN legacy_sku -> "Drops column legacy_sku."
    """
    added_text = "\n".join(hunk.added)
    if not DROP_COLUMN_TRIGGER_RE.search(added_text):
        return None
    for pat in DROP_COLUMN_NAME_RES:
        m = pat.search(added_text)
        if m:
            return Signal("stop", f"Drops column {m.group(1)}.", "drop_column")
    return Signal("stop", "Drops a column.", "drop_column")


# ============================================================================
# TESTS -> Stop, Look or Skim
#
# A test that asserts less, or is deleted, can hide a bug: Stop. A new test
# shows what the change claims: Look. Other test edits are routine: Skim.
# ============================================================================


def detect_removed_assertion(hunk, rules):
    """Stop when a hunk removes or changes an assertion line.

    Example: "-    assert total == 80".
    """
    pattern = rule(rules, "removed_assertion")["pattern"]
    if any(re.search(pattern, l) for l in hunk.removed):
        return Signal("stop", "An assertion was removed or changed.", "removed_assertion")
    return None


def detect_removed_test_function(hunk, rules):
    """Stop when a hunk removes a test function and adds none back.

    Example: a removed "def test_refund():" with no new test in its place.
    """
    pattern = rule(rules, "test_function")["pattern"]
    removed_defs = [l for l in hunk.removed if re.search(pattern, l)]
    added_defs = [l for l in hunk.added if re.search(pattern, l)]
    if removed_defs and not added_defs:
        return Signal("stop", "A test function was deleted.", "removed_test_function")
    return None


def detect_new_test_function(hunk, rules):
    """Look when a hunk adds a test function.

    Example: an added "it('refunds twice', ...)".
    """
    pattern = rule(rules, "test_function")["pattern"]
    if any(re.search(pattern, l) for l in hunk.added):
        return Signal("look", "New test functions added.", "new_test_function")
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
    removed_names = {_new_function_name(l) for l in hunk.removed} - {None}
    names = []
    for line in hunk.added:
        name = _new_function_name(line)
        if name and name not in removed_names and name not in names:
            names.append(name)
    if names:
        listed = _join_names([f"{n}()" for n in names])
        noun = "function" if len(names) == 1 else "functions"
        return Signal("look", f"New {noun} {listed} added.", "new_function", names)
    for line in hunk.added:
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
    """Every changed line pairs up with one that differs by a single identifier."""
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
    """Every removed line comes back unchanged, but inside a new condition."""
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
    return f"{_subject(name)} puts existing code behind {_join_names(unique)}."


def describe_return_changed(name, removed, added):
    """The only code change is to return lines."""
    if not removed or not added:
        return None
    if not all(re.match(r"^return\b", l) for l in removed + added):
        return None
    reason = f"{_subject(name)}'s return value changes"
    starts = [i for i in _identifiers(added) if i not in _identifiers(removed)]
    stops = [i for i in _identifiers(removed) if i not in _identifiers(added)]
    if starts:
        reason += f"; now uses {_join_names(starts)}"
    if stops:
        reason += f"; no longer uses {_join_names(stops)}"
    return reason + "."


def describe_added_locals(name, removed, added):
    """Only new local variables were added."""
    if removed or not added:
        return None
    parts = []
    for line in added:
        m = LOCAL_DECL_RE.match(line.rstrip(";"))
        if not m:
            return None
        call = CALL_RE.match(m.group(2))
        parts.append(f"{m.group(1)}, from {call.group(1)}()" if call else m.group(1))
    return f"{_subject(name)} adds {'; '.join(parts)}."


def describe_identifiers(name, removed, added):
    """Fallback: which names the changed code starts and stops using."""
    starts = [i for i in _identifiers(added) if i not in _identifiers(removed)]
    stops = [i for i in _identifiers(removed) if i not in _identifiers(added)]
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
    the first that answers wins. Comment lines are ignored throughout. Data
    files (JSON, YAML, ...) get no description.
    """
    if DATA_FILE_RE.search(path):
        return Signal("look", "Data changed.", "default")
    name = enclosing_definition(hunk)
    removed, added = _code_lines(hunk.removed), _code_lines(hunk.added)
    for rule, describer in CHANGE_DESCRIBERS:
        reason = describer(name, removed, added)
        if reason:
            return Signal("look", reason, rule)
    where = f"Changes {name}" if name else "Changes code"
    return Signal("look", f"{where}; no rule describes the change.", "default")


# ============================================================================
# SKIM
#
# Changes a reviewer can skip: imports, comments, formatting, renames, and
# files a tool wrote. (Lockfiles, generated paths, docs and test files are
# path rules in rules.json.)
# ============================================================================


def detect_import_only(hunk):
    """Skim when every changed line is an import (or blank).

    Example: "-import os" "+import os, sys".
    """
    changed = hunk.added + hunk.removed
    if not any(l.strip() for l in changed):
        return None
    if all(_is_import_line(l) for l in changed):
        return Signal("skim", "Only import statements changed.", "import_only")
    return None


def detect_comment_only(hunk):
    """Skim when every changed line is a plain comment. A comment a tool acts on
    (eslint-disable, noqa, type: ignore) does not count as plain.

    Example: "- # Old wording." "+ # New wording."
    """
    changed = [l for l in hunk.added + hunk.removed if l.strip()]
    if changed and all(_is_plain_comment_line(l) for l in changed):
        return Signal("skim", "Only comments changed.", "comment_only")
    return None


def detect_formatting_only(hunk):
    """Skim when the changed lines are the same once whitespace is stripped.

    Example: a block re-indented from 2 spaces to 4.
    """
    if not hunk.added or not hunk.removed:
        return None
    added_stripped = sorted(l.strip() for l in hunk.added)
    removed_stripped = sorted(l.strip() for l in hunk.removed)
    if added_stripped == removed_stripped:
        return Signal("skim", "Formatting only; lines are identical once whitespace is stripped.", "formatting_only")
    return None


def detect_pure_rename(file_diff):
    """Skim a file that was renamed with no change to its content.

    Example: git's "similarity index 100%" with no hunks.
    """
    if file_diff.status == "renamed" and not file_diff.hunks:
        return Signal("skim", "File renamed, no content change.", "pure_rename")
    return None


# ============================================================================
# SORTING EACH HUNK
#
# Runs every detector on a hunk; the highest pile any of them gives wins.
# ============================================================================


def classify_hunk(file_diff, hunk, rules):
    """Run every detector on one hunk. Returns the signal with the highest pile
    (the first one on a tie) and the full list of signals.
    """
    signals = []
    drop = detect_drop_column(hunk)
    if drop:
        signals.append(drop)
    # Before the content rules, so a test-value Look outranks a content-word Look.
    for s in (detect_secret(hunk, file_diff.path, rules), detect_auth_definition(hunk, file_diff.path, rules)):
        if s:
            signals.append(s)
    signals.extend(classify_hunk_content(hunk, rules, file_diff.path))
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
    comment = detect_comment_only(hunk)
    if comment:
        signals.append(comment)
    if not signals:
        signals.append(describe_change(hunk, file_diff.path))
    best = max(signals, key=lambda s: PILE_ORDER[s.pile])
    return best, signals


def triage(diff_text, rules):
    """Sort every hunk of a diff: one item per hunk with its pile, reason, rule
    and every signal that fired.
    """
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


# ============================================================================
# READING ORDER AND ROWS
#
# Turns sorted hunks into one row per file, in the order to read them, and
# suggests how to split a large change.
# ============================================================================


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


# Matches the new_function reason, with one name or a list:
# "New function a() added." or "New functions a(), b() and c() added."
NEW_FUNCTION_REASON_RE = re.compile(r"^New (functions?) (.+\)(?: and \d+ more)?) added\.$")


# Describer reasons start with the name of the code they describe, which keeps
# its case. Only these English openings are lowercased mid-sentence.
LOWERCASE_OPENINGS = ("The code ", "Changes ")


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
    return reason[0].lower() + reason[1:]


# "Changes NAME; ..." or "Changes NAME." from describe_identifiers / the default.
CHANGES_NAME_RE = re.compile(r"^Changes (?!code\b)([\w$.]+)[;.]")


SPECIFIC_DESCRIBER_RULES = frozenset({"identifier_swap", "wrapped_in_condition", "return_changed", "added_locals"})


NAMES_PER_PHRASE = 3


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


def _file_group_reason(file_items, file_status):
    """One pile and one short reason for every hunk in a file.

    The file is STOP if any hunk is STOP. The reason has at most one phrase of
    each kind, in this order: rule phrases (assertions removed, new dependency,
    ...), specific describer phrases (identifier swapped, wrapped in a
    condition, ...), new functions, the functions or constants changed, new
    tests. Names are merged across hunks and capped. A test file's helper
    functions are not listed; "new tests" covers them. A file with nothing to
    say falls back to a hunk count, or to nothing for a single hunk.
    """
    stop_items = [i for i in file_items if i["pile"] == "stop"]
    look_items = [i for i in file_items if i["pile"] == "look"]
    file_pile = "stop" if stop_items else "look"
    primary_items = stop_items if file_pile == "stop" else look_items
    path = file_items[0]["file"]
    is_test = _is_test_path(path)

    rule_phrases, specific, changed, new_tests = [], [], [], False
    for it in sorted(primary_items, key=_item_start):
        rule = it["rule"]
        if rule == "new_test_function":
            new_tests = True
        elif rule == "new_function":
            continue
        elif rule in SPECIFIC_DESCRIBER_RULES:
            phrase = it["reason"].rstrip(".")
            if phrase not in specific:
                specific.append(phrase)
        elif rule in DESCRIBER_RULES or rule == "default":
            m = CHANGES_NAME_RE.match(it["reason"])
            if m and m.group(1) not in changed:
                changed.append(m.group(1))
        else:
            phrase = _canonical_phrase(it, file_status)
            if phrase and phrase not in rule_phrases:
                rule_phrases.append(phrase)
    if file_pile == "look":
        new_tests = new_tests or any(i["rule"] == "new_test_function" for i in look_items)

    # A specific phrase about NAME says the same as "changes NAME" at greater
    # length, so it is dropped when the row will also say "changes NAME".
    specific = [ph for ph in specific if re.sub(r"'s$", "", ph.split(" ", 1)[0]) not in changed]
    phrases = list(rule_phrases) + specific
    new_names = [] if is_test else _new_function_names(file_items)
    # "sign-in code" already covers the sign-in definitions; their names stay out of the reason.
    sign_in_names = {n for it in file_items for sig in it.get("signals", []) if sig["rule"] == "auth_definition" for n in sig.get("names", [])}
    defines_functions = bool(new_names)
    new_names = [n for n in new_names if n not in sign_in_names]
    if file_status == "added":
        if defines_functions and file_pile == "stop":
            # The Stop reason already says what matters; the new names are in the file.
            phrases.append("new file")
        elif new_names:
            phrases.append("new file, new functions")
        elif not phrases and not new_tests:
            phrases.append("new file")
    elif new_names:
        noun = "function" if len(new_names) == 1 else "functions"
        listed = _join_names([f"{n}()" for n in new_names], limit=NAMES_PER_PHRASE)
        phrases.append(f"{'also adds' if file_pile == 'stop' else 'new ' + noun} {listed}" + ("" if file_pile == "stop" else " added"))
    changed = [n for n in changed if n not in new_names]
    if changed and file_status != "added":
        phrases.append(f"changes {_join_names(changed, limit=NAMES_PER_PHRASE)}")
    if new_tests and "new tests" not in phrases:
        phrases.append("new tests")

    if phrases:
        reason_text = "; ".join(phrases)
    elif file_pile == "look" and len(file_items) > 1:
        reason_text = f"{len(file_items)} hunks"
    else:
        reason_text = None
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
    "generated_path": "generated",
    "lockfile": "lockfile",
    "docs": "docs",
    "pure_rename": "renames",
}


def skim_category(item):
    return SKIM_RULE_TO_CATEGORY.get(item.get("rule"), "other")


REASON_WRAP_WIDTH = 60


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


def _skim_header(skims):
    n = len(skims)
    return f"SKIM: {n} {'hunk' if n == 1 else 'hunks'}"


def _skim_categories(skims):
    """(category, count) pairs in SKIM_CATEGORY_ORDER, empty categories left out."""
    cats = Counter(skim_category(i) for i in skims)
    return [(cat, cats[cat]) for cat in SKIM_CATEGORY_ORDER if cats.get(cat)]


def _skim_lines(skims):
    """The SKIM header, then one indented line per category with its count."""
    pairs = _skim_categories(skims)
    width = max((len(cat) for cat, _ in pairs), default=0)
    return [_skim_header(skims)] + [f"  {cat.ljust(width)}  {count}" for cat, count in pairs]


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
    lines.extend(_skim_lines(skims))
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
    skim_li = "".join(
        f"<li>{html.escape(cat)} {count}</li>" for cat, count in _skim_categories(skims)
    )
    skim_html = f"<p>{html.escape(_skim_header(skims))}</p>" + (f"<ul>{skim_li}</ul>" if skim_li else "")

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
