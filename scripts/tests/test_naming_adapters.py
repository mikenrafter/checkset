"""Resolved-adapter contracts and committed-diff admission."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from naming_check.adapters import analyze
from naming_check.cli import diagnostics, measure


class AdapterContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, source):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)

    # why: same-spelled parameters must not acquire one another's resolved uses.
    # catches: name-text matching in place of reference resolution.
    @unittest.skipUnless(os.environ.get('NAMING_PYRIGHT') or os.environ.get('NAMING_REQUIRE_LIVE'), 'set NAMING_PYRIGHT for live Pyright contract')
    def test_python_references_preserve_shadowed_identity(self):
        self.write('tools/a.py', 'def load_records(value):\n    if value:\n        return value\n    return None\n\ndef other(value):\n    return value\n')
        self.write('tools/a.py', (self.root / 'tools/a.py').read_text() + '\ndef read_failure():\n    try:\n        raise ValueError()\n    except ValueError as failure_info:\n        return str(failure_info)\n\ndef capture_reading(captured):\n    return lambda: captured\n\ncounter = 0\ndef bump_counter():\n    global counter\n    counter += 1\n\ndef collect_counts():\n    aggregate = 0\n    def append_count():\n        nonlocal aggregate\n        aggregate += 1\n    append_count()\n    return aggregate\n')
        self.write('tools/b.py', 'from a import load_records\n\nload_records(3)\n\nclass Readings:\n    def __init__(self):\n        pass\n    @property\n    def sample_count(self):\n        return 3\n    @sample_count.setter\n    def sample_count(self, replacement):\n        if replacement < 0:\n            raise ValueError()\n        self._count = replacement\n')
        rows = analyze(self.root, ['tools/a.py', 'tools/b.py'], 'python')
        parameters = [row for row in rows if row['name'] == 'value']
        self.assertEqual(len(parameters), 2)
        self.assertEqual([len(row['references']) for row in parameters], [2, 1])
        self.assertEqual([row['visibility'] for row in parameters], ['local', 'local'])
        self.assertEqual(measure(parameters[0]), (1, 0))
        function = next(row for row in rows if row['name'] == 'load_records')
        self.assertEqual(function['complexity'], 2)
        self.assertIn('failure_info', {row['name'] for row in rows})
        caught = next(row for row in rows if row['name'] == 'failure_info')
        self.assertEqual(caught['visibility'], 'local')
        self.assertEqual(len(caught['references']), 1)
        capture = next(row for row in rows if row['name'] == 'captured')
        self.assertEqual(measure(capture)[0], 2)
        self.assertEqual(parameters[0]['enclosing_complexity'], 2)
        counters = [row for row in rows if row['name'] == 'counter']
        aggregates = [row for row in rows if row['name'] == 'aggregate']
        self.assertEqual(len(counters), 1)
        self.assertEqual(counters[0]['scope'], '')
        self.assertEqual(len(aggregates), 1)
        self.assertEqual(aggregates[0]['scope'], 'collect_counts')
        self.assertEqual(measure(aggregates[0])[0], 2)
        self.assertEqual({ref['path'] for ref in function['references']}, {'tools/b.py'})
        self.assertEqual(next(row for row in rows if row['name'] == 'sample_count')['kind'], 'getter')
        self.assertEqual(sorted(row['enclosing_complexity'] for row in rows if row['name'] == 'self'), [1, 1, 2])
        self.assertEqual(next(row for row in rows if row['name'] == '__init__')['visibility'], 'public')

    # why: real-name fixtures require resolved fields, locals and constituent names.
    # catches: documentSymbol-only inventories silently omitting locals/parameters.
    @unittest.skipUnless(os.environ.get('NAMING_DART') or os.environ.get('NAMING_REQUIRE_LIVE'), 'set NAMING_DART and run adapter dart pub get for live contract')
    def test_dart_declarations_and_references_include_locals(self):
        self.write('pubspec.yaml', 'name: naming_fixture\nenvironment:\n  sdk: ">=3.9.0 <4.0.0"\n')
        self.write('lib/a.dart', 'class TodayData {\n  int sampleCount = 0;\n  int readCount(int increment) {\n    final nextCount = sampleCount + increment;\n    return nextCount;\n  }\n}\nclass CoachData {}\nclass StressData {}\nclass UpdateInfo {}\nclass BannerInfo {}\nclass _OpenStrapAppState {}\nclass _Gate {}\nclass _Loading {}\nclass Gate {}\nint readConditional(bool ready) { if (ready) return 1; return 0; }\nclass GenericRecord<RecordId> { final RecordId identifier; GenericRecord(this.identifier); }\n')
        self.write('lib/a.dart', (self.root / 'lib/a.dart').read_text() + "\nextension type RowBatch<T extends Map<String, Object?>>._(List<T> _rows) implements Iterable<T> { factory RowBatch.wrap(List<T> rows) { return RowBatch._(List<T>.unmodifiable(rows)); } }\nint sharedCount = 0;\nvoid acceptReading({required int externalCount}) {}\nString readFailure() { try { throw StateError('x'); } catch (failureInfo) { return failureInfo.toString(); } }\n")
        self.write('lib/b.dart', "export 'a.dart' show TodayData, sharedCount;\nimport 'a.dart';\nTodayData createToday() { final record = GenericRecord<int>(sharedCount); acceptReading(externalCount: record.identifier); return TodayData(); }\n")
        rows = analyze(self.root, ['lib/a.dart', 'lib/b.dart'], 'dart')
        names = {row['name']: row for row in rows}
        evidence = json.loads((SCRIPTS / 'tests/fixtures/naming/real-names.json').read_text())
        fixture_names = {entry['name'] for entry in evidence}
        self.assertEqual(fixture_names, {'TodayData', 'CoachData', 'StressData', 'UpdateInfo', 'BannerInfo', '_OpenStrapAppState', '_Gate', '_Loading'})
        self.assertTrue(fixture_names <= names.keys())
        self.assertEqual(names['nextCount']['visibility'], 'local')
        self.assertEqual(len(names['nextCount']['references']), 1)
        self.assertEqual(names['increment']['visibility'], 'local')
        self.assertEqual(names['increment']['enclosing_complexity'], 1)
        self.assertEqual(names['RecordId']['visibility'], 'local')
        representation = next(row for row in rows if row['name'] == '_rows' and row['kind'] == 'field')
        self.assertEqual(representation['scope'], 'RowBatch')
        self.assertEqual(representation['visibility'], 'library')
        self.assertEqual(names['TodayData']['visibility'], 'exported')
        self.assertEqual(names['sharedCount']['visibility'], 'exported')
        self.assertEqual(names['CoachData']['visibility'], 'public')
        self.assertEqual(names['_Gate']['visibility'], 'library')
        self.assertEqual(names['Gate']['visibility'], 'public')
        self.assertEqual(names['readConditional']['complexity'], 2)
        self.assertIn('failureInfo', names)
        self.assertEqual(names['failureInfo']['visibility'], 'local')
        self.assertEqual(len(names['failureInfo']['references']), 1)
        self.assertEqual(len([ref for ref in names['TodayData']['references'] if ref['path'] == 'lib/b.dart']), 3)
        field = next(row for row in rows if row['name'] == 'identifier' and row['kind'] == 'field')
        self.assertTrue(any(ref['path'] == 'lib/b.dart' for ref in field['references']))
        self.assertTrue(any(ref['path'] == 'lib/b.dart' for ref in names['externalCount']['references']))
        found = diagnostics(rows, {row['path'] + '::' + row['qualified'] for row in rows})
        vague_names = {row['name'] for row in found if row['rule'] == 'R9'}
        self.assertTrue({'TodayData', 'CoachData', 'StressData', 'UpdateInfo', 'BannerInfo'} <= vague_names)
        self.assertNotIn('_Gate', vague_names)
        self.assertEqual(len(names['_OpenStrapAppState']['concepts']['literal']), 1)
        self.assertEqual(len(names['_OpenStrapAppState']['concepts']['admission']), 4)

    # why: a missing server is tool failure even with syntactically valid input.
    # catches: falling back to unresolved AST reference matching.
    def test_missing_python_resolver_refuses_analysis(self):
        self.write('a.py', 'value = 1\n')
        prior = os.environ.get('NAMING_PYRIGHT')
        os.environ['NAMING_PYRIGHT'] = '/nonexistent/naming-server'
        try:
            with self.assertRaises(RuntimeError):
                analyze(self.root, ['a.py'], 'python')
        finally:
            if prior is None:
                del os.environ['NAMING_PYRIGHT']
            else:
                os.environ['NAMING_PYRIGHT'] = prior

    # why: body changes cannot force legacy renames; declaration renames are admitted.
    # catches: treating all touched method spans as admitted naming declarations.
    @unittest.skipUnless(os.environ.get('NAMING_PYRIGHT') or os.environ.get('NAMING_REQUIRE_LIVE'), 'set NAMING_PYRIGHT for live CLI contract')
    def test_cli_body_only_and_renamed_declaration_ratchet(self):
        def git(*args):
            subprocess.run(['git', '-C', str(self.root), *args], check=True, capture_output=True)
        git('init', '-q', '-b', 'main')
        git('config', 'user.name', 'Fixture'); git('config', 'user.email', 'fixture@example.invalid')
        self.write('a.py', 'def load_data():\n    return 1\n')
        git('add', 'a.py'); git('commit', '-qm', 'fixture base'); git('tag', 'base')
        self.write('a.py', 'def load_data():\n    return 2\n')
        git('add', 'a.py'); git('commit', '-qm', 'body only')
        command = [sys.executable, '-I', str(SCRIPTS / 'naming-check'), '--repo', str(self.root), '--base', 'base', '--json']
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['findings'], [])
        self.write('a.py', 'def load_info():\n    return 2\n')
        git('add', 'a.py'); git('commit', '-qm', 'rename declaration')
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        found = json.loads(result.stdout)['findings']
        self.assertTrue(any(row['rule'] == 'R9' and row['name'] == 'load_info' for row in found))
        self.assertEqual({row['severity'] for row in found}, {'suggest'})
        self.write('a.py', 'def load_stuff():\n    return 2\n')
        working = subprocess.run([*command, '--working-tree'], capture_output=True, text=True)
        self.assertEqual(working.returncode, 0, working.stderr)
        self.assertTrue(any(row['name'] == 'load_stuff' for row in json.loads(working.stdout)['findings']))
        self.write('generated.py', 'generated_count = 7\n')
        supplemental = subprocess.run([*command, '--generated', 'generated.py'], capture_output=True, text=True)
        self.assertEqual(supplemental.returncode, 0, supplemental.stderr)
        self.assertEqual(json.loads(supplemental.stdout)['generated_resolution_inputs'],
                         [{'path': 'generated.py', 'sha256': hashlib.sha256(b'generated_count = 7\n').hexdigest()}])

    # why: resolved anonymous bindings retain policy scope across comment and occurrence shifts.
    # catches: adapter-only positional keys leaking into fingerprints and ambiguous admission errors.
    @unittest.skipUnless(os.environ.get('NAMING_PYRIGHT') or os.environ.get('NAMING_REQUIRE_LIVE'), 'set NAMING_PYRIGHT for live stability contract')
    def test_python_anonymous_identity_and_ambiguous_admission(self):
        from unittest.mock import patch
        from naming_check.cli import admitted_declarations
        from naming_check.state import fingerprint
        source='def collect():\n    first = [data for data in range(1)]\n    callback = lambda data: data\n    return first, callback\n'
        self.write('a.py',source)
        before=analyze(self.root,['a.py'],'python')
        self.write('a.py','# inserted comment\n'+source.replace('range(1)','range(2)').replace('    return first, callback','    second = [data for data in range(3)]\n    other = lambda data: data\n    return first, callback'))
        after=analyze(self.root,['a.py'],'python')
        with patch('naming_check.cli.git',return_value=b'@@ -1,4 +1,7 @@\n'):
            admitted=admitted_declarations(self.root,'base','head',after,before,False)
        self.assertTrue(admitted)
        repeated=[r for r in after if r['name']=='data']
        self.assertEqual({r.get('admission') for r in repeated},{'ambiguous'})
        self.assertEqual({fingerprint(dict(r,rule='R9')) for r in before if r['name']=='data'},
                         {fingerprint(dict(r,rule='R9')) for r in repeated})

    # why: Dart callback offsets and repeated block locals cannot become policy identities.
    # catches: comment-sensitive callbacks and duplicate-local crashes in live Dart output.
    @unittest.skipUnless(os.environ.get('NAMING_DART') or os.environ.get('NAMING_REQUIRE_LIVE'), 'set NAMING_DART for live stability contract')
    def test_dart_callback_identity_and_ambiguous_admission(self):
        from unittest.mock import patch
        from naming_check.cli import admitted_declarations
        from naming_check.state import fingerprint
        self.write('pubspec.yaml','name: naming_fixture\nenvironment:\n  sdk: ">=3.9.0 <4.0.0"\n')
        source='void collect() {\n  if (true) { final data = 1; print(data); }\n  [1].map((data) => data + 1).toList();\n}\n'
        self.write('a.dart',source)
        before=analyze(self.root,['a.dart'],'dart')
        self.write('a.dart','// inserted comment\n'+source.replace('data = 1','data = 2').replace('\n}', '\n  if (false) { final data = 3; print(data); }\n  [2].map((data) => data + 2).toList();\n}'))
        after=analyze(self.root,['a.dart'],'dart')
        with patch('naming_check.cli.git',return_value=b'@@ -1,4 +1,7 @@\n'):
            admitted=admitted_declarations(self.root,'base','head',after,before,False)
        self.assertTrue(admitted)
        repeated=[r for r in after if r['name']=='data']
        self.assertEqual({r.get('admission') for r in repeated},{'ambiguous'})
        self.assertEqual({fingerprint(dict(r,rule='R9')) for r in before if r['name']=='data'},
                         {fingerprint(dict(r,rule='R9')) for r in repeated})

class DuplicateAdmissionContract(unittest.TestCase):
    # why: adding a shadowed local must report its new occurrence, not an older sibling.
    # catches: assigning admission solely by declaration-name occurrence ordinal.
    @unittest.skipUnless(os.environ.get('NAMING_DART') or os.environ.get('NAMING_REQUIRE_LIVE'), 'set NAMING_DART for live Dart admission contract')
    def test_shadowed_local_admission_uses_added_declaration_line(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            def git(*args):
                subprocess.run(['git', '-C', temporary, *args], check=True, capture_output=True)
            git('init', '-q', '-b', 'main')
            git('config', 'user.name', 'Fixture'); git('config', 'user.email', 'fixture@example.invalid')
            (root / 'pubspec.yaml').write_text('name: naming_fixture\nenvironment:\n  sdk: ">=3.9.0 <4.0.0"\n')
            source = 'void loadRecords() {\n  if (true) { final data = 1; print(data); }\n  if (false) { final data = 2; print(data); }\n}\n'
            (root / 'a.dart').write_text(source)
            git('add', 'a.dart', 'pubspec.yaml'); git('commit', '-qm', 'base'); git('tag', 'base')
            (root / 'a.dart').write_text(source.replace('void loadRecords() {\n', 'void loadRecords() {\n  if (true) { final data = 3; print(data); }\n'))
            git('add', 'a.dart'); git('commit', '-qm', 'new shadowed local')
            result = subprocess.run([sys.executable, '-I', str(SCRIPTS / 'naming-check'), '--repo', temporary,
                                     '--base', 'base', '--json'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            findings = [row for row in json.loads(result.stdout)['findings'] if row['rule'] == 'R9']
            self.assertEqual([(row['name'], row['line']) for row in findings], [('data', 2)])
