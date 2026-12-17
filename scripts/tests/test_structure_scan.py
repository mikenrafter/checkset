"""structure-scan: measured evidence for the scored structure concern (owner, 2026-12-17, SB 5 and SB 6).

The fixture is the owner's test case: shared loading handlers that every screen re-implements
(edge d3c53c24c) against one base each screen extends (edge stack4). The scan must flag the first
on all three questions (p80 caller knowledge, a repeated call chain, state re-declared per class)
and pass the second. Run: python3 -I -m unittest discover -s scripts/tests
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
SCRIPT = SCRIPTS / "structure-scan"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "structure"


def scan(*args, cwd=None):
    return subprocess.run(["python3", "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                          cwd=cwd)


class StructureScan(unittest.TestCase):
    def test_shared_handlers_reimplemented_per_screen_are_flagged(self):
        # why: SB 6: the structure concern must flag this shape on each of the owner's questions.
        # catches: counting framework calls as our boilerplate, or needing every class to repeat it.
        result = scan(*sorted((FIXTURE / "handlers").glob("*.dart")))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("repeated call chain: begin -> load -> announce in 3 classes", result.stdout)
        self.assertIn("re-declared state: _d, _loading, _token in 3 classes", result.stdout)
        self.assertIn("caller knowledge p80: 7", result.stdout)
        self.assertIn("handlers/home_screen.dart:1:", result.stdout)

    def test_one_base_each_screen_extends_passes(self):
        result = scan(*sorted((FIXTURE / "base").glob("*.dart")))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("caller knowledge p80: 2", result.stdout)

    def test_base_mode_flags_only_patterns_a_touched_class_joins(self):
        # why: ratchet: an old repeated pattern is reported only when the diff adds to it.
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        repo = Path(d.name)
        git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
        git("init", "-q", "-b", "main")
        git("config", "user.email", "t@example.invalid")
        git("config", "user.name", "t")
        git("config", "gc.auto", "0")
        (repo / "lib").mkdir()
        for name in ("shared.dart", "home_screen.dart", "sleep_screen.dart", "health_screen.dart"):
            (repo / "lib" / name).write_text((FIXTURE / "handlers" / name).read_text())
        git("add", "-A")
        git("commit", "-qm", "old pattern")
        (repo / "lib" / "other.dart").write_text("class Other {\n  int x = 1;\n}\n")
        git("add", "-A")
        git("commit", "-qm", "unrelated")
        self.assertEqual(scan("--base", "main~1", cwd=repo).returncode, 0)
        text = (FIXTURE / "handlers" / "home_screen.dart").read_text()
        (repo / "lib" / "day_screen.dart").write_text(text.replace("HomeScreen", "DayScreen"))
        git("add", "-A")
        git("commit", "-qm", "one more screen")
        result = scan("--base", "main~1", cwd=repo)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("in 4 classes", result.stdout)


if __name__ == "__main__":
    unittest.main()
