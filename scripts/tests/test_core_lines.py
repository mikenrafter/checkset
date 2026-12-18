"""Tests for core_lines, the one line counter every line count uses.

Core lines are added code lines in source files that are not tests, fixtures or generated. Every 2
added comment lines take 1 off; every 3 added blank lines inside a method or class body take 1 off.
Run: python3 -I -m unittest discover -s scripts/tests
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core_lines as cl  # noqa: E402

DART = """\
/// Loads the page.
class Loader {
  int count = 0;

  void load(int n) {
    // guard the empty case
    if (n == 0) {
      return;
    }

    count += n;
  }
}

final s = "{ not a brace // not a comment";
"""

PY = '''\
"""Module docstring."""
import os


class Loader:
    """Loads."""

    def load(self, n):
        # guard
        if not n:

            return
        self.count = n
'''


def kinds(text, path):
    return [(line.kind, line.in_body) for line in cl.classify(text, path)]


class Classify(unittest.TestCase):
    def test_dart_kinds_and_bodies(self):
        # why: the credits need comment and in-body blank lines told apart from code.
        # catches: a counter that treats strings holding `{` or `//` as braces or comments.
        got = kinds(DART, "lib/a.dart")
        self.assertEqual(got[0], ("comment", False))
        self.assertEqual(got[3], ("blank", True))     # inside class Loader
        self.assertEqual(got[5], ("comment", True))
        self.assertEqual(got[9], ("blank", True))     # inside load()
        self.assertEqual(got[13], ("blank", False))   # top level
        self.assertEqual(got[14], ("code", False))    # string with { and // is code

    def test_python_kinds_and_bodies(self):
        got = kinds(PY, "x/loader.py")
        self.assertEqual(got[0], ("comment", False))  # module docstring counts as a comment
        # catches: a triple quote inside an ordinary string read as the start of a docstring.
        text = ("def f(t):\n    if t in ('" + '"""' + "', \"'''\"):\n        pass\n"
                "    # why\n    x = '#'  # trailing\n")
        self.assertEqual([k for k, _ in kinds(text, "a.py")], ["code", "code", "code", "comment", "code"])
        self.assertEqual(got[3], ("blank", False))
        self.assertEqual(got[5], ("comment", True))   # class docstring
        self.assertEqual(got[6], ("blank", True))
        self.assertEqual(got[8], ("comment", True))
        self.assertEqual(got[10], ("blank", True))
        self.assertEqual(got[12], ("code", True))

    def test_blocks(self):
        # why: comment-density and the structure scan read method and class spans from the same parser.
        dart = {(b.kind, b.name, b.start, b.end) for b in cl.blocks(DART, "lib/a.dart")}
        self.assertEqual(dart, {("class", "Loader", 2, 13), ("method", "load", 5, 12)})
        py = {(b.kind, b.name, b.start, b.end) for b in cl.blocks(PY, "x/loader.py")}
        self.assertEqual(py, {("class", "Loader", 5, 13), ("method", "load", 8, 13)})

    def test_control_blocks_and_closures_are_not_methods(self):
        text = "void f() {\n  if (a) {\n    x();\n  }\n  list.forEach((e) {\n    g(e);\n  });\n}\n"
        self.assertEqual([(b.kind, b.name) for b in cl.blocks(text, "a.dart")], [("method", "f")])

    def test_kotlin_rust_ts_methods(self):
        kt = "class A {\n  fun go(x: Int): Int {\n    return x\n  }\n}\n"
        rs = "impl A {\n    fn go(&self) -> u8 {\n        1\n    }\n}\n"
        ts = "export class A {\n  go(x: number): number {\n    return x;\n  }\n}\n"
        for text, path in ((kt, "A.kt"), (rs, "a.rs"), (ts, "a.ts")):
            self.assertEqual(sorted((b.kind, b.name) for b in cl.blocks(text, path)),
                             [("class", "A"), ("method", "go")], path)


class Credit(unittest.TestCase):
    def test_credits_floor_per_group(self):
        # why: 2 comment lines take 1 off, 3 in-body blank lines take 1 off; remainders earn nothing.
        count = cl.Count(code=10, comments=5, body_blanks=7)
        self.assertEqual(count.credited, 10 - 2 - 2)

    def test_credited_never_negative(self):
        self.assertEqual(cl.Count(code=1, comments=10).credited, 0)

    def test_total_credits_docs_and_preserves_other_after_floor(self):
        # why: every budget uses the same total; docs cannot cancel config additions.
        # catches: source-only totals, missing other lines, or flooring after adding other.
        for count, expected in [(cl.Count(code=240, comments=100, docs=50, other=20), 160),
                                (cl.Count(code=10, docs=150, other=20), 20),
                                (cl.Count(code=240, docs=150, other=20), 160)]:
            with self.subTest(count=count):
                self.assertEqual(count.credited_core(), expected)

    def test_count_added_only_counts_added_lines(self):
        added = {6, 9, 10, 11}  # comment, blank in body, code, code
        count = cl.count_added(DART, added, "lib/a.dart")
        self.assertEqual((count.code, count.comments, count.body_blanks), (2, 1, 1))

    def test_rust_test_module_counts_as_tests(self):
        # why: co-located tests count as tests, not core.
        text = "fn a() -> u8 {\n    1\n}\n\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() {\n        assert_eq!(super::a(), 1);\n    }\n}\n"
        count = cl.count_added(text, set(range(1, 12)), "src/a.rs")
        self.assertEqual((count.code, count.tests), (3, 7))

    def test_python_doctest_counts_as_tests(self):
        text = 'def f(x):\n    """Double.\n\n    >>> f(2)\n    4\n    """\n    return 2 * x\n'
        count = cl.count_added(text, set(range(1, 8)), "a.py")
        self.assertEqual((count.code, count.comments, count.tests), (2, 3, 2))

    def test_unknown_language_counts_every_nonblank_line(self):
        count = cl.count_added("a\n\n# b\n", {1, 2, 3}, "notes.cfg")
        self.assertEqual((count.code, count.comments, count.body_blanks), (2, 0, 0))


class Paths(unittest.TestCase):
    def test_core_paths(self):
        # why: tests, fixtures, generated files, docs and config are not core lines (draft B).
        core = ["lib/a.dart", "src/main/kotlin/A.kt", "scripts/review-ledger", "pkg/x.py", "src/a.rs", "web/a.tsx"]
        not_core = ["test/a_test.dart", "tests/test_x.py", "x_test.py", "src/a.test.ts", "src/a.spec.ts",
                    "app/src/test/kotlin/ATest.kt", "fixtures/a.dart", "lib/a.g.dart", "lib/a.freezed.dart",
                    "gen/generated/a.py", "README.md", "pubspec.yaml", "Cargo.lock", "x_pb2.py"]
        for path in core:
            self.assertTrue(cl.is_core(path, shebang="#!/usr/bin/env python3" if "/" in path and "." not in path.rsplit("/", 1)[1] else ""), path)
        for path in not_core:
            self.assertFalse(cl.is_core(path), path)


class Diff(unittest.TestCase):
    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.repo = d.name
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.git("config", "gc.auto", "0")
        self.git("config", "maintenance.auto", "false")
        Path(self.repo, "lib").mkdir()
        Path(self.repo, "lib/a.dart").write_text("class A {\n}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def test_diff_counts_per_path(self):
        Path(self.repo, "lib/a.dart").write_text("class A {\n  // c1\n  // c2\n  void f() {\n    x();\n  }\n}\n")
        Path(self.repo, "test").mkdir()
        Path(self.repo, "test/a_test.dart").write_text("void main() {\n  t();\n}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "change")
        counts = cl.diff_counts(self.repo, self.base, "HEAD")
        self.assertEqual(counts["lib/a.dart"].code, 3)
        self.assertEqual(counts["lib/a.dart"].comments, 2)
        total = cl.total(counts)
        self.assertEqual(total.credited, 3)  # class comments cannot credit added method code
        self.assertEqual(total.tests, 3)     # every added test line, no credits

    def test_docs_and_fixtures(self):
        # why: doc lines are tallied for pr-size's doc credit; fixtures are not counted at all.
        Path(self.repo, "README.md").write_text("one\ntwo\n")
        Path(self.repo, "test/fixtures").mkdir(parents=True)
        Path(self.repo, "test/fixtures/a.json").write_text("{}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "docs")
        total = cl.total(cl.diff_counts(self.repo, self.base, "HEAD"))
        self.assertEqual((total.docs, total.tests, total.code), (2, 0, 0))

    def test_deleted_docs_earn_no_credit(self):
        # catches: removing documentation lowering credited core, so a PR passes by deleting docs.
        Path(self.repo, "NOTES.md").write_text("x\n" * 100)
        self.git("add", "-A")
        self.git("commit", "-qm", "notes")
        mid = self.git("rev-parse", "HEAD").strip()
        Path(self.repo, "NOTES.md").write_text("")
        self.git("commit", "-qam", "drop notes")
        total = cl.total(cl.diff_counts(self.repo, mid, "HEAD"))
        self.assertEqual(total.docs, 0)


class Breakdown(unittest.TestCase):
    def test_credits_are_separate_and_source_floor_preserves_other(self):
        # why: raw comments and blanks differ from their credits; excess credits cannot consume data.
        # catches: displaying raw counts as credits or flooring after adding other lines.
        self.assertEqual(cl.Count(code=4, comments=7, body_blanks=8, docs=130, other=9).breakdown(),
                         {"comments": 3, "body_blanks": 1, "docstrings": 0, "docs": 0})
        self.assertEqual(cl.Count(code=4, comments=7, body_blanks=8, docs=130, other=9).credited_core(), 9)


if __name__ == "__main__":
    unittest.main()
