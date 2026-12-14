```
   ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
  ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

               R  I  V  E  R  B  E  D
          owning the code your agent writes

 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
  ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
   ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
```

# riverbed

Agent skills for owning the code your agents write.

Agents write a lot of code now. Someone still has to read it, understand
it, and decide what's safe to ship, without burning out doing it --
riverbed is a growing set of agent skills built for that job.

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

## What focused-read does

focused-read reads a diff and turns it into a read-in-order report: what to
stop and read carefully, what to skim, and roughly how big the change is.
It never approves anything or judges code quality -- it only points at
where to look.

A real run looks like this (the `What this change does:` block is the
agent's contribution; everything from `3 files, 3 hunks.` down is the
script's unedited output):

```
Task: send reminders in batches

What this change does:
- Adds send_batch() for sending reminders in batches, exported from the package
  - src/notify/client.py
  - src/notify/__init__.py

Outside the stated task:
- Drops the assertion that a user is present
  - src/notify/client.py

3 files, 3 hunks.

READ IN THIS ORDER
  1. STOP  src/notify/client.py   assertions removed or changed; also adds send_batch();
                                  relates to the task (send) — lines 10-16

SKIM: 2 hunks
  imports  1
  docs     1
```

## Requirements

Python 3.8 or newer, standard library only; tests run with pytest via
`requirements-dev.txt`.

## License

(c) 2026 Paul Kist / Wild Thyme Studios. Source-available under the
[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/)
for non-commercial use; commercial use needs a separate license from Wild
Thyme Studios -- contact: wildthymestudios.com.

## References

- [The Art of Owning the Code You Didn't Write](https://wildthymes.substack.com/p/the-art-of-owning-code-you-didnt?utm_source=github&utm_medium=readme&utm_campaign=riverbed)

## More

How it works and why: [docs/about.md](docs/about.md)
