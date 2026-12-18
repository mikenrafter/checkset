"""Committed-source tests for suppression reasons and the count baseline."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import suppressions


class Suppressions(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git('init', '-qb', 'main')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '--allow-empty', '-qm', 'base')
        self.git('tag', 'base')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True,
                              text=True, capture_output=True).stdout

    def commit(self, files):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git('add', '-A')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', 'source')

    def scan(self, *args):
        return subprocess.run([str(ROOT / 'checkset'), 'suppressions', '--repo', str(self.repo),
                               *map(str, args)], text=True, capture_output=True)

    def test_diff_reads_only_additions_and_baseline_paths(self):
        # why: diff checks must not pay to decode unchanged or deletion-only files.
        # catches: scanning every tracked source, or dropping unchanged baseline counts.
        self.commit({'unchanged.py': '# noqa: E402\n',
                     'baseline.py': '# noqa: F401\n',
                     'z_deleted.py': 'first = 1\nsecond = 2\n'})
        self.git('tag', 'before')
        self.commit({'added.py': '# noqa: E501\n', 'z_deleted.py': 'first = 1\n'})
        baseline = self.repo / 'baseline.json'
        baseline.write_text('{"baseline.py": 1, "gone.py": 2}\n')
        original = suppressions.source_text
        reads = []

        def read_source(repo, revision, path):
            reads.append(path)
            if path in {'unchanged.py', 'z_deleted.py'}:
                raise AssertionError(f'unchanged source read: {path}')
            return original(repo, revision, path)

        with patch.object(suppressions, 'source_text', side_effect=read_source):
            with patch('sys.stdout'):
                status = suppressions.main(['--repo', str(self.repo), '--base', 'before',
                                            '--baseline', str(baseline)])
        self.assertEqual(status, 1)
        self.assertEqual(reads, ['added.py', 'baseline.py'])

    def test_language_directives_and_inline_reasons(self):
        # why: recognize each requested directive without treating its rule list as a reason.
        # catches: omitting a language or accepting the rule name itself as an explanation.
        cases = {'a.dart': ('// ignore: unused_local_variable', 'unused_local_variable'),
                 'b.dart': ('// ignore_for_file: unused_import', 'unused_import'),
                 'a.py': ('# noqa: E402', 'E402'), 'b.py': ('# type: ignore[attr-defined]', 'attr-defined'),
                 'c.py': ('# pyright: ignore[reportUnknownVariableType]', 'reportUnknownVariableType'),
                 'd.py': ('# pylint: disable=invalid-name', 'invalid-name'),
                 'a.ts': ('// @ts-ignore', '@ts-ignore'), 'b.js': ('// @ts-expect-error', '@ts-expect-error'),
                 'c.ts': ('// eslint-disable-next-line no-console', 'no-console'),
                 'a.rs': ('#[allow(dead_code)]', 'dead_code'),
                 'a.kt': ('@Suppress("UNCHECKED_CAST")', 'UNCHECKED_CAST'),
                 'a.java': ('@SuppressWarnings("unchecked")', 'unchecked'),
                 'a.sh': ('# shellcheck disable=SC2086', 'SC2086')}
        self.commit({name: directive + '\n' for name, (directive, _) in cases.items()})
        result = self.scan('--all')
        expected = ''.join(f'{name}:1: suppression: no reason for {rule}\n'
                           for name, (_, rule) in sorted(cases.items()))
        self.assertEqual((result.returncode, result.stdout), (1, expected))
        self.commit({name: directive + (' # ' if name.endswith(('.py', '.sh')) else ' // ') + 'Required by the legacy API\n'
                     for name, (directive, _) in cases.items()})
        result = self.scan('--all')
        self.assertEqual((result.returncode, result.stdout), (0, ''))

    def test_strings_fixtures_and_previous_line(self):
        # why: literal examples are not directives, and only the immediately preceding comment explains one.
        # catches: matching strings or accepting a distant explanation.
        self.commit({'a.py': 'example = "# noqa: E402"\ntext = """\n# type: ignore\n"""\n# Import order is required by the plugin loader\n# noqa: E402\n\n# noqa: E501\n',
                     'a.ts': 'const example = `\n// @ts-ignore\n`;\n// Vendor typing is incomplete\n// @ts-ignore\n\n// @ts-ignore\n',
                     'a.rs': 'const EXAMPLE: &str = r#"#[allow(dead_code)]"#;\n// Called through FFI\n#[allow(dead_code)]\n',
                     'a.kt': 'val example = """\n@Suppress("unused")\n"""\n',
                     'a.sh': "cat <<'END'\n# shellcheck disable=SC2086\nEND\n",
                     'tests/fixtures/fake.py': '# noqa\n', 'test/testdata/fake.dart': '// ignore: unused_import\n'})
        result = self.scan('--all')
        self.assertEqual((result.returncode, result.stdout),
                         (1, 'a.py:8: suppression: no reason for E501\na.ts:7: suppression: no reason for @ts-ignore\n'))

    def test_rule_lists_and_parenthesized_reason(self):
        # why: multiple rules remain unexplained until actual prose follows or precedes them.
        # catches: interpreting a comma-separated second rule as the reason.
        self.commit({'a.py': '# noqa: E402, F401  (plugin registration needs imports)\n# noqa: E501, F401\n',
                     'a.dart': '// ignore: unused_import, dead_code\n',
                     'a.rs': '#[allow(\n dead_code, unused_imports\n)] // Used by external generators\n'})
        result = self.scan('--all')
        self.assertEqual((result.returncode, result.stdout), (1,
            'a.dart:1: suppression: no reason for unused_import, dead_code\na.py:2: suppression: no reason for E501, F401\n'))

    def test_committed_merge_base_selection(self):
        # why: existing suppressions and uncommitted edits must not enter the added-line gate.
        # catches: scanning the worktree or comparing to the divergent base directly.
        self.commit({'old.py': '# noqa: F401\n'})
        self.git('checkout', '-qb', 'side')
        self.commit({'old.py': '# noqa: E402\n'})
        self.git('checkout', '-q', 'main')
        self.commit({'new.py': '# noqa: E501\n'})
        (self.repo / 'new.py').write_text('# noqa: E501  (a local explanation)\n')
        result = self.scan('--base', 'side')
        self.assertEqual((result.returncode, result.stdout),
                         (1, 'new.py:1: suppression: no reason for E501\n'))

    def test_baseline_never_waives_reason_and_only_shrinks(self):
        # why: a baseline cannot excuse new debt or silently grow during an update.
        # catches: skipping reason checks below baseline or writing larger counts back.
        self.commit({'a.py': '# noqa: E402\n# noqa: F401\n'})
        self.git('tag', 'old')
        baseline = self.repo / 'baseline.json'
        baseline.write_text('{"a.py": 3, "gone.py": 2}\n')
        self.commit({'a.py': '# noqa: E402\n# noqa: F401\n# noqa: E501\n'})
        result = self.scan('--base', 'old', '--baseline', baseline, '--update-baseline')
        self.assertEqual((result.returncode, result.stdout), (1, 'a.py:3: suppression: no reason for E501\n'))
        self.assertEqual(json.loads(baseline.read_text()), {'a.py': 3, 'gone.py': 2})
        self.commit({'a.py': '# noqa: E402\n# noqa: F401\n# noqa: E501  (external format)\n# noqa: E722  (legacy exception API)\n'})
        result = self.scan('--base', 'old', '--baseline', baseline, '--update-baseline')
        self.assertEqual((result.returncode, result.stdout), (0, ''))
        self.assertEqual(json.loads(baseline.read_text()), {'a.py': 3, 'gone.py': 0})

    def test_inline_comments_and_reason_adjacency(self):
        # why: whole-line kinds cannot separate an inline comment from a string on the same line.
        # catches: accepting code with a trailing comment as a preceding reason comment line.
        self.commit({'a.py': 'x = "# noqa: E402"  # noqa: F401\n'
                            'x = 1  # This explains x only\n# noqa: E501\n',
                     'a.ts': 'const x = "// @ts-ignore"; // @ts-ignore\n',
                     'a.rs': "fn f<'a>(x: &'a str) {}\n#[allow(dead_code)]\n"})
        result = self.scan('--all')
        self.assertEqual((result.returncode, result.stdout), (1,
            'a.py:1: suppression: no reason for F401\n'
            'a.py:3: suppression: no reason for E501\n'
            'a.rs:2: suppression: no reason for dead_code\n'
            'a.ts:1: suppression: no reason for @ts-ignore\n'))

    def test_baseline_checks_unchanged_excess_and_explicit_update(self):
        # why: a stale small baseline must gate unexplained existing excess even on an empty diff.
        # catches: applying the baseline only to paths with additions.
        self.commit({'a.py': '# noqa: E402\n# noqa: F401\n'})
        baseline = self.repo / 'baseline.json'
        baseline.write_text('{"a.py": 1}\n')
        result = self.scan('--base', 'HEAD', '--baseline', baseline)
        self.assertEqual((result.returncode, result.stdout), (1,
            'a.py:1: suppression: count 2 exceeds baseline 1 without reasons\n'))
        self.commit({'a.py': '# noqa: E402\n# noqa: F401  (plugin registration)\n'})
        result = self.scan('--base', 'HEAD', '--baseline', baseline)
        self.assertEqual((result.returncode, result.stdout, baseline.read_text()),
                         (0, '', '{"a.py": 1}\n'))

    def test_rust_namespaced_rules_and_native_reason(self):
        # why: Rust lint paths use :: and allow attributes have a built-in reason argument.
        # catches: splitting a namespaced rule or rejecting Rust's native reason syntax.
        self.commit({'a.rs': '#[allow(clippy::cast_possible_truncation)]\n'
                             '#[allow(dead_code, reason = "Exported to external tooling")]\n'})
        result = self.scan('--all')
        self.assertEqual((result.returncode, result.stdout), (1,
            'a.rs:1: suppression: no reason for clippy::cast_possible_truncation\n'))

    def test_dart_directives_are_case_sensitive_and_type_lint_is_a_rule(self):
        # why: uppercase SQL IGNORE prose is not a Dart ignore directive; type=lint is a rule selector.
        # catches: case-insensitive Dart matching or interpreting =lint as an explanation.
        self.commit({'a.dart': '// IGNORE: a refreshed row should win\n'
                               '// ignore_for_file: type=lint\n'})
        result = self.scan('--all')
        self.assertEqual((result.returncode, result.stdout), (0, ''))
        self.commit({'a.dart': '// IGNORE: a refreshed row should win\n\n'
                               '// ignore_for_file: type=lint\n'})
        result = self.scan('--all')
        self.assertEqual((result.returncode, result.stdout), (1,
            'a.dart:3: suppression: no reason for type=lint\n'))

    def test_nested_block_comments_are_not_code(self):
        # why: Rust, Kotlin and Dart permit nested comments whose inner close does not end the outer comment.
        # catches: ending a nested block early and treating its examples as real directives.
        self.commit({'a.dart': '/* /* */\n// ignore: dead_code\n*/\n// ignore: unused_import\n',
                     'a.kt': '/* /* */\n@Suppress("unused")\n*/\n@Suppress("UNCHECKED_CAST")\n',
                     'a.rs': '/* /* */\n#[allow(dead_code)]\n*/\n#[allow(unused_imports)]\n'})
        result = self.scan('--all')
        self.assertEqual((result.returncode, result.stdout), (1,
            'a.dart:4: suppression: no reason for unused_import\n'
            'a.kt:4: suppression: no reason for UNCHECKED_CAST\n'
            'a.rs:4: suppression: no reason for unused_imports\n'))

    def test_bad_baseline_and_bad_revision_are_tool_errors(self):
        # why: malformed state must not turn into a clean result or overwrite the baseline.
        # catches: accepting bool, negative or non-integer baseline counts.
        baseline = self.repo / 'baseline.json'
        for text in ('[]', '{"a.py": true}', '{"a.py": -1}', '{"a.py": "2"}'):
            baseline.write_text(text)
            result = self.scan('--all', '--baseline', baseline)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertEqual(baseline.read_text(), text)
        self.assertEqual(self.scan('--base', 'missing').returncode, 2)
        self.assertEqual(self.scan('--all', '--update-baseline').returncode, 2)


if __name__ == '__main__':
    unittest.main()
