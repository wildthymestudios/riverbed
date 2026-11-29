# riverbed

Guardrails for owning the code your AI agents write.

## Why this exists

Agents write a lot of code now. Someone still has to own it: read it,
understand it, and decide what's safe to ship. That job doesn't get easier
just because the code got faster to produce. riverbed is a small set of
tools that make owning that code less exhausting.

## The idea

Shape the riverbed once, and the water finds its way without you steering
every drop. The tools here sort changes and point you at what matters. They
don't decide for you. You still make the call.

Three areas, in order of how most review actually goes:

- **Comprehension** — understand what a change actually does.
- **Verification** — judge whether it's correct and ready.
- **Orchestration** — stay on top of everything in flight across your agents.

## What's here now

**diff-triage** sorts every hunk in a diff into Skim, Look, or Stop, so you
know where to spend attention before you start reading.

```
git diff | python skills/diff-triage/triage.py --text
```

See `skills/diff-triage/SKILL.md` for how an agent should use it.

## Articles

Part one: [The Art of Owning the Code You Didn't Write](#) *(link coming soon)*

## Status

Early. One skill per article, built in the open as the articles come out.

## About

Built by Paul Kist at Wild Thyme Studios.
