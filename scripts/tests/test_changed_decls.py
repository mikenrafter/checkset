"""Changed declaration contracts exercised through the shipped CLI and literal commits."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ChangedDeclarations(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='changed declarations ')
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git('init', '-qb', 'main')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, text, path='sample.py'):
        (self.repo / path).write_text(text)
        self.git('add', '-A')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def changed(self, base, head):
        result = subprocess.run([str(ROOT / 'checkset'), 'changed-decls', '--repo', str(self.repo),
                                 '--base', base, '--head', head, '--json'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_literal_edit_move_add_and_delete(self):
        # why: both revision spans must attribute deletions, moves and body-only edits.
        # catches: looking only at head spans. [patch: scripts/tests/mutations/changed-decls-head-only.patch]
        base = self.commit('class A:\n    def edit(self):\n        old = 1\n        return old\n\n'
                           '    def move(self):\n        return 2\n\n'
                           '    def gone(self):\n        return 3\n\nclass B:\n    pass\n')
        head = self.commit('class A:\n    def edit(self):\n        renamed = 1\n        return renamed\n\n'
                           '    def fresh(self):\n        return 4\n\nclass B:\n'
                           '    def move(self):\n        return 2\n')
        self.assertEqual(self.changed(base, head), [
            {'path': 'sample.py', 'kind': 'class', 'name': 'A', 'added': 4, 'deleted': 7},
            {'path': 'sample.py', 'kind': 'method', 'name': 'A.edit', 'added': 2, 'deleted': 2},
            {'path': 'sample.py', 'kind': 'method', 'name': 'A.fresh', 'added': 2, 'deleted': 0},
            {'path': 'sample.py', 'kind': 'method', 'name': 'A.gone', 'added': 0, 'deleted': 2},
            {'path': 'sample.py', 'kind': 'method', 'name': 'A.move', 'added': 0, 'deleted': 2},
            {'path': 'sample.py', 'kind': 'class', 'name': 'B', 'added': 2, 'deleted': 1},
            {'path': 'sample.py', 'kind': 'method', 'name': 'B.move', 'added': 2, 'deleted': 0},
        ])

    def test_dart_and_hand_parser_route(self):
        # why: Dart and heuristic languages share the same span attribution contract.
        # catches: implementing only Python declarations or counting the whole method as changed.
        for suffix in ('dart', 'java'):
            with self.subTest(suffix=suffix):
                path = f'code.{suffix}'
                base = self.commit('class Reader {\n  int read() {\n    return 1;\n  }\n}\n', path)
                head = self.commit('class Reader {\n  int read() {\n    return 9;\n  }\n}\n', path)
                self.assertEqual(self.changed(base, head), [
                    {'path': path, 'kind': 'class', 'name': 'Reader', 'added': 1, 'deleted': 1},
                    {'path': path, 'kind': 'method', 'name': 'Reader.read', 'added': 1, 'deleted': 1}])

    def test_direct_range_and_committed_blobs(self):
        # why: review ranges can diverge and the working tree can point elsewhere.
        # catches: substituting a merge-base, HEAD, or uncommitted source for the supplied revisions.
        common = self.commit('def common():\n    return 0\n')
        self.git('checkout', '-qb', 'side')
        base = self.commit('def removed():\n    return 1\n')
        self.git('checkout', '-q', common)
        head = self.commit('def added():\n    return 2\n')
        self.git('checkout', '-q', common)
        (self.repo / 'sample.py').write_text('invalid source!')
        self.assertEqual(self.changed(base, head), [
            {'path': 'sample.py', 'kind': 'method', 'name': 'added', 'added': 2, 'deleted': 0},
            {'path': 'sample.py', 'kind': 'method', 'name': 'removed', 'added': 0, 'deleted': 2}])

    def test_deleted_file_and_quoted_path(self):
        # why: file deletions have no head blob and Git quotes unusual pathnames in patches.
        # catches: attempting to read a deleted head blob or parsing quoted patch headers as paths.
        base = self.commit('def gone():\n    return 1\n', 'odd\tname.py')
        (self.repo / 'odd\tname.py').unlink()
        head = self.commit('def kept():\n    return 2\n', 'fresh.py')
        self.assertEqual(self.changed(base, head), [
            {'path': 'fresh.py', 'kind': 'method', 'name': 'kept', 'added': 2, 'deleted': 0},
            {'path': 'odd\tname.py', 'kind': 'method', 'name': 'gone', 'added': 0, 'deleted': 2}])

    def test_single_line_class_qualifies_its_method(self):
        # why: class and method spans can be identical on a compact declaration.
        # catches: dropping the owning class. [patch: scripts/tests/mutations/changed-decls-unqualified.patch]
        base = self.commit('class Reader { int read() { return 1; } }\n', 'compact.java')
        head = self.commit('class Reader { int read() { return 2; } }\n', 'compact.java')
        self.assertEqual(self.changed(base, head), [
            {'path': 'compact.java', 'kind': 'class', 'name': 'Reader', 'added': 1, 'deleted': 1},
            {'path': 'compact.java', 'kind': 'method', 'name': 'Reader.read', 'added': 1, 'deleted': 1}])
