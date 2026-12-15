# conventiondrift

Pre-release skeleton. The Technical Writer owns this file and will replace it.

## Use as a GitHub Action

```yaml
name: conventiondrift
on: pull_request
permissions:
  contents: read
  pull-requests: write
  security-events: write
jobs:
  drift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: SangeethNallamilli/conventiondrift@main
        with:
          fail-on: new-stale
          comment: "true"
          sarif: "true"
          history-days: "90"
          paths: ""
          exclude: "vendor/**,gen/**"
          config: path/to/.conventiondrift.yml
```

No release tag is published in this checkout yet, so the snippet uses `@main`; pin `@v1` once that tag exists.

The inputs are `fail-on` (`none`, `new-stale` or `any-stale`; empty uses the policy), `comment`, `sarif`, `history-days`, `paths`, `exclude` and `config`. An empty `config` keeps the default `.conventiondrift.yml` in the repository root.
