"""Check lexical documentation references against one committed Git tree.

Symbol lookup is deliberately textual: identifier presence, without resolving
scope, imports or overloads. Git owns the snapshot; no working-tree target is
accepted as evidence.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import html
from pathlib import Path
import posixpath
import re
import subprocess
import sys
import unicodedata
from urllib.parse import unquote

from git_input import git, merge_base

SOURCE_EXTENSIONS = frozenset(".py .dart .rs .go .c .h .cc .cpp .hpp .cs .java .kt .kts .swift .js .jsx .ts .tsx .mjs .rb .sh .bash .nix .sql .lua .ex .exs .scala .vue .svelte .php .hs .r".split())
PATH_EXTENSIONS = SOURCE_EXTENSIONS | frozenset(".md .txt .json .yaml .yml .toml .xml .html .css .scss .lock .png .jpg .jpeg .gif .svg .webp .pdf .csv .ini .cfg .conf .proto .ipynb .zip .gz .apk .aab .bin .wasm".split())
GENERATED_DIRS = frozenset({"build", "dist", "node_modules", ".dart_tool", ".gradle", "__pycache__", ".next", "coverage", "generated", ".git"})
GENERATED_SUFFIXES = (".g.dart", ".freezed.dart", ".mocks.dart", ".generated.ts", ".min.js", "_pb2.py", ".pb.go")
LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*(<[^>\n]+>|(?:[^\s()\\]|\\.|\([^()]*\))*)(?:\s+[\"'][^\n]*?[\"'])?\s*\)")
CODE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
BARE_CITATION = re.compile(r"(?<![\w/])((?:[\w.-]+/)*[\w.-]+\.[A-Za-z][\w.-]*):(\d+)(?:-(\d+))?(?![\w-])")
CITATION = re.compile(r"^(.+?):(\d+)(?:-(\d+))?$")
IDENTIFIER = re.compile(r"[^\W\d]\w*", re.UNICODE)


@dataclass(frozen=True)
class Reference:
    document: str
    line: int
    kind: str
    value: str
    path: str = ""
    anchor: str = ""
    start: int | None = None
    end: int | None = None


def prose_lines(text):
    """Yield numbered lines outside fenced blocks, retaining original line numbers."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if match:
            marker, tail = match.groups()
            if fence is None:
                fence = marker
                continue
            if marker[0] == fence[0] and len(marker) >= len(fence) and not tail.strip():
                fence = None
                continue
        if fence is None:
            yield number, line


def skip(value):
    return (not value or bool(re.match(r"(?:[a-zA-Z][\w+.-]*:|//|~[/\\])", value))
            or value.startswith(("$", "origin/", "refs/")) or "=" in value
            or any(char in value for char in "<>*?{}[]") or "..." in value)


def external(path):
    return path.startswith("../") or path == ".." or path.startswith("/")


def generated(path):
    return bool(set(Path(path).parts) & GENERATED_DIRS) or path.endswith(GENERATED_SUFFIXES)


def references(document, text, loose=False):
    for number, line in prose_lines(text):
        spans = list(CODE.finditer(line))
        # Code spans in labels or surrounding a Markdown example are not links.
        for match in LINK.finditer(line):
            if any(code.start() <= match.start() < code.end() for code in spans):
                continue
            value = match.group(1).strip("<>")
            path, separator, anchor = value.partition("#")
            path = unquote(re.sub(r"\\([() ])", r"\1", path))
            if skip(path) and path or skip(anchor) and anchor:
                continue
            yield Reference(document, number, "link", value, path, unquote(anchor))
        if not loose:
            continue
        for match in BARE_CITATION.finditer(line):
            prefix = re.search(r"\S*$", line[:match.start()]).group()
            if skip(match.group(1)) or any(char in prefix for char in "<>*?{}"):
                continue
            if any(code.start() <= match.start() < code.end() for code in spans):
                continue
            if any(link.start() <= match.start() < link.end() for link in LINK.finditer(line)):
                continue
            if any(url.start() <= match.start() < url.end() for url in re.finditer(
                    r"\b[a-zA-Z][\w+.-]*://[^\s`<>]+", line)):
                continue
            yield Reference(document, number, "citation", match.group(), match.group(1),
                            start=int(match.group(2)), end=int(match.group(3) or match.group(2)))
        for match in spans:
            value = match.group(2).strip()
            citation = CITATION.fullmatch(value)
            path = citation.group(1) if citation else value
            if skip(path) or re.search(r"\s", path):
                continue
            if "/" in path or Path(path).suffix.lower() in PATH_EXTENSIONS:
                yield Reference(document, number, "citation" if citation else "path", value,
                                path, start=int(citation.group(2)) if citation else None,
                                end=int(citation.group(3) or citation.group(2)) if citation else None)
            elif re.fullmatch(r"[A-Za-z_]\w*\(\)|[A-Za-z_]\w*\.[A-Za-z_]\w*", value):
                yield Reference(document, number, "symbol", value)


def heading_anchors(text):
    anchors, used = set(), set()
    previous = ""
    previous_number = 0
    for number, line in prose_lines(text):
        anchors.update(html.unescape(match.group(2)) for match in re.finditer(
            r"\b(?:id|name)\s*=\s*([\"'])(.*?)\1", line))
        atx = re.match(r"^ {0,3}#{1,6}(?:\s+|$)(.*)$", line)
        title = None
        if atx:
            title = re.sub(r"\s+#+\s*$", "", atx.group(1))
        elif previous.strip() and number == previous_number + 1 and re.fullmatch(r" {0,3}(?:=+|-+)\s*", line):
            title = previous.strip()
        if title is not None:
            title = re.sub(r"!?\[([^]]*)\]\([^)]*\)", r"\1", title)
            title = html.unescape(re.sub(r"<[^>]*>", "", title)).lower()
            slug = "".join(char for char in title if char in " -_" or unicodedata.category(char)[0] in "LMN")
            slug = slug.replace(" ", "-")
            anchor, suffix = slug, 0
            while anchor in used:
                suffix += 1
                anchor = f"{slug}-{suffix}"
            anchors.add(anchor)
            used.add(anchor)
        previous, previous_number = line, number
    return anchors


class Snapshot:
    def __init__(self, repo):
        self.repo = repo
        self.paths = set(git(repo, "ls-tree", "-rz", "--name-only", "HEAD").split("\0")) - {""}
        self.texts = {}
        self.anchors = {}
        self.symbols = set()
        wanted = sorted(path for path in self.paths if not generated(path)
                        and (path.lower().endswith(".md") or not Path(path).suffix or Path(path).suffix.lower() in SOURCE_EXTENSIONS))
        # One batch avoids spawning Git for every source file in large repositories.
        output = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"],
                                input="".join(f"HEAD:{path}\n" for path in wanted).encode(),
                                capture_output=True, check=True).stdout
        offset = 0
        for path in wanted:
            header_end = output.index(b"\n", offset)
            header = output[offset:header_end].split()
            size = int(header[2])
            blob = output[header_end + 1:header_end + 1 + size]
            offset = header_end + size + 2
            if b"\0" in blob:
                continue
            text = blob.decode("utf-8", errors="replace")
            self.texts[path] = text
            if Path(path).suffix.lower() in SOURCE_EXTENSIONS or text.startswith("#!"):
                self.symbols.update(IDENTIFIER.findall(text))

    def candidates(self, reference):
        path = reference.path
        if not path:
            return (reference.document,)
        local = posixpath.normpath(posixpath.join(posixpath.dirname(reference.document), path))
        root = posixpath.normpath(path)
        return tuple(dict.fromkeys((local, root))) if reference.kind != "link" else (local,)

    def inspect(self, reference, ignored):
        if reference.kind == "symbol":
            names = reference.value.removesuffix("()").split(".")
            if all(name in self.symbols for name in names):
                return None
            return f"symbol: {reference.value} was not found in tracked source"
        candidates = self.candidates(reference)
        if all(external(path) for path in candidates):
            return None
        if any(generated(path) or path in ignored for path in candidates):
            return None
        target = next((path for path in candidates if path in self.paths), None)
        if target is None and reference.kind in {"path", "link"}:
            if any(candidate == "." or any(path.startswith(candidate.rstrip("/") + "/") for path in self.paths)
                   for candidate in candidates):
                return None
        if target is None:
            return f"{reference.kind}: {reference.path} is not a tracked file"
        if reference.kind == "citation":
            text = self.texts.get(target)
            if text is None:
                text = git(self.repo, "show", f"HEAD:{target}")
            length = len(text.splitlines())
            if not 1 <= reference.start <= reference.end <= length:
                return f"citation: {reference.value} is outside 1-{length}"
        if reference.anchor and target.lower().endswith(".md"):
            if target not in self.anchors:
                self.anchors[target] = heading_anchors(self.texts.get(target, ""))
            if reference.anchor not in self.anchors[target]:
                return f"anchor: {reference.value} has no heading"
        return None


def selection(repo, base):
    ancestor = merge_base(repo, base)
    # NUL-delimited names handle spaces and Git-quoted paths without guessing.
    changed = git(repo, "diff", "--name-only", "-z", "--no-renames", ancestor, "HEAD").split("\0")
    added = {}
    for path in changed:
        if not path.lower().endswith(".md"):
            continue
        diff = git(repo, "diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", ancestor, "HEAD", "--", path)
        lines = set()
        for match in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
            start, count = int(match.group(1)), int(match.group(2) or 1)
            lines.update(range(start, start + count))
        added[path] = lines
    removed = set(git(repo, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=D", ancestor, "HEAD").split("\0")) - {""}
    return added, removed


def scan(repo, base="origin/main", all_files=False, loose=False):
    added, removed = ({}, set()) if all_files else selection(repo, base)
    snapshot = Snapshot(repo)
    refs = [ref for path in sorted(snapshot.texts) if path.lower().endswith(".md")
            for ref in references(path, snapshot.texts[path], loose)]
    candidates = sorted({path for ref in refs if ref.kind != "symbol" for path in snapshot.candidates(ref) if not external(path)}
                        | {ref.document for ref in refs})
    ignored = set()
    if candidates:
        result = subprocess.run(["git", "-C", str(repo), "check-ignore", "--no-index", "-z", "--stdin"],
                                input=("\0".join(candidates) + "\0").encode(), capture_output=True)
        if result.returncode not in (0, 1):
            raise RuntimeError(result.stderr.decode(errors="replace").strip())
        ignored = set(result.stdout.decode(errors="replace").split("\0"))
    for ref in refs:
        if ref.document in ignored:
            continue
        affected = ref.kind != "symbol" and bool(set(snapshot.candidates(ref)) & removed)
        if not all_files and ref.line not in added.get(ref.document, ()) and not affected:
            continue
        reason = snapshot.inspect(ref, ignored)
        if reason:
            yield ref, reason


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check Markdown references against committed HEAD.")
    parser.add_argument("--base", default="origin/main", metavar="REV")
    parser.add_argument("--repo", default=".", metavar="DIR")
    parser.add_argument("--all", action="store_true", help="scan every tracked Markdown file")
    parser.add_argument("--loose", action="store_true", help="also check backticked paths, line citations and symbols")
    args = parser.parse_args(argv)
    try:
        findings = list(scan(args.repo, args.base, args.all, args.loose))
        for reference, reason in findings:
            print(f"{reference.document}:{reference.line}: doc-ref: {reason}")
        return int(bool(findings))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        print(f"doc-refs: {error}", file=sys.stderr)
        return 2
