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
without burning out. Riverbed is a growing set of skills that help with
that job, for anyone working with coding agents. They cover three areas:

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
It needs only python3. An agent that runs it adds its part: a short summary
of what the change does and anything outside the task.

## Install

```
git clone https://github.com/wildthymestudios/riverbed
git diff | python3 riverbed/skills/focused-read/focused_read.py --text
```

Pass `--task "what the change was for"` to print the task at the top.
focused_read.py uses the standard library only, so there's nothing else to
install.

## Use it with your agent

Give your agent this one sentence:

> Before you summarise this change, run
> `riverbed/skills/focused-read/focused_read.py --text` on the diff and
> follow its reading order.

Change the path if you cloned Riverbed somewhere else.

For agents that read skill files, copy the whole `skills/focused-read`
folder, not just SKILL.md, so the script sits next to it. Codex reads
skills from `.agents/skills/` in your repo, or from `~/.agents/skills/` for
every project, and picks this one up when you ask it to review a change:

```
mkdir -p ~/.agents/skills
cp -r riverbed/skills/focused-read ~/.agents/skills/
```

## Claude Code plugin

For Claude Code, two commands install it for every project:

```
claude plugin marketplace add wildthymestudios/riverbed
claude plugin install riverbed@wildthymestudios
```

The skill is then available as `/riverbed:focused-read`. Without the
plugin, copy `skills/focused-read` into `~/.claude/skills/`.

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
