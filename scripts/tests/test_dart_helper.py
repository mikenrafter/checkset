"""Writable helper provisioning without a Dart SDK."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from naming_check.adapters import analyze
from naming_check.history import parse_historical


class DartHelper(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.package = self.root / 'helper'
        self.environment = patch.dict(os.environ, {
            'CHECKSET_DART_HELPER': str(self.package), 'NAMING_DART': 'fake-dart'})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def prepare(self):
        with self.assertRaisesRegex(RuntimeError, 'dart pub get'):
            analyze(self.root, ['example.dart'], 'dart')
        self.assertTrue((self.package / 'pubspec.yaml').is_file())
        config = self.package / '.dart_tool/package_config.json'
        config.parent.mkdir(parents=True)
        config.write_text('{}')
        return config

    def test_missing_helper_is_copied_and_fresh_helper_is_reused(self):
        # why: read-only installs need a writable package without recopying on every invocation.
        # catches: ignoring the override, missing sources, or rewriting a fresh package.
        config = self.prepare()
        bundled = Path(__file__).resolve().parents[1] / 'naming_check/dart'
        for relative in ['pubspec.yaml', 'pubspec.lock', 'bin/analyze.dart', 'bin/history.dart']:
            self.assertEqual((self.package / relative).read_bytes(), (bundled / relative).read_bytes())
        source = self.package / 'bin/analyze.dart'
        os.utime(source, ns=(1000000000, 1000000000))
        response = subprocess.CompletedProcess([], 0, json.dumps({'declarations': [{'name': 'readingCount'}]}), '')
        with patch('naming_check.adapters.subprocess.run', return_value=response) as run:
            self.assertEqual(analyze(self.root, ['example.dart'], 'dart'), [{'name': 'readingCount'}])
        self.assertEqual(source.stat().st_mtime_ns, 1000000000)
        self.assertEqual(config.read_text(), '{}')
        command = run.call_args.args[0]
        self.assertEqual(command[:3], ['fake-dart', '--packages=' + str(config), str(source)])

    def test_stale_sources_are_refreshed_for_analysis_and_history(self):
        # why: upgrading an immutable install must update both Dart entry points.
        # catches: trusting only a saved hash or applying the override only to live analysis.
        config = self.prepare()
        source = self.package / 'bin/analyze.dart'
        source.write_text('stale helper')
        obsolete = self.package / 'bin/obsolete.dart'
        obsolete.write_text('removed upstream')
        response = subprocess.CompletedProcess([], 0, '{"dart:one": []}', '')
        with patch('naming_check.history.subprocess.run', return_value=response) as run:
            self.assertEqual(parse_historical({'dart:one': 'void main() {}'}), {'dart:one': []})
        bundled = Path(__file__).resolve().parents[1] / 'naming_check/dart'
        self.assertEqual(source.read_bytes(), (bundled / 'bin/analyze.dart').read_bytes())
        self.assertFalse(obsolete.exists())
        self.assertEqual(run.call_args.args[0][:3], [
            'fake-dart', '--packages=' + str(config), str(self.package / 'bin/history.dart')])


    def test_dependency_update_requires_pub_get_and_copies_writable_sources(self):
        # why: package configuration from the old pubspec cannot resolve upgraded dependencies.
        # catches: hashing only bin sources or retaining config after a dependency update.
        bundled = self.root / 'bundled'
        original = Path(__file__).resolve().parents[1] / 'naming_check/dart'
        shutil.copytree(original, bundled)
        with patch('naming_check.dart_helper.BUNDLED_PACKAGE', bundled):
            config = self.prepare()
            (bundled / 'pubspec.yaml').write_text('name: upgraded_helper\n')
            (bundled / 'bin/analyze.dart').write_text('upgraded analyzer')
            for source in bundled.rglob('*'):
                if source.is_file():
                    source.chmod(0o444)
            with self.assertRaisesRegex(RuntimeError, 'dart pub get'):
                analyze(self.root, ['example.dart'], 'dart')
            self.assertEqual((self.package / 'pubspec.yaml').read_text(), 'name: upgraded_helper\n')
            script = self.package / 'bin/analyze.dart'
            self.assertEqual(script.read_text(), 'upgraded analyzer')
            self.assertNotEqual(script.stat().st_mode & 0o200, 0)
            self.assertFalse(config.exists())


if __name__ == '__main__':
    unittest.main()
