# INTERFACES (in-repo extract)

**Owner:** the team (Architect / Technical Lead). **Source:** team `INTERFACES.md` **v1.0, 2026-11-12**.
**Status:** in-repo extract of I-8 and I-9; the source document is still the authority.

**Authoritative I-4:** the locked exit-status contract (exit statuses 0 to 4) lives in the team's
`INTERFACES.md` **v1.0, 2026-11-12**, owned by the Architect / Technical Lead. It is held outside this repository and is not vendored here; this extract does not restate I-4. `docs/TRACEABILITY.md` §2.1 is the in-repo evidence map for the I-4 contract rows (CON-99).

This file carries the **I-8 money-name list** and the **I-9 JSON report** section of the team's
`INTERFACES.md`, because both are contracts this repository's code is reviewed against. The rest of
that document (I-1 to I-7, I-10 to I-14) is a team doc that is not yet in this repository, as
`TEST-STRATEGY.md` records. When the full `INTERFACES.md` lands here, these sections move into it
unchanged and this extract is deleted; until then, this file is the reviewable home of I-8 and I-9.

This extract does **not** close the traceability gap: `tools/check_test_traceability.py` still needs
`--spec/--traceability/--docs` inputs and those team documents are still outside this repository, so
the tool keeps having no target docs until the full set lands here.

## I-8 Money-name list

A value is "named like money" when its identifier, split into words at `_` and camelCase
boundaries and lowercased, contains a word from this fixed v1 list:

`price`, `prices`, `amount`, `amounts`, `total`, `totals`, `subtotal`, `cost`, `costs`, `cents`,
`fee`, `fees`, `balance`, `payment`, `refund`, `tax`, `discount`, `salary`, `wage`, `revenue`.

`size` and `sizes` are not included. `checkers/money/sites.py` implements the split and the check
(AC-F3.5). The list is data, not a promise about every English money word.

## I-9 JSON report

The report is one JSON object written in compact form (no whitespace outside JSON string values)
with sorted object keys, LF line endings and one final newline, with no wall-clock timestamp and no
absolute path, so the same input gives the same bytes. The schema is `conventiondrift-report/3`:
each side's `sites` value is an object with sorted keys `cols`, `flags`, `lines`,
`option_ids`, `option_names`, `paths`. `cols`, `flags`, `lines` and `option_ids` are parallel
arrays in the site sort order `(file, line, col, option)`; `flags[i]` is a 0-3 bitmask (bit 0
`follows`, bit 1 `recent`); `option_ids[i]` indexes `option_names`, the distinct option values
(string or null) in first-use order; and `paths` lists contiguous `[file, count]` runs in
ascending file order. Every semantic site field and value matches v1/v2. `render/jsonreport.py`
implements it.

### I-9.1 Report strings are raw data

Every string in the report — rule text, file paths, option names, `new_text`, notes, and
internal-error components and messages — is **raw data**, exactly as it appeared in the repository
or as the fixed internal text defines it. The report promises **no escaping for any sink**: it does
not HTML-escape, shell-quote, Markdown-escape or terminal-escape a value. A consumer that renders a
value into HTML, a shell command, a terminal, Markdown or a log line must escape it for that sink
itself. The one guarantee is JSON validity: each value is a JSON string, so `json.loads` returns the
original text.

### I-9.2 Lone surrogates are emitted, not rejected

A path or rule text that contains a lone (unpaired) UTF-16 surrogate is written as a `\uXXXX` escape
rather than rejected or replaced, so the emitted document is valid JSON but **not strict I-JSON**
(RFC 7493 §2.1 forbids unpaired surrogates). A consumer that requires I-JSON must reject or sanitise
such values itself. This is deliberate: the report is a lossless record of what the repository
contained, discovery already refuses paths it cannot decode, and this is a narrow documented edge
rather than a general promise.
