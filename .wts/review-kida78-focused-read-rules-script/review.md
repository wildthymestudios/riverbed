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
