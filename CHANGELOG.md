# Changelog

All notable changes to Riverbed are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Versions before
0.8.0 were never tagged; their entries come from the commit history.

## [Unreleased]

## [0.10.0] - 2026-12-21

### Changed

- The focused-read report is shorter. A row is at most four lines of at most
  100 characters, lists at most three names and five line numbers, and names
  the functions the change touches.
- Skimmed files are listed as numbered rows under SKIM.
- The report no longer says "hunks", has no note under READ IN THIS ORDER, and
  uses commas instead of dashes.
- Line numbers cover the changed lines only. One line reads "line 12".
- Data files name their format, for example "changes JSON values".
- Authentication labels say "Uses credential names" instead of sign-in wording.
- CI workflows read "CI configuration" (`ci_config`). Dockerfiles stay
  "Deployment configuration".
- The pull request comment says the rules-only sort can miss risky changes.
- The README install steps work with any agent.

### Fixed

- Fewer false flags in tests, test data and docs. Made-up keys there are no
  longer flagged; real-looking keys still are.
- CI files and tests under `build/` are no longer skimmed as generated.
- Docs files such as `.mdx` are read as docs.
- Empty or malformed diffs exit with an error instead of a partial report.
- Large changes sort in a fraction of a second instead of minutes.
- The pull request check stops after five minutes and says when it cuts output.

### If you read the JSON

- Match on `rule`, not `reason`. Reasons changed, and workflows are now
  `ci_config`.
- Items gain `matched` and `lines_side`.

## [0.9.0] - 2026-12-14

This release makes focused-read hold up on large codebases it hasn't seen.
Trial runs on six merged pull requests from microsoft/vscode,
fastapi/fastapi and vercel/next.js turned up false Stops, missed Stops and
an unhelpful reading order. All six are now eval cases. The fixes follow a
few rules of thumb rather than one rule per finding: what the code does
decides, except for four kinds of path that Stop on their own (see the
focused-read guide), and a name alone is only a hint for authentication;
comments, docstrings and prose in strings are never code; a file a tool
wrote is Skim. rules.json has 16 rules, down from 18, each with a one-line
`why`, in the same sections as focused_read.py.

### Added

- focused-read: Stops on code that decides a security boundary: request
  limits (`request_limits`), sandbox and access rules (`access_rules`), and
  transport between processes or hosts (`transport`). Limits and access
  rules stop only on a changed line that decides something or sets a
  number, so passing a setting along stays Look. Timeouts are left out on
  purpose. Product code only.
- focused-read: a reading order. Within Stop and Look: code, then config,
  docs and tests; code the rest of the change uses comes first, then bigger
  changes. Lists of six rows or more say so under READ IN THIS ORDER.
- focused-read: a deleted test file with tests in it stops as "test file
  deleted". A new file among the tests is "new tests".
- focused-read: eval cases 15 to 20, trimmed from the six pull requests
  (MIT, with their licenses). Cases can now also name per-file piles, rules
  that must not fire, text the report must not contain, and the first rows
  of the reading order.

### Changed

- The "False alarm or miss" issue form works for every Riverbed tool,
  not only focused-read.
- focused-read: sign-in is decided by what the changed code handles:
  passwords, sign-in tokens (access, refresh, id, session), cookies, auth
  headers, API keys. That is a Stop in a file or new function named for
  sign-in (auth, login, session, account, ...) and a Look anywhere else. A
  name alone is nothing, so a chat session is not sign-in. The three
  sign-in rules (`auth_module`, `auth_definition`, `auth_content`) are one
  rule, `sign_in`; its results keep those names.
- focused-read: assertions count only in test files. They are compared as
  whole statements, old against new: a changed line inside a multi-line
  assertion counts, an assertion that comes back unchanged (moved or
  re-indented) does not, and comments never do. The three test rules are
  one rule, `tests`.
- focused-read: test files are recognised in any language and layout:
  `tests/`, `test/`, `__tests__/`, `spec/` directories, and `x_test`,
  `x.test`, `xTest`, `x.spec` names. Rust, Go, Java and `describe(` tests
  are recognised as new tests.
- focused-read: docstrings, comments and prose in strings are not code. A
  hunk that only changes docstrings is Skim, and names in docstrings or
  comments never show up in a row. In Python, rows no longer take a name
  from git's hunk header, which is often a code sample in a docstring.
- focused-read: every lockfile is Skim (uv.lock, bun.lockb, go.sum, and any
  `*.lock` or `*-lock.json`), and so is a generated file: a generated path
  such as `__generated__/` or `*_pb2.py`, or a "generated" comment at its
  top (one rule, `generated`). Only a committed credential outranks them.
- focused-read: `ci_config` and `infra_config` are one rule,
  `deploy_config`.
- focused-read: a deleted file, or a hunk that leaves no lines, has no line
  range instead of "lines 0-0".
- The fake keys in the evals are labelled as fake, and a test fails if any
  other token-shaped string is committed.
- The `focused-read` and `size-check` checks run on `pull_request` instead of
  `pull_request_target`, which GitHub now restricts on public repositories.
  Both write their result to the run's Summary page; they still comment on
  branches in this repository. On a fork, `size-check` fails instead of
  commenting when a large pull request links no issue.
- The `focused-read` check's comment and summary start with a line saying
  the sort is by rules only, and that running `/riverbed:focused-read` with
  your agent gives a full read.

## [0.8.0] - 2026-12-14

### Added

- Each skill has its own page. focused-read's page covers what it does, a
  real run, and how to report a false alarm.
- CONTRIBUTING.md, with a Developer Certificate of Origin sign-off on every
  commit (`git commit -s`).
- A pull request template and a "False alarm or miss" issue form. The form
  works for every Riverbed tool: pick the tool from a list.
- Checks on every pull request: `tests` runs pytest, `focused-read` posts
  its sort of the change as a comment, and `size-check` asks for a linked
  issue on large pull requests. The two commenting checks never run code
  from the pull request.
- SECURITY.md: how to report a vulnerability privately.
- CODE_OF_CONDUCT.md: Contributor Covenant 2.1.
- This changelog, and a tests badge in the README.
- focused-read: `auth_definition` stops on added functions, classes and
  types named for sign-in. `auth_content` raises code that mentions OIDC,
  federation, Authorization, Bearer or apiKey to Look.
- focused-read: eval cases 12 to 14 for sign-in code, an unquoted key in
  YAML, and a known key prefix.

### Changed

- Relicensed from PolyForm Noncommercial 1.0.0 to the Apache License 2.0,
  with a NOTICE file.
- The README is now a landing page for Riverbed as a whole: owning the work
  your agents do, across comprehension, verification and orchestration.
  focused-read's details moved to its own page.
- The plugin and marketplace descriptions match the README.
- focused-read: a credential Stop needs a real value. `secret_value` fires
  on a quoted literal that is the whole value, or an unquoted value in a
  config or data file, and never on a function call, an identifier, a
  `$(command)` or a shell backtick. Known key prefixes (such as `sk-ant-`,
  `ghp_`, `AKIA`, `xoxb-` and private key headers) stop anywhere.
- focused-read: values with a fake marker, or far shorter than a real key
  with the same prefix, go to Look as test values.
- focused-read: `auth_module` matches sign-in words anywhere in the file
  name, including `.jsx` and `.tsx` files. Sign-in rows use short wording
  such as "sign-in module" and "touches sign-in", and a new Stop file says
  "new file" without listing its functions.

## 0.7.1 - 2026-12-13

### Changed

- focused-read: each file in the READ list gets one short reason, with at
  most one phrase of each kind and at most three names.
- focused-read: test files say "new tests" instead of listing helpers, and
  data files get no description beyond "new file".

### Fixed

- focused-read: "and N more" undercounted new functions.

## 0.7.0 - 2026-12-12

### Added

- focused-read: hunks that no rule matched now say what changed, for
  example a swapped identifier, code wrapped in a condition, or a changed
  return value.
- focused-read: comment-only hunks are skimmed under "comments".

### Changed

- focused-read: a tighter summary block from the agent, with anything
  outside the stated task in its own section.
- focused-read: SKIM prints one line per category.
- README: new banner and tagline, and essay links under References.

## 0.6.0 - 2026-12-07

### Changed

- focused-read: the READ list is grouped by file, repeats collapse, and
  line numbers stay.

## 0.5.0 - 2026-12-02

### Changed

- focused-read: files that fit no group become a "plus N other files"
  footnote.

## 0.4.0 - 2026-12-02

### Changed

- focused-read: coarser grouping when a change should be split.
- A guard for Python 3.8 and a `requirements-dev.txt` for the tests.

## 0.3.0 - 2026-12-02

### Changed

- The diff-triage skill is renamed focused-read, and its script is
  `focused_read.py`.

### Removed

- An eval stub that was not wired up.

## 0.2.0 - 2026-11-30

### Changed

- diff-triage gives a read-in-order report plus a short summary of the
  change from the agent, in place of a checklist.

## 0.1.0 - 2026-11-29

### Added

- First release: the diff-triage skill, packaged as a Claude Code plugin
  with its own marketplace, under PolyForm Noncommercial 1.0.0.
- diff-triage catches rewritten assertions and prints a fixed text report.

[Unreleased]: https://github.com/wildthymestudios/riverbed/compare/v0.10.0...HEAD
[0.10.0]: https://github.com/wildthymestudios/riverbed/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/wildthymestudios/riverbed/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/wildthymestudios/riverbed/releases/tag/v0.8.0
