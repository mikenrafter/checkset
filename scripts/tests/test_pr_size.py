"""pr-size against a throwaway git repo."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / "pr-size"


class PrSize(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.dir.name)
        self.env = dict(os.environ, XDG_STATE_HOME=str(self.repo / ".state"),
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@t")
        self.git("init", "-q", "-b", "main")
        (self.repo / "a.txt").write_text("x\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def tearDown(self):
        self.dir.cleanup()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True)

    def commit(self, name, lines):
        (self.repo / name).write_text("y\n" * lines)
        self.git("add", ".")
        self.git("commit", "-qm", name)

    def check(self, *extra):
        return subprocess.run(["python3", "-I", str(SCRIPT), "check", "--base", "main~1", *extra],
                              cwd=self.repo, env=self.env, capture_output=True, text=True)

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def change(self, core=0, comments=0, readme=0, tests=0):
        """One commit: core code and comment lines in lib/feature.dart, README lines, test SLOC."""
        self.write("lib/feature.dart", "final a = 1;\n" * core + "// note\n" * comments)
        if readme:
            self.write("README.md", "doc\n" * readme)
        if tests:
            self.write("test/feature_test.dart", "t();\n" * tests)
        self.git("add", ".")
        self.git("commit", "-qm", "change")

    def test_owner_example_passes_with_credits(self):
        # WHY: SB 8 (owner, 2026-12-17): 1,900 core + 400 comments (-200) + 150 README (-100, capped) = 1,600.
        # catches: credits not applied, an uncapped doc credit, or credits taken off tests.
        self.change(core=1900, comments=400, readme=150, tests=900)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("core 1600/2000", result.stdout)
        self.assertIn("tests 900/3500", result.stdout)

    def test_test_cap(self):
        self.change(core=1900, comments=400, readme=150, tests=3600)
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("tests 3600/3500", result.stdout)

    def test_test_ratio(self):
        # catches: a ratio taken against raw core (1,900) instead of credited core, or no ratio at all.
        self.change(core=1900, comments=400, readme=150, tests=700)
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("ratio", result.stdout)

    def test_docs_or_tests_only_have_no_ratio(self):
        self.change(readme=300, tests=50)
        self.assertEqual(self.check().returncode, 0)

    def test_rust_test_module_counts_as_tests(self):
        # WHY: co-located test regions count as tests, not core (SB 8).
        body = "fn a() -> u8 {\n    1\n}\n\n#[cfg(test)]\nmod tests {\n" + "    t();\n" * 297 + "}\n"
        self.write("src/a.rs", body)
        self.git("add", ".")
        self.git("commit", "-qm", "rust")
        result = self.check()
        self.assertIn("core 3/2000", result.stdout)
        self.assertIn("tests 300/3500", result.stdout)

    def test_refactor_only_needs_an_owner_signoff_and_is_logged(self):
        # WHY: SB 8a (owner, 2026-12-17): a refactor-only PR may skip the test ratio, with the owner's
        # signoff recorded where `report` shows it; the caps still apply.
        # catches: waiving the ratio without a signoff, an unlogged waiver, or waiving the caps too.
        self.change(core=40)
        self.assertEqual(self.check().returncode, 1)
        alone = self.check("--refactor-only")
        self.assertEqual(alone.returncode, 2, alone.stdout + alone.stderr)
        self.assertIn("owner", alone.stderr)
        signed = self.check("--refactor-only", "--signoff", "fine, rename only")
        self.assertEqual(signed.returncode, 0, signed.stdout + signed.stderr)
        report = subprocess.run(["python3", "-I", str(SCRIPT), "report"], cwd=self.repo, env=self.env,
                                capture_output=True, text=True).stdout
        self.assertIn("refactor-only", report)
        self.assertIn("fine, rename only", report)
        self.change(core=2100, tests=0)
        self.assertEqual(self.check("--refactor-only", "--signoff", "fine").returncode, 1)

    def test_lockfiles_do_not_count(self):
        # WHY: CLAIM(size-count); a dependency bump must not force a stack.
        # catches: summing every numstat row.
        self.commit("Cargo.lock", 9000)
        self.assertEqual(self.check().returncode, 0)

    def test_over_core_cap_fails_unless_a_stack_plan_is_given(self):
        self.change(core=2001, tests=1100)
        self.assertEqual(self.check().returncode, 1)
        spec = self.repo / "spec.md"
        spec.write_text("# Spec\n\n## Stack\n1. [two-way] x\n")
        self.assertEqual(self.check("--plan", str(spec)).returncode, 0)

    def test_exactly_at_core_cap_passes(self):
        self.change(core=2000, tests=1000)
        self.assertEqual(self.check().returncode, 0)

    def test_fixture_data_and_mutant_patches_do_not_count_but_test_code_does(self):
        # WHY: the owner excludes fixture data and mutant patch data (2026-12-16); test code counts as tests.
        # catches: counting test/support JSON or mutant patches, or dropping test code.
        cases = [("test/support/readings.json", "core 0/2000"), ("test/fixtures/run.csv", "core 0/2000"),
                 ("mutants/fade.patch", "core 0/2000"), ("test/mutants/count.diff", "core 0/2000"),
                 ("test/battery_test.dart", "tests 700/3500"), ("data/observations.json", "core 700/2000"),
                 ("nix/fix-build.patch", "core 700/2000")]
        for path, shown in cases:
            with self.subTest(path=path):
                base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.repo, env=self.env,
                                               text=True).strip()
                self.write(path, "row();\n" * 700)
                self.git("add", ".")
                self.git("commit", "-qm", "fixture boundary")
                try:
                    self.assertIn(shown, self.check().stdout)
                finally:
                    self.git("reset", "--hard", "-q", base)

    def test_translation_catalogs_do_not_count_but_runtime_code_does(self):
        # WHY: the owner excludes catalog churn from the split cap, not UI code.
        # catches: counting ARB rows, excluding all l10n files, or ignoring JSON everywhere.
        cases = [("lib/l10n/app_en.arb", 0), ("locales/fr.json", 0), ("res/values-fr/strings.xml", 0),
                 ("lib/l10n/runtime.dart", 700), ("data/observations.json", 700)]
        for path, counted in cases:
            with self.subTest(path=path):
                base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.repo, env=self.env,
                                               text=True).strip()
                self.write(path, "final t = 1;\n" * 700)
                self.git("add", ".")
                self.git("commit", "-qm", "catalog boundary")
                try:
                    self.assertIn(f"core {counted}/2000", self.check().stdout)
                finally:
                    self.git("reset", "--hard", "-q", base)

if __name__ == "__main__":
    unittest.main()
