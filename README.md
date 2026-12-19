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

Coding agents produce more pull requests, plans and findings than one
person can easily review, often across several workstreams at once.
Someone still has to understand that work, check it and keep track of it.
Riverbed is a set of skills for that job, for anyone working with coding
agents. They cover three areas:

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

focused-read's script runs on any diff, whether an agent or a person wrote
it. It needs only python3. When an agent runs it, the agent also writes a
short summary of what the change does and lists anything outside the task.

## Install

1. Clone Riverbed:
   ```
   git clone https://github.com/wildthymestudios/riverbed
   ```
2. In the repository you want to review, pipe the diff into the script.
   The path assumes Riverbed was cloned inside that repository; change it
   if you cloned it somewhere else:
   ```
   git diff | python3 riverbed/skills/focused-read/focused_read.py --text
   ```
3. Optional: add `--task "what the change was for"` to print the task at
   the top.

focused_read.py uses only the standard library, so there is nothing else
to install.

## Use it with your agent

Give your agent this sentence:

> Before you summarise this change, run
> `riverbed/skills/focused-read/focused_read.py --text` on the diff and
> follow its reading order.

Change the path if Riverbed is somewhere else.

To install it as a skill for an agent that reads skill folders, such as
Codex:

1. Copy the whole `skills/focused-read` folder, so focused_read.py stays
   next to SKILL.md. Codex reads skills from `.agents/skills/` in your
   repo, or from `~/.agents/skills/` for every project:
   ```
   mkdir -p ~/.agents/skills
   cp -r riverbed/skills/focused-read ~/.agents/skills/
   ```
2. Ask the agent to review a change. Codex picks up the skill on its own.

## Claude Code plugin

1. Add the marketplace and install the plugin. It is then available in
   every project:
   ```
   claude plugin marketplace add wildthymestudios/riverbed
   claude plugin install riverbed@wildthymestudios
   ```
2. In a Claude Code session, run `/riverbed:focused-read`.

To use it without the plugin, copy `skills/focused-read` into
`~/.claude/skills/`.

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
