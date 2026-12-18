"""Advisory method checks; standards owns the Dart and Python declaration spans."""
import ast
import json
from pathlib import Path
import re

import core_lines


def _python_forward(text):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    found = set()
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name.startswith('__') or re.match(r'(on|handle)[A-Z]', node.name):
            continue
        if node.decorator_list or ast.get_docstring(node) or len(node.body) != 1:
            continue
        statement = node.body[0]
        if not isinstance(statement, (ast.Return, ast.Expr)):
            continue
        call = statement.value
        if isinstance(call, ast.Await):
            call = call.value
        if not isinstance(call, ast.Call):
            continue
        # super(), callback invocation and constructor calls add semantic boundaries.
        if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'super'
               for n in ast.walk(call)):
            continue
        args = node.args
        parameters = [a.arg for a in args.posonlyargs + args.args]
        if parameters and parameters[0] in ('self', 'cls'):
            parameters.pop(0)
        if args.vararg or args.kwarg or args.kwonlyargs:
            continue
        if not isinstance(call.func, (ast.Name, ast.Attribute)):
            continue
        target = call.func.id if isinstance(call.func, ast.Name) else call.func.attr
        if target.lstrip('_')[:1].isupper() or target in parameters:
            continue
        if call.keywords or any(not isinstance(a, ast.Name) for a in call.args):
            continue
        if [a.id for a in call.args] == parameters:
            # A named function passed as a value elsewhere is a detectable callback.
            uses = [n for n in ast.walk(tree)
                    if ((isinstance(n, ast.Name) and n.id == node.name) or
                        (isinstance(n, ast.Attribute) and n.attr == node.name))
                    and not (isinstance(parents.get(n), ast.Call) and parents[n].func is n)]
            if not uses:
                found.add((node.lineno, node.name))
    return found


def _dart_forward(text, block):
    if block.declaration_kind in ('constructor', 'getter', 'setter') or block.docstring_lines:
        return False
    rows = text.splitlines()
    source = '\n'.join(rows[block.start - 1:block.end])
    if '@override' in source or '@visibleForTesting' in source or 'super.' in source or re.match(r'(on|handle)[A-Z]', block.name):
        return False
    # Reject comments and compound bodies rather than guessing at their meaning.
    signature = re.search(r'\b' + re.escape(block.name) + r'\s*\(([^()]*)\)\s*(?:async\s*)?(?:=>\s*(.*?)\s*;|\{\s*(.*?)\s*\})\s*$', source, re.S)
    if not signature or re.search(r'\bfactory\b|\bget\b|\bset\b', source):
        return False
    parameters = signature.group(1)
    if re.search(r'[{}\[\]=]', parameters):
        return False
    names = []
    for parameter in parameters.split(','):
        if not parameter.strip():
            continue
        match = re.search(r'\b([A-Za-z_]\w*)\s*$', parameter)
        if not match:
            return False
        names.append(match.group(1))
    statement = signature.group(2) if signature.group(2) is not None else signature.group(3)
    call = re.fullmatch(r'(?:return\s+)?(?:await\s+)?([\w.]+)\s*\(([^()]*)\)\s*;?', statement.strip())
    if not call or call.group(1).split('.')[-1].lstrip('_')[:1].isupper() or call.group(1) in names:
        return False
    arguments = [a.strip() for a in call.group(2).split(',') if a.strip()]
    if arguments != names:
        return False
    # A bare tear-off, including an instance tear-off, is detectable callback use.
    outside = '\n'.join(rows[:block.start - 1] + rows[block.end:])
    return not re.search(r'\b' + re.escape(block.name) + r'\s*[,;)\]}]', outside)


def pass_throughs(text, path):
    if core_lines.is_test(path):
        return []
    lang = core_lines.language(path, text.split('\n', 1)[0])
    if lang not in ('python', 'dart'):
        return []
    scopes = core_lines.blocks(text, path)
    # Without standards, avoid producing a confident structural advisory.
    scopes = [b for b in scopes if b.standards and b.kind == 'method' and not b.test]
    python = _python_forward(text) if lang == 'python' else set()
    return [b for b in scopes if (b.start, b.name) in python or
            (lang == 'dart' and _dart_forward(text, b))]


def findings(text, path, added):
    if core_lines.is_test(path):
        return []
    lang = core_lines.language(path, text.split('\n', 1)[0])
    limits = json.loads(Path(__file__).with_name('method_limits.json').read_text())
    found = []
    for block in core_lines.blocks(text, path):
        if block.kind != 'method' or block.test or not added.intersection(range(block.start, block.end + 1)):
            continue
        length = block.end - block.start + 1
        if lang in limits and length > limits[lang]:
            found.append(f'{path}:{block.start}: advisory: method {block.name} ({length} lines) exceeds {limits[lang]} lines')
    for block in pass_throughs(text, path):
        if added.intersection(range(block.start, block.end + 1)):
            found.append(f'{path}:{block.start}: advisory: shallow pass-through {block.name}')
    return found
