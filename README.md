```
  ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
   ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
  ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

                 R I V E R B E D

  ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
   ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
  ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
```

# riverbed

Agent skills for owning the code your agents write.

## Why this exists

Agents write a lot of code now. Someone still has to own it: read it,
understand it, and decide what's safe to ship. That job doesn't get easier
just because the code got faster to produce. riverbed is a growing set of
agent skills built to make that job possible without burning out the human
doing it.

## The idea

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

Every skill supports the human doing one or more of three things:

- comprehension: understand what a change actually does.
- verification: judge whether it's correct and ready.
- orchestration: stay on top of everything in flight across your agents.

## What's here now

focused-read reads a diff and turns it into a read-in-order report, so you
know where to spend attention before you start reading. It's a
comprehension skill: it won't tell you if the code is good, just what to
read first, what to skim, and roughly how big the change is.

There are two layers:

- The script (`focused_read.py`) does everything deterministic: counting
  files and hunks, grouping them into a split suggestion when a diff spans
  several areas, sorting every hunk into Stop (read this), Look (probably
  read this), or Skim (safe to skip), and printing it all as a fixed report.
  Nothing here guesses at intent.
- The one thing the script can't do is say what the change actually does.
  When run as a skill, the agent adds a short `What this change does:`
  block, grounded in the files, directly above the script's own output.
  See `skills/focused-read/SKILL.md` for the exact steps.

Run the script directly to see its half of the report:

```
git diff | python3 skills/focused-read/focused_read.py --text --task "send reminders in batches"
```

(run from a clone of this repo; it also doubles as a sanity check that the
script works.)

A real run looks like this (the `What this change does:` block is the
agent's contribution; everything from `3 files, 3 hunks.` down is the
script's unedited output):

```
Task: send reminders in batches

What this change does:
- Drops the no-user assertion and adds send_batch() for batch sending
  (src/notify/client.py)
- Exports send_batch from the package (src/notify/__init__.py)

3 files, 3 hunks.

READ IN THIS ORDER
  1. STOP  src/notify/client.py:10-19   An assertion was removed or changed.

SKIM: 2 hunks (imports 1, docs 1)
```

On a diff that spans several areas and is large enough to be worth
splitting, the script adds a lettered list of coherent, multi-file groups
(folder path plus file count) under a `Consider splitting it:` line. It
never shows a group with just one file -- a lone file is folded into its
nearest group with siblings, or left out of the list entirely.

The script never approves anything and never judges code quality; it only
points at where to look.

## Requirements

Python 3.8 or newer. Standard library only, nothing to install to run the
script itself. Tests are run with pytest; install it with
`pip install -r requirements-dev.txt`.

## Install

Install riverbed as a Claude Code plugin from its own marketplace:

```
claude plugin marketplace add wildthymestudios/riverbed
claude plugin install riverbed@wildthymestudios
```

Or inside a Claude Code session:

```
/plugin marketplace add wildthymestudios/riverbed
/plugin install riverbed@wildthymestudios
```

On a recent Claude Code, one line does both (the two-step form above works
on every version):

```
claude plugin install riverbed --marketplace wildthymestudios/riverbed
```

Once installed, the skill is available as `/riverbed:focused-read`, and
Claude will also reach for it on its own when you ask it to triage a diff —
that comes from the skill's description. It runs focused_read.py on your
`git diff` and reports what to skim, what to look at, and what to stop on.
It never approves anything; the call stays yours.

Installed this way the plugin is user-level, so it's available across all
your projects, no per-project copying. The only requirement is `python3` on
your PATH; focused_read.py is standard library only, so there's nothing to
install.

If you'd rather skip the plugin, copy the skill folder straight into your
Claude Code skills directory instead:

```
mkdir -p ~/.claude/skills
cp -r skills/focused-read ~/.claude/skills/
git diff | python3 ~/.claude/skills/focused-read/focused_read.py --text
```

## Articles

Part one: [The Art of Owning the Code You Didn't Write](#) *(link coming soon)*

## Status

Early. One skill per article, built in the open as the articles come out.

## License

(c) 2026 Paul Kist / Wild Thyme Studios.

riverbed is source-available: the code is here for you to read, run, and
learn from, free for non-commercial use, under the
[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/).
It isn't open source in the formal sense. Commercial use needs a separate
license from Wild Thyme Studios — contact: wildthymestudios.com.

## About

Built by Paul Kist at Wild Thyme Studios.
