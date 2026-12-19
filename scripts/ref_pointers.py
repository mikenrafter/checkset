"""Check that skill files point to their reference files instead of summarizing them.

The rule (mstack global instructions): describe each reference in one sentence of 5-20 words and
tell agents to read the full reference. A summary in the skill lets an agent act without opening the
file, which is the failure this check exists for.

CLAIM(pointer-shape): a sentence that links a reference file has 5-20 words of its own and a read
 verb; an index-table row's description cell has 5-20 words [check_text()].
Exit codes: 0 clean, 1 violations, 2 bad arguments or git failure.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import fnmatch
import re
import sys

from git_input import added_lines, git, merge_base, source_text

DEFAULT_GLOB = "*SKILL.md"
DEFAULT_TARGET = r"(^|/)references/[^/\s)`]+\.md"
READ_VERB = re.compile(r"\b(read|reads|see|open|opens|follow|consult|check)\b", re.I)
LINK = re.compile(r"\[([^\]\n]*)\]\(([^)\s]+)[^)]*\)")
CODE = re.compile(r"`([^`\n]+)`")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`\[*(\"'])")


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    target: str
    problem: str
    text: str

    def __str__(self):
        return f"{self.path}:{self.line}: {self.target}: {self.problem}: {self.text}"


def blocks(text):
    """(first line, last line, block text, is_table_row) for paragraphs, list items and table rows."""
    current, start, end, fence = [], 0, 0, False
    for number, line in enumerate(text.split("\n") + [""], 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            fence = not fence
            if current:
                yield start, end, " ".join(current), False
            current = []
            continue
        if fence:
            continue
        new_block = (not stripped or stripped.startswith(("#", "|", "- ", "* ", "> "))
                     or re.match(r"\d+[.)] ", stripped))
        if new_block and current:
            yield start, end, " ".join(current), False
            current = []
        if stripped.startswith("|"):
            yield number, number, stripped, True
        elif stripped and not stripped.startswith("#"):
            if not current:
                start = number
            end = number
            current.append(re.sub(r"^(?:[-*>]|\d+[.)])\s+", "", stripped))


def _targets(text, target):
    found = [t for _, t in LINK.findall(text) if target.search(t)]
    found += [t for t in CODE.findall(text) if target.search(t) and " " not in t]
    return found


def _words(text):
    plain = LINK.sub(r"\1", text)
    plain = CODE.sub(lambda m: "" if "/" in m.group(1) else m.group(1), plain)
    return [w for w in re.findall(r"[^\W_][\w'’-]*", plain)]


def check_text(path, text, target, lines=None):
    """Violations in one file; with `lines`, only blocks that touch one of those line numbers."""
    out = []
    for start, end, block, is_row in blocks(text):
        if lines is not None and not any(n in lines for n in range(start, end + 1)):
            continue
        hits = _targets(block, target)
        if not hits:
            continue
        if is_row:
            cells = [c.strip() for c in block.strip("|").split("|")]
            other = [c for c in cells if not _targets(c, target)]
            words = _words(" ".join(other))
            if not 5 <= len(words) <= 20:
                out.append(Violation(path, start, hits[0], f"index description has {len(words)} words, want 5-20",
                                     block[:160]))
            continue
        for sentence in SENTENCE_END.split(block):
            linked = _targets(sentence, target)
            if not linked:
                continue
            words = _words(sentence)
            problems = []
            if not 5 <= len(words) <= 20:
                problems.append(f"{len(words)} words, want 5-20")
            if not READ_VERB.search(LINK.sub(r"\1", sentence)):
                problems.append("no read verb (read, see, open, follow)")
            if problems:
                out.append(Violation(path, start, linked[0], "; ".join(problems), sentence[:160]))
    return out


def tracked(repo, revision, pattern):
    names = git(repo, "ls-tree", "-r", "--name-only", revision).splitlines()
    return [n for n in names if fnmatch.fnmatch(n, pattern) or fnmatch.fnmatch(n.rsplit("/", 1)[-1], pattern)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".", metavar="DIR")
    parser.add_argument("--base", default="origin/main", metavar="REV",
                        help="check only blocks with lines added since the merge base (default origin/main)")
    parser.add_argument("--all", action="store_true", help="check every matching file in full")
    parser.add_argument("--glob", default=DEFAULT_GLOB, help=f"files to check (default {DEFAULT_GLOB})")
    parser.add_argument("--target", default=DEFAULT_TARGET, help="regex for reference link targets")
    args = parser.parse_args(argv)
    try:
        target = re.compile(args.target)
        files = tracked(args.repo, "HEAD", args.glob)
        added = None
        if not args.all:
            base = merge_base(args.repo, args.base)
            added, _ = added_lines(args.repo, base, "HEAD")
        violations = []
        for path in files:
            if added is not None and not added.get(path):
                continue
            violations += check_text(path, source_text(args.repo, "HEAD", path), target,
                                     None if added is None else added[path])
    except (re.error, RuntimeError, OSError, ValueError) as error:
        print(f"ref-pointers: {error}", file=sys.stderr)
        return 2
    for v in violations:
        print(v)
    if violations:
        print(f"ref-pointers: {len(violations)} reference pointer(s) to fix: one sentence of 5-20 words that "
              "tells the agent to read the file; move any summary into the reference itself", file=sys.stderr)
    return 1 if violations else 0
