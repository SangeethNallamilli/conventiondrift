# Gate pull requests safely

By default conventiondrift reports findings without failing the check. You can make it fail a pull request when a rule becomes stale, but only after you protect the gate itself.

## `fail-on` values

| Value | Fails when |
|---|---|
| `none` (default) | Never on findings. Internal errors still exit 3. |
| `new-stale` | This pull request causes at least one new Stale finding (made stale by code, or a Stale rule added). Pre-existing Stale rules do not fail the run. |
| `any-stale` | Any rule is Stale after the pull request, including pre-existing Stale rules. |

A head-only run (shallow clone, missing object or no merge base) never fails on verdicts, in any `fail-on` mode. An internal error exits 3 under every mode, including `none`, and the Action has no opt-out.

## Set `fail-on`

In the workflow, pass the Action input:

```yaml
      - uses: SangeethNallamilli/conventiondrift@v1
        with:
          fail-on: new-stale
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

or set `fail-on: new-stale` in `.conventiondrift.yml`. An explicit Action input wins over the config file. An invalid value fails as a usage error (exit 2) with a message naming `none`, `new-stale` and `any-stale`.

## Protect the gate with branch protection

On a `pull_request` event GitHub runs the workflow file from the pull request's branch. A contributor can weaken or remove the check in their own pull request. Before you rely on conventiondrift as a merge gate:

1. Make the conventiondrift check a **required status check** in branch protection.
2. Protect `.github/workflows/` with **CODEOWNERS** review so a pull request cannot change workflow files without a maintainer's approval.
3. Use `fail-on: new-stale` or `any-stale` only together with those two controls.

## Why base policy protects the gate

In a compare run, when the effective `fail-on` is not `none`, conventiondrift reads thresholds, enabled checkers, config ignores and inline ignore markers from the **base-branch tip**, not from the pull request head. A pull request that loosens thresholds, disables a checker, adds an ignore or adds an inline marker is still judged by the base policy. The summary lists each such policy change under "Takes effect after merge". Head-only and scan modes have no base side and always use policy from the analyzed commit or scanned working tree; they never fail on verdicts, whatever `fail-on` is set.

## Read the failure

- Exit 1 means the gate was met by verdicts; the comment, annotations and summary show the findings.
- Exit 2 means a usage error; the message names the invalid flag or `fail-on` input and no report files are written.
- Exit 3 means an internal error. The summary carries an "Internal error" section with a fixed description and no stack trace, file content or token. Exit 3 wins if the gate would also have failed with exit 1.
- Exit 4 means the Action was triggered by `pull_request_target`, which is refused.

`fail-on` is also available on the CLI as `--fail-on none|new-stale|any-stale`. See [I-4 Exit status](../reference/i-4-exit-status.md) and [I-5 Action inputs and outputs](../reference/i-5-action.md).
