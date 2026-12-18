# Command contracts

`checkset <check> [args]` forwards arguments to the selected script using the
current Python interpreter in isolated mode. It preserves the working directory,
stdout, stderr and exit status. An unknown check or missing check exits 2;
`checkset --help` and `checkset -h` exit 0.

| Check | Inputs | Output | Exit codes |
| --- | --- | --- | --- |
| `core-lines` or `core_lines` | `--base REV`, `--repo DIR` | JSON object with `paths` and `total`. Each count contains `code`, `comments`, `body_blanks`, `tests`, `docs`, `other`; total also contains `credited`. | 0 measured, 2 invocation or Git failure |
| `comment-density` | `--base REV`, `--repo DIR` | `file:line: readability: ...` errors and `file:line: advisory: ...` warnings. | 0 clean or advisory only, 1 density errors, 2 invocation or Git failure |
| `structure-scan` | Files, `--api FILE` repeatable, or `--base REV` and `--repo DIR` | Existing `file:line: structure: ...` diagnostics and caller knowledge summary. | 0 no findings, 1 findings, 2 invocation, Git or file failure |
| `pr-size` | `check --base REV`, `--plan FILE`, `--refactor-only --signoff TEXT`; `override --reason TEXT`; `report --days N` | Existing size, ratio, verdict and override reports. | 0 allowed, 1 cap or ratio failure, 2 invocation or Git failure |
| `phase-name-scan` | `--repo DIR`, `--base REV`, `--head REV` or range; `--spec FILE`, `--allow REGEX`, `--mstack DIR`, `--list-words`, `--json` | Existing phase, model, spec and rollout diagnostics or JSON. | 0 clean, 1 hits, 2 invocation or Git failure |
| `doc-refs` | `--base REV`, `--repo DIR`, `--all`, `--loose` | `file:line: doc-ref: <kind>: <reason>` | 0 clean, 1 findings, 2 invocation or Git failure |
| `suppressions` | `--base REV`, `--repo DIR`, `--all`, `--baseline FILE`, `--update-baseline` | `file:line: suppression: no reason for <rule>` or a per-path count diagnostic. | 0 clean, 1 findings, 2 invocation, Git, parse or baseline error |
| `naming-check` | `--repo DIR`, `--base REV`, inventory, working-tree, configuration and resolver options | Existing naming text or version-1 JSON. | 0 advisory findings, 1 approved new findings with `--gate`, 2 invocation, coverage, resolver or Git failure |

The core-lines JSON is the single count report shape. Its raw `paths` and `total`
fields are retained. Aggregate `credited` now agrees with pr-size: source code
minus comment and in-body blank credits, minus up to the configured added-doc
credit, floored at zero, plus non-source additions. Both use
`Count.credited_core()` with the `doc_credit` read by `core_lines.size_limits()`
from `scripts/pr_size_limits.json`. This intentionally changes the provisional JSON value for ranges
containing documentation or non-source additions. PR-size exits stay unchanged. Its text report lists credit amounts separately from raw counts.
The aggregate JSON includes a `credits` object with `comments`, `body_blanks`, `docstrings` and `docs`;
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
stack-plan exception and override log under `$XDG_STATE_HOME/pr-stacks`. Density policy remains in comment-density; advisory method limits live in
`scripts/method_limits.json`. Structure thresholds remain unchanged.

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

## Line rules

These rules apply to added source lines. Raw counts remain visible; the `credits`
object reports applied credits after caps. Credits are assigned in this order:
comments, in-body blanks, public-docstring bonus. Remainders are rounded down
within each scope and never pooled across declarations or files. Documentation
credit remains PR-wide, up to 100 added lines and the remaining source count.
Non-source additions are added after source credits.

| Rule | Owner decision | Contract |
| --- | --- | --- |
| LR-1 | "30%, capped at 10 (Recommended)" | Methods below 100 lines allow zero through min(ceil(length × 0.30), 10) comment lines. At 100 or more, retain 1-10 per 100. Classes are unchanged. |
| LR-2 | "Dark strings should still have the two to one credit. It's just that they should also have the flat three." | Every docstring line retains ordinary 2:1 comment credit. Public methods and classes with documentation earn three extra credits once per declaration, capped by that scope's added code. Existing documentation also qualifies when new code is added. Public method docstrings are excluded from density; private docstrings count as ordinary comments. |
| Local caps | "limit these credits to the size of their local code. If there is a method with 10 lines and 15 credits, then it counts as 0 lines, not negative 5." | Each method owns its body and attached docstrings. Class-level code and credits exclude nested methods; the file owns the remainder. The smallest containing declaration owns a line. Excess credits cannot reduce another scope. |
| Method size | "depending on the language, we should limit the size of methods, at least via warning, so that they never exceed 200 lines" | Warn strictly above the language's limit in `method_limits.json`, initially 200 for every supported language. Warnings alone exit zero. |
| LR-5 | "this would go into pattern core and it would become an anti pattern. for now it could go in as a simple check here." | Warn for a single-statement call forwarding the declaration's parameters unchanged in the same order, optionally returning or awaiting the call. Dart and Python use standards spans. Other languages and installations without standards skip this advisory. |

Visibility and docstring spans come from standards. Fallback Python uses the
standard-library AST to attach docstrings to legacy spans; fallback Dart attaches
adjacent `///` and `/** ... */` documentation. The legacy fallback cannot promise
AST-quality spans. Python doctest examples retain their test-line treatment.

Pass-through exclusions are overrides and `super` calls, constructors and
factories, getters/setters, handlers named `on[A-Z]` or `handle[A-Z]`, detectable
callback registrations, test code including Dart `@visibleForTesting`, and documented declarations. A docstring is
treated as the author's explanation of the indirection; the check does not judge
its prose. Python decorated functions and variadic/keyword-only signatures, and
Dart optional/named/defaulted signatures are conservatively skipped. Callback
detection is file-local; registrations in other files cannot be recognized.

## Documentation references

`doc-refs` reads committed HEAD blobs. By default it checks added Markdown lines
since merge-base of `--base` and HEAD, with `origin/main` as the default base.
It also checks unchanged links targeting files removed or
renamed in that range. `--all` scans every tracked Markdown file without requiring
a base revision. No worktree content or finding baseline participates.

Relative inline Markdown links must point to tracked files or directories
containing tracked files. Markdown fragments
must match a GitHub-style heading slug, including duplicate suffixes, or an
explicit HTML id/name. Fenced code is excluded from references and headings.
`--loose` adds backticked paths, plain and backticked line citations, and
backticked symbols, including unchanged paths and citations targeting removed
or renamed files. Backticked paths resolve beside the document or repository root;
tracked directories are accepted for path literals. Citations, backticked or
plain, use inclusive 1-based line bounds. Symbols in backticks use plain text
identifier presence in tracked source, including shebang scripts. A dotted
symbol checks both identifiers without proving their scope or relationship.

URLs, globs, placeholders, environment paths, assignments, `origin/` and `refs/`
Git references, paths outside the repository, ignored paths and common generated
directories/suffixes are skipped. Ignore rules come from Git's current ignore
configuration. Reference-style links, multiline links, indented code blocks,
full CommonMark parsing and language-aware symbol resolution are outside this
check. Historical examples, external APIs and abbreviated paths can be noisy;
`--all` is an inventory to inspect, not a clean-tree adoption gate.

## Suppressions

`suppressions` reads committed HEAD. The default selection is added directive
lines since merge-base of `--base` and HEAD, with `origin/main` as the default.
For multiline attributes, adding any line of the attribute selects it. Renames
count as delete/add. `--all` checks every directive without resolving a base.
Reasons may follow the rule list or occupy the immediately preceding comment
line. For example, `# noqa: E402  (plugin registration requires import order)`
and `// ignore: unused_import — required by generated registration` qualify.
A rule list, blank line, or preceding suppression does not itself supply a reason.
Reason detection checks for explanatory text, not the truth of the explanation.

Order of precedence:

1. Selected directives always need reasons, even below a baseline count.
2. `--baseline FILE` additionally limits unexplained existing suppressions per
   path. It is a JSON object such as `{"lib/a.dart": 2}`; values must be
   nonnegative integers. Count one directive, including a multi-rule directive,
   as one suppression. A path may exceed its stored total only when reasoned
   directives cover the excess. Missing paths have a limit of zero.
3. Only a successful scan with `--update-baseline` rewrites the baseline. Each
   existing entry becomes the smaller of its stored count and its HEAD count;
   removed paths become zero. New paths and increases are never written. Without
   a baseline only the reason rule applies. Create an initial baseline explicitly
   as a JSON count map; updates cannot establish new allowances.

Dart/Python reuse standards line kinds when available and lexical scanning to
separate inline comments from literals. Fallback mode uses the same literal
scanner without an AST provider. Other requested languages use lexical
scanning. Python tokenization errors and standards parse errors exit 2. Rust
`#[allow(...)]`/`#![allow(...)]` and Kotlin/Java `@Suppress(...)`/
`@SuppressWarnings(...)` are recognized as code annotations. Shell heredoc
bodies and quoted strings are excluded. Common test-fixture and generated-path
exclusions come from core_lines; actual test code remains eligible.

This is a lexical check, not a compiler or linter configuration interpreter.
It does not follow external configuration, judge reason quality, expand
interpolated source, or parse JavaScript regex literals and JSX as a full grammar.
Directives must start a comment, and block comments must start with the directive.

## Changed declarations

`checkset changed-decls --repo DIR --base A --head B --json` compares the two
committed revisions directly, without a merge-base. It emits a JSON list with
`path`, `kind` (`class` or `method`), qualified `name`, `added`, and `deleted`.
A declaration includes added lines within its span at B and deleted lines within
its span at A. Classes include their methods' changes, so summing declaration
counts does not yield a file's diff size. Renamed declarations have separate old
and new entries. File renames count as deletion plus addition. Output is sorted
by path and qualified name. Dart and Python use the same optional pattern-core
standards provider and fallback warning as core-lines; other languages use its
hand parser. Unsupported files yield no declarations. Git or parse failures exit
2; unreadable UTF-8 blobs are skipped with a warning.
