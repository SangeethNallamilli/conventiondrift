# Add the Action to a repository

This guide adds conventiondrift to a Python repository that has an instruction file such as `AGENTS.md`. You need no secrets and no other workflow files.

## Steps

1. Create `.github/workflows/conventiondrift.yml` with this workflow:

   ```yaml
   name: conventiondrift
   on: pull_request
   permissions:
     contents: read
     pull-requests: write
     security-events: write
   jobs:
     conventiondrift:
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@v4
           with:
             fetch-depth: 0
         - uses: SangeethNallamilli/conventiondrift@v1
           env:
             GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
   ```

2. Keep the permissions exactly as shown. `contents: read` reads the repository, `pull-requests: write` maintains the sticky comment, and `security-events: write` uploads SARIF to code scanning. Do not add broader permissions.

3. Keep `fetch-depth: 0` on checkout. A shallow clone cannot compare the base with the head; it produces a head-only report and summary with no comment and no annotations.

4. Do not change the trigger to `pull_request_target`. The Action refuses that trigger with exit 4 and reads nothing from the pull request.

5. Open a pull request that changes Python code governed by a rule in the instruction file. When the workflow finishes, check for one comment, annotations on the instruction file lines, a job summary, a SARIF upload and the four step outputs.

## The `@v1` tag is not published yet

`v1` is the release tag for the Action. It becomes available when the `v1` release is published. Until then, replace `@v1` with a published branch, tag or full commit SHA from `SangeethNallamilli/conventiondrift`.

## When no comment appears

- The pull request caused no finding and fixed nothing. With no existing comment, there is nothing to post; with an existing comment, it is updated to the resolved text.
- The checkout is shallow (`fetch-depth: 1`). Set `fetch-depth: 0`.
- The pull request came from a fork or from Dependabot. The token is read-only, so conventiondrift skips the comment and SARIF upload and says so in the summary; annotations and the summary still report findings, and the `results.sarif` artifact is still written when `sarif: true`.
- The Action input `comment` is `false`.
- No instruction file was found. The summary says "No instruction files found".

## Security notes

- Use `GITHUB_TOKEN` as shown. No repository or organization secrets, personal access tokens or API keys are needed.
- The Action sends no telemetry and contacts only the GitHub API for the comment and SARIF upload.
- Repository code is parsed as data and never executed.
- Before using `fail-on` as a merge gate, follow [Gate pull requests safely](gate-prs.md).
