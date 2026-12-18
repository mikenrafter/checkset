"""Tests for phase-name-scan."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "phase-name-scan"
MSTACK = SCRIPT.parents[1]


def _load_module():
    loader = importlib.machinery.SourceFileLoader("phase_name_scan_mod", str(SCRIPT))
    spec = importlib.util.spec_from_loader("phase_name_scan_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["phase_name_scan_mod"] = mod
    loader.exec_module(mod)
    return mod


MOD = _load_module()


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        text=True,
        stderr=subprocess.PIPE,
    )


def _init_repo(root: Path) -> Path:
    repo = root / "proj"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test Author")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "README.md").write_text("# Sample project\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "initial commit")
    return repo


def _commit_file(repo: Path, rel_path: str, content: str, message: str) -> str:
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(repo, "add", rel_path)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").strip()


def _run_scan(repo: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--repo", str(repo), *extra],
        capture_output=True,
        text=True,
    )


class PhaseNameScanFixturesTest(unittest.TestCase):
    def test_ordinary_code_and_ui_strings_produce_zero_hits(self):
        # WHY: false positives on everyday code identifiers and UI strings make
        # the scanner unusable on real product repositories.
        # catches: scanning non-comment code lines or ordinary UI strings
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "lib/ui/badge.dart",
                "\n".join([
                    "class BadgeWidget {",
                    "  final color = Colors.green;",
                    "  final greenBand = 42;",
                    "  final title = 'Pilot';",
                    "  final retryLabel = 'Retry round';",
                    "  final url = 'https://example.com/hardening/r3';",
                    "  int whole(double x) => x.round();",
                    "  double rounded(double x) => x.roundToDouble();",
                    "  // Sleep phase transitions across N1, N2, N3 stages.",
                    "  // P50 and P95 latencies stay under 20 ms.",
                    "  // WAL checkpoint and AWS S3 backup archive.",
                    "  // Workout interval timer banks round 1 on work flip.",
                    "  // Optical sensor uses red and IR channels.",
                    "}",
                ]) + "\n",
                "feat(ui): add badge widget and interval rounding",
            )
            proc = _run_scan(repo, "--base", base)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(proc.stdout.strip(), "")

    def test_flags_added_and_renamed_paths_and_comments_and_test_names(self):
        # WHY: process words and spec ids leak into test filenames, comments,
        # test descriptions across languages, and commit subjects.
        # catches: missing any of the three scanned surfaces (paths, comments/tests, commits)
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "test/battery_usage_hardening_test.dart",
                "\n".join([
                    "// Subsumes the RED-phase battery check (S1-S15).",
                    "void main() {",
                    "  test('S1 usable forecast', () {",
                    "    const label = 'Pilot';",
                    "  });",
                    "  testWidgets(",
                    "    'holdout battery view renders',",
                    "    (tester) async {},",
                    "  );",
                    "  group('S3 archive', () {});",
                    "}",
                ]) + "\n",
                "docs(battery): comment fixups (r3)",
            )
            _commit_file(
                repo,
                "tests/test_sync.py",
                "\n".join([
                    "def test_hardening_check():",
                    "    note = '# hardening inside string is not a comment'",
                    "    # review round check for Q-12",
                    "    assert note",
                ]) + "\n",
                "fix(step2): fence wipe (Sol r5 P2.5)",
            )
            _commit_file(
                repo,
                "src/lib.rs",
                "\n".join([
                    "/* step-back note for chunk A */",
                    "#[test]",
                    "fn slice_2_behavior() {}",
                ]) + "\n",
                "test(battery): oracle check (S1-S15)",
            )
            _commit_file(
                repo,
                "web/app.test.ts",
                "\n".join([
                    "describe('slice 4 checkout', () => {",
                    "  it('handles spec gate fallback', () => {});",
                    "});",
                ]) + "\n",
                "test(web): add checkout tests",
            )
            # Rename a clean file into a bad path
            _commit_file(repo, "test/plain_test.dart", "void main() {}\n", "test: plain")
            _git(repo, "mv", "test/plain_test.dart", "test/plain_hardening_test.dart")
            _git(repo, "commit", "-m", "chore: rename plain test")

            proc = _run_scan(repo, "--base", base, "--json")
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            hits = payload["hits"]

            path_hits = {h["path"] for h in hits if h["kind"] == "path"}
            self.assertIn("test/battery_usage_hardening_test.dart", path_hits)
            self.assertIn("test/plain_hardening_test.dart", path_hits)

            # UI string "Pilot" inside test body must NOT be flagged, nor "# hardening" string in Python.
            for h in hits:
                self.assertNotIn("const label = 'Pilot'", h["text"])
                self.assertNotIn("inside string is not a comment", h["text"])

            test_name_words = {(h["path"], h["word"]) for h in hits if h["kind"] == "test_name"}
            self.assertIn(("test/battery_usage_hardening_test.dart", "S1"), test_name_words)
            self.assertIn(("test/battery_usage_hardening_test.dart", "holdout"), test_name_words)
            self.assertIn(("test/battery_usage_hardening_test.dart", "S3"), test_name_words)
            self.assertIn(("tests/test_sync.py", "hardening"), test_name_words)
            self.assertIn(("src/lib.rs", "slice 2"), test_name_words)
            self.assertIn(("web/app.test.ts", "slice 4"), test_name_words)
            self.assertIn(("web/app.test.ts", "spec gate"), test_name_words)

            commit_words = {h["word"] for h in hits if h["kind"] == "commit"}
            self.assertTrue({"(r3)", "Sol", "r5", "P2.5", "S1-S15"}.issubset(commit_words), commit_words)

    def test_skips_test_phase_git_trailer(self):
        # WHY: build-loop/references/phases.md mandates `Test-Phase: red|green|white-box`
        # git trailers for `tq log record`; flagging them would break the loop itself.
        # catches: scanning Test-Phase: trailer lines as process-word leaks
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "lib/core.dart",
                "int add(int a, int b) => a + b;\n",
                "fix(core): preserve precision\n\nTest-Phase: review-fix\nTest-Phase: green\n",
            )
            proc = _run_scan(repo, "--base", base)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_commit_text_allows_process_words_but_not_spec_ids(self):
        # WHY: commit messages may discuss process, but must not leak specification ids.
        # catches: flagging process words in commit messages, or letting spec ids through there.
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(repo, "lib/a.dart", "int a() => 1;\n",
                         "fix(core): hardening pass after review round 2 (green)\n")
            self.assertEqual(_run_scan(repo, "--base", base).returncode, 0)
            _commit_file(repo, "lib/b.dart", "int b() => 2;\n", "fix(core): close S4 from the ledger\n")
            proc = _run_scan(repo, "--base", base, "--json")
            self.assertEqual(proc.returncode, 1, proc.stdout)
            words = {h["word"] for h in json.loads(proc.stdout)["hits"] if h["kind"] == "commit"}
            self.assertEqual(words, {"S4"})

    def test_repo_lexicon_and_config_overrides(self):
        # WHY: projects that genuinely own a word (like `hardening` in metallurgy or
        # `pilot` in aviation) must be able to allow it via their own lexicon or
        # `.phase-name-scan` with zero friction.
        # catches: failing to load docs/lexicon.md, LEXICON.md, lexicon.md, or .phase-name-scan
        for lex_rel in ("docs/lexicon.md", "LEXICON.md", "lexicon.md"):
            with self.subTest(lexicon=lex_rel), tempfile.TemporaryDirectory() as tmp:
                repo = _init_repo(Path(tmp))
                base = _git(repo, "rev-parse", "HEAD").strip()
                _commit_file(
                    repo,
                    "lib/alloy.dart",
                    "// Steel hardening schedule.\nint heat() => 800;\n",
                    "feat: steel hardening curve",
                )
                # Before lexicon entry: must flag hardening.
                before = _run_scan(repo, "--base", base)
                self.assertEqual(before.returncode, 1)
                self.assertIn("hardening (process)", before.stdout)

                # Once defined in the repo's lexicon: becomes clean.
                _commit_file(
                    repo,
                    lex_rel,
                    "# Lexicon\n\n- **Hardening** — heat-treating steel alloy.\n",
                    "docs: define alloy terms",
                )
                after = _run_scan(repo, "--base", base)
                self.assertEqual(after.returncode, 0, after.stdout + after.stderr)

        # Now verify `.phase-name-scan` at repo root with # comments.
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "lib/ecg.dart",
                "// Check S2 state flag before append.\nint flag() => 1;\n",
                "feat: handle S2 state flag",
            )
            before = _run_scan(repo, "--base", base)
            self.assertEqual(before.returncode, 1)
            self.assertIn("S2 (spec)", before.stdout)

            _commit_file(
                repo,
                ".phase-name-scan",
                "# Hardware packet field names used in this repo\nS2  # ECG status byte\n",
                "chore: configure scanner exceptions",
            )
            after = _run_scan(repo, "--base", base)
            self.assertEqual(after.returncode, 0, after.stdout + after.stderr)

    def test_inline_allow_marker_requires_reason_and_cli_allow_regex(self):
        # WHY: every inline exception must explain why it is allowed; a bare marker
        # without a reason must not silence a hit.
        # catches: accepting `phase-name-scan: allow` with an empty reason
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "lib/notes.dart",
                "\n".join([
                    "// hardening note // phase-name-scan: allow metallurgy domain",
                    "// phase-name-scan: allow hardware packet field",
                    "// S2 packet bit stays set",
                    "// phase-name-scan: allow",
                    "// holdout without a reason must still fail",
                ]) + "\n",
                "feat: add notes",
            )
            proc = _run_scan(repo, "--base", base)
            self.assertEqual(proc.returncode, 1)
            lines = proc.stdout.strip().splitlines()
            self.assertEqual(len(lines), 1, lines)
            self.assertIn("holdout (process)", lines[0])

            # --allow regex suppresses the remaining hit.
            allowed = _run_scan(repo, "--base", base, "--allow", r"holdout")
            self.assertEqual(allowed.returncode, 0, allowed.stdout)

    def test_spec_file_adds_project_ids_from_markdown_and_json_ledger(self):
        # WHY: project-specific spec ids (like 8F or REQ-42 or ledger finding F9-1)
        # cannot be hard-coded in mstack and must load from `--spec <file>`.
        # catches: ignoring `--spec` or failing to parse markdown / JSON ledgers
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = _init_repo(tmp_path)
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "lib/feature.dart",
                "// Implements 8F and REQ-42 after F9-1.\nint x() => 1;\n",
                "feat: implement feature",
            )
            # Without --spec: none of 8F / REQ-42 / F9-1 are in the general shapes.
            clean = _run_scan(repo, "--base", base)
            self.assertEqual(clean.returncode, 0, clean.stdout)

            md_spec = tmp_path / "spec.md"
            md_spec.write_text("# Spec\n\n## 8F — Chart key row\n- **REQ-42**: show value\n", encoding="utf-8")
            ledger = tmp_path / "ledger.json"
            ledger.write_text(json.dumps({"rounds": [{"findings": [{"id": "F9-1"}]}]}), encoding="utf-8")

            flagged = _run_scan(repo, "--base", base, "--spec", str(md_spec), "--spec", str(ledger), "--json")
            self.assertEqual(flagged.returncode, 1)
            words = {h["word"] for h in json.loads(flagged.stdout)["hits"]}
            self.assertEqual(words, {"8F", "REQ-42", "F9-1"})

    def test_bundled_and_live_word_lists_preserve_mstack_terms(self):
        # WHY: the bundled vocabulary preserves source terms; explicit mstack inputs
        # must also discover new rituals and review-ledger verbs.
        # catches: losing entries from the bundled vocabulary
        live = MOD.build_word_lists()
        self.assertIn("hardening", live.process_standalone)
        self.assertIn("concern bar", live.process_standalone)
        self.assertIn("practice digest", live.process_standalone)
        self.assertIn("owner-ok", live.process_standalone)
        self.assertIn("implementation-check", live.review_ledger_verbs)
        self.assertIn("Sol", live.model_names)

        # catches: hard-coding terms instead of deriving explicit mstack inputs.
        # Synthetic tree with a new ritual and review-ledger verb.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "docs" / "lexicon.md").write_text(
                "# Lexicon\n\n## Rituals\n\n**Wobble check.** A synthetic test ritual.\n",
                encoding="utf-8",
            )
            scripts = root / "skills" / "build-loop" / "scripts"
            scripts.mkdir(parents=True)
            (scripts / "review-ledger").write_text(
                "def main(sub):\n    sub.add_parser('mega-audit')\n",
                encoding="utf-8",
            )
            derived = MOD.build_word_lists(skill_dir=root / "skills" / "build-loop", mstack_root=root)
            self.assertIn("wobble check", derived.process_standalone)
            self.assertIn("mega-audit", derived.process_standalone)
            self.assertIn("mega-audit", derived.review_ledger_verbs)

    def test_default_base_output_format_and_usage_errors(self):
        # WHY: callers depend on exit code 2 for usage errors, exit 1 for hits,
        # `path:line: <word> (<list>) <text>` formatting, and default merge-base lookup.
        # catches: wrong exit codes or output format drift
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            _git(repo, "checkout", "-b", "feature")
            _commit_file(repo, "lib/a.dart", "// nit cull cleanup\n", "chore: tidy")

            # Default --base resolves merge-base with main automatically.
            proc = _run_scan(repo)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(
                proc.stdout.strip(),
                "lib/a.dart:1: nit cull (process) // nit cull cleanup",
            )

            # Usage errors exit 2.
            self.assertEqual(_run_scan(repo, "--allow", "[unclosed").returncode, 2)
            self.assertEqual(_run_scan(repo, "--spec", str(Path(tmp) / "missing.md")).returncode, 2)
            self.assertEqual(_run_scan(repo, "--base", "no-such-ref").returncode, 2)
            self.assertEqual(_run_scan(repo, "main..HEAD", "--base", "main").returncode, 2)

    def test_rollout_flags_comments_and_test_names_never_commits(self):
        # WHY: rollout-state text ("trial, Home only", "Everything-quiet experiment",
        # "Adapted from <sha>", "(owner, <date>)", "Off by default upstream",
        # "for now", "not yet implemented", "until ... lands", "used to ...") tells
        # how far a change has got rather than what the code does, and belongs out
        # of code/comments/test names while remaining legal in commit messages.
        # catches: missing any rollout-state shape or falsely scanning commit messages for rollout
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "lib/ui2/skeleton/shown.dart",
                "// THE APP'S DISPLAY LAYER FOR LOADED VALUES (trial, Home only).\nclass Shown {}\n",
                "Trial one loading interface on Home (for now, adapted from dc8eb0dfb, until PR lands)",
            )
            _commit_file(
                repo,
                "lib/ui2/skeleton/load_cause.dart",
                "\n".join([
                    "/// text, per-figure fades. Off by default upstream; off, screens converted",
                    "/// Everything-quiet experiment (Q-1): after the first accepted value, no",
                    "enum LoadCause { sync }",
                ]) + "\n",
                "feat: add load cause (owner, 2026-12-16) used to fall back",
            )
            _commit_file(
                repo,
                "lib/ui2/screens/home_load.dart",
                "/// Home's reads, in one place (owner, 2026-12-16): one load model per screen.\nclass HomeLoad {}\n",
                "feat: add home load model (not yet on main)",
            )
            _commit_file(
                repo,
                "test/loading_quiet_day_test.dart",
                "\n".join([
                    "void main() {",
                    "  // why: the quiet experiment cannot relabel yesterday's accepted figure as",
                    "  // (owner Q-20). Adapted from dc8eb0dfb's test, Home only.",
                    "  test('Home quiet day removes stale figures', () {});",
                    "}",
                ]) + "\n",
                "test: witness quiet flag on Home",
            )
            _commit_file(
                repo,
                "test/loading_unkeyed_region_test.dart",
                "\n".join([
                    "// A region under a ShownScope with no section key used to fall back to the",
                    "// unmasked legacy path without a word.",
                    "void main() {}",
                ]) + "\n",
                "test: assert unkeyed regions",
            )
            _commit_file(
                repo,
                "lib/data/notes.dart",
                "\n".join([
                    "// LOGGING ONLY for now: no notification.",
                    "// Adapter not yet implemented for second hardware revision.",
                    "// Keeps the shim until the migration lands.",
                    "// Keeps the shim until #42 merges.",
                    "// Fixed after commit 1f85b10 returned null.",
                    "// Sleep tab only.",
                    "int note() => 1;",
                ]) + "\n",
                "chore: notes",
            )
            _commit_file(
                repo,
                "test/rollout_name_test.dart",
                "void main() {\n  test('for now skips pass until branch ships', () {});\n}\n",
                "test: rollout name check",
            )

            proc = _run_scan(repo, "--base", base, "--json")
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            hits = json.loads(proc.stdout)["hits"]

            # Commit messages must never emit rollout hits (and none of these carry spec ids).
            commit_hits = [h for h in hits if h["kind"] == "commit"]
            self.assertEqual(commit_hits, [], commit_hits)

            rollout_hits = {(h["path"], h["line"], h["word"]) for h in hits if h["list"] == "rollout"}
            self.assertIn(("lib/ui2/skeleton/shown.dart", 1, "trial"), rollout_hits)
            self.assertIn(("lib/ui2/skeleton/shown.dart", 1, "Home only"), rollout_hits)
            self.assertIn(("lib/ui2/skeleton/load_cause.dart", 1, "Off by default upstream"), rollout_hits)
            self.assertIn(("lib/ui2/skeleton/load_cause.dart", 2, "Everything-quiet experiment"), rollout_hits)
            self.assertIn(("lib/ui2/screens/home_load.dart", 1, "(owner, 2026-12-16)"), rollout_hits)
            self.assertIn(("test/loading_quiet_day_test.dart", 2, "the quiet experiment"), rollout_hits)
            self.assertIn(("test/loading_quiet_day_test.dart", 3, "Adapted from dc8eb0dfb"), rollout_hits)
            self.assertIn(("test/loading_quiet_day_test.dart", 3, "Home only"), rollout_hits)
            self.assertIn(("test/loading_unkeyed_region_test.dart", 1, "used to fall"), rollout_hits)
            self.assertIn(("lib/data/notes.dart", 1, "for now"), rollout_hits)
            self.assertIn(("lib/data/notes.dart", 2, "not yet implemented"), rollout_hits)
            self.assertIn(("lib/data/notes.dart", 3, "until the migration lands"), rollout_hits)
            self.assertIn(("lib/data/notes.dart", 4, "until #42 merges"), rollout_hits)
            self.assertIn(("lib/data/notes.dart", 5, "1f85b10"), rollout_hits)
            self.assertIn(("lib/data/notes.dart", 6, "Sleep tab only"), rollout_hits)

            test_name_rollout = {(h["path"], h["word"]) for h in hits if h["kind"] == "test_name" and h["list"] == "rollout"}
            self.assertIn(("test/rollout_name_test.dart", "for now"), test_name_rollout)
            self.assertIn(("test/rollout_name_test.dart", "until branch ships"), test_name_rollout)

            # Existing spec hits on the same lines must still be reported alongside rollout hits.
            spec_words = {(h["path"], h["word"]) for h in hits if h["list"] == "spec"}
            self.assertIn(("lib/ui2/skeleton/load_cause.dart", "Q-1"), spec_words)
            self.assertIn(("test/loading_quiet_day_test.dart", "Q-20"), spec_words)

    def test_rollout_cleaned_comments_and_domain_uses_produce_zero_hits(self):
        # WHY: domain uses ("a multi-key trial", "the simultaneous-H10 experiment",
        # "a trial comparing detailed logs", haptic probe trials, runtime "not yet valid",
        # "until the read lands", passive "is used to", BLE UUIDs, "Android only",
        # "Vitals only swaps...") and cleaned comments must not trigger false hits.
        # catches: overly broad rollout regexes firing on domain prose or clean code
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "lib/ui2/skeleton/shown.dart",
                "\n".join([
                    "// THE APP'S DISPLAY LAYER FOR LOADED VALUES.",
                    "/// A legacy refresh keeps its retained value current until the read lands.",
                    "class Shown {}",
                ]) + "\n",
                "feat: clean shown display layer",
            )
            _commit_file(
                repo,
                "lib/ui2/skeleton/load_cause.dart",
                "\n".join([
                    "/// text, per-figure fades. Off by default; off, screens converted",
                    "/// Quiet after the first load: once a section has an accepted value, no",
                    "enum LoadCause { sync }",
                ]) + "\n",
                "feat: clean load cause comments",
            )
            _commit_file(
                repo,
                "lib/ui2/screens/home_load.dart",
                "\n".join([
                    "/// Home's reads, in one place: one load model per screen.",
                    "/// Owner: this model owns Home's request state (day, days, token, sections).",
                    "// Vitals only swaps recovery and strain for resting HR and HRV.",
                    "// This screen only draws what it published.",
                    "class HomeLoad {}",
                ]) + "\n",
                "feat: clean home load model",
            )
            _commit_file(
                repo,
                "lib/ui2/skeleton/async_section.dart",
                "// where render geometry is not yet valid (a sliver child has no position).\nclass AsyncSection {}\n",
                "feat: check geometry after frame",
            )
            _commit_file(
                repo,
                "lib/domain_uses.dart",
                "\n".join([
                    "// BLE pairing runs a multi-key trial before giving up.",
                    "// Confirmed in the simultaneous-H10 experiment, second reason to happen.",
                    "// A meal with no macros is valid: a trial comparing detailed logs.",
                    "/// Executed — three controlled trials, 2026-08-19/20, plus zero event-57s.",
                    "// Direct trial of per-subject personalization for wrist-PPG staging.",
                    "/// One trial: [commands] single buzzes, [spacingMs] apart.",
                    "/// Rest after every trial: the motor cools, and trials do not overlap.",
                    "/// Two that did score is quietly a different experiment with different variance.",
                    "// Used to validate input bounds; the key is used to encrypt the payload.",
                    "// Channels are merged upstream (`pinetime.dart`) with no marker.",
                    "// Android only: iOS exposes no unpair API. Tests only.",
                    "// Onboarding offers \"Skip for now\" as the only way back.",
                    "// BLE UUIDs 0000180d, 6e40fff0…, fd4b0001-0000, hex 0x1a2b3c4d, color #1a2b3c4d.",
                    "// Reference https://example.com/commits/1a2b3c4d and doi:10.1371/journal.pone.0169616.",
                    "int ok() => 1;",
                ]) + "\n",
                "Trial one loading interface on Home (for now, until PR lands)",
            )
            _commit_file(
                repo,
                "test/loading_quiet_day_test.dart",
                "\n".join([
                    "void main() {",
                    "  // why: quiet loading must never relabel yesterday's accepted figure as",
                    "  test('a Slow inside a keyed Slow takes its section, one mask only', () {});",
                    "  test('groups readings by owner', () {});",
                    "}",
                ]) + "\n",
                "test: clean quiet day and owner grouping tests",
            )

            proc = _run_scan(repo, "--base", base)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(proc.stdout.strip(), "")

    def test_rollout_honors_lexicon_config_inline_and_cli_overrides(self):
        # WHY: rollout hits must obey the exact same four override paths as process
        # and spec hits, and bare inline markers without a reason must still fail.
        # catches: bypassing repo_allowed, inline allow, or --allow for rollout hits
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            base = _git(repo, "rev-parse", "HEAD").strip()
            _commit_file(
                repo,
                "lib/a.dart",
                "\n".join([
                    "// Keep fallback for now // phase-name-scan: allow staged migration",
                    "// phase-name-scan: allow pinned commit hash",
                    "// Verified against commit 1f85b10 on hardware.",
                    "// phase-name-scan: allow",
                    "// Keep shim until the refactor lands.",
                    "// Off by default upstream; legacy path.",
                    "// Display layer (trial).",
                    "int a() => 1;",
                ]) + "\n",
                "feat: add rollout notes",
            )
            # Without repo config, lexicon, or --allow: lines 5, 6 and 7 must fail;
            # lines 1 and 3 are inline-allowed, while line 4's bare marker is ignored.
            first = _run_scan(repo, "--base", base, "--json")
            self.assertEqual(first.returncode, 1, first.stdout)
            words = {(h["line"], h["list"], h["word"]) for h in json.loads(first.stdout)["hits"]}
            self.assertEqual(
                words,
                {
                    (5, "rollout", "until the refactor lands"),
                    (6, "rollout", "Off by default upstream"),
                    (7, "rollout", "trial"),
                },
            )

            # Project lexicon allows `trial` automatically.
            _commit_file(
                repo,
                "docs/lexicon.md",
                "# Lexicon\n\n- **Trial** — a single controlled hardware probe run.\n",
                "docs: define trial in project lexicon",
            )
            lex = _run_scan(repo, "--base", base, "--json")
            self.assertEqual(lex.returncode, 1, lex.stdout)
            words_lex = {(h["line"], h["word"]) for h in json.loads(lex.stdout)["hits"]}
            self.assertEqual(
                words_lex,
                {
                    (5, "until the refactor lands"),
                    (6, "Off by default upstream"),
                },
            )

            # `.phase-name-scan` can allow a rollout canonical category ("upstream").
            _commit_file(repo, ".phase-name-scan", "upstream\n", "chore: allow upstream")
            second = _run_scan(repo, "--base", base, "--json")
            self.assertEqual(second.returncode, 1, second.stdout)
            words2 = {(h["line"], h["word"]) for h in json.loads(second.stdout)["hits"]}
            self.assertEqual(words2, {(5, "until the refactor lands")})

            # CLI `--allow` suppresses the remaining rollout hit.
            third = _run_scan(repo, "--base", base, "--allow", r"until the refactor lands")
            self.assertEqual(third.returncode, 0, third.stdout + third.stderr)

    def test_list_words_includes_rollout_list(self):
        # WHY: callers inspecting derived rules via `--list-words` (plain or JSON)
        # need visibility into the rollout rule set alongside process and spec.
        # catches: omitting rollout rules from `--list-words`
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            plain = _run_scan(repo, "--list-words")
            self.assertEqual(plain.returncode, 0, plain.stderr)
            self.assertIn("rollout:", plain.stdout)
            js = _run_scan(repo, "--list-words", "--json")
            self.assertEqual(js.returncode, 0, js.stderr)
            data = json.loads(js.stdout)
            self.assertIn("rollout_rules", data)
            self.assertGreaterEqual(len(data["rollout_rules"]), 8)


if __name__ == "__main__":
    unittest.main()
