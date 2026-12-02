```
       .~~~.       .~~~.       .~~~.
    __/     \_____/     \_____/     \__
   /  ~  ~  ~  ~  ~  ~  ~  ~  ~  ~  ~   \
   \__  ~  ~  ~  ~  ~  ~  ~  ~  ~  ~  __/
      \_____/     \_____/     \_____/

             r i v e r b e d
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

focused-read sorts every hunk in a diff into Skim, Look, or Stop, so you know
where to spend attention before you start reading. It's a comprehension
skill: it won't tell you if the code is good, just where to look first and
what you can safely skim.

```
git diff | python3 skills/focused-read/focused_read.py --text
```

(run from a clone of this repo; it also doubles as a sanity check that the
script works.)

See `skills/focused-read/SKILL.md` for how an agent should use it.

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
