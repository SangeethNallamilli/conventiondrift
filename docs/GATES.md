# GATES.md: conventiondrift quality gates

Owner: Tech Lead, acting as interim Gatekeeper (D-TL-03). Locked 2026-11-12 (ET), before any production code.
Source: Test Engineer's proposal, TEST-STRATEGY.md §2, accepted unchanged.
These thresholds can be raised but never lowered. Changing one needs a new DECISIONS.md entry made before the change.

## Merge gate (every change)
1. Coverage: at least 90% of lines and 85% of branches overall.
2. Mutation score: at least 80% overall. **Report-only since D-TL-29(d)** (owner instruction 2026-11-12, recorded in CON-16; the weekly schedule runs it, owner decision 2026-11-13, as cited in `ci.yml`): it is not in the required `ci` aggregate, so a score below this line does not block a merge today. The numeric target is unchanged, and making it blocking again is the owner's call only.
3. Critical modules: at least 95% branch coverage and a 90% mutation score. These are rule extraction, checker mapping, the verdict engine, the before/after comparison, and escaping. The 95% branch half is enforced by `scripts/ci/check_coverage.py`; the 90% mutation half carries the same D-TL-29(d) report-only status as item 2.
4. Zero flaky tests. No retries in CI.
5. The fast CI stage finishes in under 5 minutes.
6. Every AC it touches is mapped to a test in TRACEABILITY.md. Every bug fix comes with a regression test.
7. Code Reviewer approval.
8. Security gate passed (owned by the Security Reviewer): no open High or Critical findings, a clean dependency scan, no unvetted new dependencies, and no secrets.

## Release gate
- Every merge-gate check is green on the release candidate.
- QA-REPORT.md shows every AC passing, each with its own QA scenario.
- The Security Reviewer has signed off on the final release.
- Docs and CHANGELOG.md have been checked against the real software (Technical Writer).
- No open Medium or higher security findings (from SECURITY-LOG.md).

## Pre-build gates
- Spec gate: every AC is pass/fail testable (Test Engineer), the scope is feasible (Architect), and the threat-model inputs are covered (Security Reviewer).
- Design gate: DESIGN.md and INTERFACES.md are locked, and the fault-injection hook meets T-22 (Security Reviewer sign-off).
