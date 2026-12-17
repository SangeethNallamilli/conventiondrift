# conventiondrift documentation

conventiondrift checks whether a Python codebase still follows the rules written in its AI agent instruction files, such as `AGENTS.md` and `CLAUDE.md`. On a pull request it reports only the rules whose status the pull request changed, using a sticky comment, annotations, a job summary, SARIF and step outputs.

It is a static checker: it parses repository files as data and never runs or imports your code.

## Start here

- [Quickstart](quickstart.md) - run the checker locally and add the workflow to a repository.
- [How-to guides](how-to/index.md) - configure policy, silence a rule, use the CLI, gate pull requests and read the outputs.
- [Checkers](checkers/index.md) - one page for each of the eight checkers:
  [logging](checkers/logging.md), [http-client](checkers/http-client.md),
  [test-framework](checkers/test-framework.md), [money](checkers/money.md),
  [string-format](checkers/string-format.md), [exceptions](checkers/exceptions.md),
  [type-hints](checkers/type-hints.md) and [package-manager](checkers/package-manager.md).
- [Full reference](reference/index.md) - the stable interfaces: the CLI, the pull request comment, exit status, Action inputs and outputs, the config file, the inline ignore marker, the money-name list and the JSON report.
- [How it works](how-it-works.md) - discovery, rule extraction, checkers, verdicts and before/after comparison.
- [Troubleshooting](troubleshooting.md) - common symptoms, causes and fixes.
- [Platform notes](platform-notes.md) - supported runners, operating systems, Python and Git versions, and platform-specific limits.

## What it never does

- It never runs, imports or executes repository code.
- It never calls an AI model or any non-GitHub network service, and it sends no telemetry.
- It needs no repository or organization secrets; the Action uses GitHub's automatic `GITHUB_TOKEN`.
- It does not block a pull request by default: `fail-on` defaults to `none`.

The public [README](https://github.com/SangeethNallamilli/conventiondrift/blob/main/README.md) carries the short setup, comparison and security guide. These pages are the longer user documentation set.
