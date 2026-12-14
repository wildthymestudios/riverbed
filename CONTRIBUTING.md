# Contributing to riverbed

Thanks for helping. Riverbed gets better from real code it hasn't seen yet, so your reports and fixes matter.

## What helps most, in order

1. **A false alarm or a miss.** Open an issue with the "False alarm or miss" form. Pick the tool from the list, then give the input (for example a diff, or a trimmed piece of it), what the tool said, and what it should have said.
2. **A test case.** Turn that report into a case in `evals/cases/`: a `change.diff`, a `task.txt` and an `expected.json`. Copy an existing case to see the shape. `expected.json` can also name the pile of each file, rules that must not fire, text the report must not contain, and the first rows of the reading order: see the top of `evals/test_focused_read.py`. A case from another project's code needs a license that allows it: keep its LICENSE file in the case folder and name the source in `expected.json`, as cases 15 to 20 do. Test cases are the easiest contributions to review, and they're how the rules improve.
3. **A rule fix.** Change `skills/focused-read/rules.json` or `focused_read.py`, and include a test case that fails before your fix and passes after it.
4. **Anything bigger:** open an issue first, so we can agree it fits before you spend time on it.

## The rules

- **Sign off every commit.** Add a `Signed-off-by:` line with `git commit -s`. It states that you have the right to submit the code under this project's license (the [Developer Certificate of Origin](https://developercertificate.org/)). Pull requests without it can't merge.
- **Tests must pass.** Run `pytest` before you open a pull request. The same tests run on every pull request.
- **Keep pull requests small.** One rule, one fix, one case. A large pull request without a linked issue will be asked to split. The `size-check` check asks for a linked issue: on a branch in this repository it leaves a comment; on a fork it fails, with the note on the check's Summary page. `focused-read` posts its sort of your change the same way: as a comment on a branch here, and on the Summary page for every pull request.

## What to expect

Riverbed is maintained by one person alongside other work. There's no promised response time. Every report gets read, and good ones become test cases.

## License

By contributing, you agree that your contribution is licensed under the [Apache License 2.0](LICENSE), the same license as the project.
