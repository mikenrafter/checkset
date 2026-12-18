"""Selection and failure contracts from the extraction review."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from parser_support import parser_warning

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import git_input
from naming_check import cli as naming

ROOT = Path(__file__).resolve().parents[2]
loader = importlib.machinery.SourceFileLoader('phase_review', str(ROOT / 'scripts/phase-name-scan'))
spec = importlib.util.spec_from_loader(loader.name, loader)
phase = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = phase
loader.exec_module(phase)


class ReviewFixes(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.git('init', '-qb', 'main')
        self.commit()
        self.git('tag', 'base')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], capture_output=True,
                              text=True, check=True).stdout.strip()

    def commit(self):
        self.git('add', '-A')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '--allow-empty', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def run_check(self, check, *args):
        return subprocess.run([sys.executable, '-I', str(ROOT / 'checkset'), check, *args],
                              cwd=self.repo, capture_output=True, text=True)

    def divergent(self):
        (self.repo / 'keep.py').write_text('# spec gate existing\nsaved_count = 1\n')
        ancestor = self.commit()
        self.git('checkout', '-qb', 'side')
        (self.repo / 'keep.py').unlink()
        self.commit()
        self.git('checkout', '-qb', 'feature', ancestor)
        (self.repo / 'a.py').write_text('# nit cull cleanup\nnew_count = 2\n')
        head = self.commit()
        return ancestor, head

    def test_pr_size_uses_common_ancestor(self):
        # why: deletion on the base branch must not count as additions on the feature.
        # catches: pr-size compares directly to a divergent base instead of its merge-base.
        self.divergent()
        result = self.run_check('pr-size', 'check', '--base', 'side')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            'core 1/2000 = code 1 - comments 0 - in-body blanks 0 - public docstrings 0 - docs 0 (source floored at 0) + other 0, tests 0/3500\n'
            'ratio: test SLOC 0 is under 0.5 x credited core 1\nverdict: ratio\n', parser_warning('python')))

    def test_phase_selects_explicit_head_and_ancestor(self):
        # why: HEAD can be on a different branch from the requested scan.
        # catches: either phase or shared merge-base ignores --head.
        ancestor, head = self.divergent()
        self.git('checkout', 'side')
        result = self.run_check('phase-name-scan', '--base', 'side', '--head', 'feature')
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (1, 'a.py:1: nit cull (process) # nit cull cleanup\n', ''))
        self.assertEqual(git_input.merge_base(self.repo, 'side', 'feature'), ancestor)
        self.assertEqual(self.git('rev-parse', 'feature'), head)

    def test_naming_uses_common_ancestor(self):
        # why: admission and history must start at the common ancestor.
        # catches: naming uses rev-parse(base) instead of merge-base(base, HEAD).
        ancestor, head = self.divergent()
        output = io.StringIO()
        # Resolver boundary only: Git selection and admission still use the real repository.
        with patch.object(naming, 'inventory', return_value=([], {'python': 1}, [])), \
                contextlib.redirect_stdout(output):
            code = naming.main(['--repo', str(self.repo), '--base', 'side', '--json',
                                '--cache-dir', str(self.repo / 'cache')])
        self.assertEqual(code, 0)
        self.assertEqual({key: json.loads(output.getvalue())['revisions'][key]
                          for key in ('base', 'head')}, {'base': ancestor, 'head': head})

    def test_orphan_errors_preserve_each_command_style(self):
        # why: Git can fail without stderr when branches have no common ancestor.
        # catches: command prefix/fallback removal and phase/naming style substitutions.
        self.git('checkout', '--orphan', 'lonely')
        (self.repo / 'orphan.txt').write_text('unrelated root\n')
        self.commit()
        self.git('checkout', 'main')
        cases = [('pr-size', ('check', '--base', 'lonely'),
                  'pr-size: git merge-base lonely HEAD failed\n'),
                 ('phase-name-scan', ('--base', 'lonely'),
                  'phase-name-scan: git merge-base lonely HEAD failed: \n'),
                 ('naming-check', ('--base', 'lonely'), 'naming-check: \n')]
        for check, args, expected in cases:
            with self.subTest(check=check):
                result = self.run_check(check, *args)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (2, '', expected))
        with self.assertRaisesRegex(RuntimeError, '^git merge-base lonely HEAD failed: $'):
            phase._git(self.repo, 'merge-base', 'lonely', 'HEAD')
        with self.assertRaisesRegex(ValueError, 'Unknown Git error style: typo'):
            git_input.git(self.repo, 'status', error_style='typo')

    def test_naming_runner_errors_use_stderr_only(self):
        # why: pre-selection Git failures share naming's stderr-only format.
        # catches: naming's binary runner switches to command style or decodes stderr strictly.
        missing = 'caf\udcff'
        with self.assertRaisesRegex(RuntimeError, '^fatal: invalid object name .caf�.\\.$'):
            naming.git(self.repo, 'show', missing + ':a.py')

    def test_invalid_base_bytes_preserve_git_diagnostic(self):
        # why: a byte-valued invalid ref is a Git error, not a Python decoding error.
        # catches: strict decoding of merge-base stderr in naming-check.
        result = self.run_check('naming-check', '--base', 'caf\udcff')
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, '', 'naming-check: fatal: Not a valid object name caf�\n'))

    def test_non_utf8_files_are_skipped_with_warning(self):
        # why: encoded sources must not crash or silently count as valid UTF-8.
        # catches: strict diff/blob decoding in pr-size, core-lines and comment-density.
        (self.repo / 'latin.py').write_bytes(b'# caf\xe9\nbad_count = 1\n')
        (self.repo / 'valid.py').write_text('good_count = 2\n')
        self.commit()
        warning = 'warning: skipping non-UTF-8 file HEAD:latin.py\n'
        for check, args, status in [('pr-size', ('check', '--base', 'base'), 1),
                                    ('core-lines', ('--base', 'base'), 0),
                                    ('comment-density', ('--base', 'base'), 0)]:
            with self.subTest(check=check):
                result = self.run_check(check, *args)
                self.assertEqual((result.returncode, result.stderr), (status, warning + parser_warning('python')))
                if check == 'core-lines':
                    self.assertEqual(json.loads(result.stdout)['total']['code'], 1)
                    self.assertEqual(set(json.loads(result.stdout)['paths']), {'valid.py'})
        result = self.run_check('phase-name-scan', '--base', 'base')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))

    def test_phase_tolerates_non_utf8_comment(self):
        # why: replacement decoding must still scan the comment around invalid bytes.
        # catches: phase's text runner switches back to strict decoding.
        (self.repo / 'latin.py').write_bytes(b'# nit cull caf\xe9\n')
        self.commit()
        result = self.run_check('phase-name-scan', '--base', 'base')
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (1, 'latin.py:1: nit cull (process) # nit cull caf�\n', ''))

    def test_partial_mstack_keeps_explicit_lexicon_and_bundled_skills(self):
        # why: a lexicon-only source tree must retain both its rituals and bundled skill terms.
        # catches: snapshot gate uses and, or snapshot overrides an explicit lexicon.
        source = self.repo / 'source'
        (source / 'docs').mkdir(parents=True)
        (source / 'docs/lexicon.md').write_text('## Rituals\n\n**Wobble check.** A ritual.\n')
        (self.repo / 'a.py').write_text('# wobble check\n# spec gate\n')
        self.commit()
        result = self.run_check('phase-name-scan', '--base', 'base', '--mstack', str(source))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            'a.py:1: wobble check (process) # wobble check\na.py:2: spec gate (process) # spec gate\n', ''))
        words = phase.build_word_lists(skill_dir=phase.SKILL_DIR, mstack_root=source)
        self.assertIn('wobble check', words.process_standalone)
        self.assertIn('spec gate', words.process_standalone)
        self.assertIn('implementation-check', words.review_ledger_verbs)

    def test_partial_mstack_keeps_explicit_skills_and_bundled_lexicon(self):
        # why: explicitly supplied skills must survive fallback of the lexicon source.
        # catches: snapshot overrides an explicit skill directory.
        skills = self.repo / 'skills/build-loop'
        (skills / 'scripts').mkdir(parents=True)
        (skills / 'scripts/review-ledger').write_text("sub.add_parser('mega-audit')\n")
        words = phase.build_word_lists(skill_dir=skills, mstack_root=phase.MSTACK_ROOT)
        self.assertIn('mega-audit', words.review_ledger_verbs)
        self.assertIn('practice digest', words.process_standalone)

    def test_bundled_vocabulary_matches_supplied_mstack(self):
        # why: an explicit integration tree must detect vocabulary snapshot drift.
        # catches: bundled terms lag behind live mstack derivation.
        tree = os.environ.get('CHECKSET_MSTACK')
        if not tree:
            self.skipTest('set CHECKSET_MSTACK to an mstack tree for live vocabulary parity')
        source = Path(tree).resolve()
        self.assertEqual(json.loads((ROOT / 'scripts/phase_vocabulary.json').read_text()),
                         phase.vocabulary_sources(source))

    def test_short_help_matches_long_help(self):
        # why: standard help aliases must share a successful exit and the same report.
        # catches: umbrella treats -h as an unknown check.
        short = subprocess.run([sys.executable, '-I', str(ROOT / 'checkset'), '-h'], capture_output=True)
        long = subprocess.run([sys.executable, '-I', str(ROOT / 'checkset'), '--help'], capture_output=True)
        self.assertEqual((short.returncode, short.stdout, short.stderr), (0, long.stdout, long.stderr))
