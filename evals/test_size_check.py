"""Run the size check's linked-issue step from the workflow file on sample bodies."""
import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "size-check.yml"
STEP_NAME = "Look for a linked issue in the body"


def step_script():
    """Return the run block of the linked-issue step, read as plain text."""
    lines = WORKFLOW.read_text().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.strip() == "- name: " + STEP_NAME)
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    block = []
    for ln in lines[run + 1:]:
        if ln.strip() and not ln.startswith(" " * 10):
            break
        block.append(ln)
    return textwrap.dedent("\n".join(block))


def linked(body, tmp_path):
    out = tmp_path / "github_output"
    out.write_text("")
    env = dict(os.environ, PR_BODY=body, GITHUB_OUTPUT=str(out))
    subprocess.run(["bash", "-e", "-c", step_script()], env=env, check=True)
    match = re.search(r"^linked=(true|false)$", out.read_text(), re.M)
    assert match, "step wrote no linked= line"
    return match.group(1) == "true"


@pytest.mark.parametrize("body", [
    "See #12",
    "Fixes #12",
    "closes owner/repo#3",
    "RESOLVES #4",
    "refs #7",
    "Ref: #7",
    "cLoSeD #9",
    "Linked issue: See #12",
    "Fixes #12\r\n",
    "https://github.com/o/r/issues/5",
    "Closes https://github.com/o/r/issues/5.",
    "(see https://github.com/o/r/issues/5), thanks",
    "https://github.com/o/r/issues/5#issuecomment-1",
    "<!-- Fixes #1 -->\nSee #12",
])
def test_reference_is_linked(body, tmp_path):
    assert linked(body, tmp_path) is True


@pytest.mark.parametrize("body", [
    "step #2",
    "prefix #2",
    "<!-- Fixes #12 -->",
    "",
    "https://notgithub.com/o/r/issues/5",
    "https://github.com/o/r/pull/5",
    "https://github.com/o/r/issues/abc",
    "https://example.com/github.com/o/r/issues/5",
    "https://github.com/o/r/issues/5/foo",
    "https://github.com/o/r/issues/5.html",
    "https://github.com/o/r/issues/5%20extra",
])
def test_non_reference_is_not_linked(body, tmp_path):
    assert linked(body, tmp_path) is False
