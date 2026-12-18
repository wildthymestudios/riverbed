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
agent's contribution; everything from `4 files, 4 hunks.` down is the
script's unedited output):

```
Task: send reminders in batches

What this change does:
- Adds send_batch() for sending reminders in batches, exported from the package
  - src/notify/client.py
  - src/notify/__init__.py

Outside the stated task:
- Drops the test's check that a sent reminder has a user
  - tests/test_client.py

4 files, 4 hunks.

READ IN THIS ORDER
  1. STOP  tests/test_client.py   assertions removed or changed — lines 22-23
  2. LOOK  src/notify/client.py   new function send_batch() added — lines 10-17

SKIM: 2 hunks
  imports  1
  docs     1
```

## What makes a Stop

Stops come from what the changed code does, not from file names alone:

- authentication logic or an authentication module: changed code that
  names passwords, access tokens, cookies, auth headers or API keys, in a
  file or a new function whose name has an authentication word (auth,
  login, session, account, ...). The name alone is not enough: a chat
  session is not a match. The same code anywhere else is a Look,
  "references authentication or credentials". These rules match names, so
  they cannot tell a user signing in from code calling an API with a key;
  each reason says what it matched and on which line, for example
  "matched `accessToken` on line 42".
- a committed credential, a dropped column or a migration, CI and
  deployment config.
- a test that loses or changes an assertion, or a deleted test file.
- code that decides a security boundary: a request size or rate limit, a
  sandbox or access rule, or how processes and hosts talk to each other.

Lockfiles, generated files, docstring-only edits and pure renames are
Skim. Everything else is Look, listed code first, then config, docs and
tests, with the code the rest of the change uses at the top.

## Found a false alarm or a miss?

Open an issue at
[github.com/wildthymestudios/riverbed/issues](https://github.com/wildthymestudios/riverbed/issues).
Include the diff (or a trimmed piece of it), what focused-read said, and
what it should have said. Those reports are how the rules get better.
