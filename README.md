```
  ~  ~~~   ~~~~~~   ~~~   ~~~~~~~~   ~~~~   ~~~~~~   ~~~   ~  ~~~~
 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
   ~~~~~~  ~~~~~~~~~~~~~  ~~~~~~~~~~~~~~~~~~  ~~~~~~~~~~~~  ~~~~~~
      .-.        __         .--.        _         .-.       __
  ___(   )______(  )_______(    )______( )_______(   )_____(  )___
  o  .  o   .  o  .   o  .  o   .  o  .   o  .  o   .  o  .   o

                      R  I  V  E  R  B  E  D
                owning the work your agents do
```

# riverbed

[![tests](https://github.com/wildthymestudios/riverbed/actions/workflows/tests.yml/badge.svg)](https://github.com/wildthymestudios/riverbed/actions/workflows/tests.yml)

Agent skills for owning the work your agents do.

Agents now produce more than one person can comfortably take in: pull
requests, plans, findings, and several workstreams running at once.
Someone still has to understand it, check it, and stay on top of it,
without burning out. Riverbed is a growing set of skills for Claude Code
that help with that job, across three areas:

- **Comprehension:** what does it actually do?
- **Verification:** is it right, and is it ready?
- **Orchestration:** am I on top of it all?

Riverbed grows alongside
[The Wild Thyme Dispatch](https://wildthymes.substack.com/?utm_source=github&utm_medium=readme&utm_campaign=riverbed)
series on owning agent output: each essay covers a skill, and Riverbed adds
a tool for practising it.

| Area | Tool | Status |
| --- | --- | --- |
| Comprehension | [`focused-read`](skills/focused-read/README.md): what changed, where, and where to read first | Available |
| Verification | | Coming |
| Orchestration | | Coming |

## Works with

focused-read's script runs on any diff, written by any agent or by a person.
It needs only python3. The Claude Code plugin is the easiest install, and it
adds the agent's part: a short summary of what the change does and anything
outside the task.

## Install

### Claude Code plugin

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

### Any agent, or none

```
git clone https://github.com/wildthymestudios/riverbed
git diff | python3 riverbed/skills/focused-read/focused_read.py --text
```

Pass `--task "what the change was for"` to print the task at the top.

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

## Skills

Each skill has its own page with what it does, a real run, and how to
report a false alarm.

- [focused-read](skills/focused-read/README.md): turns a diff into a
  read-in-order report of what to stop on, what to look at, and what to
  skim. It never approves anything.

## Requirements

Python 3.8 or newer, standard library only; tests run with pytest via
`requirements-dev.txt`.

## License

Licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE). Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## References

- [The Art of Owning the Code You Didn't Write](https://wildthymes.substack.com/p/the-art-of-owning-code-you-didnt?utm_source=github&utm_medium=readme&utm_campaign=riverbed)
- [The Butcher's Knife](https://wildthymes.substack.com/p/the-butchers-knife?utm_source=github&utm_medium=readme&utm_campaign=riverbed)

## More

How it works and why: [docs/about.md](docs/about.md)

What changed in each release: [CHANGELOG.md](CHANGELOG.md)
