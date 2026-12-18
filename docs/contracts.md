# Command contracts

`checkset <check> [args]` forwards arguments to the selected script using the
current Python interpreter in isolated mode. It preserves the working directory,
stdout, stderr and exit status. An unknown check or missing check exits 2;
`checkset --help` and `checkset -h` exit 0.

| Check | Inputs | Output | Exit codes |
| --- | --- | --- | --- |
| `core-lines` or `core_lines` | `--base REV`, `--repo DIR` | JSON object with `paths` and `total`. Each count contains `code`, `comments`, `body_blanks`, `tests`, `docs`, `other`; total also contains `credited`. | 0 measured, 2 invocation or Git failure |
| `comment-density` | `--base REV`, `--repo DIR` | Existing `file:line: readability: ...` diagnostics. | 0 clean, 1 findings, 2 invocation or Git failure |
| `structure-scan` | Files, `--api FILE` repeatable, or `--base REV` and `--repo DIR` | Existing `file:line: structure: ...` diagnostics and caller knowledge summary. | 0 no findings, 1 findings, 2 invocation, Git or file failure |
| `pr-size` | `check --base REV`, `--plan FILE`, `--refactor-only --signoff TEXT`; `override --reason TEXT`; `report --days N` | Existing size, ratio, verdict and override reports. | 0 allowed, 1 cap or ratio failure, 2 invocation or Git failure |
| `phase-name-scan` | `--repo DIR`, `--base REV`, `--head REV` or range; `--spec FILE`, `--allow REGEX`, `--mstack DIR`, `--list-words`, `--json` | Existing phase, model, spec and rollout diagnostics or JSON. | 0 clean, 1 hits, 2 invocation or Git failure |
| `naming-check` | `--repo DIR`, `--base REV`, inventory, working-tree, configuration and resolver options | Existing naming text or version-1 JSON. | 0 advisory findings, 1 approved new findings with `--gate`, 2 invocation, coverage, resolver or Git failure |

The core-lines JSON is the single count report shape. Its raw `paths` and `total`
fields are retained. Aggregate `credited` now agrees with pr-size: source code
minus comment and in-body blank credits, minus up to the configured added-doc
credit, floored at zero, plus non-source additions. Both use
`Count.credited_core()` with the `doc_credit` read by `core_lines.size_limits()`
from `scripts/pr_size_limits.json`. This intentionally changes the provisional JSON value for ranges
containing documentation or non-source additions. PR-size exits stay unchanged. Its text report lists credit amounts separately from raw counts.
The aggregate JSON includes a `credits` object with `comments`, `body_blanks` and `docs`;
`Count.breakdown()` supplies these amounts for both reports. `Count.credited` remains the source-only intermediate measurement.

## Git selection

`core-lines --base A --head B --json` compares A directly to B, independent of HEAD
and without resolving a merge-base. Omit `--head` to retain the default merge-base scope.

For core-lines, pr-size, comment-density and structure-scan, the shared Git
module resolves the merge-base with HEAD and parses the existing zero-context,
no-renames diff. Phase and naming retain their distinct selection flags while
sharing Git execution, merge-base resolution and the hunk-header parser. Renames retain the previous delete/add behavior.
Comment density enables deletion anchors within surviving files and skips
whole-file deletions; structure scan retains its added-lines selection. Missing
references raise a tool error. The inherited diff parser has no new guarantees
for quoted or unusual paths.

Comment density reads committed HEAD content. Structure scan walks tracked files
and reads their working-tree contents, retaining its existing behavior for absent
files. A changed-line selection is not a stored finding baseline.

## Measurement and policy

Line and span measurement stays in core_lines. PR-size retains its caps, ratio,
stack-plan exception and override log under `$XDG_STATE_HOME/pr-stacks`. Density limits and structure
thresholds remain in the respective checks, unchanged from mstack.

Dart and Python use `pattern_core.standards` when importable, or one persistent
`pattern-core standards --stream` worker when the executable is on PATH. Line
kinds and declaration spans share that provider across core-lines, pr-size,
comment-density and structure-scan. Python docstrings retain the existing comment
credit, and doctest examples retain their test-line treatment. Syntax errors
produce tool errors instead of guessed measurements.

Without pattern-core, the hand parser remains available and prints one warning
per language to stderr. Other languages retain their brace or hash-comment
heuristics. `scripts/hand_parsed_languages.json` lists their primary ownership;
the ownership test rejects both an unlisted hand-parser language and a language
that has moved to the AST provider without leaving the list. Fallback support
for Dart and Python does not restore their primary hand-parser ownership.

Unknown languages count nonblank lines in the measurement API, but Git-mode
density and structure checks select recognized source paths only.

## Vocabulary and naming state

Phase scanning uses a bundled extraction of mstack vocabulary. Its word lists,
source provenance fields and default reports match the source at extraction;
`--mstack DIR` still derives live vocabulary from that tree. Updating mstack alone
does not update the bundled list. `--spec` and project allowlists retain their
existing behavior.

Naming retains its own inventory, working-tree mode, history caches, baselines,
exceptions and approval gates. Read [naming policy](naming.md) and
[resolver setup](../scripts/naming_check/ADAPTERS.md) before use. Resolver caches
are invalidated by code signatures; moved code can cause recomputation.

## Deferred interfaces

Unified findings and baselines across checks, staged or working-tree modes for
the line checks, capabilities/version negotiation, packaging, scout installation
and mstack compatibility wrappers remain outside this local scaffold.

## Source encoding

Pr-size, core-lines and comment-density skip committed files that are not valid
UTF-8 and emit `warning: skipping non-UTF-8 file REV:PATH` on stderr. Skipped
files contribute no counts or density findings; the exit code reflects the
remaining files. Git diff text uses replacement decoding so a non-UTF-8 hunk
cannot prevent selection of other files. Phase-name-scan also uses replacement
decoding and scans comments around replacement characters.
