# Label lock (CON-33 B)

Status: **open** — no labels committed yet.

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
