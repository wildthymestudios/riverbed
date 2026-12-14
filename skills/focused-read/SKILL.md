---
name: focused-read
description: Use this after finishing a code change, or when asked to review a diff. Sorts every hunk into Skim, Look, or Stop so a human reviewer knows where to spend attention, and flags anything that looks outside the stated task.
---

# focused-read

A deterministic script does the mechanical sorting: counting, grouping, and
text-matching against the diff. You add the one thing it cannot do: say
what the change does, in your own words, grounded in the files you can see.

You are not approving anything. You are pointing a human reviewer at what
matters.

## Steps

1. Get the diff (`git diff`, `git diff --staged`, or whatever diff you were
   asked to review), and know the task you were given (the issue, the
   prompt, the ticket) in one line.
2. Run it through focused_read.py, the script in this skill's own directory
   (the same folder SKILL.md is in, wherever that was installed):
   ```
   git diff | python3 focused_read.py --text --task "<the task you were given, one line>"
   ```
   run from that directory, or with the absolute path to that focused_read.py
   if you're elsewhere. Use `--html out.html` if a shareable report is useful.
   If you don't have a one-line task description, omit `--task` — the
   script will say so rather than guess one.
   With `--task`, a Stop or Look row whose file path or changed names share a
   word with the task ends in `relates to the task (<word>)`. That note never
   moves a row between piles. A row without it can still belong to the task:
   the match is on words, so judge the outside-the-task bullets yourself.
3. Write a `What this change does:` block and place it directly under the
   `Task:` line the script printed, above the `N files, M hunks.` line.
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
4. Show the human reviewer the rest of the script's output — everything
   from the `N files, M hunks.` line down — exactly as it printed, inside a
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
