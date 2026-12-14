# Decisions

| Phase | Decision | Why | Cost if wrong | Decided by |
|---|---|---|---|---|
| review | Fixes for Required items are made by the dispatched worker directly, no Sonnet implementer | Orca worker cannot ask Paul locally; the task says the worker owns the PR | a fix lands without a separate implementer pass | coordinator |
| limit ruling | Close the review with no open findings to carry into the report. | The final patch preserves the `new file` label after filtering sign-in function names, and the regression test verifies the resulting reason. | Affected rows could omit the `new file` label. Fixing that would require a focused change to reason formatting and a regression test. | Wade |
