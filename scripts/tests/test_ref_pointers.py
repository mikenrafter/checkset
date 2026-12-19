"""Literal CLI fixtures for reference pointers in skill files."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]

GOOD = "# Skill\n\nRead [Rounds](references/rounds.md) in full before the second review round.\n"


class RefPointers(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ref pointers ")
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout

    def commit(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def run_check(self, *args):
        return subprocess.run([str(ROOT / "checkset"), "ref-pointers", "--repo", str(self.repo), *args],
                              capture_output=True, text=True)

    def test_a_short_read_pointer_passes(self):
        self.commit("skills/a/SKILL.md", GOOD)
        self.assertEqual(self.run_check("--all").returncode, 0)

    def test_a_summary_sentence_fails_with_its_word_count(self):
        # WHY: a long description lets an agent act on the summary without opening the file.
        # catches: counting the link target's path as words, or checking only the read verb
        self.commit("skills/a/SKILL.md", "# Skill\n\nRead [Rounds](references/rounds.md), which says round one "
                    "uses Sol, round two uses Fable, round three steps back and every round needs an exchange.\n")
        out = self.run_check("--all")
        self.assertEqual(out.returncode, 1)
        self.assertIn("SKILL.md:3: references/rounds.md: 22 words, want 5-20", out.stdout)

    def test_a_pointer_must_tell_the_agent_to_read(self):
        # catches: a bare mention ("Details: `references/x.md`.") passing as a pointer
        self.commit("skills/a/SKILL.md", "# Skill\n\nThe rules for every review round live in `references/rounds.md`.\n")
        out = self.run_check("--all")
        self.assertIn("no read verb", out.stdout)

    def test_index_rows_need_a_described_reason(self):
        self.commit("skills/a/SKILL.md", "| file | when |\n|---|---|\n| `references/eta.md` | Every ETA. |\n"
                    "| `references/rounds.md` | Before you brief a reviewer for any round. |\n")
        out = self.run_check("--all")
        self.assertEqual(out.stdout.count("index description"), 1)
        self.assertIn("references/eta.md: index description has 2 words", out.stdout)

    def test_only_added_blocks_count_against_a_base(self):
        # WHY: existing violations are allowed until fixed (a ratchet); a change may not add new ones.
        # catches: reporting untouched blocks, or missing a new one in the same file
        old = "# Skill\n\nRules live in `references/old.md`.\n"
        self.commit("skills/a/SKILL.md", old)
        self.git("tag", "base")
        self.commit("skills/a/SKILL.md", old + "\nSome unrelated new sentence here.\n")
        self.assertEqual(self.run_check("--base", "base").returncode, 0)
        self.commit("skills/a/SKILL.md", old + "\nMore rules live in `references/new.md`.\n")
        out = self.run_check("--base", "base")
        self.assertEqual(out.returncode, 1)
        self.assertIn("references/new.md", out.stdout)
        self.assertNotIn("references/old.md", out.stdout)

    def test_code_fences_and_other_files_are_ignored(self):
        self.commit("skills/a/SKILL.md", "# Skill\n\n```\nsee references/x.md for everything and more words\n```\n")
        self.commit("skills/a/references/x.md", "Rules live in `references/y.md`.\n")
        self.assertEqual(self.run_check("--all").returncode, 0)


if __name__ == "__main__":
    unittest.main()
