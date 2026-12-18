# Naming checks

Run `checkset naming-check --base <base>` to check a committed range. Findings are review suggestions by default. The checker never renames
code. Use analyzer or language-server rename operations for a chosen correction.
Read this reference in full before configuring naming policy or refreshing state.

## Inputs and resolution

The CLI checks committed declarations added or renamed since the merge base.
Body edits preserve legacy names. `--working-tree` explicitly includes local
changes. `--inventory` reports the whole selected tree, including legacy aliases;
it does not admit old declarations for enforcement.

Dart uses the bundled analyzer package. Run `dart pub get` in
`scripts/naming_check/dart/` once. Set `NAMING_DART` to the Flutter SDK Dart
executable for Flutter projects. Python uses `NAMING_PYRIGHT` when set, an explicit
`pyright-langserver` executable with optional arguments; otherwise it finds
`pyright-langserver` on PATH. Missing resolvers and
unsupported configured languages exit 2. There is no regex fallback.

Use `--generated 'lib/l10n/*.dart'` for ignored imports required by resolution.
These files are copied into disposable snapshots, excluded from measurement,
and recorded by SHA-256. The checker writes neither source nor generated files.
JSON reports actual source revisions, coverage, score components, history and
baseline status. Text uses `path:line: readability: severity rule name evidence; action`.

## Configuration and state

Optional project-root inputs have version 1. Explicit `--config`, `--baseline`,
`--exceptions` and `--order` paths select other locations. Keep them with the project.

`naming-check.json` selects `include`, `exclude`, `generated`, `languages`,
`default_branch`, `domains` mapping path globs to semantic domains, `acronyms`
mapping spellings to expansions, `common_words`, `common_verbs`, `heads` and
framework `idioms` as exact-symbol patterns. `annotations` maps canonical term
IDs to `roles` and optional `vague_rationale`; definitions remain in the lexicon.
The JSON inventory exposes IDs with lexicon provenance.

`naming-baseline.json` stores `rule_version`, justified finding fingerprints,
per-kind `order` and identity-based `suffixes`. Fingerprints use the rule and
normalized admission key: repository-relative path, lexical name and kind.
Anonymous offsets and occurrence ordinals are removed. Each key stores a count;
only occurrences exceeding that allowance are new. Line movement preserves scope. A schema or rule-version mismatch exits 2 with a migration
instruction. To migrate an older rule version, run
`--inventory --baseline-out /path/outside/repo/migration.json`. This proposal-only
path ignores obsolete finding allowances while retaining order/suffix state.
Review the new counts and supply justifications before replacing the old file;
the checker never edits it. Ordinary checks still reject the old version.
A baseline is accepted project policy, never an automatic clean
bill for the current tree.

`naming-exceptions.yaml` has `version: 1` and an `exceptions` list. Each entry
requires exact `scope: "path::QualifiedSymbol#R5"`, nonempty `reason`,
`approved_by`, `date` and `expires`, both ISO dates. Expiry is exclusive and uses the current UTC date, independently of the history
cutoff. Expiry is capped at 180 days from approval; expired and unmatched
entries appear in the report. Wildcards
are rejected. Use quoted scalar values; multiline YAML and arbitrary YAML tags
are unsupported. Agents request owner decisions and do not approve exceptions.
An expired exception exposes the finding again.

`.naming-order.json` maps `kinds` to `order` and `bar`. Supported pairs are
function/verb, type/head, field/head, getter/head and predicate/predicate,
with `-first` or `-last`. Bars range from 0.80 through 1. Exact fractions are
stored in baseline high-water state. Fewer than twenty eligible aged names
produces no convention verdict. A 100% bar remains 100% after dissent appears;
the report shows the split. Direction reversals require owner review.
Fields and getters remain report-only.

## History and vocabulary

The base index supplies votes; copies introduced in the evaluated diff cannot
approve one another. Presence requires three distinct declarations integrated
on the default branch at least seven days before the cutoff. Common vocabulary
and explicit canonical roles are separate admission routes. Role inference is
advisory and permits multiple roles for the same token.

History walks first-parent integration commits, using committer timestamps.
Squash availability starts at the squash integration. Historical Python and
Dart ASTs reconstruct named lexical identities; reference reach is measured by
the resolved current adapters. Anonymous Dart scopes and unnamed constructors
supply no historical votes. File renames do not transfer age without a resolved
identity mapping. Removed and reintroduced declarations start a new age window.

`--default-branch` overrides discovery; `--cutoff` supplies an explicit ISO
instant. Otherwise the cutoff is HEAD's committer timestamp, recorded in JSON.
The history tip is the latest default first-parent commit available in the base
ancestry by the cutoff. A second-parent merge base cannot supply integration proof.
Unknown branches, shallow history without a matching verified cache,
nonmonotonic/future timestamps and unmodeled identities produce R7 override
requests when the presence route needs them. They do not count as votes.
Consistently rewritten history cannot be detected from Git timestamps alone.

Caches live under `$XDG_CACHE_HOME/naming-check`, or `--cache-dir`. Historic
syntax is keyed by language, blob hash and adapter/rule/config signature.
Proof indexes also include repository identity, default tip and selected paths.
Checksums validate stored provenance before reuse. Current reference resolution always runs live, so a missing resolver remains
exit 2 even with valid historical proof. Delete the affected history cache to recompute; never repair missing history
by inventing dates. A local cache is trusted local state, not a signed history
attestation from another party.

For residual projects, set `NAMING_RESIDUAL` to the trusted residual executable,
or pass `--residual-executable`. Project config cannot select executables. A
residual-flavoured project with zero loaded entries warns once per check.
The existing `residual config` and `list terminology`
interfaces identify the authoritative metadata directory. Read its existing
lexicon CSV with term, definition, domain and raw aliases. `list stressors`,
`list purposes`, `list attractors` and `matrix show --csv` supply available
context. Missing semantic classification stays unknown. Alias strings remain
raw until an owner-reviewed `reviewed_residual_aliases` entry supplies exact
banned spellings, approval and evidence. Never guess string delimiters.

Other projects use `docs/lexicon.md`. A Markdown table has Term, Definition,
Domain and optional Banned synonyms columns; comma-separated banned spellings
are explicit policy. Existing `**Term.** Definition` paragraphs remain readable,
with their section as domain. Concept IDs derive from source, domain and term.
Banned matches are domain-scoped and reported across the selected tree.

## Rollout and refresh

Every rule ships at `suggest`. `stages` may advance a rule only with an approval
record naming `rule`, exact `project`, `language`, `approved_by`, `date`, and
nonempty real-fixture `evidence`. R4 explicit undefined vocabulary, R5 reviewed
banned aliases and deterministic R12 test-name constraints are the only
block-eligible families. Inferred public vocabulary remains advisory unless
explicitly listed in `public_vocabulary`. Length, grammar, order, suffixes,
collisions and missing rationale can never block.

The optional `--gate` is a deviation from draft-v4 §12: enforcement requires an
explicit invocation flag as well as approval-backed policy. This keeps the
build-loop hook report-only while projects review rollout.

A normal check exits 0 for findings. `--gate` exits 1 only for approved,
deterministic, admitted findings absent from the reviewed baseline and without
an active exact exception. Inventory and policy edits cannot make unchanged
legacy declarations block. Parser/config/resolver failures exit 2 in either
mode. Test-label semantics are not implemented yet and remain explicitly
unmeasured. A non-suggest stage on R12–R14 exits 2 until those rules exist.

To refresh, run `--inventory --json --baseline-out /path/outside/repo/proposal.json`
on a full default-branch checkout. Review findings and sample false positives,
order counts and high-water fractions, suffix additions/retirements, and
exception expiry. Proposals have empty reasons and cannot load as baselines.
Replace proposal justifications with the owner's accepted
reasons before copying reviewed state into the tracked baseline. The checker
refuses every proposal destination inside the repository. It never lowers order bars or changes
learned direction. A proposed update is evidence for review, not approval.
