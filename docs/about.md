[<- back to the README](../README.md)

# About riverbed

## What riverbed is

riverbed is a set of agent skills for reviewing code that an agent wrote or
that you didn't write. Each skill does one mechanical step, such as sorting
a change into what to read and what to skim. The human makes every decision.
The tools never approve anything.

Most skills point at where to look and in what order. Others set up a rule
that you write once and a machine enforces, like a lint check.

## The three areas

Every skill supports the human doing one or more of three things:

- comprehension: understand what a change actually does.
- verification: judge whether it's correct and ready.
- orchestration: stay on top of everything in flight across your agents.

## How focused-read actually works

There are two layers.

The script (`focused_read.py`) does everything it can state as fact from
the diff alone: counting files and changes, grouping them into a split
suggestion when a diff spans several coherent areas, sorting every change
into Stop (read this), Look (probably read this), or Skim (low risk by
these rules)
and printing that as a read-in-order list, collapsing the same change
repeated across many files into a single row instead of listing it N
times, and summarizing what got skimmed and why. Nothing here guesses at
intent.

The one thing the script can't do is say what the change actually does.
When run as a skill, the agent adds a short `What this change does:` block,
grounded in the files it can see: naming the file or files each bullet
refers to, and flagging anything that looks outside the stated task. See
`skills/focused-read/SKILL.md` for the exact steps.

The script never approves anything and never judges code quality. Neither
does the agent. Both only point at where to look. The human decides.

## Status and what's next

Early. One skill so far, with more to come as the articles come out.
Scoring the agent's half of the report is future work, and it isn't wired
up yet. That means checking whether the summary caught what was outside the
task and whether it is grounded in the real diff, with something like a
Braintrust eval.
