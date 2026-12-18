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

## Step 2: size and naming checks

Source for these moves: mstack `93eac4342170a9cce4d706152b3fbf92b8917f83`.
Mstack's checkout and HEAD were unchanged by this work. No remote was added and
nothing was pushed. Commits `791a260`, `fb63fb4` and `48b9223` move pr-size,
phase-name-scan and naming-check respectively. `7c754f6` extracts their shared
Git operations. The final step adds umbrella dispatch and reconciles counting.

Tests use isolated unittest discovery as above, selecting `test_pr_size.py`,
`test_phase_name_scan.py` and `test_naming*.py` for the per-check runs.

| Check | Mstack baseline | Moved | After shared Git extraction |
| --- | --- | --- | --- |
| pr-size | 11 passed | 11 passed | 11 passed |
| phase-name-scan | 13 passed | 13 passed | 13 passed |
| naming-check | 49 run, 6 skipped | 47 run, 6 skipped | 47 run, 6 skipped |

Two naming tests remain in mstack: resolver setup/handback documentation and the
build-loop skill word cap. The moved severity test retains its behavior checks
while its naming-reference assertion stays in the mstack copy. Adapter setup,
Dart manifests and source, and real-name fixtures move with the engine. Six
live Dart/Pyright tests skip because the required resolver configuration is
absent; these results do not establish live resolver equivalence.

The standalone suite ran 107 tests before and after shared extraction, with six
skips in each run. The final suite adds one count reconciliation test. The CLI
forwarding table now also exercises help and missing-base failures for all three
new commands. `--help` matches all three source commands byte for byte.

### Differential runs

Each comparison checks the complete tuple of exit code, stdout bytes and stderr
bytes. The moved scripts were compared directly, then compared after shared
extraction, then through the final umbrella command.

| Repository/range | pr-size | phase-name-scan | naming-check |
| --- | --- | --- | --- |
| edge, base main, initial move | identical, exit 1 | identical, exit 1 | identical, exit 2 |
| mstack, base HEAD~40, all stages | identical, exit 0 | identical, exit 1 | identical, exit 2 |
| edge, base HEAD~1, shared/final | identical, exit 0 | identical, exit 0 | identical, exit 2 |

Naming reaches the same missing Dart resolver error in both repositories and
copies. The initial edge phase comparison includes 120,348 stdout bytes, while
the mstack phase comparison includes 439. The full `--list-words --json` report
also matches the source. Lexicon-only and missing `--mstack` directory
fallbacks match too. Phase's current derived vocabulary is bundled as
`phase_vocabulary.json`; explicit `--mstack` inputs continue to read live files,
including synthetic additions exercised by the moved test. This removes the
installed skill-tree dependency without copying workflow implementations.

Git execution, text/binary handling, existing failure-message styles, merge-base
resolution with an optional head, and the hunk-header regex now live in
`git_input.py`. Per-check path filters, rename policy, chunking, batch reads and
working-tree selection stay in their existing engines.

### Count reconciliation and red/green evidence

The two commands already used `core_lines.diff_counts`, but provisional JSON
used the source-only `Count.credited`. Pr-size also applied documentation credit
and counted non-source additions. Both now use `Count.credited_core` for the
aggregate, reading the same documentation credit from `pr_size_limits.json`.
The single JSON shape keeps its existing fields and changes `total.credited` to
that reconciled value. Pr-size's text, policy and exit behavior are unchanged.

The new CLI regression failed before the change: 130 code lines, four comments,
120 added doc lines and seven data lines reported 128 instead of 35. The
independently calculated expectation is 130 - 2 - 100 + 7 = 35. The nine-test CLI
suite then passed, and the full suite ran 108 tests with six resolver skips.
Three deliberately replayed faults fail the focused regression: restoring the
old JSON formula, counting other lines twice in pr-size, and dispatching pr-size
to core-lines. No fault survived. `tq lint --since 7c754f6` exits 0 with one
existing justified forwarding-table suppression. `tq catches --worktree` finds
prose-only annotations unreplayable; the three faults above were replayed
separately. No resolver was installed, no Nix activation was attempted, and no
mstack wrappers were changed.

The queued final run completed with exit 0: 108 tests in 139.193 seconds,
six resolver skips. A final targeted phase run after preserving partial-mstack
fallbacks passed all 13 tests.

## Vocabulary maintenance

Run `python3 -I scripts/update-phase-vocabulary --mstack /path/to/mstack` to
regenerate `scripts/phase_vocabulary.json` from build-loop documentation, the
mstack lexicon and review-ledger commands. Set `CHECKSET_MSTACK=/path/to/mstack`
when running the test suite to compare every snapshot field with live derivation.
Without that explicit tree the parity test skips with a stated reason.
