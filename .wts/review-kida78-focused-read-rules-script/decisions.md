# Decisions

| Phase | Decision | Why | Cost if wrong | Decided by |
|---|---|---|---|---|
| review | Fixes for Required items are made by the dispatched worker directly, no Sonnet implementer | Orca worker cannot ask Paul locally; the task says the worker owns the PR until review asks are answered | a fix lands without a separate implementer pass | coordinator |
| review | Keep `auth_definition` with the code and declaration checks above. | The brief requires an authentication Stop for `anthropic-client.ts`, whose filename has no auth term. | Narrow or replace the detector and update its fixtures. | Wade |
| limit ruling | Accept the updated patch and carry the multiline-comment limitation into the report. | The regression tests cover the reported failures, and the remaining limitation can add an advisory hint without changing the code under review. | A reviewer may spend extra time on a comment-only change. Fixing it would require tracking comment state across hunk lines and adding a regression case. | Wade |
