# Extraction record

Source: mstack commit `03713b2096364308b399fd8ff6a45f9c91eca452`, under
`skills/build-loop/scripts`. Copied code retains its MIT license. The mstack
checkout was not edited. This repository has no remote.

## Preserved tests

Commands use `python3 -I -m unittest discover -s <tests> -p test_<check>.py`.
Source tests use mstack's scripts/tests directory; moved tests use this
repository's scripts/tests directory.

| Check | Source baseline | Moved before extraction | After extraction |
| --- | --- | --- | --- |
| core_lines | 15 passed | 15 passed | 15 passed |
| comment-density | 9 passed | 9 passed | 9 passed |
| structure-scan engine | 3 passed | 3 passed | 3 passed |
| structure review-ledger integration | 1 passed | Remains in mstack | Remains in mstack |

The structure source suite ran 4 tests in total. Its review-ledger integration
test checks mstack concern names and policy bars; copying that test would require
the workflow implementation the proposal explicitly keeps in mstack.

At extraction, four CLI tests passed before and after the move, for 31 standalone
tests in total. Their coverage was:

| Case | Checks tested |
| --- | --- |
| Full report and exit parity with direct scripts | comment-density, structure-scan |
| Help and missing-reference exit parity | core-lines, comment-density, structure-scan |
| Explicit API files | structure-scan |
| Literal count JSON and alias parity | core-lines |
| Unknown command | umbrella dispatcher |
| Repository paths containing spaces | core-lines |
| Divergent base and uncommitted source changes | core-lines |

The review fixes add per-check divergent-base tests for comment-density and
structure-scan, a rename count and a deletion count for core-lines, and a
deleted-file regression for comment-density. Uncommitted source selection is
still tested only for core-lines. The standalone suite now has 36 tests.

## Shared core

The original core_lines parser, path classification and measurement remain one
implementation used by both checks. Git invocation, the existing changed-line
parser and merge-base resolution live in git_input. core_lines re-exports its
previous Git helpers so callers retain the same imports. All three CLI commands
use the shared merge-base resolver.

The extraction moves existing code and centralizes duplicate merge-base calls.
No shared finding or baseline implementation existed in these checks. Their
existing text reports and exits remain unchanged. See [contracts](contracts.md)
for the proposal interfaces deferred by this boundary.

## Additional verification

Three deliberate faults were replayed in temporary copies: comparing directly
to the base, dropping deletion anchors and dropping forwarded arguments. Each
made its targeted suite fail. `tq lint --since a78a60f` reports no unsuppressed
findings. One guarded-assert suppression documents that a table-driven test
always executes nine literal cases. The six inherited prose-only `catches`
annotations are unreplayable by tq; the three mutations above were replayed
separately. The Nix shell example was not executed; all Python test commands and
local CLI help were executed.
