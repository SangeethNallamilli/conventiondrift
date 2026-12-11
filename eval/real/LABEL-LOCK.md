# Label lock (CON-33 B)

Status: **committed** — blind labels landed in `0d5cd5c` before the tool run.

- Label revision: `0d5cd5c` (first commit containing the labels).
- Blind labels: 292 across 25 repositories, all `label_provenance.blind: true`.
- Two selected repositories (`google-research/timesfm`,
  `Usagi-org/ai-goofish-monitor`) have no recognised rule sentence and cannot
  enter the v1 manifest (labels must be non-empty); they stay in the selection
  with 0 labels.
- Measured floors: labels 292/120 **PASS**; Stale labels 0/20 **FAIL**;
  repositories with a Stale label 0/10 **FAIL**; labels per repository 23/27
  **FAIL**. Real Stale precision is not computable (0 Stale verdicts).
- Run: 24 of 25 labelled entries ran. `nextlevelbuilder/ui-ux-pro-max-skill`
  exits 3 with a `history` component error, so 9 labels are unevaluated and the
  harness gate is `passed: false` with `failures: []`. AC-N1.2 / AC-N1.3 are
  not claimed as met.
- `label_revision` is required for any change to a committed label.
- B plans zero corrections. A revision in B means the first labelling was
  wrong, and the revision block must say what was wrong and why.
- The narrow `rule_text` correction in `eval/README.md` (a sentence the
  extractor does not recognise at all) is not a licence to widen here.

## Blind audit by Developer 2

Developer 2 re-labelled three repositories drawn with seed `20261211` from the
frozen list, writing in its own agent directory, with no sight of my labels or
the tool output.

**Disclosure: the audit is not an independent post-label check.** It arrived
on 2026-12-11 before I had written any label for those three repositories.
There were no labels to compare, so the audit is recorded as an input I have
now seen, not as an independent verification. This weakens it, and the lock
records that rather than presenting it as clean.

| Repository | Pinned SHA |
|---|---|
| huggingface/smolagents | `d4b50abb3d5a1d3aff391876276d145c36418370` |
| SuperClaude-Org/SuperClaude_Framework | `ad307ed7640ea8a70a973a97343a766afe711154` |
| ScrapeGraphAI/Scrapegraph-ai | `194055e203afce41ed4e70365dbc416bad756115` |

Developer 2 reported 13 rules: 9 from the selected `AGENTS.md` files and 4 from
SuperClaude's root `CLAUDE.md`. Verdicts: 11 Not verifiable, 2 Insufficient
data (both package-manager), and zero Stale, Holds, Migrating or Contested. Its
judgement calls were the `- [ ]` shape at Scrapegraph `AGENTS.md` L34 and two
package-manager mappings where the sentence is about lockfile editing or
python-versus-uv, not manager choice.

Disagreement count: **not yet computable**. My labels for the three do not
exist. Each will be written with the audit already seen, marked non-blind in
this file, and every disagreement resolved against the verdict definitions:
a label changes only with a stated reason, otherwise the disagreement is
recorded as a judgement call and, if the tool differs, as a defect.

## Per-repository counts and judgement calls

To be recorded per repository as labels lands. The PR body carries the same
table: repository, rules labelled, verdict distribution, judgement calls.

## Early yield probe (not labels)

Read the instruction files of the first five ranked repositories at their pinned
SHAs and applied each checker's `match_rule` semantics to their directive
sentences. This is a probe of the rule surface, not a label set: it assigns no
verdicts.

- The only checker-mappable code-convention sentence is TheAlgorithms/Python's
  "annotate every function parameter and return value with type hints"
  (`type_hints`). last30days-skill names `pytest` only inside a CI command line.
- None of the five states a logging/print, HTTP-client, string-format,
  package-manager choice, money or exception rule.
- The rest is process, review, repository-layout or architecture guidance,
  which is Not verifiable by construction.

If the remaining twenty-five look like this, the pre-registered 20-Stale floor
will fail on the real-repo set. That is a population finding about repositories
that carry a root `AGENTS.md`, not a labelling problem, and the floors and
selection stay unchanged.

## Comparison with the first audit (non-blind)

My labels for the three audit repositories were written after Developer 2's
audit summary and table were in hand. They are in
`eval/real/labels/audit-3.json`, 16 rules across the three repositories, and
every one carries `label_provenance.blind: false`. **This is an adjudication,
not an independent agreement.**

| Measure | Result |
|---|---|
| Rules shared with Developer 2 | 13 |
| Verdict disagreements on shared rules | 0 |
| Rules I added | 3 |
| Labels changed because of the audit | 0 |

The three additions are all `checker: null` / Not verifiable: smolagents
"new built-in tools ... belong on the Hub, not in this repository", Scrapegraph
"never commit secrets", and Scrapegraph "prefer small, reviewable diffs; do not
reformat ... untouched files". Developer 2 did not enumerate them; they are a
coverage difference, not a verdict dispute.

Developer 2's two mapping judgement calls hold against the checker contracts:
`uv.lock` alone names no manager, but `uv lock` / `uv sync` are whole-word `uv`,
so Scrapegraph line 50 maps to package-manager; and `pip` is a whole-word
manager name in SuperClaude `CLAUDE.md` line 7. Both are Insufficient data, 2
and 0 sites, below the minimum of 5.

Because the harness requires `label_provenance.blind: true` for a manifest
entry, these three repositories cannot enter the blind real-repo manifest. The
blind set is therefore the other 27 unless the Manager rules otherwise; this is
recorded rather than worked around.

## Per-repository counts

The three audit repositories, from `eval/real/labels/audit-3.json`:

| Repository | Rule sentences | Checker-mappable | Mappable, no measurable sites | Not verifiable | Insufficient data | Other verdicts |
|---|---:|---:|---:|---:|---:|---:|
| huggingface/smolagents | 4 | 0 | 0 | 4 | 0 | 0 |
| ScrapeGraphAI/Scrapegraph-ai | 7 | 1 | 1 | 6 | 1 | 0 |
| SuperClaude-Org/SuperClaude_Framework | 5 | 1 | 1 | 4 | 1 | 0 |
| **Total** | **16** | **2** | **2** | **14** | **2** | **0** |

The rest of the 27 blind repositories are labelled next; this table grows with
them and is repeated in `eval/real/README.md`.

## Ruling on the contaminated audit repos

The three repositories in `labels/audit-3.json` are shipped as a separate
adjudicated record with `label_provenance.blind: false`; they are not relabelled
to fit the harness and are excluded from blind precision and recall. The blind
set is 27 repositories, and the pre-registered floors apply to that 27. A
failed floor on 27 is reported as a failed gate exactly as it would be on 30.
