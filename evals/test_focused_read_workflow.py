"""Tests for .github/workflows/focused-read.yml, run through the workflow's own shell.

The repo has no YAML parser, so the test reads the workflow as text, pulls out
the `run:` script of each step by name, and runs it under bash with a stub
`python` and a stub `gh` first on PATH.
"""
import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "focused-read.yml"

SORT_STEP = "Run the base branch's focused_read.py on the diff"
SUMMARY_STEP = "Write the sort to the job summary"
COMMENT_STEP = "Create or update the comment (branches in this repository only)"

CAP = 60000
WARNING = "::warning title=focused-read::"


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def step_script(name):
    """The `run:` script of the step called `name`, as bash would receive it."""
    lines = WORKFLOW.read_text().splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == f"- name: {name}")
    step_indent = _indent(lines[start])
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].strip() and _indent(lines[i]) <= step_indent:
            end = i
            break
    step = lines[start + 1 : end]
    for i, line in enumerate(step):
        if line.strip().startswith("run:"):
            key_indent = _indent(line)
            rest = line.strip()[len("run:") :].strip()
            if rest != "|":
                script = rest
                break
            block = []
            for body in step[i + 1 :]:
                if body.strip() and _indent(body) <= key_indent:
                    break
                block.append(body)
            first = next(b for b in block if b.strip())
            cut = _indent(first)
            script = "\n".join(b[cut:] for b in block).rstrip("\n") + "\n"
            break
    else:
        raise AssertionError(f"no run: in step {name!r}")
    script = script.replace("${{ steps.diff.outputs.ok }}", "true")
    assert "${{" not in script
    return script


def sort_job_header():
    """The lines of the `sort:` job before its `steps:`."""
    lines = WORKFLOW.read_text().splitlines()
    start = next(i for i, l in enumerate(lines) if l == "  sort:")
    end = next(i for i in range(start, len(lines)) if lines[i] == "    steps:")
    return lines[start:end]


STUB_PYTHON = '#!/bin/bash\ncat "$SORT_FIXTURE"\n'
STUB_GH = """#!/bin/bash
echo "$*" >> "$RUNNER_TEMP/gh.log"
case "$*" in
  *--paginate*)
    [ "$GH_FAIL" = list ] && exit 1
    printf '%s' "$GH_IDS"
    exit 0 ;;
  *"-X PATCH"*|*"-X POST"*)
    [ "$GH_FAIL" = write ] && exit 1
    exit 0 ;;
esac
exit 0
"""


def run_steps(tmp_path, fixture, gh_ids="", gh_fail=""):
    """Run the sort, summary and comment steps. Returns (summary, comment, gh_log, stdout, exit codes)."""
    work = tmp_path / "work"
    stubs = tmp_path / "stubs"
    runner = tmp_path / "runner"
    for d in (work, stubs, runner):
        d.mkdir(parents=True)
    for name, body in (("python", STUB_PYTHON), ("gh", STUB_GH)):
        (stubs / name).write_text(body)
        (stubs / name).chmod(0o755)
    (tmp_path / "fixture.txt").write_bytes(fixture)
    summary = tmp_path / "summary.md"
    summary.write_bytes(b"")
    env = {
        **os.environ,
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(runner),
        "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_OUTPUT": str(tmp_path / "output.txt"),
        "REPO": "o/r",
        "PR": "7",
        "PR_TITLE": "t",
        "SORT_FIXTURE": str(tmp_path / "fixture.txt"),
        "GH_IDS": gh_ids,
        "GH_FAIL": gh_fail,
    }
    stdout = b""
    codes = []
    for step in (SORT_STEP, SUMMARY_STEP, COMMENT_STEP):
        done = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step_script(step)],
            cwd=work,
            env=env,
            capture_output=True,
        )
        stdout += done.stdout
        codes.append(done.returncode)
    log = runner / "gh.log"
    gh_log = log.read_text().splitlines() if log.exists() else []
    return summary.read_bytes(), (runner / "comment.md").read_bytes(), gh_log, stdout.decode(), codes


def fenced(report):
    """(payload between the fences, lines after the closing fence). The payload keeps its exact bytes."""
    marker = b"\n```\n"
    start = report.index(marker) + len(marker)
    close = report.index(b"\n```\n", start - 1)
    # The closing fence is a line of its own: the payload ends where "\n```\n" begins.
    # When the payload ends in a newline, that newline is the one before the fence.
    payload = report[start : close + 1]
    return payload, report[close + len(marker) :].decode().splitlines()


def test_workflow_bounds_output_and_reports_comment_failures(tmp_path):
    # A. The job stops after five minutes.
    assert "    timeout-minutes: 5" in sort_job_header()

    # B. Exactly 60,000 bytes: kept in full, no notice, with and without a final newline.
    line = b"x" * 99 + b"\n"
    exact = line * 600
    assert len(exact) == CAP
    no_newline = exact[:-1] + b"x"  # still exactly 60,000 bytes
    for n, fixture in enumerate((exact, no_newline)):
        summary, comment, _, _, codes = run_steps(tmp_path / f"b{n}", fixture)
        assert codes == [0, 0, 0]
        for report in (summary, comment):
            assert b"60,000 bytes" not in report
            payload, after = fenced(report)
            if fixture.endswith(b"\n"):
                assert payload == fixture
            else:
                # No final newline: the newline before the closing fence is Markdown framing.
                assert payload == fixture + b"\n"
                assert len(fixture) == CAP and len(payload) == CAP + 1
            assert after[-1].startswith("_Advice only")

    # C. Over the cap, with multibyte text and varied line lengths: whole lines only, counted in bytes.
    lines = [("é" * (1 + k % 37) + f" line {k}").encode() for k in range(4000)]
    big = b"\n".join(lines) + b"\n"
    assert len(big) > CAP and len(big.decode()) < CAP * 2
    summary, comment, _, _, codes = run_steps(tmp_path / "c", big)
    assert codes == [0, 0, 0]
    for report in (summary, comment):
        payload, after = fenced(report)
        assert len(payload) <= CAP
        kept = payload.split(b"\n")[:-1]
        assert payload.endswith(b"\n") and len(kept) >= 1
        assert kept == lines[: len(kept)]
        # One more line would not have fit.
        assert len(payload) + len(lines[len(kept)]) + 1 > CAP
        assert any("60,000 bytes" in a for a in after)

    # D. Small, no final newline: the closing fence still starts its own line.
    summary, comment, _, _, _ = run_steps(tmp_path / "d", b"first\nlast")
    for report in (summary, comment):
        assert b"\nlast\n```\n" in report
        assert b"60,000 bytes" not in report

    # E. Successful writes: one PATCH or one POST, and no warning.
    _, _, log, out, codes = run_steps(tmp_path / "e1", b"x\n", gh_ids="123\n")
    writes = [l for l in log if "-X " in l]
    assert codes == [0, 0, 0] and len(writes) == 1
    assert writes[0].startswith("api -X PATCH repos/o/r/issues/comments/123 ")
    assert WARNING not in out
    _, _, log, out, codes = run_steps(tmp_path / "e2", b"x\n")
    writes = [l for l in log if "-X " in l]
    assert codes == [0, 0, 0] and len(writes) == 1
    assert writes[0].startswith("api -X POST repos/o/r/issues/7/comments ")
    assert WARNING not in out

    # F. A failed write warns once, points to the job summary, and leaves the step green.
    for n, ids in enumerate(("123\n", "")):
        _, _, log, out, codes = run_steps(tmp_path / f"f{n}", b"x\n", gh_ids=ids, gh_fail="write")
        assert codes == [0, 0, 0]
        assert len([l for l in log if "-X " in l]) == 1
        warnings = [l for l in out.splitlines() if l.startswith(WARNING)]
        assert len(warnings) == 1 and "job summary" in warnings[0]
    # A failed lookup keeps its warning and writes nothing.
    _, _, log, out, codes = run_steps(tmp_path / "f2", b"x\n", gh_fail="list")
    assert codes == [0, 0, 0]
    assert not [l for l in log if "-X " in l]
    warnings = [l for l in out.splitlines() if l.startswith(WARNING)]
    assert len(warnings) == 1 and "Couldn't list" in warnings[0]


def test_the_comment_says_the_sort_is_rules_only_and_how_to_get_a_full_read(tmp_path):
    summary, comment, _, _, codes = run_steps(tmp_path, b"x\n")
    assert codes == [0, 0, 0]
    expected = (
        "Sorted by rules only, which can miss risky changes. For a full read, have your agent run "
        "the focused-read skill on this change. In Claude Code, run `/riverbed:focused-read`."
    )
    for report in (summary, comment):
        assert expected in report.decode()
