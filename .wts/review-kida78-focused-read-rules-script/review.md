## Review round 1

### Required

- [Bug] `skills/focused-read/focused_read.py:230`: In `deploy/run.sh`, `password=$(loadPassword)` produces a credential Stop for a command substitution. Reject shell command substitutions as references while preserving Stops for literal unquoted config values and independently detected key prefixes.
- [Bug] `skills/focused-read/focused_read.py:231`: A quoted passphrase such as `password = "correct horse battery staple"` misses the credential Stop because the matcher rejects whitespace. Match the complete quoted literal, including spaces and escaped quotes, before classifying the value.
- [Bug] `skills/focused-read/rules.json:29`: `reauth.ts` gets no authentication Stop even though the approved brief requires `auth` to match anywhere in the filename. Apply the approved substring match to the basename while keeping directory names out of the match.
- [Bug] `skills/focused-read/focused_read.py:222`: An inline comment containing `Bearer` can supply the only authentication signal, and the separate path filter at `rules.json:89` lets `service = oidc` in a `.conf` file trigger `auth_content`. Exclude comments and data files from this rule while preserving matches on actual header strings.
- [Bug] `skills/focused-read/focused_read.py:309`: A Markdown example containing `function resolveAuth() {` becomes an authentication Stop. The declaration pattern also treats `const auth = (existingAuth);` as a function definition. Restrict the detector to code files and require actual declaration or function-expression syntax.
- [Bug] `skills/focused-read/focused_read.py:1140`: Collapsed Look rows lose the `--task` note even when every member hunk matches. Pass task words through the grouped row builder and add a regression test that preserves grouping and pile order.

### Notes

- None.

### Declined to judge

- Fake-marker collisions in real keys are an accepted tradeoff in the supplied intent.

### Strengths

- The PR #47 fixture checks the two authentication Stops, the identity-token pass-through, and the fake-value Look. All 78 tests passed on Python 3.10.14.

## Review round 2

### Required

- [Bug] `skills/focused-read/focused_read.py:290`: In a shell script, ``password=`loadPassword` `` still produces a credential Stop. Treat shell backticks as command substitution in the named-value check and preserve independent known-prefix scanning.
- [Bug] `skills/focused-read/focused_read.py:253`: `const token = "abcdefgh".trim()` produces a credential Stop even though the assigned value is a call result. Check that the matched literal is the complete value before emitting `secret_value`.
- [Bug] `skills/focused-read/rules.json:29`: `Session.tsx` misses the filename-based authentication Stop because the extension list omits TSX, which the new auth-definition detector already treats as code. Include JSX and TSX in the filename rule and extend the basename regression test.
- [Bug] `skills/focused-read/focused_read.py:224`: `retry(req); /* Bearer tokens expire */` still fires `auth_content` from the comment alone. Skip C-style block comments while retaining authentication words in actual header strings.
- [Bug] `skills/focused-read/focused_read.py:1072`: `const status = 1; // update currency` gets a task note for `update currency` because the identifier scan includes trailing comments. Strip comments before extracting task words from changed code.

### Notes

- [Minor] `skills/focused-read/rules.json:29`: Update the PR description to say the filename rule uses substring matching. It still describes the earlier word-boundary behavior.

### Declined to judge

- Fake-marker collisions in real keys were accepted in the supplied intent.

### Strengths

- All 83 eval tests passed on Python 3.10.14. The new regressions verify that collapsed rows keep their task note without changing pile order and that quoted passphrases with spaces or escaped quotes receive a credential Stop.

## Limit ruling

The updated patch addresses all five Required findings from round 2. I verified that all 87 evals pass on Python 3.10.14. The worker also reported 87 passing on Python 3.8 and confirmed that the PR description was corrected to say substring matching.

Carry one limitation into the report. Comment filtering works line by line, so text inside a multiline block comment can still affect authentication or task hints when the opening delimiter is outside the changed lines.
