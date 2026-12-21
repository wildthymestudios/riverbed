# focused-read

Part of [riverbed](../../README.md). Skill area: Comprehension, meaning what changed, where, and where to read first.

focused-read is for reading an agent's change, or someone else's, in code
you don't know yet.

## What it does

focused-read reads a diff and prints a report in the order to read it: what
to stop and read carefully, what to look at, what to skim, and roughly how
big the change is. It never approves anything or judges code quality. It
only points at where to look.

A Stop means "slow down and read this part yourself." It is never a
verdict on the code.

A real run looks like this (the `What this change does:` block is the
agent's contribution; everything from `4 files changed in 5 places.` down is the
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

4 files changed in 5 places.

READ IN THIS ORDER
  1. STOP  tests/test_client.py     assertions removed or changed, removed line 6
  2. LOOK  src/notify/client.py     adds send_batch(), lines 11-18

SKIM
  3. SKIM  src/notify/__init__.py   imports
  4. SKIM  README.md                docs
```

Line ranges cover the lines that changed. `lines 11-18` counts in the new
file; `removed line 6` is a change that only removes lines, counted in
the old file. A change to one line reads `line 12`. A file with several
changes gives the line each one starts on. A row names what changed: functions,
classes and top-level names it adds, changes or removes, at most three of
one kind and five line numbers, then how many more there are (`and 6
more`, `+46 more`). In Python, a change below a def line the diff
doesn't show is named from the file on disk, when the script runs in the
repository and the file matches the diff. When no name can be found it
says `changes code`. A
row takes at most four lines, and no line of it is wider than 100
characters: a long path gets a line of its own, with the reason below it.
The last line says what can be skimmed, by kind, naming up to three files
of each.

## What makes a Stop

Most Stops come from what the changed code does. Five kinds of path also
Stop on their own, whatever the change in them is:

- environment files such as `.env` and `.env.production`.
- CI config: GitHub Actions workflows, `.circleci/config.yml`, a
  Jenkinsfile, `.gitlab-ci.yml`, and Azure Pipelines files, including
  ones kept under `build/`.
- deployment config: a Dockerfile and `docker-compose.yml`.
- migrations: code and SQL files under `migration/`, `migrations/` or
  `db/migrate/`.
- payment or checkout modules: code files whose names start with
  `payment`, `billing`, `checkout` or `invoice`.

The rest come from the changed lines:

- authentication logic or an authentication module: changed code that
  names passwords, access tokens, cookies, auth headers or API keys, in a
  file or a new function whose name has an authentication word (auth,
  login, session, account, ...). The name alone is not enough: a chat
  session is not a match. The same code anywhere else is a Look,
  "uses credential names such as accessToken". These rules match names,
  so they cannot tell a user signing in from code calling an API with a
  key. A row gives one or two of the names it matched and none past
  that. Test files that use auth helpers are just tests: the rule skips
  them unless a real-looking secret was added.
- a committed credential, or a dropped column. In a test file most
  values are made up, so only a key of a known shape (`ghp_`, `sk-`,
  `AKIA`, ...) that also looks random, or a long random-looking value,
  counts. Words and obvious fakes such as `"old-access"` or
  `"fake-token"` do not, and neither does a key with a run of one
  character, a sequence such as `0123` or `abcd`, a short repeated
  pattern, or a word such as `example`. SQL in a test file is test input,
  so only a migration call that drops a column counts there.
- an added data-deletion statement: `DELETE FROM`, `TRUNCATE TABLE`, `.destroy_all(`
  or `.objects.all().delete(`. The rule does not read a WHERE clause, so it
  cannot tell a bulk delete from a single row. In a test file a statement
  inside a string is test input and does not count.
- a test that loses or changes an assertion, or a deleted test file.
- code that decides a security boundary: a request size or rate limit, a
  sandbox or access rule, or how processes and hosts talk to each other.

Test data is not flagged for what its lines say, apart from a key that
looks real. A fixture, expected output or sample diff (`.diff`,
`.patch`, `.json`, `.yml`, `.txt`, `.snap` and the like) in a `tests/`,
`evals/`, `fixtures/` or similar folder is a Look that reads "new test
case", or "test data changed" for an edit. A key of a known shape
that looks random Stops there, as in a test file; a made-up one does
not. Docs quote made-up keys as examples, so a fake key there is
nothing; a real-looking one still Stops.

Lockfiles, generated files, docs (`.md`, `.mdx`, `.rst`, `.adoc`),
imports, docstring-only edits and pure renames are Skim. A file under
`build/` counts as generated only when it is build output, such as a
`.jar` or anything under `build/outputs/`; build scripts and tests there
are read like any other code. Everything else is Look, listed code first, then config, docs and
tests, with the code the rest of the change uses at the top. Files with
nothing but Skim changes follow under SKIM, one numbered row each with
the kinds of change, at most 10, then how many more there are.

## Found a false alarm or a miss?

Open an issue at
[github.com/wildthymestudios/riverbed/issues](https://github.com/wildthymestudios/riverbed/issues).
Include the diff (or a trimmed piece of it), what focused-read said, and
what it should have said. Those reports are how the rules get better.
