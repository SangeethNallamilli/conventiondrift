# Real-repository evaluation set (CON-33 B)

Thirty real public Python repositories at pinned commit SHAs, plus blind labels.
This slice proves the checkers against real-world convention drift; the
synthetic set in `eval/synthetic/` proves each verdict cell.

Nothing from these repositories is executed, built or installed. No repository
is vendored into this tree: only the instruction-file path, its SHA-256, the
pinned commit SHA and the labels are committed. Submodules are never
initialised. Size and file caps are applied during selection, before any
labelling, so a slow scan is not the thing that disqualifies a repository.

## Selection rule B-v1

The rule is fixed and a third party can re-run it against the committed
snapshot.

1. Query the GitHub REST repository search:

   ```text
   GET https://api.github.com/search/repositories
       ?q=language:Python stars:>=1000 archived:false fork:false pushed:>=2026-06-11
       &sort=stars&order=desc&per_page=100&page=1..10
   ```

   Snapshot date 2026-12-11. The ten raw responses are committed under
   `eval/real/snapshot/` and their SHA-256 digests are recorded in
   `selection.json` (`page_sha256`, `combined_sha256`). `page_sha256` digests
   the compact JSON of each page, not the bytes of the committed file:
   `hashlib.sha256(json.dumps(page, separators=(",", ":"), sort_keys=True).encode())`.
   `combined_sha256` is the SHA-256 of the ten hex digests concatenated with no
   separator. Reproduce both:

   ```sh
   python3 - <<'PY'
   import hashlib, json
   from pathlib import Path

   selection = json.loads(Path("eval/real/selection.json").read_text())
   for index, want in enumerate(selection["page_sha256"], 1):
       page = json.loads(Path(f"eval/real/snapshot/page-{index:02d}.json").read_text())
       got = hashlib.sha256(
           json.dumps(page, separators=(",", ":"), sort_keys=True).encode()
       ).hexdigest()
       assert got == want, (index, got, want)
   combined = hashlib.sha256("".join(selection["page_sha256"]).encode()).hexdigest()
   assert combined == selection["combined_sha256"], combined
   print("all page and combined digests match")
   PY
   ```

2. Walk the ranked list (stars descending) and keep the first 30 that pass
   every gate, in order:

   | Gate | Value |
   |---|---|
   | Primary language | Python |
   | Archived, fork, own repo | excluded |
   | Repository size | ≤ 80,000 KB |
   | Licence (SPDX) | MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, MPL-2.0 |
   | Topics | none of `http-client`, `http`, `logging`, `testing`, `test-framework`, `packaging`, `formatter`, `code-formatter`, `type-checking`, `type-hints`, `money`, `exceptions`, `error-handling` |
   | Instruction file | every root `AGENTS.md` and `CLAUDE.md`, regular file, 512 B to 64 KiB, at least 10 non-blank lines (pointer stubs under 512 B excepted) |
   | Python substance | at least 30 non-test `.py` files in the pinned tree |

   The topic gate keeps out repositories whose product *is* one of the modelled
   facilities (an HTTP client library, a logging library, a test framework), so
   a clean result is not a tautology.

   Language mix is Python only on purpose: the v1 extractor parses Python, and
   a repository in another language would yield zero sites by construction, so
   no label on it could be verified. Including a token non-Python repo would
   overstate coverage.

3. Stop at 30. A qualifying repository is never skipped to improve the mix.

### Pool and fallback

The first pass read the top 300 ranked repositories and produced 25 qualifiers.
The pool was extended to the top 1,000 (the search API's ceiling) without
relaxing any gate, and the 30th qualifier was found at rank 361. Every examined
candidate and its exclusion reason is in `selection.json` (`excluded`) and
`EXCLUSIONS.md`. No criterion was relaxed to reach 30; had the full pool
produced fewer, the shortfall and exclusion counts would ship as the result.

## Limitations of this set

Two limits must travel with the published numbers:

1. The topic gate removes repositories whose product is one of the modelled
   facilities. That avoids tautological Holds, but precision and recall on this
   set say nothing about HTTP-client, logging, test-framework, money,
   exceptions, type-hints, formatter or packaging libraries themselves.
2. The query is `language:Python` and the licence gate admits six permissive
   licences only, so the set is permissively licensed, Python-primary
   repositories. Polyglot repositories with Python as a second language never
   entered the pool. This is narrower than the 20-plus-10 split the plan
   described; it is a limitation of B, not a defect, and the snapshot is not
   re-queried to widen it.

The instruction-file addendum in `instruction-file-audit.md` records that 18
repositories carry a second root instruction file, which the tool also reads.

## Licence and redistribution

Selection admits permissive licences only. The committed evaluation data is
the pinned SHA, the instruction-file path and digest, and short rule sentences
needed to score a match. Repository code is not copied into this tree, so the
set does not redistribute third-party source. A clone script resolves each
repository at the pinned SHA at run time.

## Blind labelling discipline

1. Labels are written from the instruction file and the code at the pinned SHA,
   before the tool is run against that repository.
2. The first commit containing the labels records the label revision and is
   referenced in the PR that adds the labels.
3. `label_revision` is required for any later change to a label. B plans zero
   corrections: a revision in B means the first labelling was wrong and the
   block must say so. The narrow correction rule in `eval/README.md` (a
   `rule_text` that is not a rule the extractor recognises) is not a licence to
   widen here.
4. Developer 2 re-labels three randomly chosen repositories blind, from the
   instruction file and code only, with no sight of the labels or the tool
   output. Every disagreement is resolved in writing before the run: either
   the label changes with a stated reason, or it is recorded as a judgement
   call. The audit, and what it changed, is recorded in the label lock.

## Pre-registered floors and failure policy

Registered before the first label, not after the run. The floors apply to the
**27 blind repositories**. Three adjudicated audit repositories are a separate
record and are excluded from the blind metrics, so the repository denominator is 27.

| Quantity | Floor |
|---|---|
| Labels in the real-repo set | ≥ 120 |
| Stale-labelled rules | ≥ 20 |
| Repositories carrying at least one Stale label | ≥ 10 |
| Labels per repository | ≥ 2 |

The published set is **27 blind real repositories, 3 adjudicated audit
repositories excluded from the blind metrics**. The run publishes Stale
precision and recall for the blind real repos, for the synthetic set, and
combined, each with the verdict count behind it. A missed
floor is reported as a failed release gate, not explained away. If the set has
no drift, or the labels show the tool is wrong, that number is published as
found; labels are not adjusted to move it.

## Reproducing

Each repository is cloned at the SHA in `selection.json`; the branch is never
used. Clones are throwaway and live outside this tree. `eval/output.json` is
the only source quoted for published numbers, and each number names the file
and field it came from.

## Published result

The labels were committed at `063f7e6` before the tool was run. The
published `eval/output.json` is the run at `1a01809`; its `manifest_sha256`
`a475ada4179df4bba1a00f1fe87104d7951be77bc0212e9e1389f0aec00bd0dc` matches
the manifest that holds those labels.

| Floor | Required | Measured | Result |
|---|---:|---:|---|
| Labels in the real-repo set | ≥ 120 | 292 | **PASS** |
| Stale-labelled rules | ≥ 20 | 0 | **FAIL** |
| Repositories with at least one Stale label | ≥ 10 | 0 | **FAIL** |
| Labels per included repository | ≥ 2 | 23 of 27 | **FAIL** |

The real-corpus Stale floor was not met. The measured shortfall is 0 Stale
labels against a floor of 20, in 0 repositories against a floor of 10. The
finding is that this set of popular real repositories contains few
checker-testable rules: 278 of the 292 labels are Not verifiable by
construction, 12 map to a checker but have fewer than five measurable sites,
one Holds and one is Contested. The floors and the selection were not changed,
and no label was adjusted after the run.

Per-repository shortfalls against the >= 2 floor, in one place:

| Repository | Labels |
|---|---:|
| `github/spec-kit` | 1 |
| `usestrix/strix` | 1 |
| `google-research/timesfm` | 0 |
| `Usagi-org/ai-goofish-monitor` | 0 |

The two zero-label repositories stay in the 27-repository denominator and count
as 0, so the per-repository floor is 23 of 27, not 23 of 25.

### The B floors are enforced in code

`tools/run_eval.py` applies the four B floors in addition to AC-N1.2/N1.3 and
publishes the counts under `gate.real_set`. The denominator is
`selection.json` minus `labels/audit-3.json`: 27 blind repositories, with a
selected repository that carries no label counted as 0 rather than dropped.
The failure codes are `real_labels_total_floor`, `real_stale_labels_floor`,
`real_stale_repos_floor` and `real_labels_per_repo_floor`. The check is not
part of the required `ci` job because the full run needs the 25 clones; the
command is:

```sh
python3 tools/run_eval.py --manifest eval/manifest.json --allow-clone --json
```

Recorded at commit `1a01809`: exit 1. `real_labels_total_floor` passed (292
against 120), while `real_stale_labels_floor` (0 against 20),
`real_stale_repos_floor` (0 against 10) and `real_labels_per_repo_floor` (23
of 27) failed. The gate red at this head has two separate causes: the `history`
run error on `nextlevelbuilder/ui-ux-pro-max-skill` below, which sets
`passed: false` on its own, and the three B floor failures. Neither is
suppressed.

Real-entry Stale precision is **not computable**: the run produced 0 real Stale
verdicts, so there is no denominator. The output records
`metrics.precision.real.precision_percent: null` and
`stale_verdicts: 0`; no percentage is quoted. The synthetic set carries the
combined figure (24/24, 100%), and AC-N1.2 / AC-N1.3 are **not** claimed as met
by this slice.

## Coverage and run errors

Twenty-seven blind repositories were selected. Two of them,
`google-research/timesfm` and `Usagi-org/ai-goofish-monitor`, contain no
recognised rule sentence at their pinned SHAs: TimesFM's `AGENTS.md` is setup
and command guidance, and Usagi's two instruction files are Chinese and match
none of the eight English imperative shapes. The v1 manifest rejects an entry
with an empty label list, so those two cannot enter `eval/manifest.json`
without inventing a label. They stay in `selection.json` and are reported here
with 0 labels; the blind run covers 25 repositories. This is a manifest-schema
limitation, not a post-hoc exclusion for a bad result.

One run error remains: `nextlevelbuilder/ui-ux-pro-max-skill` exits 3 with a
`history` component error on a full clone, so its 9 labels are not evaluated
and the output reports 24 real entries. The exit 3 is recorded as a defect on
CON-33 and is not fixed in this PR. The run error sets `passed: false` on its
own; separately, the three B floors above are now encoded in the gate and fail
with their named codes. The AC floors themselves pass on the synthetic set.

## Per-repository rule counts

The counts separate "the instruction file does not talk about code" from "it
talks about code but the tool cannot see the sites". These are the 25 blind
repositories that yield at least one recognised rule; the three adjudicated
audit repositories are in `labels/audit-3.json` and are excluded from the blind
metrics.

| Repository | Rule sentences | Checker-mappable | Mappable, no measurable sites | Not verifiable | Insufficient data | Other verdicts |
|---|---:|---:|---:|---:|---:|---:|
| AgriciDaniel/claude-seo | 6 | 0 | 0 | 6 | 0 | 0 |
| NandhaKishorM/laya | 2 | 0 | 0 | 2 | 0 | 0 |
| PrefectHQ/fastmcp | 44 | 2 | 0 | 42 | 0 | 2 |
| TheAlgorithms/Python | 2 | 0 | 0 | 2 | 0 | 0 |
| abi/screenshot-to-code | 6 | 3 | 3 | 3 | 3 | 0 |
| anthropics/claude-quickstarts | 52 | 1 | 1 | 51 | 1 | 0 |
| browser-use/browser-use | 10 | 2 | 2 | 8 | 2 | 0 |
| exo-explore/exo | 5 | 0 | 0 | 5 | 0 | 0 |
| getzep/graphiti | 9 | 0 | 0 | 9 | 0 | 0 |
| github/spec-kit | 1 | 0 | 0 | 1 | 0 | 0 |
| huggingface/pytorch-image-models | 3 | 0 | 0 | 3 | 0 | 0 |
| img2threejs/img2threejs | 2 | 0 | 0 | 2 | 0 | 0 |
| mem0ai/mem0 | 33 | 1 | 1 | 32 | 1 | 0 |
| modelcontextprotocol/python-sdk | 15 | 1 | 1 | 14 | 1 | 0 |
| mukul975/Anthropic-Cybersecurity-Skills | 7 | 0 | 0 | 7 | 0 | 0 |
| mvanhorn/last30days-skill | 12 | 1 | 1 | 11 | 1 | 0 |
| nextlevelbuilder/ui-ux-pro-max-skill | 9 | 0 | 0 | 9 | 0 | 0 |
| openai/openai-python | 4 | 0 | 0 | 4 | 0 | 0 |
| scrapy/scrapy | 14 | 0 | 0 | 14 | 0 | 0 |
| teng-lin/notebooklm-py | 2 | 0 | 0 | 2 | 0 | 0 |
| tirth8205/code-review-graph | 21 | 0 | 0 | 21 | 0 | 0 |
| usestrix/strix | 1 | 0 | 0 | 1 | 0 | 0 |
| verl-project/verl | 3 | 0 | 0 | 3 | 0 | 0 |
| virgiliojr94/book-to-skill | 12 | 0 | 0 | 12 | 0 | 0 |
| wshobson/agents | 17 | 3 | 3 | 14 | 3 | 0 |
| **Total** | **292** | **14** | **12** | **278** | **12** | **2** |

The frozen selection record is `eval/real/selection.json` at this head. Its
content is unchanged since `010ccc2`, the post-rebase equivalent of the
pre-rebase `89866f1`: `git diff 010ccc2 HEAD -- eval/real/selection.json` is
empty. No committed document cites the earlier, sign-off-only rewrite identity.
