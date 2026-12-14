```
  ~  ~~~   ~~~~~~   ~~~   ~~~~~~~~   ~~~~   ~~~~~~   ~~~   ~  ~~~~
 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
   ~~~~~~  ~~~~~~~~~~~~~  ~~~~~~~~~~~~~~~~~~  ~~~~~~~~~~~~  ~~~~~~
      .-.        __         .--.        _         .-.       __
  ___(   )______(  )_______(    )______( )_______(   )_____(  )___
  o  .  o   .  o  .   o  .  o   .  o  .   o  .  o   .  o  .   o

                      R  I  V  E  R  B  E  D
               owning the code your agents write
```

# riverbed

Agent skills for owning the code your agents write.

Moving through a pull request shouldn't burn you out. If you know what
changed and where, you can decide what to do next. Experience trains your
eye for that, especially on code you built yourself. Riverbed is for the
other case: going in cold, on an agent's change or someone else's, in code
you don't know yet.

Riverbed is a growing set of skills for Claude Code. It grows alongside
[The Wild Thyme Dispatch](https://wildthymes.substack.com/?utm_source=github&utm_medium=readme&utm_campaign=riverbed)
series on owning agent output: each essay covers a skill, and Riverbed adds
a tool for practising it.

| Skill area | Tool | Status |
| --- | --- | --- |
| Comprehension: what changed, where, and where to read first | `focused-read` | Available |

## Install

Install riverbed as a Claude Code plugin from its own marketplace:

```
claude plugin marketplace add wildthymestudios/riverbed
claude plugin install riverbed@wildthymestudios
```

The skill is then available as `/riverbed:focused-read`. Claude will also
reach for it on its own when you ask it to triage a diff, because the
skill's description tells it to. It runs focused_read.py on your `git diff`
and reports what to skim, what to look at, and what to stop on. It never
approves anything. The call stays yours.

The plugin installs at user level, so it works across all your projects
with no per-project copying. The only requirement is `python3` on your
PATH. focused_read.py uses the standard library only, so there's nothing
else to install.

### Other ways to install

Inside a Claude Code session:

```
/plugin marketplace add wildthymestudios/riverbed
/plugin install riverbed@wildthymestudios
```

On a recent Claude Code, one line does both:

```
claude plugin install riverbed --marketplace wildthymestudios/riverbed
```

Without the plugin, copy the skill folder into your Claude Code skills
directory:

```
mkdir -p ~/.claude/skills
cp -r skills/focused-read ~/.claude/skills/
git diff | python3 ~/.claude/skills/focused-read/focused_read.py --text
```

## What focused-read does

focused-read reads a diff and turns it into a read-in-order report: what to
stop and read carefully, what to skim, and roughly how big the change is.
It never approves anything or judges code quality. It only points at where
to look.

A Stop means "slow down and read this part yourself." It is never a
verdict on the code.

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
  1. STOP  src/notify/client.py   assertions removed or changed; also adds send_batch() —
                                  lines 10-16

SKIM: 2 hunks
  imports  1
  docs     1
```

## Found a false alarm or a miss?

Open an issue at
[github.com/wildthymestudios/riverbed/issues](https://github.com/wildthymestudios/riverbed/issues).
Include the diff (or a trimmed piece of it), what focused-read said, and
what it should have said. Those reports are how the rules get better.

## Requirements

Python 3.8 or newer, standard library only; tests run with pytest via
`requirements-dev.txt`.

## License

(c) 2026 Paul Kist / Wild Thyme Studios. Source-available under the
[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0/)
for non-commercial use. Commercial use needs a separate license from Wild
Thyme Studios; contact: wildthymestudios.com.

## References

- [The Art of Owning the Code You Didn't Write](https://wildthymes.substack.com/p/the-art-of-owning-code-you-didnt?utm_source=github&utm_medium=readme&utm_campaign=riverbed)
- [The Butcher's Knife](https://wildthymes.substack.com/p/the-butchers-knife?utm_source=github&utm_medium=readme&utm_campaign=riverbed)

## More

How it works and why: [docs/about.md](docs/about.md)
