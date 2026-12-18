# Lexicon

| Term | Meaning | Owner |
| --- | --- | --- |
| Core lines | Added source code lines, with one credit per two added comment lines and one per three added blank lines inside bodies; the result floors at zero. | `scripts/core_lines.py`, `Count.credited` |
| Credited core | Core lines minus capped added-documentation credits, floored at zero, plus non-source additions. This is the aggregate reported by core-lines and pr-size. | `scripts/core_lines.py`, `Count.credited_core` |
| Body | A method or class span recognized by the language heuristic. | `scripts/core_lines.py`, `blocks` |
| Deletion anchor | A surviving line beside a deletion, included when a check must notice removal-only changes. | `scripts/git_input.py`, `added_lines` |
| Caller knowledge | Distinct project names, named arguments and overridden hooks a caller needs. | `scripts/structure-scan`, `knowledge` |
| Caller knowledge p80 | The nearest-rank 80th percentile over counted callers. | `scripts/structure-scan`, `p80` |
