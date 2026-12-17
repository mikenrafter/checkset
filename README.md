# checkset

Portable project checks for code line counts, comment density and class structure.

> Local scaffold. No release, Nix package or compatibility wrappers are available yet.

These checks previously lived inside mstack's workflow scripts. This repository
lets projects run them through one command while retaining their existing
arguments, reports and exit codes. The mstack copies remain available.

## Install and use

With Nix, supply Python and Git in a shell:

```sh
nix shell nixpkgs#python3 nixpkgs#git # Provide the runtime dependencies.
```

Without Nix: use Python 3.10 or newer and Git on your PATH. From this checkout:

```sh
./checkset --help # List the checks.
export PATH="$PWD:$PATH" # Make checkset available in this shell.
checkset core-lines --repo /path/to/project --base main # Print committed line counts as JSON.
checkset comment-density --repo /path/to/project --base main # Check touched methods and classes.
checkset structure-scan --repo /path/to/project --base main # Report touched class structure.
checkset structure-scan path/to/source.dart # Scan explicit files.
```

Replace the example paths with your project's paths. Each check accepts `--help`.
The `core_lines` command is an alias for `core-lines`.

Core lines are added code lines, reduced by comment and in-body blank-line
credits. Comment density checks the comment count against method and class size.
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
The `core-lines` JSON shape is provisional until the generic `pr-size` measurement
moves here and the two outputs are reconciled. There are no stored finding
baselines or unified finding schema in this scaffold.

## For agents and contributors

No build step or third-party Python dependencies are required.

```sh
python3 -I -m unittest discover -s scripts/tests # Run the engine and CLI tests.
```

`scripts/core_lines.py` owns line classification, block spans and measurement.
`scripts/git_input.py` owns Git invocation and changed-line selection.
The executable scripts own their thresholds and text reports; `checkset` forwards
arguments and exit status. Tests and synthetic fixtures live in `scripts/tests`.
See [the extraction record](docs/extraction.md) for provenance and test counts.
This repository is excluded from a truss trial because mstack relies on these checks.

## Credits

Extracted from [mstack](https://github.com/mikenrafter/mstack), by Tyler Slaughter.
The original MIT license is retained.

## License

MIT; see LICENSE.
