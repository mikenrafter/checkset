"""The umbrella preserves check contracts while running outside its own checkout."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "scripts/tests/fixtures/structure"


class Cli(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="checkset cli ")
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "-q", "-b", "main")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "--allow-empty", "-qm", "base")
        self.git("tag", "base")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-qm", "change")

    def run_cli(self, *args):
        return subprocess.run([str(ROOT / "checkset"), *map(str, args)], cwd=self.repo,
                              capture_output=True, text=True)

    def test_counts_have_a_literal_json_contract(self):
        # why: a new CLI must expose the existing measurement without losing comment credits.
        (self.repo / "a.py").write_text("def f():\n    # first\n    # second\n    return 1\n")
        self.commit()
        result = self.run_cli("core-lines", "--base", "base")
        counts = {"code": 2, "comments": 2, "body_blanks": 0, "tests": 0, "docs": 0, "other": 0}
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         {"paths": {"a.py": counts}, "total": {**counts, "credited": 1}})
        alias = self.run_cli("core_lines", "--base", "base")
        self.assertEqual((alias.returncode, alias.stdout, alias.stderr),
                         (result.returncode, result.stdout, result.stderr))

    # tq: allow guarded-assert cases starts with three literal cases and always executes all nine.
    def test_dispatch_preserves_full_reports_errors_and_help(self):
        # why: argument forwarding must preserve stdout, stderr and findings versus tool-failure exits.
        (self.repo / "a.dart").write_text("void load() {\n" + "  x();\n" * 58 + "}\n")
        self.commit()
        handlers = sorted((FIXTURES / "handlers").glob("*.dart"))
        cases = [("comment-density", ["--base", "base"], 1),
                 ("structure-scan", handlers, 1),
                 ("structure-scan", [*handlers, "--api", FIXTURES / "handlers/shared.dart"], 1)]
        for check in ("core-lines", "comment-density", "structure-scan"):
            cases += [(check, ["--help"], 0), (check, ["--base", "missing-base"], 2)]
        for check, args, status in cases:
            with self.subTest(check=check, args=args):
                direct = subprocess.run(["python3", "-I", str(ROOT / "scripts" / check), *map(str, args)],
                                        cwd=self.repo, capture_output=True, text=True)
                umbrella = self.run_cli(check, *args)
                self.assertEqual(direct.returncode, status, direct.stdout + direct.stderr)
                self.assertEqual((umbrella.returncode, umbrella.stdout, umbrella.stderr),
                                 (direct.returncode, direct.stdout, direct.stderr))

    def test_default_base_uses_merge_base_and_committed_content(self):
        # why: comparing directly to a divergent base or reading uncommitted content changes the scope.
        path = self.repo / "a.py"
        path.write_text("def f():\n    return 0\n")
        self.commit()
        self.git("checkout", "-qb", "side")
        path.write_text("def f():\n    return 7\n")
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-q", "main")
        path.write_text("def f():\n    return 0\n\ndef g():\n    return 3\n")
        self.commit()
        path.write_text("def changed():\n    return 9\n")
        result = self.run_cli("core-lines", "--repo", self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["total"],
                         {"code": 2, "comments": 0, "body_blanks": 0, "tests": 0,
                          "docs": 0, "other": 0, "credited": 2})

    def test_unknown_check_is_an_invocation_error(self):
        # why: misspelling a check must never look like a clean scan.
        result = self.run_cli("unknown")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, "", "usage: checkset <check> [args]\nchecks: comment-density, core-lines, core_lines, structure-scan\n"))


if __name__ == "__main__":
    unittest.main()
