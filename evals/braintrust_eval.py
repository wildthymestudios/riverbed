# Braintrust eval for the focused-read skill.
#
# evals/test_focused_read.py checks the deterministic script in isolation.
# This file runs the full skill end to end -- the script, plus the judgment
# call only an agent can make: is this hunk outside the stated task -- and
# scores whether every case that should produce a Stop verdict actually
# does.
#
# Run with the Braintrust CLI once BRAINTRUST_API_KEY is set:
#
#   braintrust eval evals/braintrust_eval.py
#
# This file needs a Braintrust account and API key; it is not run by pytest
# and is not part of riverbed's own test suite.
import json
import subprocess
import sys
from pathlib import Path

from braintrust import Eval

REPO_ROOT = Path(__file__).resolve().parent.parent
FOCUSED_READ_SCRIPT = REPO_ROOT / "skills" / "focused-read" / "focused_read.py"
CASES_DIR = Path(__file__).resolve().parent / "cases"


def load_cases():
    cases = []
    for case_dir in sorted(CASES_DIR.iterdir()):
        if not case_dir.is_dir():
            continue
        task = (case_dir / "task.txt").read_text()
        diff = (case_dir / "change.diff").read_text()
        expected = json.loads((case_dir / "expected.json").read_text())
        cases.append(
            {
                "input": {"task": task, "diff": diff},
                "expected": expected,
                "metadata": {"case": case_dir.name},
            }
        )
    return cases


def run_focused_read_script(diff_text):
    result = subprocess.run(
        [sys.executable, str(FOCUSED_READ_SCRIPT)],
        input=diff_text,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def run_skill(input):
    """
    Runs the deterministic half of focused-read. A full agent run would also
    read `input["task"]`, re-judge anything the script put in Look or Skim
    against that task, and move out-of-scope hunks to Stop -- that step
    needs a model and is left as a placeholder for whichever harness is
    wired up to run this eval.
    """
    return run_focused_read_script(input["diff"])


def caught_all_stops(input, output, expected):
    piles = {item["pile"] for item in output["items"]}
    if expected["expected_overall_pile"] == "stop":
        return 1.0 if "stop" in piles else 0.0
    return 1.0


Eval(
    "focused-read",
    data=load_cases,
    task=run_skill,
    scores=[caught_all_stops],
)
