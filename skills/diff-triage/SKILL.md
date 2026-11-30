---
name: diff-triage
description: Use this after finishing a code change, or when asked to review a diff. Sorts every hunk into Skim, Look, or Stop so a human reviewer knows where to spend attention, and flags anything that looks outside the stated task.
---

# diff-triage

A deterministic script does the mechanical sorting. You add one thing it
cannot do: judge whether a change is outside the task you were given.

You are not approving anything. You are pointing a human reviewer at what
matters.

## Steps

1. Get the diff (`git diff`, `git diff --staged`, or whatever diff you were
   asked to review).
2. Run it through triage.py, the script in this skill's own directory (the
   same folder SKILL.md is in, wherever that was installed):
   ```
   git diff | python3 triage.py --text
   ```
   run from that directory, or with the absolute path to that triage.py if
   you're elsewhere. Use `--html out.html` if a shareable report is useful.
   Read the JSON output (default, no `--text`) if you need the per-hunk
   reasons and rule names for your own report. The script's output is a
   mechanical pass, not a verdict: if it reports zero rule-based stops,
   that is not a clearance, just a sign that no rule fired. Step 3 is
   still yours to do.
3. Re-read the task you were given (the issue, the prompt, the ticket). For
   every hunk the script put in Look or Skim, ask: does this file or change
   belong to that task? If no, move it to Stop and say why in one sentence.
   The script cannot know what task you were working on — this judgment is
   yours alone.
4. Write a short report for the human reviewer. The final Stop list is
   yours to write, not the script's: it's the rule hits from step 2 plus
   anything you flagged as out of scope in step 3.
   - Stop items first, each with the file, the line range, and why.
   - Then Look items, same format.
   - Then a one-line count of Skim items ("14 skim hunks: docs, formatting,
     lockfile").
   - Every claim cites the file and line range it refers to. Don't describe
     a change you haven't actually read.
5. When you are unsure whether something is in scope, put it in Stop. Over-
   flagging costs the reviewer a few seconds; under-flagging costs them a
   bug they shipped without knowing it was there.

## What this is not

- Not a code review. The script and your report point at what to read; they
  don't judge code quality.
- Not an approval. Never say a diff is "safe to merge" or "good to ship."
  Say what's in each pile and why, and let the human decide.
- Not a replacement for reading the Stop pile yourself before reporting on
  it. If you haven't read the actual lines, say so instead of guessing.
