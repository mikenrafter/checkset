# Command contracts

`checkset <check> [args]` forwards arguments to the selected script using the
current Python interpreter in isolated mode. It preserves the working directory,
stdout, stderr and exit status. An unknown check or missing check exits 2;
`checkset --help` exits 0.

| Check | Inputs | Output | Exit codes |
| --- | --- | --- | --- |
| `core-lines` or `core_lines` | `--base REV`, `--repo DIR` | JSON object with `paths` and `total`. Each count contains `code`, `comments`, `body_blanks`, `tests`, `docs`, `other`; total also contains `credited`. | 0 measured, 2 invocation or Git failure |
| `comment-density` | `--base REV`, `--repo DIR` | Existing `file:line: readability: ...` diagnostics. | 0 clean, 1 findings, 2 invocation or Git failure |
| `structure-scan` | Files, `--api FILE` repeatable, or `--base REV` and `--repo DIR` | Existing `file:line: structure: ...` diagnostics and caller knowledge summary. | 0 no findings, 1 findings, 2 invocation, Git or file failure |

The core-lines JSON command is new; core_lines previously exposed only a Python
module. Its counting and credit formulas are unchanged. Its JSON is a measurement
report, not a finding schema. The JSON shape is provisional until the generic
`pr-size` measurement moves here and the two outputs are reconciled. The other
two commands retain their text report formats.

## Git selection

The shared Git module resolves the merge-base with HEAD and parses the existing
zero-context, no-renames diff. Renames retain the previous delete/add behavior.
Comment density enables deletion anchors within surviving files and skips
whole-file deletions; structure scan retains its added-lines selection. Missing
references raise a tool error. The inherited diff parser has no new guarantees
for quoted or unusual paths.

Comment density reads committed HEAD content. Structure scan walks tracked files
and reads their working-tree contents, retaining its existing behavior for absent
files. A changed-line selection is not a stored finding baseline.

## Measurement and policy

Line and span measurement stays in core_lines. Density limits and structure
thresholds remain in the respective checks, unchanged from mstack. The parser
recognizes Python indentation, brace-language declarations and hash-comment
languages, with language-specific limitations. The moved tests cover Dart,
Python, Kotlin, Rust and TypeScript examples; they do not establish compiler-level
parsing for every accepted extension. Unknown languages count nonblank lines in
the measurement API, but Git-mode density and structure checks select recognized
source paths only.

## Deferred interfaces

None of the first checks has a stored baseline or versioned finding envelope to
extract. Adding those would change contracts and introduce a new implementation.
Unified JSON findings, baseline storage, staged or working-tree selection modes,
capabilities/version negotiation, packaging, scout installation and mstack
compatibility wrappers remain outside this local scaffold.
