"""Find suppression directives in committed source and enforce explained additions."""
from collections import Counter
from dataclasses import dataclass
import argparse
import io
import json
from pathlib import Path
import re
import sys
import tokenize

from core_lines import is_fixture, is_generated, language
from standards_backend import analyze
from git_input import added_lines, git, merge_base, source_text

EXTENSIONS = {'.dart', '.py', '.pyi', '.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx',
              '.rs', '.kt', '.kts', '.java', '.sh', '.bash'}
DIRECTIVES = {
    'dart': r'ignore(?:_for_file)?\s*:',
    'python': r'noqa\b\s*: ?|noqa\b|(?:type|pyright):\s*ignore\b|pylint:\s*disable(?:-next)?\s*=',
    'ts': r'@ts-(?:ignore|expect-error)\b|eslint-disable(?:-next-line|-line)?\b',
    'hash': r'shellcheck\s+disable=',
}
RULE = r'type=lint|[A-Za-z_@][\w@./-]*(?:::[\w]+)*|\d+'
RULES = re.compile(r'\s*(' + RULE + r')(?:\s*,\s*(' + RULE + r'))*')


@dataclass(frozen=True)
class Suppression:
    path: str
    line: int
    end_line: int
    language: str
    rule: str
    reason: bool


def lexical_parts(text, lang):
    """Return code with literals/comments blanked and real comment spans."""
    masked = list(text)
    comments = []

    def blank(start, end):
        masked[start:end] = ['\n' if char == '\n' else ' ' for char in text[start:end]]

    if lang == 'python':
        offsets = [0]
        for row in text.splitlines(keepends=True):
            offsets.append(offsets[-1] + len(row))
        try:
            for token in tokenize.generate_tokens(io.StringIO(text).readline):
                if token.type in (tokenize.STRING, tokenize.COMMENT):
                    start = offsets[token.start[0] - 1] + token.start[1]
                    end = offsets[token.end[0] - 1] + token.end[1]
                    blank(start, end)
                    if token.type == tokenize.COMMENT:
                        comments.append((start, end, token.string[1:]))
        except (tokenize.TokenError, IndentationError) as error:
            raise RuntimeError(f'cannot tokenize Python source: {error}') from error
        return ''.join(masked), comments

    cursor = 0
    heredocs = []
    while cursor < len(text):
        start = cursor
        if lang == 'hash' and (cursor == 0 or text[cursor - 1] == '\n') and heredocs:
            delimiter, tabs = heredocs.pop(0)
            while cursor < len(text):
                end = text.find('\n', cursor)
                end = len(text) if end < 0 else end + 1
                row = text[cursor:end].rstrip('\r\n')
                blank(cursor, end)
                cursor = end
                if (row.lstrip('\t') if tabs else row) == delimiter:
                    break
            continue
        if lang == 'hash' and text.startswith('<<', cursor):
            heredoc = re.match(r"<<(-?)\s*(['\"]?)([\w]+)\2", text[cursor:])
            if heredoc:
                heredocs.append((heredoc[3], bool(heredoc[1])))
                cursor += heredoc.end()
                continue
        marker = '#' if lang == 'hash' else '//'
        if text.startswith(marker, cursor) and (lang != 'hash' or cursor == 0 or text[cursor - 1].isspace()):
            end = text.find('\n', cursor)
            end = len(text) if end < 0 else end
            comments.append((cursor, end, text[cursor + len(marker):end]))
            blank(cursor, end)
            cursor = end
            continue
        if lang != 'hash' and text.startswith('/*', cursor):
            end, depth = cursor + 2, 1
            while end < len(text) and depth:
                if text.startswith('/*', end) and lang in ('dart', 'rust', 'kotlin'):
                    depth += 1
                    end += 2
                elif text.startswith('*/', end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
            comments.append((cursor, end, text[cursor + 2:end - 2]))
            blank(cursor, end)
            cursor = end
            continue
        raw = re.match(r'(?:br|r)(#+)?"', text[cursor:]) if lang == 'rust' and text[cursor] in 'rb' else None
        if raw:
            closer = '"' + (raw[1] or '')
            end = text.find(closer, cursor + raw.end())
            cursor = len(text) if end < 0 else end + len(closer)
            blank(start, cursor)
            continue
        quote = text[cursor]
        # A Rust lifetime is an identifier, not an opening character literal.
        lifetime = lang == 'rust' and quote == "'" and re.match(r"'[A-Za-z_]\w*(?!')\b", text[cursor:])
        if quote in ('"', "'", '`') and not lifetime:
            delimiter = quote * 3 if text.startswith(quote * 3, cursor) else quote
            cursor += len(delimiter)
            while cursor < len(text):
                if text.startswith(delimiter, cursor):
                    cursor += len(delimiter)
                    break
                if text[cursor] == '\\' and not (lang == 'hash' and quote == "'"):
                    cursor += 2
                else:
                    cursor += 1
            blank(start, min(cursor, len(text)))
            continue
        cursor += 1
    return ''.join(masked), comments


def explanation(tail):
    tail = re.sub(r'^[\s:;#/*()\[\]{}—–-]+', '', tail)
    return bool(re.search(r'[A-Za-z]{2,}', tail))


def find_suppressions(text, path):
    """Count directives once, retaining their full rule lists and reason status."""
    if is_fixture(path) or is_generated(path):
        return []
    rows = text.splitlines()
    lang = language(path, rows[0] if rows else '')
    if Path(path).suffix not in EXTENSIONS and not (not Path(path).suffix and lang in ('hash', 'python')):
        return []
    kinds = None
    code, comments = lexical_parts(text, lang)
    line_at = lambda offset: text.count('\n', 0, offset) + 1
    pattern = re.compile(r'^\s*(?:' + DIRECTIVES[lang] + ')', re.I if lang == 'python' else 0) if lang in DIRECTIVES else None
    comment_lines = {}
    for start, end, content in comments:
        for number, row in enumerate(content.splitlines(), line_at(start)):
            comment_lines[number] = row.strip(' *')

    def previous_reason(number):
        previous = comment_lines.get(number - 1, '')
        return (bool(previous) and explanation(previous)
                and not (pattern and pattern.match(previous))
                and rows[number - 2].lstrip().startswith(('#', '//', '/*', '*'))
                and not rows[number - 2].lstrip().startswith('#!'))

    found = []
    for start, end, content in comments:
        number = line_at(start)
        if not pattern or not (match := pattern.match(content)):
            continue
        if kinds is None and lang in ('dart', 'python'):
            report = analyze(text, lang, path)
            if report is not None and report['errors']:
                raise RuntimeError(f"{path}: standards parse errors: {report['errors']}")
            kinds = report['lines'] if report is not None else []
        if kinds and kinds[number - 1]['kind'] not in ('comment', 'code'):
            continue
        tail = content[match.end():]
        directive = match.group().strip()
        default = directive.rstrip(':= ').lower()
        if directive.lower().startswith(('type:', 'pyright:')):
            bracket = re.match(r'\s*\[([^]]*)\]', tail)
            rule = bracket[1].strip() if bracket else default
            tail = tail[bracket.end():] if bracket else tail
        elif directive.lower().startswith('@ts-'):
            rule = directive.lower()
        else:
            rules = RULES.match(tail)
            rule = ', '.join(re.findall(RULE, rules.group())) if rules else default
            tail = tail[rules.end():] if rules else tail
        found.append(Suppression(path, number, line_at(end), lang, rule,
                                 explanation(tail) or previous_reason(number)))
    if lang in ('rust', 'kotlin', 'java'):
        attribute = re.compile(r'#\s*!?\s*\[\s*allow\s*\((.*?)\)\s*\]|@(?:file:)?Suppress(?:Warnings)?\s*\((.*?)\)', re.S)
        for match in attribute.finditer(text):
            if not code[match.start():match.start() + 1].strip():
                continue
            number, end_line = line_at(match.start()), line_at(match.end())
            body = match[1] if match[1] is not None else match[2]
            native_reason = re.search(r'\breason\s*=\s*"([^"]*)"', body) if lang == 'rust' else None
            rules = re.findall(RULE, body[:native_reason.start()] if native_reason else body)
            end_of_line = text.find('\n', match.end())
            end_of_line = len(text) if end_of_line < 0 else end_of_line
            inline = any(start >= match.end() and start < end_of_line and explanation(content)
                         for start, _, content in comments)
            found.append(Suppression(path, number, end_line, lang, ', '.join(rules),
                                     inline or bool(native_reason and explanation(native_reason[1])) or previous_reason(number)))
    return sorted(found, key=lambda item: item.line)


def inventory(repo, paths=None):
    tracked = set(git(repo, 'ls-tree', '-rz', '--name-only', 'HEAD').split('\0'))
    paths = tracked if paths is None else tracked.intersection(paths)
    findings = []
    for path in sorted(filter(None, paths)):
        if is_fixture(path) or is_generated(path):
            continue
        if Path(path).suffix not in EXTENSIONS and Path(path).suffix:
            continue
        text = source_text(repo, 'HEAD', path)
        if text is not None:
            findings.extend(find_suppressions(text, path))
    return findings


def load_baseline(path):
    counts = json.loads(Path(path).read_text())
    if not isinstance(counts, dict) or any(not isinstance(key, str) or type(count) is not int or count < 0
                                           for key, count in counts.items()):
        raise ValueError('baseline must be a JSON object mapping paths to nonnegative integer counts')
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default='.')
    parser.add_argument('--base', default='origin/main')
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--baseline')
    parser.add_argument('--update-baseline', action='store_true')
    args = parser.parse_args(argv)
    if args.update_baseline and not args.baseline:
        parser.error('--update-baseline requires --baseline FILE')
    try:
        baseline = load_baseline(args.baseline) if args.baseline else None
        changed = None if args.all else added_lines(args.repo, merge_base(args.repo, args.base), 'HEAD')[0]
        paths = None if changed is None else {path for path, lines in changed.items() if lines}
        if paths is not None and baseline is not None:
            paths.update(baseline)
        found = inventory(args.repo, paths)
        selected = [item for item in found if changed is None or
                    any(line in changed.get(item.path, ()) for line in range(item.line, item.end_line + 1))]
        errors = [f'{item.path}:{item.line}: suppression: no reason for {item.rule}'
                  for item in selected if not item.reason]
        counts = Counter(item.path for item in found)
        if baseline is not None:
            unexplained = Counter(item.path for item in found if not item.reason)
            for path, count in sorted(counts.items()):
                if count > baseline.get(path, 0) and unexplained[path] > baseline.get(path, 0):
                    message = f'{path}:1: suppression: count {count} exceeds baseline {baseline.get(path, 0)} without reasons'
                    errors.append(message)
        for error in errors:
            print(error)
        if errors:
            return 1
        if args.update_baseline:
            lowered = {path: min(count, counts[path]) for path, count in sorted(baseline.items())}
            destination = Path(args.baseline)
            temporary = destination.with_name(destination.name + '.tmp')
            try:
                temporary.write_text(json.dumps(lowered, indent=2) + '\n')
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
        return 0
    except (RuntimeError, OSError, ValueError) as error:
        print(f'checkset suppressions: {error}', file=sys.stderr)
        return 2
