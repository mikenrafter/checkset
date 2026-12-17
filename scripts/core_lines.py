"""The one line counter for every line count in mstack (owner, 2026-12-17, SB 2 and SB 8).

Used by review-ledger (fix-round budget), pr-stacks' pr-size (PR and stack-layer caps),
comment-density and structure-scan. Read references/line-counts.md for the rules in prose.

Path kinds, first match wins: fixture (never counted), test file (every added line is a test
line), generated (never counted), documentation (added + deleted lines), source (classified line
by line), anything else (not counted). Test lines are SLOC: code lines only.

Line kinds in a source file: code, comment or blank. A blank line is "in a body" when it sits
inside a method or class. Lines in a co-located test region (Rust `#[cfg(test)]` items, Python
doctest lines) are test lines, not code.

Core lines = added code lines. Credits: every 2 added comment lines take 1 off; every 3 added
blank lines inside a method or class body take 1 off. Credits floor per total, never below 0.

The parser is a heuristic, not a compiler. Brace languages (Dart, Kotlin, TypeScript/JavaScript,
Rust, Java, Swift, Go, C family): strings and comments are skipped; a `{` opens a class when its
header names class/interface/enum/struct/trait/impl/object/mixin/extension/record, and a method
when the header is a balanced `name(...)` that is not a call, a control keyword or an assignment
(arrow functions bound to a name count). A header is the code since the last `;`, `{`, `}` or
complete line. Python: `def` and `class` blocks by indentation; docstrings are comments.
"""
from dataclasses import dataclass, field
import fnmatch
import re
import subprocess

BRACE = {".dart": "dart", ".kt": "kotlin", ".kts": "kotlin", ".ts": "ts", ".tsx": "ts", ".js": "ts",
         ".jsx": "ts", ".mjs": "ts", ".cjs": "ts", ".rs": "rust", ".java": "java", ".swift": "swift",
         ".go": "go", ".c": "c", ".h": "c", ".cc": "c", ".cpp": "c", ".hpp": "c", ".cs": "c",
         ".scala": "c", ".m": "c", ".mm": "c"}
HASH = {".sh": "hash", ".bash": "hash", ".fish": "hash", ".nix": "hash", ".rb": "hash"}
PYTHON = {".py": "python", ".pyi": "python"}

# Generated and catalogue files: never counted (moved here from pr-size, owner 2026-11-18).
GENERATED = ["*.lock", "*-lock.json", "*-lock.yaml", "flake.lock", "Cargo.lock", "go.sum",
             "*.snap", "*.min.js", "*.generated.*", "*/generated/*", "generated/*", "*.pb.go", "*_pb2.py",
             "*.g.dart", "*.freezed.dart", "*.mocks.dart", "*.gr.dart",
             "*.arb", "*.po", "*.pot", "*.xcstrings", "*.strings", "*.stringsdict",
             "res/values*/strings.xml", "*/res/values*/strings.xml"]
# JSON/YAML are catalogues only in named localization directories.
GENERATED += [pattern
              for directory in ("locale", "locales", "l10n", "i18n", "translations")
              for extension in ("json", "yaml", "yml")
              for pattern in (f"{directory}/*.{extension}", f"*/{directory}/*.{extension}")]
TEST_DIRS = {"test", "tests", "__tests__", "spec", "androidTest", "integration_test", "testing"}
FIXTURE_DIRS = {"fixtures", "fixture", "testdata", "test_data", "goldens", "__snapshots__"}
MUTANT_DIRS = {"mutants", "mutations", "mutation"}
DATA_EXTENSIONS = (".json", ".jsonl", ".ndjson", ".yaml", ".yml", ".csv", ".tsv", ".txt", ".xml")
PATCH_EXTENSIONS = (".patch", ".diff")
TEST_NAMES = ["*_test.*", "test_*.py", "*.test.*", "*.spec.*", "*Test.kt", "*Test.java", "*Tests.swift",
              "*Test.swift", "*_spec.rb"]
DOC_EXTENSIONS = (".md", ".rst", ".adoc")
DOC_DIRS = {"docs", "doc"}


@dataclass
class Count:
    code: int = 0
    comments: int = 0
    body_blanks: int = 0
    tests: int = 0
    docs: int = 0
    other: int = 0       # non-blank added lines of data, config and patch files (pr-size only)

    @property
    def credited(self):
        """Core lines after the comment and blank-line credits."""
        return max(0, self.code - self.comments // 2 - self.body_blanks // 3)

    def credited_core(self, doc_credit=0):
        """credited, minus up to doc_credit changed documentation lines (pr-size, SB 8)."""
        return max(0, self.credited - min(doc_credit, self.docs))

    def add(self, other):
        for name in ("code", "comments", "body_blanks", "tests", "docs", "other"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        return self


@dataclass
class Line:
    kind: str            # code | comment | blank
    in_body: bool = False
    test: bool = False


@dataclass
class Block:
    kind: str            # class | method
    name: str
    start: int           # 1-based header line
    end: int             # 1-based last line
    test: bool = False
    calls: list = field(default_factory=list)


# ---- paths -------------------------------------------------------------------------------------

def _dirs(path):
    return set(path.split("/")[:-1])


def is_fixture(path):
    dirs = _dirs(path)
    return bool(dirs & FIXTURE_DIRS) or (bool(dirs & TEST_DIRS) and path.endswith(DATA_EXTENSIONS)) \
        or (bool(dirs & (TEST_DIRS | MUTANT_DIRS)) and path.endswith(PATCH_EXTENSIONS))


def is_test(path):
    name = path.rsplit("/", 1)[-1]
    return bool(_dirs(path) & TEST_DIRS) or any(fnmatch.fnmatch(name, p) for p in TEST_NAMES)


def is_generated(path):
    return any(fnmatch.fnmatch(path, p) for p in GENERATED)


def is_doc(path):
    name = path.rsplit("/", 1)[-1]
    return path.endswith(DOC_EXTENSIONS) or name.upper().startswith("README") or bool(_dirs(path) & DOC_DIRS)


def language(path, shebang=""):
    name = path.rsplit("/", 1)[-1]
    ext = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    for table in (BRACE, PYTHON, HASH):
        if ext in table:
            return table[ext]
    if not ext and shebang.startswith("#!"):
        if "python" in shebang:
            return "python"
        if re.search(r"\b(ba|z|fi|)sh\b|nix-shell", shebang):
            return "hash"
    return None


def path_kind(path, shebang=""):
    """fixture | test | generated | doc | source | other."""
    if is_fixture(path):
        return "fixture"
    if is_test(path):
        return "test"
    if is_generated(path):
        return "generated"
    if is_doc(path):
        return "doc"
    return "source" if language(path, shebang) else "other"


def is_core(path, shebang=""):
    return path_kind(path, shebang) == "source"


# ---- brace languages ---------------------------------------------------------------------------

CLASS_RE = re.compile(r"\b(class|interface|enum|struct|trait|impl|object|mixin|extension|record|union)\b"
                      r"\s*(?:<[^>]*>\s*)?([A-Za-z_]\w*)?")
DECL_RE = re.compile(r"\b(fun|fn|function|func|def)\b")
CONTROL = {"if", "for", "while", "switch", "catch", "when", "match", "else", "do", "try", "finally",
           "return", "synchronized", "using", "foreach", "lock", "with", "yield", "await", "async",
           "sync", "loop", "unsafe", "guard", "defer", "assert", "super", "this", "new", "throw"}
ARROW_RE = re.compile(r"([A-Za-z_$][\w$]*)\s*[:=]\s*(?:async\s*)?(?:\([^()]*\)|[A-Za-z_$][\w$]*)\s*"
                      r"(?::[^=]*)?=>\s*$")
CONTINUE_END = (",", "(", "[", "=", ":", "->", "=>", "&&", "||", "+", "-", "?", ".", "<")
CONTINUE_START = ("->", ":", ".", "where", "{", ")", "?", "=>", "&&", "||", "throws", "async", "extends",
                  "implements", "with", "on ", "+", "<")


def _top_level_assign(text):
    depth = 0
    for i, ch in enumerate(text):
        if ch in "([<":
            depth += 1
        elif ch in ")]>" and depth:
            depth -= 1
        elif ch == "=" and depth == 0:
            before, after = text[i - 1:i], text[i + 1:i + 2]
            if before not in "=!<>+-*/%&|^?" and after not in "=>":
                return True
    return False


def classify_header(header):
    """(kind, name, test) for the code before a `{`: class, method or other."""
    text = " ".join(header.split())
    test = "#[cfg(test)]" in text.replace(" ", "")
    text = re.sub(r"#\[[^\]]*\]|@\w+(?:\([^()]*\))?", " ", text).strip()
    paren = text.find("(")
    head = text if paren < 0 else text[:paren]
    m = CLASS_RE.search(head)
    if m and not re.search(r"\bnew\b|=", head[:m.start()]):
        return "class", m.group(2) or m.group(1), test
    if re.match(r"^(pub(\([^)]*\))?\s+)?mod\s+\w+$", text):
        return "module", text.split()[-1], test
    getter = re.search(r"\bget\s+([A-Za-z_]\w*)\s*$", text)
    if getter:
        return "method", getter.group(1), test
    arrow = ARROW_RE.search(text)
    if arrow:
        return "method", arrow.group(1), test
    if paren < 0 or text.count("(") != text.count(")"):
        return "other", "", test
    word = re.search(r"([A-Za-z_$][\w$]*)\s*(?:<[^()]*>)?\s*$", head)
    if not word or word.group(1) in CONTROL:
        return "other", "", test
    declared = bool(DECL_RE.search(head))
    before = head[:word.start()].rstrip()
    if not declared and (before.endswith((".", "?.", "!", "=", "(", ",", "return")) or _top_level_assign(head)):
        return "other", "", test
    if not declared and re.match(r"^(else|return|await|throw|new)\b", text):
        return "other", "", test
    return "method", word.group(1), test


def _scan_brace(lines, lang):
    infos, blocks = [], []
    stack = []                 # frames: [kind, name, start, test, saved_pending]
    pending = []               # [(line_index, text)] since the last boundary
    in_block = False
    string = None              # open multi-line string delimiter
    for i, line in enumerate(lines):
        has_code = has_comment = False
        in_body = any(f[0] in ("class", "method") for f in stack)
        text = []
        j, n = 0, len(line)
        if string is not None:
            has_code = True
        while j < n:
            if in_block:
                has_comment = True
                end = line.find("*/", j)
                if end < 0:
                    j = n
                    break
                in_block, j = False, end + 2
                continue
            if string is not None:
                end = line.find(string, j)
                while end > 0 and line[end - 1] == "\\" and len(string) == 1:
                    end = line.find(string, end + 1)
                if end < 0:
                    j = n
                    break
                j, string = end + len(string), None
                text.append('""')
                continue
            ch = line[j]
            if line.startswith("//", j):
                has_comment = True
                break
            if line.startswith("/*", j):
                has_comment, in_block, j = True, True, j + 2
                continue
            if ch.isspace():
                text.append(" ")
                j += 1
                continue
            has_code = True
            triple = line[j:j + 3]
            if triple in ('"""', "'''") and lang in ("dart", "kotlin", "swift", "c"):
                string, j = triple, j + 3
                continue
            if ch == "`" and lang in ("ts", "go"):
                string, j = "`", j + 1
                continue
            if ch == "'" and lang == "rust":
                m = re.match(r"'(\\.[^']*|[^\\'])'", line[j:])
                if not m:
                    text.append(ch)
                    j += 1
                    continue
                text.append('""')
                j += m.end()
                continue
            if ch in "\"'":
                k = j + 1
                while k < n and line[k] != ch:
                    k += 2 if line[k] == "\\" else 1
                if k >= n and lang == "rust" and ch == '"':
                    string, j = '"', n
                    break
                text.append('""')
                j = k + 1
                continue
            if ch == "{":
                _flush(pending, i, text)
                header_line = pending[0][0] if pending else i
                header = " ".join(t for _, t in pending)
                kind, name, test = classify_header(header)
                # A block opened inside an unclosed header (a closure argument, Dart named parameters)
                # hands that header back when it closes, so the outer declaration is still classified.
                parens = header.count("(") - header.count(")")
                saved = list(pending) if kind == "other" and parens > 0 else None
                stack.append([kind, name, header_line, test, saved])
                pending = []
            elif ch == "}":
                _flush(pending, i, text)
                if stack:
                    kind, name, start, test, saved = stack.pop()
                    if kind in ("class", "method"):
                        blocks.append(Block(kind, name, start + 1, i + 1, test))
                    elif test:
                        blocks.append(Block("module", name, start + 1, i + 1, test))
                    pending = (saved + [(i, "{}")]) if saved is not None else []
                else:
                    pending = []
            elif ch == ";":
                _flush(pending, i, text)
                if not any(t.count("(") > t.count(")") for _, t in pending[:1]) or \
                        sum(t.count("(") - t.count(")") for _, t in pending) <= 0:
                    pending = []
            else:
                text.append(ch)
            j += 1
        _flush(pending, i, text)
        if pending and _ends_statement(pending, lines, i):
            pending = []
        kind = "code" if has_code else ("comment" if has_comment or in_block else "blank")
        infos.append(Line(kind, in_body))
    return infos, blocks


def _flush(pending, i, text):
    chunk = "".join(text).strip()
    text.clear()
    if chunk:
        pending.append((i, chunk))


def _ends_statement(pending, lines, i):
    """A complete line ends a statement unless it or the next code line continues it."""
    joined = " ".join(t for _, t in pending)
    if joined.count("(") != joined.count(")") or joined.count("[") != joined.count("]"):
        return False
    last = pending[-1][1].rstrip()
    if last.endswith(CONTINUE_END) or re.fullmatch(r"(#\[.*\]|@\w+(\(.*\))?)", last):
        return False
    for nxt in lines[i + 1:]:
        stripped = nxt.strip()
        if stripped and not stripped.startswith(("//", "/*", "*")):
            return not stripped.startswith(CONTINUE_START)
    return True


# ---- python and hash-comment languages ---------------------------------------------------------

DEF_RE = re.compile(r"^(\s*)(?:async\s+def|def|class)\s+(\w+)")
DOC_START = re.compile(r"^[rRuUbBfF]{0,2}(\"\"\"|''')")


def _scan_python(lines):
    infos, starts = [], []     # starts: (index, indent) of statement-start code lines
    string, doc, doctest, depth = None, False, False, 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if string is not None:
            closes = string in line
            if doc:
                if stripped.startswith(">>>") or (doctest and stripped and not stripped.startswith(string)):
                    doctest = True
                    infos.append(Line("code", test=True))
                else:
                    doctest = False
                    infos.append(Line("comment"))
            else:
                infos.append(Line("code"))
            if closes:
                rest = line[line.index(string) + 3:]
                string, doc, doctest = None, False, False
                opened, delta = _py_scan(rest)
                string, depth = opened, max(0, depth + delta)
            continue
        if not stripped:
            infos.append(Line("blank"))
            continue
        if stripped.startswith("#"):
            infos.append(Line("comment"))
            continue
        at_start = depth == 0
        # A string that starts a statement is a docstring: its lines are comments, doctest lines tests.
        m = DOC_START.match(stripped) if at_start else None
        if m:
            delim = m.group(1)
            rest = stripped[m.end():]
            if delim not in rest:
                string, doc = delim, True
            infos.append(Line("comment"))
            continue
        if at_start:
            starts.append((i, len(line) - len(line.lstrip())))
        infos.append(Line("code"))
        opened, delta = _py_scan(line)
        if opened:
            string, doc = opened, False
        depth = max(0, depth + delta)
    blocks = _python_blocks(lines, infos, starts)
    for b in blocks:
        for k in range(b.start, b.end):
            if infos[k].kind == "blank":
                infos[k].in_body = True
            elif b.kind in ("class", "method"):
                infos[k].in_body = True
    return infos, blocks


def _py_scan(line):
    """(open triple-quote delimiter or None, bracket depth change) for one line of Python code."""
    depth, j, n = 0, 0, len(line)
    while j < n:
        ch = line[j]
        if ch == "#":
            break
        if ch in "\"'":
            delim = line[j:j + 3] if line[j:j + 3] in ('"""', "'''") else ch
            end = line.find(delim, j + len(delim))
            while end > 0 and len(delim) == 1 and line[end - 1] == "\\":
                end = line.find(delim, end + 1)
            if end < 0:
                return (delim if len(delim) == 3 else None), depth
            j = end + len(delim)
            continue
        depth += (ch in "([{") - (ch in ")]}")
        j += 1
    return None, depth


def _python_blocks(lines, infos, starts):
    blocks = []
    for pos, (i, indent) in enumerate(starts):
        m = DEF_RE.match(lines[i])
        if not m:
            continue
        stop = len(lines)
        for j, other_indent in starts[pos + 1:]:
            if other_indent <= indent:
                stop = j
                break
        end = i
        for k in range(i, stop):
            ind = len(lines[k]) - len(lines[k].lstrip())
            if infos[k].kind != "blank" and (infos[k].kind == "code" or ind > indent):
                end = k
        kind = "class" if lines[i].lstrip().startswith("class") else "method"
        blocks.append(Block(kind, m.group(2), i + 1, end + 1))
    return blocks


def _scan_hash(lines):
    return [Line("blank" if not s.strip() else ("comment" if s.strip().startswith("#") else "code"))
            for s in lines], []


def _scan(text, path):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    lang = language(path, lines[0] if lines else "")
    if lang == "python":
        return _scan_python(lines)
    if lang == "hash":
        return _scan_hash(lines)
    if lang is None:
        return [Line("code" if s.strip() else "blank") for s in lines], []
    infos, blocks = _scan_brace(lines, lang)
    for b in blocks:
        if b.test:
            for k in range(b.start - 1, b.end):
                infos[k].test = True
    return infos, [b for b in blocks if b.kind in ("class", "method")]


def classify(text, path):
    """One Line per line of text."""
    return _scan(text, path)[0]


def blocks(text, path):
    """Methods and classes with 1-based inclusive spans."""
    return _scan(text, path)[1]


def count_added(text, added, path):
    """Count the added lines (1-based numbers) of one source file."""
    count = Count()
    for n, line in enumerate(classify(text, path), 1):
        if n not in added:
            continue
        if line.test:
            count.tests += line.kind == "code"
        elif line.kind == "code":
            count.code += 1
        elif line.kind == "comment":
            count.comments += 1
        elif line.in_body:
            count.body_blanks += 1
    return count


# ---- git ---------------------------------------------------------------------------------------

HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _git(repo, *args):
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or f"git {' '.join(args)} failed")
    return out.stdout


def added_lines(repo, old, new, anchors=False):
    """({path: added 1-based line numbers in new}, {path: deleted line count}) for old..new.

    With `anchors`, a pure deletion also marks the lines either side of the gap in new, so a check on
    touched code sees a block whose lines were only removed."""
    added, deleted, path = {}, {}, None
    diff = _git(repo, "diff", "-U0", "--no-color", "--no-renames", "--no-ext-diff", old, new)
    for row in diff.splitlines():
        if row.startswith("diff --git "):
            path = None
        elif row.startswith("--- "):
            source = row[4:]
            path = source[2:] if source.startswith("a/") else None
        elif row.startswith("+++ "):
            target = row[4:]
            path = target[2:] if target.startswith("b/") else path
            if path is not None:
                added.setdefault(path, set())
                deleted.setdefault(path, 0)
        elif path is not None:
            m = HUNK.match(row)
            if m:
                old_len = 1 if m.group(1) is None else int(m.group(1))
                start, length = int(m.group(2)), 1 if m.group(3) is None else int(m.group(3))
                added[path].update(range(start, start + length))
                if anchors and length == 0 and old_len:
                    added[path].update(n for n in (start, start + 1) if n > 0)
                deleted[path] += old_len
    return added, deleted


def diff_counts(repo, old, new):
    """{path: Count} for every counted path changed between two revisions."""
    added, deleted = added_lines(repo, old, new)
    counts = {}
    for path, lines in added.items():
        content = _git(repo, "show", f"{new}:{path}") if lines else ""
        kind = path_kind(path, content.split("\n", 1)[0])
        if kind == "test":
            infos = classify(content, path)
            counts[path] = Count(tests=sum(1 for n in lines if n <= len(infos) and infos[n - 1].kind == "code"))
        elif kind == "doc":
            counts[path] = Count(docs=len(lines))  # deleted lines never earn credit
        elif kind == "source" and lines:
            counts[path] = count_added(content, lines, path)
        elif kind == "other" and lines:
            rows = content.split("\n")
            counts[path] = Count(other=sum(1 for n in lines if n <= len(rows) and rows[n - 1].strip()))
    return counts


def total(counts):
    result = Count()
    for count in counts.values():
        result.add(count)
    return result
