# Root instruction-file audit (CON-33 B)

The B-v1 gate recorded and gated one root instruction file per repository. The
blind audit found that `SuperClaude-Org/SuperClaude_Framework` also has a root
`CLAUDE.md` (256 non-blank lines) and that the tool discovers it, so a second
file entered the label source without passing the gate.

Audited all 30 selected repositories at their pinned SHAs on 2026-12-11.

## Result

| Measure | Count |
|---|---|
| Repositories with a second root `AGENTS.md`/`CLAUDE.md` | 18 |
| Second file is a pointer stub (< 512 B) | 10 |
| Second file is substantive (≥ 512 B) | 8 |
| Repositories that fail the corrected gate | 0 |

The 10 stubs are 9 to 134 bytes: `last30days-skill`, `screenshot-to-code`,
`mem0`, `exo`, `wshobson/agents`, `book-to-skill`, `pytorch-image-models`,
`fastmcp`, `modelcontextprotocol/python-sdk`, `verl`. They are pointers to the
other file and carry no rules of their own.

The 8 substantive second files all pass the size and line gates:

| Repository | First file | Second file |
|---|---|---|
| nextlevelbuilder/ui-ux-pro-max-skill | `AGENTS.md` 4,871 B / 64 lines | `CLAUDE.md` 6,457 B / 97 lines |
| browser-use/browser-use | `AGENTS.md` 3,296 B / 41 lines | `CLAUDE.md` 3,296 B / 41 lines |
| AgriciDaniel/claude-seo | `AGENTS.md` 10,239 B / 160 lines | `CLAUDE.md` 21,876 B / 283 lines |
| getzep/graphiti | `AGENTS.md` 7,423 B / 35 lines | `CLAUDE.md` 6,134 B / 124 lines |
| tirth8205/code-review-graph | `AGENTS.md` 2,958 B / 48 lines | `CLAUDE.md` 16,063 B / 133 lines |
| SuperClaude-Org/SuperClaude_Framework | `AGENTS.md` 2,860 B / 32 lines | `CLAUDE.md` 12,982 B / 256 lines |
| Usagi-org/ai-goofish-monitor | `AGENTS.md` 3,085 B / 32 lines | `CLAUDE.md` 3,011 B / 76 lines |
| teng-lin/notebooklm-py | `AGENTS.md` 2,114 B / 30 lines | `CLAUDE.md` 5,335 B / 69 lines |

## Corrected rule reading

The gate applies to every root instruction file the tool discovers, not one:
each root `AGENTS.md` and `CLAUDE.md` that is a regular file must be 512 B to
64 KiB with at least 10 non-blank lines, unless it is a pointer stub (under
512 B that only refers to the other file). All 30 repositories pass under this
reading, so the selected set is unchanged; the recorded file list in
`selection.json` was incomplete for 18 of them and the label source is both
files. `selection.json` stays frozen as the selection record; this file is the
addendum that governs labelling.
