# checkset

Portable project checks for change size, comments, structure and naming.

These checks previously lived inside mstack's workflow scripts. This repository
lets projects run them through one command while retaining their existing
arguments, reports and exit codes. mstack retains compatibility wrappers for one release.

## Install and use

With Nix, run the packaged CLI or enter a shell:

```sh
nix run github:mikenrafter/checkset -- --help
nix shell github:mikenrafter/checkset
```

The package supplies Python 3.13 and Git. Naming resolvers are optional and installed separately.
`nix flake check` runs the suite without network access.

Without Nix: use Python 3.13 (tested; the code targets Python 3.10 or newer) and Git on your PATH. From this checkout:

```sh
./checkset --help # List the checks.
export PATH="$PWD:$PATH" # Make checkset available in this shell.
checkset core-lines --repo /path/to/project --base main # Print committed line counts as JSON.
checkset comment-density --repo /path/to/project --base main # Check touched methods and classes.
checkset structure-scan --repo /path/to/project --base main # Report touched class structure.
checkset structure-scan path/to/source.dart # Scan explicit files.
checkset pr-size check --base main # Check size caps and the test-to-core ratio.
checkset phase-name-scan --repo /path/to/project --base main # Find workflow names in changes.
checkset doc-refs --repo /path/to/project --base main # Check added Markdown references.
checkset suppressions --repo /path/to/project --base main # Require reasons for added suppressions.
checkset suppressions --repo /path/to/project --all # Inspect all existing suppressions.
checkset doc-refs --repo /path/to/project --all # Check all Markdown links and anchors.
checkset doc-refs --repo /path/to/project --all --loose # Include paths, citations and symbols.
checkset naming-check --repo /path/to/project --base main --json # Report declaration naming.
checkset ref-pointers --repo /path/to/project --base main # Skill files point to references, not summarize them.
```

Replace the example paths with your project's paths. Each check accepts `--help`.
The `core_lines` command is an alias for `core-lines`.

Credited core lines are added code lines, reduced by comment, in-body blank-line
and capped documentation credits, plus non-source additions. Comment density checks the comment count against method and class size.
Structure scanning measures caller knowledge, repeated call chains and repeated
state declarations. [Command contracts](docs/contracts.md) describes their limits
and [the lexicon](docs/lexicon.md) defines the measurements.

## Limits

Git mode examines committed changes from the merge-base of `--base` and `HEAD`.
The default base is `origin/main`; repositories without that reference must pass
`--base`. Changes in the index or working tree are outside that range. Structure
scan reads working-tree source while selecting touched lines from the committed
range, preserving its original behavior.

The parsers use heuristics. Unsupported source languages are skipped by Git-mode
density and structure checks. Explicit structure scans can produce no classes
for unsupported inputs. A clean report is not proof of architectural quality.
`core-lines` and `pr-size` share the credited-core formula and documentation
credit from `scripts/pr_size_limits.json`. The JSON report retains raw path
counts, separate aggregate credits and one aggregate credited total. PR caps and signoff logging remain
pr-size policy. Phase scanning bundles the extracted vocabulary; `--mstack DIR`
selects live mstack vocabulary. Naming checks need Dart analyzer or Pyright
resolvers and retain their own policy, history and baseline formats. See
[naming setup](scripts/naming_check/ADAPTERS.md). No unified finding schema exists.

`ref-pointers` checks skill files (`*SKILL.md`; `--glob` changes it) against the rule that each
reference file gets one sentence of 5-20 words telling the agent to read it, so an agent opens the
file instead of acting on a summary. Each sentence that links a `references/*.md` file (`--target`
changes the pattern) needs 5-20 words of its own and a read verb (read, see, open, follow); an index
table row's description cell needs 5-20 words. With `--base`, only blocks with added lines count, so
existing pointers are allowed until someone edits them. It does not judge whether surrounding
sentences summarize the file.

`doc-refs` checks Markdown links and heading anchors against committed HEAD.
`--loose` also checks backticked repository paths, line citations and backticked
`<name>()` or `<Class>.<member>` symbols. Symbol checking is plain text identifier
lookup in tracked source, including shebang scripts; it does not resolve scope, imports or external APIs. Dotted
symbols require both identifiers somewhere in source. Short filenames must be
relative to the document or repository root. Historical notes and external API
mentions can therefore produce findings. No stale-reference baseline is stored.

`suppressions` requires a reason beside each added directive or in a comment
on the immediately preceding line. It recognizes Dart ignores, Python noqa/type/
Pyright/pylint ignores, JS/TS type and ESLint ignores, Rust allow attributes,
Kotlin/Java suppression annotations, and shellcheck disables. Strings, fixtures
and generated files are skipped; real test source is included. `--all` checks
all committed suppressions without requiring a base. See the [suppression
contract](docs/contracts.md#suppressions) for baseline precedence and limits.

## For agents and contributors

The line, density, structure, size and phase checks need Python and Git. Naming
checks also need their language resolvers; Dart dependencies require `dart pub get`.

```sh
python3 -I -m unittest discover -s scripts/tests # Run the engine and CLI tests.
```

`scripts/core_lines.py` owns line classification, block spans and measurement.
`scripts/git_input.py` owns Git invocation and changed-line selection.
The executable scripts own their thresholds and text reports; `checkset` forwards
arguments and exit status. Tests and synthetic fixtures live in `scripts/tests`.
See [the extraction record](docs/extraction.md) for provenance and test counts.

## Credits

Extracted from [mstack](https://github.com/mikenrafter/mstack), by Tyler Slaughter.
The original MIT license is retained.

## License

MIT; see LICENSE.
