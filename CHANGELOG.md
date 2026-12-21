# Changelog

All notable changes to Riverbed are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Versions before
0.8.0 were never tagged; their entries come from the commit history.

## [Unreleased]

## [0.10.0] - 2026-12-21

This release makes the focused-read report shorter and easier to read, and
cuts false flags in tests, test data and docs. Reasons now say what matched
and where, rows name the functions a change is about, and a malformed diff
fails with a message instead of a partial report. Several reasons, labels
and one rule name changed; see "Output you may need to update" under Changed.

### Changed

- focused-read report layout, in text, HTML and the pull request comment:
  - The first line reads "17 files changed in 111 places." (or "1 file
    changed." when no lines show). Reports and error messages no longer
    say "hunks".
  - READ IN THIS ORDER follows its heading directly, with no note under
    it. JSON keeps its `note` key, now always null.
  - A row's reason and its lines are separated by a comma, as in "changes
    JSON values, line 3". In the HTML report a colon follows the file name.
    Output has no em dashes or en dashes.
  - A row names at most three functions or matches of one kind, then "and
    N more", and at most five line numbers, then "+N more". A row wraps to
    at most four lines, and no printed line is wider than 100 characters.
    A long path moves the reason column right, up to column 50; a longer
    path gets a line of its own with the reason below it.
  - Lines cover the changed lines, not the surrounding context. One line
    reads "line 12" and "removed line 12". On a side of the diff with one
    change a row gives its range ("line 26; removed lines 981-1053"); with
    several, the line each starts on ("removed lines 621, 828").
  - Skimmed files are listed under a SKIM heading as numbered rows that
    continue the numbering above and use the same columns ("13. SKIM
    CHANGELOG.md   docs"). The reason lists the file's kinds of change
    (imports, comments, docs, formatting, generated, lockfile, renames,
    other changes), with no line numbers. A file that has a Stop or Look
    row gets no SKIM row. At most 10 are listed, then "and N more files".
  - The suggested split counts every file. A folder with one file joins
    the group that shares the deepest folder with it, a folder's group
    takes in the folders inside it, and no group's folder holds another
    group's. Files in no group are listed after the groups, as "plus 4
    other files: ...", or "top-level files" when all of them are. Groups
    are listed in reading order.
- focused-read: a row says what a change is about. It names the
  functions, classes, Go and Rust types and top-level names a change
  touches ("changes Refresh and isKeyNotFound"), adds ("adds a(), b(), c()
  and 20 more functions"; a Stop row says "also adds") and removes
  ("removes has_credential_content"). Several changes described the same
  way in one file are listed together in its "changes ..." list. A new
  file names up to three of its functions ("new file with a(), b() and
  c()"). A data file names its format ("changes JSON values", and the same
  for YAML, TOML, CSV, TSV, XML, INI, lockfile, snapshot and SVG files).
  Only when no name can be found does a row say "changes code". When the
  script runs in the repository and the file on disk matches, the
  enclosing Python def or class is read from the file; git's hunk header
  is not used for Python.
- focused-read: reasons name the matched identifier and its line, for
  example "Uses credential names: matched `accessToken` on line 42." This
  covers the authentication, limits and protections, `delete_data` and
  `broad_except` rules. A row gives one or two of the names in plain words
  without line numbers ("uses credential names such as AuthConfig"), and
  none past two.
- focused-read: authentication labels say what the rules can see, which is
  credential names in the code, not whether a user signs in. "Sign-in
  code" is now "Authentication logic", "Sign-in module" is "Authentication
  module" and "Touches sign-in" is "Uses credential names".
- focused-read: `delete_data` reads "Data deletion statement" instead of
  "Bulk data deletion", since it cannot tell a bulk delete from a single
  row.
- focused-read: `deploy_config` is split in two. GitHub Actions
  workflows, `.circleci/config.yml`, a Jenkinsfile, `.gitlab-ci.yml`,
  `bitbucket-pipelines.yml` and Azure Pipelines YAML are `ci_config`, "CI
  configuration". A Dockerfile and `docker-compose.yml` stay
  `deploy_config`, "Deployment configuration". Both are Stop.
- focused-read: a reason keeps the case of a first word that is an
  acronym or has a capital after its first letter, such as CI, API, SQL
  or `renderOrderTable`. Ordinary first words are still lowercased.
- focused-read: `--html OUT` writes the report to OUT and prints nothing
  else unless `--text` is given too.
- focused-read: without `--task`, the task line reads "(not provided; pass
  --task to include it)".
- The pull request comment says the sort is by rules only and can miss
  risky changes, and to have your agent run the focused-read skill for a
  full read (`/riverbed:focused-read` in Claude Code).
- README: install steps work with any agent, Codex included. They clone to
  `~/riverbed` and run the script with `python3`; the Claude Code plugin
  and manual setup have their own section.
- README and SKILL.md: the diff command is `git add -N . && git diff
  --no-color --src-prefix=a/ --dst-prefix=b/`, so new, staged and
  committed changes are all included. SKILL.md runs focused_read.py by
  its absolute path from the repository under review; run from the
  skill's folder, `git diff` read the wrong directory.
- Documentation: the guide lists the path rules that Stop on their own,
  and the about page describes Skim as low risk by these rules.
- Output you may need to update:
  - The `reason` of items and of `read_order` rows changed for the rules
    above, in every format. Match on the `rule` field, which is stable,
    not on the wording. A workflow file is now `ci_config`, not
    `deploy_config`.
  - JSON items gain `matched`, a list of `{"name", "line", "where"}` with
    `where` one of `added`, `removed`, `enclosing`, `definition` or `file`,
    and `lines_side`. The `lines` field keeps its "12-12" form, and
    `skim_categories` is unchanged.
  - Anything that splits a row on the old dash separator needs updating.
  - rules.json keeps the `sign_in` section and rule names, so a custom rules
    file passed with `--rules` still loads. Its own labels are used,
    followed by what matched.
  - Eval cases `12-stop-anthropic-sign-in` and
    `15-stop-vscode-session-files-not-sign-in` are renamed
    `12-stop-anthropic-api-authentication` and
    `15-stop-vscode-session-files-not-authentication`.

### Fixed

- focused-read: fewer false flags in tests, test data and docs.
  - Test data (fixtures, expected output, sample diffs and the like in a
    `tests/`, `evals/`, `fixtures/`, `testdata/` or similar folder) is not
    flagged for what its lines say: not for a dropped column, a DELETE or
    a made-up key it quotes. A new file reads "new test case" and an edit
    reads "test data changed". The new `test_data` rule in rules.json
    holds the path pattern. A test `.sql` file is not test data, since its
    statements run.
  - In tests and test data, a value that reads as words or an obvious fake
    (`"old-access"`, `"fake-token"`, `"dummy"`) is not a credential. A key
    of a known shape (`ghp_`, `github_pat_`, `sk-`, `AKIA`, `xoxb-`, ...)
    Stops there only when it also looks random; repeated characters, runs
    such as `0123` or `abcd`, short repeated patterns and words such as
    `example` or `placeholder` mark it as made up. In product code a known
    key shape still Stops on its shape alone. Made-up keys in tests, test
    data and docs no longer get a "Test credential values" Look.
  - The authentication Look no longer fires in test files unless a
    real-looking secret was added. On cli/cli #15360 this removes a false
    Stop and takes the label from 7 of 10 files to 5.
  - `drop_column` no longer matches SQL in a test file. `delete_data` no
    longer matches `DELETE FROM` in a string in a test, or quoted in a
    test `.sql` file; a statement a `.sql` file runs still Stops.
    `delete_data`, `drop_column` and `broad_except` skip prose in strings
    and docs files.
  - A function in a docs file is a code sample, so the file stays Skim.
  - `.mdx`, `.markdown`, `.adoc` and `.asciidoc` files are docs, and
    `docs` no longer matches every `.txt` file.
- focused-read: the authentication rule no longer matches a definition a
  hunk deletes whole. Removing a credential check from a function that
  stays still matches, also when git shows the function removed and added
  again. A hunk at the top of a file counts as reaching the end of the
  file only when the file on disk ends there, so a partial delete in a
  diff made with `-U0` keeps its flag.
- focused-read: `broad_except` also matches `except Exception as e:`,
  `except BaseException:`, Java `catch (Exception e)` and JavaScript or
  TypeScript `catch (e)`.
- focused-read: the generated rule no longer matches every `build/`
  folder, only build output (`.jar`, `.class`, `.o`, `.map` and the like,
  or anything under `build/outputs/`, `build/intermediates/`,
  `build/generated/` or `build/tmp/`). A test under `build/` or `dist/` is
  a test, and pipeline YAML under `build/` is CI configuration. On
  microsoft/vscode #354298 four Azure Pipelines files are now Stops and a
  new test is a Look; they were Skim.
- focused-read: swapping two lines is no longer Skim as "formatting
  only".
- focused-read: a change inside a bracketed import list (Python's `from x
  import (` and Go's `import (`) is Skim as imports.
- focused-read: `spec-parser.ts` and `test-mode.ts` are product code, not
  tests.
- focused-read: a new file in tests reads "new tests", "new assertions" or
  "new file in tests", by what it holds. A test file with no new tests
  names the helpers it adds.
- focused-read: no more reasons like "x adds x".
- focused-read: a row for the same change in 4 or more files names files
  that share a name by their path below their common folder ("spot-check
  items/handler.py and users/handler.py").
- focused-read: the credential rule takes its pile and reason from
  rules.json, and the test-file pattern comes from `tests.path` in the
  rules in use, including a file passed with `--rules`.
- focused-read: empty or unreadable input, and diffs it cannot read (no
  a/ b/ prefixes, color, combined merge diffs, broken hunks), exit 1 with
  a message on stderr instead of an empty or partial report.
- focused-read: quoted paths and paths with " b/" keep their own hunks,
  changed lines that start with `--` or `++` are kept, mode-only changes
  and empty files get a Look row, and invalid UTF-8 is replaced with a
  warning instead of crashing.
- focused-read: a large replaced hunk no longer takes minutes. A
  2,500-line hunk went from 98 s to 0.1 s.
- The pull request check stops after five minutes, says when it cuts the
  sort at 60,000 bytes, and warns when its comment fails to post.
- The size check accepts a close, fix, resolve, ref or see keyword
  followed by an issue number, or a github.com issue URL. A bare `#12` no
  longer counts.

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
