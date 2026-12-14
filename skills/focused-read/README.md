# focused-read

Part of [riverbed](../../README.md). Skill area: Comprehension, meaning what changed, where, and where to read first.

Moving through a large change shouldn't burn you out. If you know what
changed and where, you can decide what to do next. Experience trains your
eye for that, especially on code you built yourself. focused-read is for
the other case: going in cold, on an agent's change or someone else's, in
code you don't know yet.

## What it does

focused-read reads a diff and turns it into a read-in-order report: what to
stop and read carefully, what to skim, and roughly how big the change is.
It never approves anything or judges code quality. It only points at where
to look.

A Stop means "slow down and read this part yourself." It is never a
verdict on the code.

A real run looks like this (the `What this change does:` block is the
agent's contribution; everything from `3 files, 3 hunks.` down is the
script's unedited output):

```
Task: send reminders in batches

What this change does:
- Adds send_batch() for sending reminders in batches, exported from the package
  - src/notify/client.py
  - src/notify/__init__.py

Outside the stated task:
- Drops the assertion that a user is present
  - src/notify/client.py

3 files, 3 hunks.

READ IN THIS ORDER
  1. STOP  src/notify/client.py   assertions removed or changed; also adds send_batch() —
                                  lines 10-16

SKIM: 2 hunks
  imports  1
  docs     1
```

## Found a false alarm or a miss?

Open an issue at
[github.com/wildthymestudios/riverbed/issues](https://github.com/wildthymestudios/riverbed/issues).
Include the diff (or a trimmed piece of it), what focused-read said, and
what it should have said. Those reports are how the rules get better.
