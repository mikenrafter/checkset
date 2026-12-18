"""Resolved declarations, one-based lines, zero-based columns, bounded subprocesses.

Dart uses analyzer elements; Python AST supplies spans and Pyright supplies every
reference identity. References are restricted to the explicit analyzed file set.
Absent resolver support is a RuntimeError, never a syntax-only fallback.
"""
import ast
import json
import io
import tokenize
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
from urllib.parse import unquote, urlparse

from .dart_helper import dart_package
from .lsp import Client


class BindingCoverageError(RuntimeError):
    """Syntax is valid but this file's binding model is incomplete."""


class Declarations(list):
    def __init__(self):
        super().__init__()
        self.incomplete = []


def analyze(root, files, language):
    root = Path(root).resolve()
    if language == 'dart':
        dart = os.environ.get('NAMING_DART') or shutil.which('dart')
        if not dart:
            raise RuntimeError('Dart resolver missing; set NAMING_DART to a Flutter SDK dart executable')
        package = dart_package()
        config = package / '.dart_tool/package_config.json'
        if not config.is_file():
            raise RuntimeError(f'Dart adapter dependencies missing; run dart pub get in {package}')
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json') as manifest:
            json.dump(files, manifest); manifest.flush()
            result = subprocess.run([dart, f'--packages={config}', str(package / 'bin/analyze.dart'),
                                     str(root), manifest.name], capture_output=True, text=True, timeout=600)
        if result.returncode:
            raise RuntimeError(result.stderr.strip())
        return json.loads(result.stdout)['declarations']
    if language != 'python':
        raise RuntimeError(f'Unsupported naming language: {language}')
    # Resolve covered files together so unsupported syntax cannot erase their findings.
    rows = Declarations()
    sources = {}
    for path in files:
        source = (root / path).read_text()
        try:
            declarations = python_declarations(source,path)
        except BindingCoverageError as error:
            rows.incomplete.append(dict(path=path,reason=str(error)))
            continue
        sources[path] = source
        rows.extend(declarations)
    files = list(sources)
    if not files:
        return rows
    command = shlex.split(os.environ.get('NAMING_PYRIGHT', 'pyright-langserver'))
    if '--stdio' not in command:
        command.append('--stdio')
    client = Client(command, root)
    try:
        initialized = client.request('initialize', {'processId': os.getpid(), 'rootUri': root.as_uri(),
            'capabilities': {'workspace': {'configuration': True}},
            'workspaceFolders': [{'uri': root.as_uri(), 'name': root.name}]})
        if not initialized.get('capabilities', {}).get('referencesProvider'):
            raise RuntimeError('Python resolver does not advertise referencesProvider')
        client.notify('initialized', {})
        for path in files:
            source = sources[path]
            client.notify('textDocument/didOpen', {'textDocument': {'uri': (root / path).as_uri(),
                          'languageId': 'python', 'version': 1, 'text': source}})
        allowed = set(files)
        syntax = {path: ast.parse((root / path).read_text()) for path in files}
        ownership = {path: python_scope_records(tree, (root / path).read_text()) for path, tree in syntax.items()}
        blocks = {path: python_block_records(tree) for path, tree in syntax.items()}
        for row in rows:
            locations = client.request('textDocument/references', {'textDocument': {
                'uri': (root / row['path']).as_uri()}, 'position': {
                'line': row['line'] - 1, 'character': row['column']},
                'context': {'includeDeclaration': False}})
            if locations is None:
                raise RuntimeError(f'Unresolved Python references: {row["path"]}:{row["line"]} {row["name"]}')
            for location in locations:
                target = Path(unquote(urlparse(location['uri']).path))
                try:
                    relative = target.relative_to(root).as_posix()
                except ValueError:
                    continue
                if relative not in allowed:
                    continue
                start = location['range']['start']
                owner = python_reference_owner(ownership[relative], start['line'] + 1, start['character'])
                row['references'].append({'path': relative, 'module': relative, 'line': start['line'] + 1,
                    'column': start['character'], 'scope': owner['scope'] if owner else '', 'class_scope': owner['class_scope'] if owner else '', 'block': python_block(blocks[relative], start['line'] + 1)})
        return rows
    finally:
        client.close()


def python_declarations(source, path):
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as error:
        raise RuntimeError(f'Python syntax error in {path}: {error}') from error
    unsupported = tuple(getattr(ast, name) for name in ('TypeAlias', 'TypeVar', 'ParamSpec', 'TypeVarTuple') if hasattr(ast, name))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.NamedExpr):
            ancestor = parents.get(node)
            while ancestor is not None and not isinstance(ancestor, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                if isinstance(ancestor, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                    raise BindingCoverageError(f'Python comprehension assignment binding coverage unavailable at {path}:{node.lineno}; extend the resolver-backed binding adapter before measuring it')
                ancestor = parents.get(ancestor)
        capture = ((isinstance(node, getattr(ast, 'MatchAs', ())) or isinstance(node, getattr(ast, 'MatchStar', ()))) and node.name) or (isinstance(node, getattr(ast, 'MatchMapping', ())) and node.rest)
        if isinstance(node, unsupported) or capture:
            raise BindingCoverageError(f'Python binding coverage unavailable for {type(node).__name__} at {path}:{node.lineno}; extend the resolver-backed binding adapter before measuring it')
    lines = source.splitlines()
    lexical = list(tokenize.generate_tokens(io.StringIO(source).readline))
    blocks = python_block_records(tree)
    rows = []
    scope_controls = {(): python_binding_directives(tree)}
    exported = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '__all__' for t in node.targets):
            try:
                exported.update(ast.literal_eval(node.value))
            except (ValueError, TypeError):
                raise BindingCoverageError(f'Dynamic Python __all__ cannot be resolved: {path}')

    def visit(node, scopes, function):
        previous_scopes, previous_function = scopes, function
        if isinstance(node, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            scopes = [*scopes, f'<{type(node).__name__}@{node.lineno}:{node.col_offset}>']
            function = True
        kind = None
        declaration_line = getattr(node, 'lineno', 0)
        column_is_text = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = node.name
            kind = 'type' if isinstance(node, ast.ClassDef) else 'function'
            if kind == 'function':
                kind = python_accessor_kind(node) or kind
                if node.name in ('__init__', '__new__') and any(row['kind'] == 'type' and row['qualified'] == '.'.join(scopes) for row in rows):
                    kind = 'constructor'
            column = lines[node.lineno - 1].index(name, node.col_offset)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            name, kind = node.name, 'local' if function else 'field'
            after = (node.type.end_lineno, len(lines[node.type.end_lineno - 1].encode()[:node.type.end_col_offset].decode()))
            before = (node.body[0].lineno, len(lines[node.body[0].lineno - 1].encode()[:node.body[0].col_offset].decode()))
            token = next((token for token in lexical if token.type == tokenize.NAME and token.string == name and after <= token.start < before), None)
            if token is None:
                raise BindingCoverageError(f'Cannot resolve exception binding location: {path}:{node.lineno} {name}')
            declaration_line, column = token.start
            column_is_text = True
        elif isinstance(node, ast.arg):
            name, kind, column = node.arg, 'parameter', node.col_offset
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            name, kind, column = node.id, 'local' if function else 'field', node.col_offset
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Name) and node.value.id in ('self', 'cls'):
            classes = [row['qualified'] for row in rows if row['kind'] == 'type' and '.'.join(scopes).startswith(row['qualified'] + '.')]
            if classes:
                scopes = max(classes, key=len).split('.')
                function = False
                name, kind = node.attr, 'field'
                column = node.end_col_offset - len(name.encode())
        if kind:
            controls = scope_controls.get(tuple(scopes), (set(), set()))
            control = 'global' if name in controls[0] else 'nonlocal' if name in controls[1] else None
            if control and kind in ('type', 'function', 'getter', 'setter', 'constructor', 'parameter'):
                raise BindingCoverageError(f'Controlled declaration binding coverage unavailable at {path}:{declaration_line} {name}; extend the binding adapter before measuring it')
            if not scopes or isinstance(node, ast.Attribute):
                control = None
            local = kind in ('local', 'parameter') or (kind in ('function', 'getter', 'setter', 'constructor', 'type') and function)
            visibility = 'local' if local else 'exported' if name in exported and not scopes else python_visibility(name)
            signature = lines[declaration_line - 1].encode()[:column].decode() + name if not column_is_text else lines[declaration_line - 1][:column + len(name)]
            column = len(lines[declaration_line - 1].encode()[:column].decode().encode('utf-16-le')) // 2 if not column_is_text else len(lines[declaration_line - 1][:column].encode('utf-16-le')) // 2
            class_owners = [row['qualified'] for row in rows if row['kind'] == 'type' and ('.'.join(scopes) == row['qualified'] or '.'.join(scopes).startswith(row['qualified'] + '.'))]
            row = dict(_binding_control=control, path=path, module=path, name=name, kind=kind, visibility=visibility, line=declaration_line,
                       column=column, end_line=node.end_lineno, end_column=len(lines[node.end_lineno - 1].encode()[:node.end_col_offset].decode().encode('utf-16-le')) // 2,
                       class_scope=max(class_owners, key=len, default=''), scope='.'.join(scopes), qualified='.'.join([*scopes, name]), references=[],
                       complexity=python_complexity(node) if kind in ('function', 'getter', 'setter', 'constructor') else 0,
                       block=node.body[0].lineno if isinstance(node, ast.ExceptHandler) else python_block(blocks, declaration_line, parameter_scope=scopes if kind == 'parameter' else None),
                       signature=signature,
                       overridable=bool(kind in ('function', 'getter', 'setter', 'constructor') and class_owners and not any(isinstance(decorator, ast.Name) and decorator.id == 'staticmethod' for decorator in node.decorator_list) and not (name.startswith('__') and not name.endswith('__'))), resolver='pyright-references+python-ast')
            # Reassignments belong to the same lexical binding, not new declarations.
            if not any(r['qualified'] == row['qualified'] for r in rows):
                rows.append(row)
            if kind in ('type', 'function', 'getter', 'setter', 'constructor'):
                scopes = [*scopes, name + f'<{kind}>' if kind in ('getter', 'setter') else name]
                function = kind != 'type'
                scope_controls[tuple(scopes)] = python_binding_directives(node)
        for child in ast.iter_child_nodes(node):
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)) and child is node.generators[0]:
                for grandchild in ast.iter_child_nodes(child):
                    visit(grandchild, previous_scopes if grandchild is child.iter else scopes, previous_function if grandchild is child.iter else function)
            else:
                visit(child, scopes, function)
    visit(tree, [], False)
    rows = python_normalize_bindings(rows, exported)
    owner_complexity = {record['scope']: record['complexity'] for record in python_scope_records(tree, source) if record['owner']}
    for row in rows:
        row['enclosing_complexity'] = owner_complexity.get(row['scope'], 0)
    return rows


def python_block_records(tree):
    blocks, parameters = [], []
    for node in ast.walk(tree):
        for _, field in ast.iter_fields(node):
            if isinstance(field, list) and field and all(isinstance(item, ast.stmt) for item in field):
                blocks.append((field[0].lineno, field[-1].end_lineno))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parameters.append((node.name, node.lineno, node.body[0].lineno))
    return blocks, parameters


def python_block(records, line, parameter_scope=None):
    blocks, parameters = records
    if parameter_scope:
        for name, header, body in parameters:
            if name == parameter_scope[-1] and header <= line <= body:
                return body
    candidates = [(end - start, start) for start, end in blocks if start <= line <= end]
    return min(candidates)[1] if candidates else 0


def python_complexity(node):
    nested = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef,
              ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
    def count(current):
        if current is not node and isinstance(current, nested):
            return 0
        increment = int(isinstance(current, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp)))
        if isinstance(current, ast.BoolOp):
            increment += len(current.values) - 1
        if isinstance(current, ast.comprehension):
            increment += 1 + len(current.ifs)
        return increment + sum(count(child) for child in ast.iter_child_nodes(current))
    return 1 + count(node)


def python_scope_records(tree, source):
    lines = source.splitlines()
    records = []
    def position(line, byte_column):
        return line, len(lines[line - 1].encode()[:byte_column].decode().encode('utf-16-le')) // 2
    def record(node, scopes, class_scope, complexity, owner=True):
        records.append(dict(start=position(node.lineno, node.col_offset),
                            end=position(node.end_lineno, node.end_col_offset),
                            scope='.'.join(scopes), class_scope=class_scope, complexity=complexity, owner=owner))
    def walk(node, scopes, class_scope):
        previous = scopes
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            accessor = python_accessor_kind(node) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
            scopes = [*scopes, node.name + f'<{accessor}>' if accessor else node.name]
            if isinstance(node, ast.ClassDef):
                class_scope = '.'.join(scopes)
            record(node, scopes, class_scope, 0 if isinstance(node, ast.ClassDef) else python_complexity(node))
        elif isinstance(node, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            scopes = [*scopes, f'<{type(node).__name__}@{node.lineno}:{node.col_offset}>']
            record(node, scopes, class_scope, python_complexity(node))
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                record(node.generators[0].iter, previous, class_scope, 0, owner=False)
        for child in ast.iter_child_nodes(node):
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)) and child is node.generators[0]:
                for grandchild in ast.iter_child_nodes(child):
                    walk(grandchild, previous if grandchild is child.iter else scopes, class_scope)
            else:
                walk(child, scopes, class_scope)
    walk(tree, [], '')
    return records


def python_reference_owner(records, line, column):
    matches = [record for record in records if record['start'] <= (line, column) < record['end']]
    return min(matches, key=lambda record: (record['end'][0] - record['start'][0],
               record['end'][1] - record['start'][1]), default=None)


def python_binding_directives(root):
    global_names, nonlocal_names = set(), set()
    def walk(node):
        if node is not root and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, ast.Global):
            global_names.update(node.names)
        elif isinstance(node, ast.Nonlocal):
            nonlocal_names.update(node.names)
        for child in ast.iter_child_nodes(node):
            walk(child)
    walk(root)
    return global_names, nonlocal_names


def python_normalize_bindings(rows, exported):
    ordinary = {(row['scope'], row['name']): row for row in rows if not row['_binding_control']}
    normalized = []
    for row in rows:
        control = row.pop('_binding_control')
        if control == 'nonlocal':
            scopes = row['scope'].split('.')
            target = None
            for length in range(len(scopes) - 1, 0, -1):
                candidate = ordinary.get(('.'.join(scopes[:length]), row['name']))
                if candidate and candidate['kind'] in ('local', 'parameter'):
                    target = candidate
                    break
            if target is None:
                raise BindingCoverageError(f'Unresolved nonlocal binding: {row["path"]}:{row["line"]} {row["name"]}')
            continue
        if control == 'global':
            target = ordinary.get(('', row['name']))
            if target:
                continue
            row.update(scope='', qualified=row['name'], kind='field', class_scope='',
                       visibility='exported' if row['name'] in exported else python_visibility(row['name']))
            ordinary[('', row['name'])] = row
        normalized.append(row)
    return normalized


def python_accessor_kind(node):
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Name) and decorator.id == 'property':
            return 'getter'
        if isinstance(decorator, ast.Attribute) and decorator.attr in ('getter', 'setter'):
            return decorator.attr
    return None


def python_visibility(name):
    return 'library' if name.startswith('_') and not (name.startswith('__') and name.endswith('__')) else 'public'
