# Decisions

| Phase | Decision | Why | Cost if wrong | Decided by |
|---|---|---|---|---|
| review | Fixes for Required items are made by the dispatched worker directly, no Sonnet implementer | Orca worker cannot ask Paul locally; the task says the worker owns the PR | a fix lands without a separate implementer pass | coordinator |
