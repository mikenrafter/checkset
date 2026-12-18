"""comment-density: readability errors for touched methods and classes.

Methods below 100 allow up to min(ceil(30%), 10); longer methods need 1-10 per 100.
Classes of 300+ lines need 10-30
per 1000 class-level comment lines. Ceilings apply at every size. Tests are exempt; only methods and
classes the diff touches are checked. Run: python3 -I -m unittest discover -s scripts/tests
"""
import subprocess
import tempfile
import unittest
from parser_support import parser_warning
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "comment-density"


def method(name, lines, comments=0, doc=0):
    """A Dart method `lines` long (header and closing brace included) with comment lines inside."""
    body = ["  // why\n"] * comments + ["  x();\n"] * (lines - 2 - comments)
    return "/// doc\n" * doc + f"void {name}() {{\n" + "".join(body) + "}\n"


def klass(lines, comments):
    body = ["  // why\n"] * comments + ["  int a = 1;\n"] * (lines - 2 - comments)
    return "class A {\n" + "".join(body) + "}\n"


class CommentDensity(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.repo = Path(d.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.git("config", "gc.auto", "0")
        self.git("config", "maintenance.auto", "false")
        self.write("README.md", "x\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                              text=True).stdout

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def run_on(self, files):
        for path, text in files.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "change")
        return subprocess.run(["python3", "-I", str(SCRIPT), "--base", "main~1"], cwd=self.repo,
                              capture_output=True, text=True)

    def test_long_method_without_comments_is_a_readability_error(self):
        # catches: no floor for methods at the 100-line boundary.
        result = self.run_on({"lib/a.dart": method("load", 100)})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("lib/a.dart:1:", result.stdout)
        self.assertIn("readability", result.stdout)
        self.assertIn("load", result.stdout)

    def test_long_method_with_one_comment_passes(self):
        result = self.run_on({"lib/a.dart": method("load", 100, comments=1)})
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_doc_comment_above_the_method_counts(self):
        result = self.run_on({"lib/a.dart": method("load", 60, doc=1)})
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_ceiling_applies_to_short_methods(self):
        # why: ceil(30% of 20) permits six comment lines.
        self.assertEqual(self.run_on({"lib/a.dart": method("f", 20, comments=6)}).returncode, 0)
        result = self.run_on({"lib/a.dart": method("f", 20, comments=7)})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("at most 6", result.stdout)

    def test_untouched_methods_are_not_checked(self):
        # why: ratchet: only methods and classes the diff touches.
        self.write("lib/a.dart", method("old", 60))
        self.git("add", "-A")
        self.git("commit", "-qm", "old code")
        self.git("tag", "base2")
        self.write("lib/a.dart", method("old", 60) + method("fresh", 10))
        self.git("commit", "-qam", "add fresh")
        result = subprocess.run(["python3", "-I", str(SCRIPT), "--base", "base2"], cwd=self.repo,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_deleting_comments_touches_the_method(self):
        # catches: a deletion-only change skipping the check because no line was added.
        self.write("lib/a.dart", method("load", 101, comments=1))
        self.git("add", "-A")
        self.git("commit", "-qm", "commented")
        self.git("tag", "base3")
        self.write("lib/a.dart", method("load", 100))
        self.git("commit", "-qam", "drop the comment")
        result = subprocess.run(["python3", "-I", str(SCRIPT), "--base", "base3"], cwd=self.repo,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("load", result.stdout)

    def test_deleted_files_are_skipped_without_hiding_surviving_findings(self):
        # why: whole-file deletions have no HEAD content, but surviving touched methods still need checks.
        # catches: anchoring a deleted file and trying git show HEAD:lib/gone.dart, or skipping the range.
        self.write("lib/gone.dart", method("gone", 60))
        self.git("add", "-A")
        self.git("commit", "-qm", "file to delete")
        self.git("tag", "before-delete")
        (self.repo / "lib/gone.dart").unlink()
        self.git("commit", "-qam", "delete whole file")
        result = subprocess.run(["python3", "-I", str(SCRIPT), "--base", "before-delete"],
                                cwd=self.repo, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.write("lib/kept.dart", method("kept", 100))
        self.git("add", "-A")
        self.git("commit", "-qm", "add uncommented method")
        result = subprocess.run(["python3", "-I", str(SCRIPT), "--base", "before-delete"],
                                cwd=self.repo, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (1, "lib/kept.dart:1: readability: method kept (100 lines) has 0 comment lines; "
                          "needs at least 1\n", parser_warning("dart")))

    def test_size_warning_does_not_fail_cli(self):
        # why: warnings must be useful without turning the advisory size policy into a gate.
        # catches: returning one for any finding instead of only density errors
        result = self.run_on({"lib/a.dart": method("load", 201, comments=2)})
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout,
                         "lib/a.dart:1: advisory: method load (201 lines) exceeds 200 lines\n")

    def test_tests_are_exempt(self):
        result = self.run_on({"test/a_test.dart": method("load", 60, comments=30)})
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_class_floor_and_ceiling(self):
        # why: classes of 300+ lines need 10-30 class-level comment lines per 1000 (3-9 at 320, ceil).
        for comments, code in ((2, 1), (3, 0), (10, 0), (11, 1)):
            with self.subTest(comments=comments):
                result = self.run_on({"lib/k.dart": klass(320, comments)})
                self.assertEqual(result.returncode, code, result.stdout)

    def test_python_method(self):
        text = "def load(rows):\n" + "    x = 1\n" * 99
        result = self.run_on({"pkg/a.py": text})
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("pkg/a.py:1:", result.stdout)


if __name__ == "__main__":
    unittest.main()
