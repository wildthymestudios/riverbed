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

1. Clone Riverbed into your home folder, outside the project you want to
   review:
   ```
   git clone https://github.com/wildthymestudios/riverbed ~/riverbed
   ```
2. In the root of the project you want to review, pipe the diff into the
   script. To review everything you have changed since `HEAD`, including
   staged changes and new files:
   ```
   git add -N . && git diff --no-color --src-prefix=a/ --dst-prefix=b/ HEAD | python3 ~/riverbed/skills/focused-read/focused_read.py --text
   ```
   `git add -N .` records an intent-to-add entry in the index for each new
   file that is not ignored, so the diff can show it. It does not stage
   the file's contents.
3. To review the commits on a branch instead, diff against the base ref
   the branch started from. Replace `origin/main` with your base ref:
   ```
   git diff --no-color --src-prefix=a/ --dst-prefix=b/ origin/main...HEAD | python3 ~/riverbed/skills/focused-read/focused_read.py --text
   ```
4. Optional: add `--task "what the change was for"` to print the task at
   the top.

The flags give the script the patch format it reads, also when
`diff.noprefix`, `diff.mnemonicPrefix` or `color.ui=always` is set. If
it gets another format, or no diff at all, it prints the reason on
stderr and exits with status 1.

focused_read.py uses only the standard library, so there is nothing else
to install.

## Use it with your agent

Give your agent this sentence:

> Before you summarise this change, run `git add -N . && git diff --no-color --src-prefix=a/ --dst-prefix=b/ HEAD | python3 ~/riverbed/skills/focused-read/focused_read.py --text`
> from the project root and follow its reading order.

Change the path if Riverbed is somewhere else.

To install it as a skill for an agent that reads skill folders, such as
Codex:

1. Copy the whole `skills/focused-read` folder, so focused_read.py stays
   next to SKILL.md. Codex reads skills from `.agents/skills/` in your
   repo, or from `~/.agents/skills/` for every project:
   ```
   mkdir -p ~/.agents/skills
   cp -r ~/riverbed/skills/focused-read ~/.agents/skills/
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

To use it without the plugin:

1. Clone Riverbed to `~/riverbed` as in Install, then copy the whole skill
   folder:
   ```
   mkdir -p ~/.claude/skills
   cp -r ~/riverbed/skills/focused-read ~/.claude/skills/
   ```
2. In the root of your project, run the installed script:
   ```
   git add -N . && git diff --no-color --src-prefix=a/ --dst-prefix=b/ HEAD | python3 ~/.claude/skills/focused-read/focused_read.py --text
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
