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
   The script's output is a mechanical pass, not a verdict: if it reports
   zero stops, that is not a clearance, just a sign that no rule fired.
3. Re-read the task you were given (the issue, the prompt, the ticket). For
   every hunk the script put in Look or Skim, ask: does this file or change
   belong to that task? If no, that's a Stop the script couldn't catch.
   The script cannot know what task you were working on — this judgment is
   yours alone. When unsure, treat it as out of scope. Over-flagging costs
   the reviewer a few seconds; under-flagging costs them a bug they shipped
   without knowing it was there.
4. Show the human reviewer the script's `--text` output exactly as it
   printed, inside a fenced code block. Do not rephrase it, reformat it,
   summarize it, or restate the piles in your own words. The script owns
   the format; your job is to run it and judge scope, not to narrate it.
5. Only if step 3 found something out of scope that the script's output
   didn't already flag as Stop, add exactly one line below the code block,
   in this form and nothing else:
   ```
   Also stop (out of scope): <file>:<lines> -- <one short reason>
   ```
   If there's more than one, one line each, same form. If step 3 found
   nothing extra, add no line and no commentary at all.

## What this is not

- Not a code review. The script and your report point at what to read; they
  don't judge code quality.
- Not an approval. Never say a diff is "safe to merge" or "good to ship."
  Say what's in each pile and why, and let the human decide.
- Not a replacement for reading the Stop pile yourself before reporting on
  it. If you haven't read the actual lines, say so instead of guessing.
