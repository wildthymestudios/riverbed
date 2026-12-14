[<- back to the README](../README.md)

# About riverbed

## Why this exists

Agents write a lot of code now. Someone still has to own it: read it,
understand it, and decide what's safe to ship. That job doesn't get easier
just because the code got faster to produce. riverbed is a growing set of
agent skills built to make that job possible without burning out the human
doing it.

Shape the riverbed once, and the water finds its way without you steering
every drop. Each skill sorts, points, or sets something up once, so effort
moves out of the reviewer's head and into the setup. That's subtraction:
less for the human to carry, not less for the human to decide. The tools
never make the call. You still own it.

Some of that setup is a rule you write once and the machine enforces
forever, like a lint check or a guardrail. That's one mode, not the whole
idea. Most of what riverbed does is closer to pointing: showing you where
to look, in what order, so your own judgment goes where it's needed instead
of everywhere at once.

## The three areas

Every skill supports the human doing one or more of three things:

- comprehension: understand what a change actually does.
- verification: judge whether it's correct and ready.
- orchestration: stay on top of everything in flight across your agents.

## How focused-read actually works

There are two layers.

The script (`focused_read.py`) does everything it can state as fact from
the diff alone: counting files and hunks, grouping them into a split
suggestion when a diff spans several coherent areas, sorting every hunk
into Stop (read this), Look (probably read this), or Skim (safe to skip)
and printing that as a read-in-order list, collapsing the same change
repeated across many files into a single row instead of listing it N
times, and summarizing what got skimmed and why. Given the task line, it
also marks the Stop and Look rows whose paths or changed names share a word
with it, without moving any row between piles. Nothing here guesses at
intent.

The one thing the script can't do is say what the change actually does.
When run as a skill, the agent adds a short `What this change does:` block,
grounded in the files it can see: naming the file or files each bullet
refers to, and flagging anything that looks outside the stated task. See
`skills/focused-read/SKILL.md` for the exact steps.

The script never approves anything and never judges code quality. Neither
does the agent. Both only point at where to look -- the human still
decides.

## Status and what's next

Early. One skill so far, with more to come as the articles come out.
Scoring the agent's half of the report -- did the summary actually catch
what was outside the task, is it grounded in the real diff -- with
something like a Braintrust eval is future work; it isn't wired up yet.
