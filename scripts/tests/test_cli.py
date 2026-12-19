"""The umbrella preserves check contracts while running outside its own checkout."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from parser_support import parser_warning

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
                         {"paths": {"a.py": counts}, "total": {**counts, "credits": {"comments": 1, "body_blanks": 0, "docstrings": 0, "docs": 0}, "credited": 1}})
        alias = self.run_cli("core_lines", "--base", "base")
        self.assertEqual((alias.returncode, alias.stdout, alias.stderr),
                         (result.returncode, result.stdout, result.stderr))

    # tq: allow guarded-assert cases starts with five literal cases and always executes all fifteen.
    def test_dispatch_preserves_full_reports_errors_and_help(self):
        # why: argument forwarding must preserve stdout, stderr and findings versus tool-failure exits.
        (self.repo / "a.dart").write_text("void load() {\n" + "  x();\n" * 98 + "}\n")
        self.commit()
        handlers = sorted((FIXTURES / "handlers").glob("*.dart"))
        cases = [("comment-density", ["--base", "base"], 1),
                 ("structure-scan", handlers, 1),
                 ("structure-scan", [*handlers, "--api", FIXTURES / "handlers/shared.dart"], 1)]
        cases += [("pr-size", ["--help"], 0),
                  ("pr-size", ["check", "--base", "missing-base"], 2)]
        for check in ("core-lines", "comment-density", "structure-scan", "phase-name-scan", "naming-check"):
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
                          "docs": 0, "other": 0, "credits": {"comments": 0, "body_blanks": 0, "docstrings": 0, "docs": 0}, "credited": 2})

    def test_comment_density_uses_merge_base_for_a_divergent_base(self):
        # why: changes unique to the base must not touch an old uncommented method.
        # catches: comment-density compares directly to args.base instead of the merge-base.
        path = self.repo / "old.dart"
        path.write_text("void old() {\n" + "  x();\n" * 98 + "}\n")
        self.commit()
        self.git("checkout", "-qb", "side")
        path.write_text(path.read_text().replace("x();", "y();"))
        self.commit()
        self.git("checkout", "-q", "main")
        (self.repo / "fresh.dart").write_text("void fresh() {\n  x();\n}\n")
        self.commit()
        result = self.run_cli("comment-density", "--base", "side")
        advisory = "fresh.dart:1: advisory: shallow pass-through fresh\n" if not parser_warning("dart") else ""
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, advisory, parser_warning("dart")))

    def test_structure_scan_uses_merge_base_for_a_divergent_base(self):
        # why: base-only changes must not enroll old classes in the structure ratchet.
        # catches: structure-scan compares directly to args.base instead of the merge-base.
        for name in ("shared.dart", "home_screen.dart", "sleep_screen.dart", "health_screen.dart"):
            (self.repo / name).write_text((FIXTURES / "handlers" / name).read_text())
        self.commit()
        self.git("checkout", "-qb", "side")
        path = self.repo / "home_screen.dart"
        path.write_text(path.read_text().replace("_loading = true", "_loading = false"))
        self.commit()
        self.git("checkout", "-q", "main")
        (self.repo / "other.dart").write_text("class Other {\n  int x = 1;\n}\n")
        self.commit()
        result = self.run_cli("structure-scan", "--base", "side")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "caller knowledge p80: 0 over 0 classes; chain 3, 3+ classes\n", parser_warning("dart")))

    def test_rename_counts_the_whole_destination_as_added(self):
        # why: the no-renames contract counts a rename as deletion plus a complete addition.
        # catches: git_input.added_lines drops --no-renames and counts only the edited line.
        source = self.repo / "old.py"
        source.write_text("def f():\n" + "    x = 1\n" * 8 + "    return 1\n")
        self.commit()
        self.git("tag", "before-rename")
        destination = self.repo / "new.py"
        source.rename(destination)
        destination.write_text(destination.read_text().replace("return 1", "return 2"))
        self.commit()
        result = self.run_cli("core-lines", "--base", "before-rename")
        # Ten source lines, no comment or blank credits; the deleted source earns no credit.
        counts = {"code": 10, "comments": 0, "body_blanks": 0, "tests": 0, "docs": 0, "other": 0}
        self.assertEqual((result.returncode, result.stderr), (0, parser_warning("python")))
        self.assertEqual(json.loads(result.stdout),
                         {"paths": {"new.py": counts}, "total": {**counts, "credits": {"comments": 0, "body_blanks": 0, "docstrings": 0, "docs": 0}, "credited": 10}})

    def test_deleted_source_earns_no_core_line_credit(self):
        # why: deleting a source file must not subtract from additions in another file.
        # catches: treating removed source lines as negative core lines or attempting to read HEAD:gone.py.
        (self.repo / "gone.py").write_text("def gone():\n    return 1\n")
        self.commit()
        self.git("tag", "before-delete")
        (self.repo / "gone.py").unlink()
        (self.repo / "kept.py").write_text("def kept():\n    return 2\n")
        self.commit()
        result = self.run_cli("core-lines", "--base", "before-delete")
        counts = {"code": 2, "comments": 0, "body_blanks": 0, "tests": 0, "docs": 0, "other": 0}
        self.assertEqual((result.returncode, result.stderr), (0, parser_warning("python")))
        self.assertEqual(json.loads(result.stdout),
                         {"paths": {"kept.py": counts}, "total": {**counts, "credits": {"comments": 0, "body_blanks": 0, "docstrings": 0, "docs": 0}, "credited": 2}})

    def test_count_json_and_pr_size_agree_on_docs_and_data(self):
        # why: provisional JSON omitted the documentation credit and non-source additions.
        # catches: core-lines reports only source credit, or pr-size adds data twice.
        (self.repo / "a.py").write_text("x = 1\n" * 130 + "# note\n" * 4)
        (self.repo / "README.md").write_text("documentation\n" * 120)
        (self.repo / "settings.json").write_text("entry\n" * 7)
        (self.repo / "test_sample.py").write_text("assert True\n" * 40)
        self.commit()
        counted = self.run_cli("core-lines", "--base", "base")
        sized = self.run_cli("pr-size", "check", "--base", "base")
        # 130 code - 4/2 comments - min(100, 120) docs + 7 data = 35 core.
        self.assertEqual((counted.returncode, counted.stderr), (0, parser_warning("python")))
        self.assertEqual(json.loads(counted.stdout)["total"],
                         {"code": 130, "comments": 4, "body_blanks": 0, "tests": 40,
                          "docs": 120, "other": 7, "credits": {"comments": 2, "body_blanks": 0, "docstrings": 0, "docs": 100}, "credited": 35})
        self.assertEqual((sized.returncode, sized.stdout, sized.stderr),
                         (0, "core 35/2000 = code 130 - comments 2 - in-body blanks 0 - public docstrings 0 - docs 100 (source floored at 0) + other 7, tests 40/3500\nverdict: ok\n", parser_warning("python")))

    def test_exact_range_uses_both_revisions_without_merge_base(self):
        # why: a review fix measures two supplied SHAs, even on divergent branches with HEAD elsewhere.
        # catches: merging the base or ignoring --head counts the wrong interval.
        path = self.repo / "a.py"
        path.write_text("x = 1\n" * 5)
        self.commit()
        self.git("tag", "common")
        self.git("checkout", "-qb", "side")
        path.write_text("x = 1\n" * 2)
        self.commit()
        self.git("checkout", "-q", "main")
        path.write_text("x = 1\n" * 9 + "# why\n" * 4)
        (self.repo / "README.md").write_text("doc\n" * 2)
        (self.repo / "config.json").write_text("row\n" * 3)
        self.commit()
        self.git("checkout", "-q", "common")
        exact = self.run_cli("core-lines", "--base", "side", "--head", "main", "--json")
        self.assertEqual((exact.returncode, exact.stderr), (0, parser_warning("python")))
        # Exact range adds seven code, four comments, two docs and three other: 7 - 2 - 2 + 3 = 6.
        self.assertEqual(json.loads(exact.stdout)["total"],
                         {"code": 7, "comments": 4, "body_blanks": 0, "tests": 0,
                          "docs": 2, "other": 3,
                          "credits": {"comments": 2, "body_blanks": 0, "docstrings": 0, "docs": 2}, "credited": 6})

    def test_unknown_check_is_an_invocation_error(self):
        # why: misspelling a check must never look like a clean scan.
        result = self.run_cli("unknown")
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (2, "", "usage: checkset <check> [args]\nchecks: changed-decls, comment-density, core-lines, core_lines, doc-refs, naming-check, phase-name-scan, pr-size, ref-pointers, structure-scan, suppressions\n"))


if __name__ == "__main__":
    unittest.main()
