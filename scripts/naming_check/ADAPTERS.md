# Resolved naming adapters

Read [the naming reference](../../docs/naming.md) in full before changing
policy. The CLI checks committed declarations against the merge base.
`--working-tree` includes staged, unstaged and untracked sources. Pure moves
retain legacy admission; uncertain moves and repeated bindings stay advisory.
`--inventory` reports the entire selection without admitting legacy names.

Run `dart pub get` in `dart/` before first use. `NAMING_DART` selects the Flutter
SDK Dart executable; otherwise Dart is found on PATH. The adapter pins analyzer
through its own pubspec and lockfile. Python uses `NAMING_PYRIGHT` as a shell-split
server command with optional arguments, or `pyright-langserver` on PATH.
`--stdio` is added when absent. No shell is invoked. Missing resolvers exit 2;
reference resolution always runs live, independently of historical caches.
Scout-module provisioning will follow separately.

For a read-only install such as a Nix package, set
`CHECKSET_DART_HELPER=/writable/dir`. The first Dart check copies the bundled
pubspec, lockfile and `bin/` sources there, then reports the `dart pub get`
command to run in that directory. Keep the override set for subsequent checks;
both live analysis and history use it. Source hashes refresh stale copies,
including removed scripts, while fresh copies retain their files and dependency
configuration. Changes to the pubspec or lockfile require `dart pub get` again.
The directory is dedicated to the helper; refreshes replace its `bin/` tree.
Copied files are writable even when bundled sources are read-only. With the
override unset, the helper stays beside the installed Python sources as before.

```sh
naming-check --repo /path/to/project --base main --json
naming-check --repo /path/to/edge --base HEAD --inventory --include 'lib/*' --json
naming-check --repo /path/to/mstack --base HEAD --inventory --include 'skills/*/scripts/*' --json
```

Repeated `--include` and `--exclude` accept shell-style path globs. Defaults
exclude `lib/pilot/*`, `.g.dart` and `.freezed.dart` from measurement. Committed
sources remain available for import resolution. Supported languages are Dart
and Python, including Python shebang scripts. Coverage reports file counts,
unsupported counts and incomplete files. Empty supported selections or a
configured language with zero files exit 2. Unmodelled Python binding syntax
skips that file, retains other diagnostics and exits 2. Test declarations are
available for resolution; test-label rules R12–R14 remain unimplemented, and
only their suggest stage is accepted.

Both adapters emit declaration kind, lexical owner, span, visibility, resolved
references within the selected set, and function complexity. Lines are one-based;
columns are zero-based UTF-16 offsets. Public/overridable reach floors are applied
by the rule layer. A declaration with no references has D=0. Complexity counts
AST branches, conditional expressions, catches and short-circuit alternatives,
excluding nested functions; these are syntactic approximations.

Python global and nonlocal assignments retain their original binding owner.
Accessor bodies, anonymous functions and comprehensions have lexical scopes.
Capture patterns, PEP 695 declarations, comprehension assignment expressions and
controlled function/class redeclarations currently produce incomplete coverage.
Dart resolves type tokens, identifiers, argument labels, operators, pattern fields
and constructor forwarding. Generic members resolve to their base declaration.
Extension-type representation fields and primary constructors are included.
Constructor field parameters carry alias provenance to avoid duplicate votes.

Admission, fingerprints, exact exceptions and history share normalized lexical
keys. Anonymous offsets and occurrence ordinals remain resolver-local data;
comment shifts preserve policy identity. The counted baseline allows existing
occurrences, with only excess counts considered new. History uses seven-day
first-parent integration proof and blob caches invalidated by code/config changes.
Unknown or timed-out history supplies override requests, never invented votes.

Every rule defaults to suggest. Approved warn/block stages, exact dated exceptions,
lexicon policy and suffix/order evidence are described in the naming reference.
`--gate` exits 1 only for approved deterministic new admitted findings; ambiguous
admissions never block. A normal report-only check exits 0. Invocation, syntax,
configuration, resolver, Git and incomplete-coverage failures exit 2. Text includes
severity; JSON includes revision provenance and baseline/exception status.

For ignored generated imports, pass an explicit `--generated` relative glob.
Inputs are copied into the disposable resolver snapshot, excluded from naming
measurement and recorded with SHA-256 hashes. The checker never modifies sources.
`--baseline-out` writes an unapproved proposal outside the repository; its empty
reasons must be reviewed before it can become accepted policy.

Set `NAMING_DART` and `NAMING_PYRIGHT` for live adapter fixtures.
`NAMING_REQUIRE_LIVE=1` turns absent resolver configuration into test failures
instead of skips. Fixtures exercise resolved references, real-name cases,
comment-stable fingerprints and ambiguous repeated Python/Dart bindings.
For residual projects select the executable through `--residual-executable` or
`NAMING_RESIDUAL`; project configuration cannot choose a command or its arguments.

Run the required resolver fixtures after installing both toolchains:

```sh
NAMING_REQUIRE_LIVE=1 python3 -I -m unittest discover -s scripts/tests -p 'test_naming_*.py'
```

Live resolver tests require the toolchains above. The local extraction tests
report their resolver skips in the extraction record.
