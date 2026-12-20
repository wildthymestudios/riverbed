---
name: focused-read
description: Use this after finishing a code change, or when asked to review a diff. Sorts every change into Skim, Look, or Stop so a human reviewer knows where to spend attention, and flags anything that looks outside the stated task.
---

# focused-read

A deterministic script does the mechanical sorting: counting, grouping, and
text-matching against the diff. You add the one thing it cannot do: say
what the change does, in your own words, grounded in the files you can see.

You are not approving anything. You are pointing a human reviewer at what
matters.

## Steps

1. Pick the scope and know the task you were given (the issue, the
   prompt, the ticket) in one line. Run these from the root of the
   repository you are reviewing. Use one of these two commands, unless you
   were given another diff to review, and keep the flags:
   - Working tree against `HEAD`, including staged changes and new files
     that are not ignored. `git add -N .` records intent-to-add index
     entries for the new files so the diff shows them:
     ```
     git add -N . && git diff --no-color --src-prefix=a/ --dst-prefix=b/ HEAD
     ```
   - Commits on a branch, against the base ref you were given (for
     example `origin/main`). Use the same base ref in step 2:
     ```
     git diff --no-color --src-prefix=a/ --dst-prefix=b/ <base>...HEAD
     ```
2. Pipe the command you chose in step 1 into focused_read.py, the script
   in the same folder as this SKILL.md. Call the script by its absolute
   path. For the working tree:
   ```
   git add -N . && git diff --no-color --src-prefix=a/ --dst-prefix=b/ HEAD | python3 /absolute/path/to/focused_read.py --text --task "<the task you were given, one line>"
   ```
   For a branch, pipe `git diff --no-color --src-prefix=a/ --dst-prefix=b/ <base>...HEAD`
   into the same script command instead.
   Do not change into the skill's folder first. `git diff` would then read
   that folder instead of the change you were asked to review.
   Add `--html out.html` if a shareable report is useful. It writes the
   file and prints nothing else unless `--text` is given too.
   If you don't have a one-line task description, omit `--task`. The
   script then says so instead of guessing one.
   If the script exits with a nonzero status, show its stderr to the
   user, then check the repository, the diff command and the review
   scope. Do not report that there is nothing to review after a failed
   run, and do not write the report.
3. Write a `What this change does:` block and place it directly under the
   `Task:` line the script printed, above the `N files changed in M places.` line.
   This is the only part of the report you produce; everything else is the
   script's own output, unedited.
   The block has two parts, in this order:
   ```
   What this change does:
   - <behaviour change that does the task>
     - <file>
     - <file>
   - ...

   Outside the stated task:
   - <change that goes beyond the task>
     - <file>
   ```
   - **For the task:** 1 to 4 bullets. One bullet per behaviour change,
     covering every file involved in it. Don't write one bullet per file.
     The script already lists the files below your block.
   - **Outside the stated task:** one bullet per change that doesn't
     belong to the task you were given. Omit the heading when there are
     none. This is the one judgment call in this skill. When unsure, list
     it anyway: over-flagging costs the reviewer a few seconds; under-flagging
     costs them a bug they shipped without knowing it was there. These
     bullets are never cut to save space.
   - Under every bullet, list the file(s) it refers to as indented
     sub-bullets, one file per line, so the reviewer can check it against
     the diff. Use the full path as the script prints it. Keep the bullet
     itself to one sentence with no file names in it.
   - Don't write bullets for tests, docs or imports. They show up in the
     script's output. The exception is when they go outside the task,
     for example a test that was deleted or weakened.
   - Describe what the code now does, not how. Helper names, test cases
     and refactor mechanics stay out unless they are the change itself.
   - State only what you can see in the diff. Don't speculate about intent
     or quality, and don't say anything is safe, correct, or good.
4. Show the human reviewer the rest of the script's output, everything
   from the `N files changed in M places.` line down, exactly as it printed, inside a
   fenced code block. Do not rephrase it, reformat it, summarize it, or add
   anything to it (no checklist, no disclaimer, no "safe to merge"). The
   script owns that part of the report; your only contribution is the
   `What this change does:` block above it.

## What this is not

- Not a code review. The script and your report point at what to read; they
  don't judge code quality.
- Not an approval. Never say a diff is "safe to merge" or "good to ship."
  Say what's in each pile and why, and let the human decide.
- Not a replacement for reading the Stop pile yourself before reporting on
  it. If you haven't read the actual lines, say so instead of guessing.
