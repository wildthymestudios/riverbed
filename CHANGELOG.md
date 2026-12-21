# Changelog

All notable changes to Riverbed are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Versions before
0.8.0 were never tagged; their entries come from the commit history.

## [Unreleased]

### Changed

- README: install steps for any agent come first, then how to use it
  with your agent (Codex included); the Claude Code plugin moved to its
  own section. The intro no longer names Claude Code.
- The focused-read comment on pull requests says the sort is by rules
  only, which can miss risky changes, and to have your agent run the
  focused-read skill for a full read, with `/riverbed:focused-read` as the
  Claude Code command.
- focused-read: clearer labels for authentication matches. The rules
  match credential names in the code (`apiKey`, `accessToken`, cookies,
  auth headers), which cannot tell a user signing in from code calling an
  API with a key, so the labels no longer say "sign-in". "Sign-in code" is
  now "Authentication logic", "Sign-in module" is "Authentication module"
  and "Touches sign-in" is "Uses credential names". "Test credential
  values" is unchanged.
- focused-read: reasons now name the matched identifier and its line, for
  example "Uses credential names: matched `accessToken` on line 42." This
  applies to the authentication rules (`auth_definition`, `auth_module`,
  `auth_content`), the limits and protections rules
  (`request_limits`, `access_rules`, `transport`) and the content rules
  (`delete_data`, `broad_except`). `auth_definition` and `auth_module` also
  name the new definition or the file name that matched. A row in READ IN
  THIS ORDER says it in plain words and gives one or two of the names, with
  no line numbers: "uses credential names such as AuthConfig", "data
  deletion statement (DELETE FROM)". Past two names it gives none.
- focused-read: `delete_data` reads "Data deletion statement" instead of
  "Bulk data deletion". Its pattern does not read a WHERE clause, so it
  cannot tell a bulk delete from a single row.
- The label and reason changes above move no hunk to another pile. The
  path rule changes and the fixes below do, and each says so.
- Output you may see change:
  - The `reason` of these rules' items, and the `reason` of their rows in
    `read_order`, in JSON, text and HTML reports. Anything that matches on
    the old wording ("Sign-in code.", "Touches sign-in.", "Request
    limits.", ...) needs updating; the `rule` field is unchanged and is the
    stable thing to match on.
  - Each signal in the JSON `items` has a new `matched` key: a list of
    `{"name", "line", "where"}`, where `where` is `added`, `removed`,
    `enclosing`, `definition` or `file`. It is empty for rules that do not
    match names or text.
  - Eval cases `12-stop-anthropic-sign-in` and
    `15-stop-vscode-session-files-not-sign-in` are renamed
    `12-stop-anthropic-api-authentication` and
    `15-stop-vscode-session-files-not-authentication`.
  - rules.json keeps the `sign_in` section and rule name, so a custom
    rules file passed with `--rules` still loads. Its own labels are used,
    followed by what matched.
- focused-read: a Look row for an edited data file names the file's format
  instead of saying "data changed", which read as if stored data had
  changed. A JSON file reads "changes JSON values", and YAML, TOML, CSV,
  TSV, XML, INI, lockfile, snapshot and SVG files read the same way. The
  hunk's own reason changes to match, for example "Changes YAML values."
- focused-read: a change to a single line reads "line 12" instead of
  "lines 12-12", and "removed line 12" instead of "removed lines 12-12".
  Longer ranges still read "lines 1-112". This applies to rows in text,
  HTML and the pull request comment, to the `reason` of rows in JSON
  `read_order`, and to the "Read file:line" hint on a row of repeated
  changes. The JSON `lines` field of each item keeps its "12-12" form.
- focused-read: output has no em dashes or en dashes. A row's reason and
  its lines are now separated by a comma, as in "changes JSON values,
  line 3", in text, HTML, the pull request comment and the `reason` of
  rows in JSON `read_order`. In the HTML report a colon, not a dash,
  follows the file name. Anything that splits a row on the old dash
  separator needs updating.
- focused-read: rows in READ IN THIS ORDER are short again. A row names at
  most three functions or matches of one kind, then "and N more", and at
  most five line numbers, then "+N more". A row wraps to at most four
  lines; when it would need more, it lists fewer names, then fewer line
  numbers. No printed line of a row is wider than 100 characters: a long
  path moves the reason column right, but no further than column 50, and
  a longer path gets a line of its own with the reason below it. On pull
  requests #18 to #21 together, the longest row went from 14 lines to 4
  and the report from 42 lines to 28.
- focused-read: when a file has several changes described the same way
  ("render_text now calls _hunk_count instead of len" and the same for two
  more functions), the row names those functions in its "changes ..."
  list instead of repeating the phrase. A file with one such change keeps
  its phrase.
- focused-read: a row says "adds a(), b() and c()" for new functions,
  and "adds a(), b(), c() and 20 more functions" past three, instead of
  "new functions ... added". A Stop row still says "also adds".
- focused-read: on a side of the diff with one change, a row gives its
  range ("line 26; removed lines 981-1053"); with several, the line each
  starts on ("removed lines 621, 828").
- focused-read: the suggested split counts every file. A folder with one
  file joins the group that shares the deepest folder with it, so
  `.github/pull_request_template.md` and two workflows make `.github/ (3
  files)`. No group's folder holds another group: a folder's group takes
  in the folders inside it (`src/` and `src/sub/` make one `src/`
  group), and a lone file stays out of a group when joining would make
  `internal/ (3 files)` next to `internal/config/ (5 files)`. Files in
  no group are listed by path after the groups, as "plus 4 other files:
  ...", or "top-level files" when all of them are, even when they also
  have a row. Groups are listed in reading order. The HTML report lists
  those files too.
- focused-read: the note under READ IN THIS ORDER ("Stops first. Within
  each pile: ...") is gone from the text report, the pull request comment
  and the HTML report. The rows follow the heading directly, in the same
  order as before. JSON keeps its `note` key, now always null.
- focused-read: the SKIM block ("SKIM: 3 hunks" and a count per kind)
  lists files the way READ IN THIS ORDER does: a SKIM heading, then one
  numbered row per file, numbered on from the rows above and in the same
  columns ("  13. SKIM  CHANGELOG.md   docs"). A row's reason is the file's
  kinds of change, comma-separated (imports, comments, docs, formatting,
  generated, lockfile, renames, other changes), with no line numbers. A
  file that also has a Stop or Look row gets no SKIM row: that row covers
  it. At most 10 SKIM rows are listed, then "and N more files". With
  nothing to skim there is no SKIM heading. The pull request comment and
  the HTML report show the same rows. JSON `skim_categories` is
  unchanged.
- focused-read: reports no longer say "hunks". The first line reads "17
  files changed in 111 places." (or "1 file changed." when no lines show),
  in text, HTML and the pull request comment, and the two errors about a
  malformed diff say "change" and "line" instead. JSON keys are unchanged.
- focused-read: `deploy_config` is split in two. GitHub Actions workflows,
  `.circleci/config.yml`, a Jenkinsfile, `.gitlab-ci.yml`,
  `bitbucket-pipelines.yml` and Azure Pipelines files (`azure-pipelines.yml`
  and YAML under an `azure-pipelines/` or `pipelines/` folder, including
  `build/azure-pipelines/`) are `ci_config`, "CI configuration"; a
  Dockerfile and `docker-compose.yml` stay
  `deploy_config`, "Deployment configuration". Both are Stop. Anything that
  matches on the rule name `deploy_config` for a workflow file needs
  updating.
- focused-read: a reason keeps the case of a first word that is an acronym
  or has another capital after its first letter. "CI or deployment
  configuration" no longer reads "cI or deployment configuration", and
  the same holds for API, SQL, JSON, YAML, HTTP and names such as
  `renderOrderTable`. Ordinary first words are still lowercased, as in
  "changes Page". This applies to rows in text, HTML, the pull request
  comment and the `reason` of rows in JSON `read_order`.

### Fixed

- focused-read: `broad_except` no longer matches prose in Markdown and
  other docs files, such as a changelog line that quotes `except
  Exception:`.
- focused-read: `drop_column` no longer matches SQL in a test file, where
  it is test input. A migration call that drops a column still counts.
- focused-read: the authentication rule no longer matches a definition
  that a hunk deletes whole, such as a removed `has_credential_content()`
  that called `credential_matches()`. Deleted code cannot run, and its
  callers change in hunks of their own. Removing a credential check from a
  function that stays is still a match, also when the change rewrites the
  whole function and git shows it removed and added again. A hunk at the
  top of a file no longer assumes git's 3 lines of context: it counts as
  reaching the end of the file only when the file on disk ends where the
  hunk does, so a partial delete in a diff made with `-U0` keeps its flag.
- focused-read: the authentication Look no longer fires in test files,
  where tests that use auth helpers or set dummy credentials
  (`os.environ["PAYMENTS_API_KEY"] = "x"`) are just tests. It fires
  there only when a real-looking secret was added, which the secret rule
  Stops. On cli/cli #15360 the label went from 7 of 10 files to 5.
- focused-read: in a test file, a value that reads as words or as an
  obvious fake is not a credential: `Token: "old-access"`,
  `RefreshToken: "old-refresh"`, `"fake-token"`, `"dummy"`. Only a known
  key prefix (`ghp_`, `sk-`, `AKIA`, ...) or a long random-looking value
  counts there, and it Stops. This removes the false Stop on cli/cli
  #15360. Made-up keys in test files no longer give a "Test credential
  values" Look either; outside tests they still do.
- focused-read: the generated rule no longer matches every `build/`
  folder. A file there is generated only when it is build output (`.jar`,
  `.class`, `.o`, `.map` and the like, or anything under `build/outputs/`,
  `build/intermediates/`, `build/generated/` or `build/tmp/`). A test
  under `build/` or `dist/` is a test. Pipeline YAML under `build/` is CI
  configuration. On
  microsoft/vscode #354298 four hand-written Azure Pipelines files are now
  Stops and a new test there is a Look; they were Skim.
- focused-read: `.mdx`, `.markdown`, `.adoc` and `.asciidoc` files are
  docs, like `.md` and `.rst`. A docs page in next.js no longer reads as
  "changes code".
- focused-read: `delete_data` no longer matches `DELETE FROM` inside a
  string in a test file, or quoted inside SQL in a test `.sql` file. A
  statement a test `.sql` file runs still counts.
- focused-read: a hunk that deletes a function whole reads "removes
  has_credential_content" instead of listing it under "changes".
- focused-read: test data is not flagged for what its lines say, apart
  from a key that looks real. A fixture, expected output or sample diff
  (`.diff`, `.patch`, `.json`, `.yml`, `.txt`, `.snap` and the like) in a
  `tests/`, `evals/`, `fixtures/`, `testdata/` or similar folder no longer
  Stops on a dropped column, a DELETE or a made-up key it quotes, and no
  longer gets a "Test credential values" Look. A key of a known shape that
  looks random still Stops there. A new file reads "new test case" and an
  edit reads "test data changed", whatever its format. The new `test_data`
  rule in rules.json holds the path pattern. A test `.sql` file is not
  test data: the statements in it run.
- focused-read: in a test file or test data, a key of a known shape
  (`ghp_`, `github_pat_`, `sk-`, `AKIA`, `xoxb-`, ...) Stops only when it
  also looks random. A run of four of one character, four letters or
  digits counting up or down (`0123`, `abcd`), a short repeated pattern or
  a word such as `example`, `fake`, `test`, `dummy` or `placeholder` marks
  it as made up; only the part after the key's prefix is judged. In
  product code a key of a known shape still Stops on its shape alone. The
  fake keys in this repository's tests and eval fixtures repeat a short
  pattern on purpose, and the tests that need a real-looking key draw one
  at run time.
- focused-read: docs no longer get a "Test credential values" Look for a
  made-up key they quote. A real-looking key in docs still Stops.
- focused-read: a row for the same change in 4 or more files names files
  that share a name by their path below the folder they share ("Read
  cart/handler.py:1; spot-check items/handler.py and users/handler.py.")
  instead of "handler.py" three times.

- focused-read: empty or unreadable input exits 1 with a message on
  stderr instead of an empty report.
- focused-read: unsupported diffs (no a/ b/ prefixes, color, combined
  merge diffs, broken hunks) exit 1 instead of dropping files.
- focused-read: quoted paths and paths with " b/" keep their own hunks.
- focused-read: changed lines that start with `--` or `++` are kept.
- focused-read: mode-only changes and empty files get a Look row.
- focused-read: invalid UTF-8 is replaced with a warning, not a crash.
- README and SKILL.md: diff with `git add -N .` and
  `--no-color --src-prefix=a/ --dst-prefix=b/` so new, staged and
  committed changes are included.
- README: clone to `~/riverbed`, run the script with `python3`, and run
  the manual Claude Code setup from your project.
- focused-read: a changed-line range covers the changed lines, not the
  surrounding context. A hunk that only removes lines reports
  `removed lines 11-12`, and JSON items gain a `lines_side` key.
- focused-read: a Look row with no specific reason names what the change
  is about: the functions, classes, Go and Rust types and top-level names
  it changes ("changes Refresh and isKeyNotFound"), the ones it adds
  ("adds OrderEvent") and the ones it removes. A new file names up to
  three of its functions ("new file with a(), b() and c()") instead of
  "new file, new functions". Only when no name can be found does it say
  "changes code"; a data file names its format, such as "changes JSON
  values". The hunk's own reason reads "Changes NAME." or "Changes code."
  without "no rule describes the change". In Python, git's hunk header is
  still not used, since it is often a code sample from a docstring. When
  the script runs in the repository and the file on disk matches the
  hunk, the enclosing def or class is read from the file instead
  ("changes _solve_generator").
- focused-read: `--html OUT` writes the report to OUT and prints nothing
  else, unless `--text` is given too. It used to print the JSON as well.
- focused-read: without `--task`, the task line reads "(not provided; pass
  --task to include it)".
- focused-read: a change inside a bracketed import list (Python's
  `from x import (` and Go's `import (`) is Skim as imports.
- focused-read: new Go and Rust functions read as new functions ("adds
  SetErrOut()"), as Python and JavaScript ones do. A test file with no
  new tests names the helpers it adds instead of saying "changes code".
- focused-read: a function in a docs file is a code sample, not a new
  function, so the file stays Skim.
- focused-read: no more reasons like "x adds x".
- focused-read: the credential rule takes its pile and reason from
  rules.json.
- focused-read: the test-file pattern comes from `tests.path` in the rules in
  use, including a file passed with `--rules`.
- focused-read: `docs` no longer matches every `.txt` file.
- The size check accepts a close, fix, resolve, ref or see keyword followed
  by an issue number, or a github.com issue URL. A bare `#12` no longer
  counts.
- Documentation: the guide lists the path rules that Stop on their own, and
  the about page describes Skim as low risk by these rules.
- focused-read: swapping two lines is no longer Skim as "formatting only".
- focused-read: `spec-parser.ts` and `test-mode.ts` are product code, not
  tests.
- focused-read: `broad_except` matches `except Exception as e:`,
  `except BaseException:`, Java `catch (Exception e)` and JavaScript or
  TypeScript `catch (e)`.
- focused-read: `delete_data` and `drop_column` skip prose in strings and
  docs files. SQL that starts a string or sits in a `.sql` file still Stops.
- focused-read: a new file in tests reads "new tests", "new assertions" or
  "new file in tests", by what it holds.
- focused-read: SKILL.md says to run focused_read.py by its absolute path
  from the repository under review. Running it from the skill's folder
  made `git diff` read the wrong directory.
- focused-read: a large replaced hunk no longer takes minutes. A
  2,500-line hunk went from 98 s to 0.1 s.
- The pull request check stops after five minutes, says when it cuts
  the sort at 60,000 bytes, and warns when its comment fails to post.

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

[Unreleased]: https://github.com/wildthymestudios/riverbed/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/wildthymestudios/riverbed/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/wildthymestudios/riverbed/releases/tag/v0.8.0
