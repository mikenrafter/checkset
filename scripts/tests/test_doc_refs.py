"""Literal CLI fixtures for committed documentation references."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class DocRefs(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="doc refs ")
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "-q", "-b", "main")
        self.write("src/model.py", "class Model:\n    def run(self):\n        pass\n")
        self.write("docs/target.md", "# Hello, *World*!\n# Hello, *World*!\n\nSetext title\n------------\n# Café 東京\n")
        self.commit()
        self.git("tag", "base")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout

    def write(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "--allow-empty", "-qm", "fixture")

    def scan(self, *args):
        return subprocess.run([str(ROOT / "checkset"), "doc-refs", "--repo", str(self.repo),
                               *args], capture_output=True, text=True)

    def test_relative_links_and_heading_slugs(self):
        # why: punctuation, duplicate headings, Unicode and setext have distinct GitHub anchors.
        # catches: accepting every anchor whenever its target file exists.
        self.write("docs/read.md", "[ok](target.md#hello-world)\n[duplicate](target.md#hello-world-1)\n[setext](target.md#setext-title)\n[unicode](target.md#café-東京)\n[bad](target.md#absent)\n[missing](lost.md)\n")
        self.commit()
        result = self.scan("--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "docs/read.md:5: doc-ref: anchor: target.md#absent has no heading\n"
            "docs/read.md:6: doc-ref: link: lost.md is not a tracked file\n", ""))

    def test_paths_citations_and_symbols(self):
        # why: nonexistent paths and symbols plus both citation bounds must produce findings.
        # catches: looking only for a path's existence without checking the citation range.
        self.write("README.md", "`src/model.py` `docs/target.md`\n`src/missing.py`\n`src/model.py:3`\n`src/model.py:2-3`\n`src/model.py:0`\n`src/model.py:2-4`\n`src/model.py:3-2`\n`run()` `Model.run`\n`vanished()` `Model.lost`\n")
        self.commit()
        result = self.scan("--loose", "--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:2: doc-ref: path: src/missing.py is not a tracked file\n"
            "README.md:5: doc-ref: citation: src/model.py:0 is outside 1-3\n"
            "README.md:6: doc-ref: citation: src/model.py:2-4 is outside 1-3\n"
            "README.md:7: doc-ref: citation: src/model.py:3-2 is outside 1-3\n"
            "README.md:9: doc-ref: symbol: vanished() was not found in tracked source\n"
            "README.md:9: doc-ref: symbol: Model.lost was not found in tracked source\n", ""))

    def test_skips_have_a_positive_control(self):
        # why: examples, generated outputs and external destinations are not repository claims.
        # catches: scanning fenced examples or treating URL and glob literals as local paths.
        self.write(".gitignore", "ignored/\n")
        self.write("README.md", "[web](https://example.invalid/a) `https://example.invalid/a`\n`src/*.py` `<repo>/src/a.py` `src/.../a.py`\n`build/out.py` `ignored/lost.py` `node_modules/a.js`\n```python\n`fenced/missing.py`\n```\n~~~~\n[missing](fenced.md)\n~~~\n~~~~\n`real/missing.py`\n")
        self.commit()
        result = self.scan("--loose", "--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:11: doc-ref: path: real/missing.py is not a tracked file\n", ""))

    def test_default_only_added_lines_but_rechecks_deleted_and_renamed_paths(self):
        # why: an unchanged doc becomes stale when code disappears or moves.
        # catches: scanning only added Markdown hunks and missing unchanged references.
        self.write("README.md", "`old/missing.py`\n`src/model.py`\n[old](docs/target.md)\n")
        self.commit()
        self.git("tag", "before")
        self.git("mv", "src/model.py", "src/new.py")
        self.git("rm", "docs/target.md")
        self.write("README.md", (self.repo / "README.md").read_text() + "`new/missing.py`\n")
        self.commit()
        result = self.scan("--loose", "--base", "before")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:2: doc-ref: path: src/model.py is not a tracked file\n"
            "README.md:3: doc-ref: link: docs/target.md is not a tracked file\n"
            "README.md:4: doc-ref: path: new/missing.py is not a tracked file\n", ""))

    def test_head_and_merge_base_not_worktree_or_divergent_tip(self):
        # why: uncommitted edits and changes only on the base branch are outside the contract.
        # catches: reading Markdown from disk rather than committed HEAD.
        self.write("README.md", "`old/missing.py`\n")
        self.commit()
        self.git("checkout", "-qb", "side")
        self.write("README.md", "replaced on side\n")
        self.commit()
        self.git("checkout", "-q", "main")
        self.write("README.md", "`old/missing.py`\n`src/model.py`\n")
        self.commit()
        self.write("README.md", "`dirty/missing.py`\n")
        result = self.scan("--loose", "--base", "side")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_source_search_does_not_accept_documentation_as_proof(self):
        # why: mentioning a removed symbol in prose cannot prove it exists in source.
        # catches: searching Markdown and finding the citation itself.
        self.write("README.md", "`gone()`\n")
        self.commit()
        result = self.scan("--loose", "--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:1: doc-ref: symbol: gone() was not found in tracked source\n", ""))

    def test_spaces_encoded_links_root_resolution_and_untracked_files(self):
        # why: links resolve beside their document; literals also resolve from the repository root.
        # catches: using filesystem exists and accepting untracked targets.
        self.write("docs/two words.md", "# Title\n")
        self.write("docs/read.md", "[spaces](two%20words.md#title)\n`src/model.py`\n`target.md`\n`untracked.py`\n")
        self.commit()
        self.write("untracked.py", "pass\n")
        result = self.scan("--loose", "--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "docs/read.md:4: doc-ref: path: untracked.py is not a tracked file\n", ""))

    def test_plain_citations_and_url_citations(self):
        # why: line citations also appear outside code spans; URLs must remain external.
        # catches: recognizing citations only inside backticks.
        self.write("README.md", "src/model.py:2-3\nsrc/model.py:4\nhttps://example.invalid/model.py:99\n")
        self.commit()
        result = self.scan("--loose", "--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:2: doc-ref: citation: src/model.py:4 is outside 1-3\n", ""))

    def test_html_anchors_and_duplicate_slug_collisions(self):
        # why: GitHub accepts explicit HTML ids and avoids all previous slug collisions.
        # catches: duplicate counters ignoring explicitly numbered heading titles.
        self.write("docs/target.md", '# Foo\n# Foo\n# Foo-1\n# Foo\n<a id="custom"></a>\n')
        self.write("README.md", "[a](docs/target.md#foo-1-1) [b](docs/target.md#foo-2) [c](docs/target.md#custom)\n[bad](docs/target.md#foo-3)\n")
        self.commit()
        result = self.scan("--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:2: doc-ref: anchor: docs/target.md#foo-3 has no heading\n", ""))

    def test_runtime_paths_and_git_refs_are_skipped(self):
        # why: the trial found Git refs and runtime environment paths mistaken for repository paths.
        # catches: interpreting any slash-bearing code span as a repository path.
        self.write("README.md", "`origin/main` `$XDG_STATE_HOME/state.json` `APP=/path/to/project`\n`../sibling/src/a.py` `/var/log/a.txt`\n`src/missing.py`\n")
        self.commit()
        result = self.scan("--loose", "--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:3: doc-ref: path: src/missing.py is not a tracked file\n", ""))

    def test_plain_citations_skip_globs_and_placeholders(self):
        # why: matching a substring of a glob must not turn it into a concrete citation.
        # catches: bare citation scanning accepts a path containing dots or a wildcard prefix.
        self.write("README.md", "src/foo...py:99 src/*foo/bar.py:99\nsrc/model.py:4\n")
        self.commit()
        result = self.scan("--loose", "--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:2: doc-ref: citation: src/model.py:4 is outside 1-3\n", ""))

    def test_default_checks_only_links_and_anchors_in_both_scopes(self):
        # why: prose literals are noisy, but broken links must still fail by default.
        # catches: leaving paths, plain citations or symbols enabled without --loose.
        self.write("README.md", "`src/missing.py` `src/model.py:99` src/model.py:99 `gone()` `Model.lost`\n[missing](lost.md)\n[anchor](docs/target.md#missing)\n")
        self.commit()
        for scope in (("--all",), ("--base", "base")):
            with self.subTest(scope=scope):
                result = self.scan(*scope)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
                    "README.md:2: doc-ref: link: lost.md is not a tracked file\n"
                    "README.md:3: doc-ref: anchor: docs/target.md#missing has no heading\n", ""))

    def test_default_rechecks_unchanged_links_to_removed_files(self):
        # why: narrowing reference kinds must retain checks on unchanged broken links.
        # catches: restricting default scans to added lines only.
        self.write("README.md", "[old](docs/target.md)\n`src/model.py`\n")
        self.commit()
        self.git("tag", "before")
        self.git("rm", "docs/target.md", "src/model.py")
        self.commit()
        result = self.scan("--base", "before")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:1: doc-ref: link: docs/target.md is not a tracked file\n", ""))

    def test_links_to_tracked_directories(self):
        # why: the default trial flags valid GitHub links to tracked directories.
        # catches: requiring every Markdown link destination to be a blob.
        self.write("README.md", "[docs](docs/) [root](.) [source](src)\n[missing](absent/)\n")
        self.write("docs/read.md", "[parent](../) [root source](../src/)\n[missing](absent/)\n")
        self.commit()
        result = self.scan("--all")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1,
            "README.md:2: doc-ref: link: absent/ is not a tracked file\n"
            "docs/read.md:2: doc-ref: link: absent/ is not a tracked file\n", ""))

    def test_bad_base_and_nonrepo_are_tool_errors(self):
        # why: an invalid comparison must not be reported as a clean scan or a finding.
        # catches: swallowing Git errors and returning success.
        result = self.scan("--base", "does-not-exist")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("does-not-exist", result.stderr)
        result = self.scan("--unknown")
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
