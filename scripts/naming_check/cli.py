"""Committed Git inventories and advisory diagnostics; no rollout state is mutated."""
import argparse
import copy
import datetime as dt
from collections import Counter, defaultdict
import fnmatch
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from .adapters import analyze
from .rules import ConceptVocabulary, concepts, exposure, tokens
from .state import Settings, apply_policy, baseline_proposal, digest, declaration_key, exception_report
from .history import HistoryIndex, parse_historical, store, select_tip
from .lexicon import Lexicon
from .policy import evaluate

VAGUE = set('data info item thing stuff temp obj value result handle process manager helper util misc'.split())
TYPE_KINDS = {'type'}


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace').strip())
    return result.stdout


def source_language(path, content):
    if path.endswith('.dart'):
        return 'dart'
    if path.endswith('.py') or (not Path(path).suffix and content.startswith(b'#!') and b'python' in content.split(b'\n', 1)[0]):
        return 'python'
    return None


def inventory(root, revision, includes, excludes, generated=()):
    """Materialize tracked sources at the actual revision, excluding ignored edits."""
    paths = (git(root, 'ls-tree', '-rz', '--name-only', revision) if revision else git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')).decode().split('\0')
    def content_at(path):
        return git(root, 'show', f'{revision}:{path}') if revision else (root / path).read_bytes()
    grouped = defaultdict(list)
    unsupported = 0
    with tempfile.TemporaryDirectory(prefix='naming-snapshot-') as temporary:
        snapshot = Path(temporary)
        for path in sorted(set(paths)):
            if not revision and not (root / path).is_file():
                continue
            if not path:
                continue
            # Keep package manifests/imports available even when rules target a subdirectory.
            if path.endswith(('pubspec.yaml', 'analysis_options.yaml', 'pyrightconfig.json')):
                target = snapshot / path; target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content_at(path))
            selected = any(fnmatch.fnmatch(path, pattern) for pattern in includes) and not any(fnmatch.fnmatch(path, pattern) for pattern in excludes)
            content = content_at(path) if path.endswith(('.dart', '.py')) or not Path(path).suffix else b''
            language = source_language(path, content)
            if selected and not language and Path(path).suffix.lower() not in {'.md','.yml','.yaml','.json','.lock'}:
                unsupported += 1
            if language:
                target = snapshot / path; target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                if selected:
                    grouped[language].append(path)
        generated_inputs = []
        for pattern in generated:
            for source in sorted(root.glob(pattern)):
                if not source.is_file():
                    continue
                relative = source.relative_to(root)
                target = snapshot / relative
                if target.exists() and revision:
                    raise RuntimeError(f'Generated input overlaps a committed file: {relative}')
                for selected in grouped.values():
                    if relative.as_posix() in selected:
                        selected.remove(relative.as_posix())
                content = source.read_bytes()
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                generated_inputs.append(dict(path=relative.as_posix(), sha256=hashlib.sha256(content).hexdigest()))
        configuration_paths = {root / '.dart_tool/package_config.json'}
        configuration_paths.update(root / Path(path).parent / '.dart_tool/package_config.json'
                                   for path in paths if path.endswith('pubspec.yaml'))
        for package_config in sorted(configuration_paths):
            if not grouped['dart'] or not package_config.exists():
                continue
            from urllib.parse import urljoin, unquote, urlparse
            original = json.loads(package_config.read_text())
            for package in original['packages']:
                resolved = urljoin(package_config.as_uri(), package['rootUri'])
                if urlparse(resolved).scheme != 'file':
                    raise RuntimeError(f'Unsupported Dart package URI: {resolved}')
                original_path = Path(unquote(urlparse(resolved).path))
                try:
                    package['rootUri'] = (snapshot / original_path.relative_to(root)).as_uri()
                except ValueError:
                    package['rootUri'] = resolved
            destination = snapshot / package_config.relative_to(root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps(original))
        rows = []
        incomplete = []
        for language, files in sorted(grouped.items()):
            if files:
                declarations = analyze(snapshot, sorted(files), language)
                rows.extend(declarations)
                incomplete.extend(getattr(declarations,'incomplete',[]))
        occurrences = Counter()
        for row in rows:
            key = (row['path'], row['qualified'])
            occurrences[key] += 1
            if occurrences[key] > 1:
                row['qualified'] += '#' + str(occurrences[key])
        return rows, {**{language: len(files) for language, files in grouped.items() if files}, 'unsupported': unsupported, 'incomplete': incomplete}, generated_inputs


def measure(row):
    references = row['references']
    reach = 0
    for reference in references:
        if reference.get('module', reference['path']) != row.get('module', row['path']):
            reach = max(reach, 4)
        elif reference['scope'] != row['scope'] and reference['scope'] != row['qualified']:
            reach = max(reach, 3 if reference.get('class_scope', '') != row.get('class_scope', '') else 2)
        else:
            reach = max(reach, int(reference.get('block') != row.get('block')))
    by_file = defaultdict(list)
    for reference in references:
        by_file[reference['path']].append(reference['line'])
    span = max((max(lines) - min(lines) for lines in by_file.values()), default=0)
    distance = 0 if span <= 10 else 1 if span <= 40 else 2
    return reach, distance


def diagnostics(rows, admitted, settings=None, lexicon=None):
    type_words = {row['name']: row['name'] for row in rows if row['kind'] in TYPE_KINDS}
    vocabularies = {}
    for domain in {settings.domain(row['path']) if settings else 'global' for row in rows}:
        words = dict(type_words)
        if lexicon:
            words.update({entry['term']: entry['id'] for entry in lexicon.applicable(domain)})
        vocabularies[domain] = ConceptVocabulary(words)
    owners = {}
    for row in rows:
        if row['kind'] in ('function', 'getter', 'setter', 'constructor'):
            owners.setdefault((row['path'], row['qualified']), row)
    found = []
    collisions = defaultdict(list)
    for row in rows:
        vocabulary = vocabularies[settings.domain(row['path']) if settings else 'global']
        literal, admission = concepts(row['name'], vocabulary, self_name=row['name'] if row['kind'] in TYPE_KINDS else None)
        row['concepts'] = dict(literal=literal, admission=admission)
        reach, distance = measure(row)
        owner = owners.get((row['path'], row['scope']))
        complexity = row.get('enclosing_complexity', owner['complexity'] if owner else 0) if row['kind'] in ('local', 'parameter') else 0
        complexity_score = 0 if complexity <= 5 else 1 if complexity <= 15 else 2
        row['exposure'] = exposure(row['visibility'], reach, distance, complexity_score,
                                   overridable=row['overridable'])
        identity = row['path'] + '::' + row['qualified']
        row['identity'] = identity
        canonical = tuple(sorted(word for word in admission if word not in ('for', 'of', 'to')))
        collisions[canonical].append(row)
        if identity not in admitted or any(part in ('test', 'tests') for part in Path(row['path']).parts) or row['name'].startswith('test_'):
            continue
        def emit(rule, message, action):
            found.append({**row, 'rule': rule, 'nm_source': {'R2': 'NM 4', 'R9': 'NM 6'}[rule], 'severity': 'suggest', 'deterministic': True,
                          'message': message, 'action': action})
        vague = sorted(set(tokens(row['name'])) & VAGUE)
        exempt = set()
        if settings and lexicon:
            for entry in lexicon.applicable(settings.domain(row['path'])):
                annotation = settings.config.get('annotations', {}).get(entry['id'], {})
                term_parts = tokens(entry['term'])
                name_parts = tokens(row['name'])
                if annotation.get('vague_rationale') and term_parts and any(name_parts[index:index+len(term_parts)] == term_parts for index in range(len(name_parts))):
                    exempt.update(term_parts)
        vague = sorted(set(vague) - exempt)
        if vague:
            emit('R9', 'vague constituent tokens: ' + ', '.join(vague), 'review domain meaning; do not pad the name')
        if len(admission) > 5:
            emit('R2', f'{len(admission)} admission concepts exceeds target five', 'review the declaration responsibility')
        if row['exposure']['tier'] != 'T0' and len(row['name'].lstrip('_')) < 3 and row['name'].lower().lstrip('_') not in ((settings.config.get('acronyms', {}) if settings else {}) | {'x':'coordinate','y':'coordinate','z':'coordinate'}):
            emit('R2', 'short spelling needs acronym or contextual evidence', 'review contextual exemption')
    for key, peers in collisions.items():
        if len(peers) < 2:
            continue
        # Identical spellings in separate lexical scopes are not permutation drift.
        if len({peer['name'] for peer in peers}) < 2:
            continue
        for row in peers:
            if row['identity'] in admitted and not any(part in ('test', 'tests') for part in Path(row['path']).parts) and not row['name'].startswith('test_'):
                found.append({**row, 'rule': 'R8', 'nm_source': 'NM 4', 'severity': 'suggest', 'deterministic': True,
                    'message': 'canonical concept multiset also used by ' + ', '.join(sorted({p['name'] for p in peers if p['name'] != row['name']})),
                    'action': 'review whether the names express different meanings'})
    return sorted(found, key=lambda row: (row['path'], row['line'], row['rule'], row['identity']))


def admitted_declarations(root, base, head, rows, prior, working_tree):
    """Admit actual added name locations, including new shadowed bindings.

    Unchanged occurrence counts retain legacy names despite body edits.
    Ambiguous matches remain advisory.
    """
    import re
    key = declaration_key
    old_counts = Counter(key(row) for row in prior)
    current = defaultdict(list)
    for row in rows:
        current[key(row)].append(row)
    old_paths = {row['path'] for row in prior}
    added = {}
    tracked = set(git(root,'ls-files','-z').decode().split('\0')) if working_tree else set()
    admitted = set()
    for binding, declarations in current.items():
        path = binding[0]
        if path not in old_paths:
            admitted.update(row['path'] + '::' + row['qualified'] for row in declarations)
            continue
        delta = len(declarations) - old_counts[binding]
        if delta <= 0:
            continue
        if path not in added:
            arguments = ['diff', '--unified=0', '--no-ext-diff', '--no-textconv', '--no-color', base]
            if not working_tree:
                arguments.append(head)
            if working_tree and path not in tracked:
                from difflib import SequenceMatcher
                original = next(row.get('comparison_source',path) for row in prior if row['path']==path)
                before = git(root,'show',base+':'+original).decode().splitlines()
                after = (root/path).read_text().splitlines()
                added[path] = {line+1 for tag,_,_,start,end in SequenceMatcher(None,before,after,autojunk=False).get_opcodes() if tag != 'equal' for line in range(start,end)}
            else:
                patch = git(root, *arguments, '--', path).decode()
                lines = set()
                for match in re.finditer(r'^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@', patch, re.MULTILINE):
                    start = int(match[1]); count = int(match[2]) if match[2] is not None else 1
                    lines.update(range(start, start + count))
                added[path] = lines
        candidates = [row for row in declarations if row['line'] in added[path]]
        if old_counts[binding] and len(candidates) > delta:
            for row in candidates:
                row['admission'] = 'ambiguous'
        admitted.update(row['path'] + '::' + row['qualified'] for row in candidates)
    return admitted


def rename_comparison(root, base, head, rows, prior, working_tree):
    """Compare moves separately from age proof, including untracked destinations."""
    comparison = copy.deepcopy(prior)
    arguments = ['diff', '--name-status', '-z', '-M', base]
    if not working_tree:
        arguments.append(head)
    changes = git(root, *arguments).decode().split('\0')
    mapping = {}
    index = 0
    while index < len(changes) and changes[index]:
        status = changes[index]; index += 1
        if status.startswith('R'):
            old, new = changes[index:index+2]; index += 2
            mapping[old] = new
        else:
            index += 1
    old_paths = {row['path'] for row in prior}
    new_paths = {row['path'] for row in rows}
    deleted = old_paths - new_paths - mapping.keys()
    for path in sorted(new_paths - old_paths - set(mapping.values())):
        names = Counter(declaration_key(row)[1:] for row in rows if row['path'] == path)
        matches = []
        overlap_found = False
        for old in deleted:
            previous = Counter(declaration_key(row)[1:] for row in prior if row['path'] == old)
            overlap = sum((names & previous).values())
            overlap_found |= overlap > 0
            if overlap * 2 > sum(previous.values()):
                matches.append(old)
        if len(matches) == 1:
            mapping[matches[0]] = path
            deleted.remove(matches[0])
        elif overlap_found:
            # A whole-file admission concurrent with deletion needs a move decision.
            for row in rows:
                if row['path'] == path:
                    row['admission'] = 'ambiguous'
    for previous in comparison:
        previous['comparison_source'] = previous['path']
        previous['path'] = mapping.get(previous['path'],previous['path'])
    return comparison


def finding_text(row):
    return f'{row["path"]}:{row["line"]}: readability: {row["severity"]} {row["rule"]} {row["name"]} {row["message"]}; {row["action"]}'


def main(argv=None):
    parser = argparse.ArgumentParser(description='Suggest naming improvements for added/renamed declarations')
    parser.add_argument('--repo', type=Path, default=Path('.'))
    parser.add_argument('--base', default='origin/main')
    parser.add_argument('--inventory', action='store_true')
    parser.add_argument('--gate', action='store_true', help='fail on approved, admitted findings absent from the reviewed baseline')
    parser.add_argument('--working-tree', action='store_true')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--include', action='append', default=[])
    parser.add_argument('--exclude', action='append', default=[])
    parser.add_argument('--generated', action='append', default=[], help='ignored generated sources used only for resolution (relative glob)')
    parser.add_argument('--residual-executable', help='trusted residual executable; project files cannot select commands')
    parser.add_argument('--language', choices=['dart', 'python'])
    for option in ('config', 'baseline', 'exceptions', 'order', 'cache-dir', 'baseline-out', 'default-branch', 'cutoff'):
        parser.add_argument('--'+option)
    args = parser.parse_args(argv)
    root = args.repo.resolve()
    try:
        head = git(root, 'rev-parse', 'HEAD').decode().strip()
        base = git(root, 'merge-base', args.base, head).decode().strip()
        settings = Settings.load(root,args.config,args.baseline,args.exceptions,args.order,migration=bool(args.inventory and args.baseline_out))
        lexicon = Lexicon.load(root,settings,args.residual_executable)
        includes = args.include or settings.config.get('include', ['*'])
        excludes = args.exclude + settings.config.get('exclude', []) + ['*.g.dart', '*.freezed.dart', 'lib/pilot/*']
        generated = args.generated + settings.config.get('generated', [])
        cutoff = args.cutoff or git(root,'show','-s','--format=%cI',head).decode().strip()
        code_version = digest({str(path.relative_to(Path(__file__).parent)):hashlib.sha256(path.read_bytes()).hexdigest() for path in [*Path(__file__).parent.glob('*.py'),*Path(__file__).parent.glob('dart/bin/*.dart')]})
        cache_version = digest([settings.signature,code_version,'analyzer-10.0.1',hashlib.sha256((Path(__file__).parent/'dart/bin/history.dart').read_bytes()).hexdigest()])
        def resolved(revision):
            # Reference reach requires live coverage, even when history is cached.
            return inventory(root,revision,includes,excludes,generated)
        rows, coverage, generated_inputs = resolved(None if args.working_tree else head)
        if not args.json and coverage.get('unsupported'):
            print(f'naming-check: unsupported files: {coverage["unsupported"]}',file=sys.stderr)
        required = [args.language] if args.language else settings.config.get('languages', [])
        missing = [language for language in required if not coverage.get(language)]
        if missing or not any(coverage.get(language) for language in ('python','dart')):
            error = RuntimeError('Configured language has zero files: '+', '.join(missing) if missing else 'Includes match no supported files')
            error.coverage = coverage
            raise error
        if args.language and {language for language in ('python','dart') if coverage.get(language)} - {args.language}:
            raise RuntimeError(f'Analyzed files conflict with configured language {args.language}')
        if base == head and not args.working_tree:
            prior = copy.deepcopy(rows)
        else:
            prior, prior_coverage, _ = resolved(base)
            coverage.setdefault('incomplete',[]).extend(dict(entry,revision=base) for entry in prior_coverage.get('incomplete',[]))
        default = args.default_branch or settings.config.get('default_branch')
        if not default:
            discovered = subprocess.run(['git','-C',str(root),'symbolic-ref','refs/remotes/origin/HEAD'],capture_output=True,text=True)
            default = discovered.stdout.strip() if discovered.returncode == 0 else 'main'
        # Restrict evidence to the default-branch ancestry already available at base.
        try:
            history_default = select_tip(root,default,base,cutoff)
        except ValueError:
            history_default = None
        prior = HistoryIndex(root,history_default or '__naming_unavailable_default_history__',cutoff,args.cache_dir,cache_version).attach(prior,parse_historical)
        by_identity = {declaration_key(row):row['history'] for row in prior}
        for row in rows:
            row['history'] = by_identity.get(declaration_key(row),dict(eligible=False,reason='new declaration; no prior default-branch proof',override_request=False,cutoff=cutoff))
        # Rename comparison is separate from history proof; no age transfers here.
        comparison = rename_comparison(root,base,head,rows,prior,args.working_tree)
        admitted = admitted_declarations(root,base,head,rows,comparison,args.working_tree)
        scanned = {row['path']+'::'+row['qualified'] for row in rows}
        found = diagnostics(rows,scanned,settings,lexicon)
        additional, policy_measurements = evaluate(rows,prior,settings,lexicon)
        found.extend(additional)
        policy_date = dt.datetime.now(dt.timezone.utc).date().isoformat()
        found = apply_policy(found,settings,admitted,policy_date)
        found = [row for row in found if args.inventory or row['rule']=='R5' or row['admitted']]
        revisions = dict(policy_date=policy_date,base=base,head=head,working_tree=args.working_tree,default_branch=default,history_tip=history_default,cutoff=cutoff,cutoff_source='explicit --cutoff' if args.cutoff else 'HEAD committer timestamp')
        proposal = baseline_proposal(found,settings,revisions,policy_measurements)
        for kind,value in proposal['order'].items():
            value.update(default_branch_sha=history_default,evidence_cutoff=cutoff)
        if args.baseline_out:
            destination=Path(args.baseline_out).resolve()
            if destination.is_relative_to(root):
                raise ValueError('Checks cannot write proposals inside the repository; choose an output in the research sidecar and review it first')
            store(destination,proposal)
        exceptions = exception_report(found,settings,policy_date)
        report = dict(version=1, revisions=revisions, coverage=coverage, exceptions=exceptions,
                      declarations=len(rows), admitted=len(admitted), findings=found, generated_resolution_inputs=generated_inputs,
                      measurements={'rules': dict(Counter(row['rule'] for row in found)),
                        'visibility': dict(Counter(row['visibility'] for row in rows)),
                        'exposure': dict(Counter(row['exposure']['score'] for row in rows)),
                        'components': {component: dict(Counter(row['exposure'][component] for row in rows)) for component in ('V', 'R', 'D', 'C')},
                        'kinds': dict(Counter(row['kind'] for row in rows)), **policy_measurements,
                        'history': dict(Counter('eligible' if row['history'].get('eligible') else 'unknown' if row['history'].get('override_request') else 'young' for row in rows)),
                        'baseline': dict(Counter(row['baseline_status'] for row in found))},
                      not_yet_measured=['test-label semantics'], stage='suggest' if not settings.config.get('stages') else 'configured', baseline_proposal=proposal)
        if args.json:
            print(json.dumps(report, sort_keys=True))
        else:
            for row in found:
                print(finding_text(row))
        for entry in exceptions:
            if entry['expired'] or not entry['matched']:
                statuses = ', '.join(label for label, applies in [('expired',entry['expired']),('unmatched',not entry['matched'])] if applies)
                print(f'naming-check: exception {statuses}: {entry["scope"]}',file=sys.stderr)
        if coverage.get('incomplete'):
            for entry in coverage['incomplete']:
                print(f'naming-check: incomplete coverage: {entry["path"]}: {entry["reason"]}',file=sys.stderr)
            return 2
        return int(args.gate and any(row['severity']=='block' for row in found))
    except Exception as error:
        if args.json:
            print(json.dumps({'version': 1, 'error': str(error), 'coverage': getattr(error,'coverage','incomplete'), 'findings': []}))
        print(f'naming-check: {error}', file=sys.stderr)
        return 2
