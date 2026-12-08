"""
Sieve-Core — tests for the public text check.

What is fixed here:
  - The version agrees across pyproject.toml, the module, CHANGELOG.md and
    the README titles.
  - The public text of the current tree passes tools/check_public_text.py.
  - Every kind of finding turns the check red (one input per kind), and
    plain text stays green.
  - The per-file baseline for the code files can only go down: more
    findings than the baseline are red, and a baseline larger than the
    real count is red.
  - The extra patterns (a file named by an environment variable) are
    applied and never echo the matched text.
  - No rules document is stored in the repository.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))

import sieve_core  # noqa: E402

CHECKER = REPO / "tools" / "check_public_text.py"
README_TITLE = "# Sieve-Core (v%s-MVP)" % sieve_core.__version__


def load_checker():
    spec = importlib.util.spec_from_file_location("check_public_text",
                                                  CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_checker(args=None):
    cmd = [sys.executable, str(CHECKER)] + [str(a) for a in (args or [])]
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", env=env)


def write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class VersionPins(unittest.TestCase):
    def test_version_sources_agree(self):
        pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
        match = re.search(r'^version = "([^"]+)"', pyproject, re.M)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), sieve_core.__version__)

        changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        match = re.search(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.M)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), sieve_core.__version__)

        for name in ("README.md", "README.ja.md"):
            text = (REPO / name).read_text(encoding="utf-8")
            self.assertIn(README_TITLE, text, name)
            self.assertEqual(text.count(README_TITLE), 1, name)


class CurrentTreePasses(unittest.TestCase):
    def test_checker_exits_zero_on_repo(self):
        proc = run_checker()
        self.assertEqual(proc.returncode, 0,
                         f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn("violations 0", proc.stdout)

    def test_default_scan_covers_the_public_files(self):
        mod = load_checker()
        findings, scanned = mod.scan_repo(REPO)
        self.assertEqual(findings, [])
        names = {p.relative_to(REPO).as_posix() for p in scanned}
        for expected in ("README.md", "README.ja.md", "CHANGELOG.md",
                         "pyproject.toml", "sieve_core.py",
                         "test_v1_3_0_probes.py"):
            self.assertIn(expected, names)
        self.assertIn("tools/check_public_text.py", names)
        self.assertIn("test_public_text.py", names)
        self.assertIn(".github/workflows/release.yml", names)

    def test_baseline_is_a_plain_mapping_of_counts(self):
        data = json.loads((REPO / "tools" /
                           "public_text_baseline.json").read_text("utf-8"))
        self.assertIsInstance(data, dict)
        for key, value in data.items():
            self.assertIsInstance(key, str)
            self.assertIsInstance(value, int)
            self.assertGreaterEqual(value, 0)


class EachKindTurnsRed(unittest.TestCase):
    """One input per kind of finding; each must turn the check red."""

    RED_INPUTS = [
        ("dev_environment", "Measured on a sandbox."),
        ("dev_environment", "Saved to /Users/someone/work."),
        ("dev_environment", "Saved to /home/someone/work."),
        ("dev_environment", "Saved to C:\\Users\\someone\\work."),
        ("section_ref", "See §3.1 for details."),
        ("dated_decision", "Changed by the 2026-11-23 decision."),
        ("dated_decision", "2026-11-23 の決定により変更。"),
        ("vendor_suffix", "ExampleApp-style notes"),
        ("vendor_suffix", "ExampleApp-like notes"),
        ("vendor_suffix", "ExampleApp風のノート"),
        ("vendor_suffix", "ExampleApp 風のノート"),
        ("placeholder", "TODO: fill in."),
        ("test_number", "Added NT-T13 for this."),
    ]

    def test_each_input_is_flagged_through_text_option(self):
        for token, text in self.RED_INPUTS:
            with tempfile.TemporaryDirectory() as td:
                probe = write(td, "probe.txt", text + "\n")
                proc = run_checker(["--text", probe])
                self.assertEqual(proc.returncode, 1, (token, text,
                                                      proc.stdout))
                self.assertIn(token, proc.stdout, text)
                self.assertIn("probe.txt", proc.stdout)

    def test_plain_text_stays_green(self):
        samples = [
            "Added: a getting-started screen. Fixed: a heading overlap.",
            "北風が吹く。 style guide. likely and unlikely words.",
            "この検ふるいは関係を観測できます。",
            "Release 1.3.0 of 2026-12-08 is the fifth one.",
        ]
        for text in samples:
            with tempfile.TemporaryDirectory() as td:
                probe = write(td, "ok.txt", text + "\n")
                proc = run_checker(["--text", probe])
                self.assertEqual(proc.returncode, 0, (text, proc.stdout))

    def test_commit_message_text_is_checked_like_any_text(self):
        with tempfile.TemporaryDirectory() as td:
            clean = write(td, "clean.txt",
                          "fix: heading overlap\n\nThe sidebar heading no "
                          "longer overlaps the page name.\n")
            self.assertEqual(run_checker(["--text", clean]).returncode, 0)
            dirty = write(td, "dirty.txt",
                          "fix: rename heading\n\n- measured 2026-11-23 on "
                          "/home/someone\n")
            self.assertEqual(run_checker(["--text", dirty]).returncode, 1)

    def test_usage_errors_exit_two(self):
        self.assertEqual(run_checker(["--nonsense"]).returncode, 2)
        self.assertEqual(run_checker(["--text"]).returncode, 2)
        self.assertEqual(
            run_checker(["--text", "no-such-file.txt"]).returncode, 2)


class BaselineAndScopes(unittest.TestCase):
    """The scan of a repository tree: scopes and the baseline."""

    def setUp(self):
        self.mod = load_checker()

    def _repo(self, td, *, code="x = 1\n", readme="# Title\n",
              changelog="## [0.2.0] - 2026-12-01\n\n- Added a feature.\n"):
        write(td, "README.md", readme)
        write(td, "CHANGELOG.md", changelog)
        write(td, "sieve_core.py", code)

    def test_document_findings_are_zero_tolerance(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, readme="# Title\n\nSee §2 for details.\n")
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual([f[2] for f in findings], ["section_ref"])

    def test_test_numbers_are_flagged_in_documents_only(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, readme="# Title\n\nCovered by NT-T01.\n")
            write(td, "probe_lane.py",
                  '"""NT-T01: a test description."""\n')
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual([(f[0], f[2]) for f in findings],
                             [("README.md", "test_number")])

    def test_only_the_newest_changelog_section_is_checked(self):
        old = ("## [0.2.0] - 2026-12-01\n\n- Added a feature.\n\n"
               "## [0.1.0] - 2026-11-29\n\n- Fixed as in §2.\n")
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, changelog=old)
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual(findings, [])
        newest = ("## [0.2.0] - 2026-12-01\n\n- Fixed as in §2.\n")
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, changelog=newest)
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual([f[2] for f in findings], ["section_ref"])
            self.assertEqual(findings[0][1], 3)

    def test_code_findings_above_the_baseline_are_red(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, code="# see §4 of the document\nx = 1\n")
            findings, _ = self.mod.scan_repo(td)
            tokens = [f[2] for f in findings]
            self.assertIn("section_ref", tokens)
            self.assertIn("over_baseline", tokens)

    def test_code_findings_within_the_baseline_pass(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, code="# see §4 of the document\nx = 1\n")
            write(td, "tools/public_text_baseline.json",
                  '{"sieve_core.py": 1}\n')
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual(findings, [])

    def test_a_baseline_above_the_real_count_is_red(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td)
            write(td, "tools/public_text_baseline.json",
                  '{"sieve_core.py": 2}\n')
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual([f[2] for f in findings], ["stale_baseline"])

    def test_exempt_files_are_not_scanned(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td)
            write(td, "test_public_text.py", "# see §1\n")
            write(td, "tools/check_public_text.py", "# see §1\n")
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual(findings, [])


class ExtraPatterns(unittest.TestCase):
    """Patterns kept outside the repository, passed through a file."""

    def _run(self, probe, extra):
        env = dict(os.environ)
        env["PUBLIC_TEXT_EXTRA_PATTERNS"] = str(extra)
        return subprocess.run(
            [sys.executable, str(CHECKER), "--text", str(probe)],
            capture_output=True, text=True, encoding="utf-8", env=env)

    def test_extra_pattern_turns_a_clean_text_red(self):
        with tempfile.TemporaryDirectory() as td:
            extra = write(td, "extra.txt",
                          "# comment\n\nsecret_demo=ExampleSecretWord\n")
            probe = write(td, "p.txt",
                          "A line with ExampleSecretWord inside.\n")
            proc = self._run(probe, extra)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertIn("secret_demo", proc.stdout)

    def test_extra_pattern_never_echoes_the_matched_text(self):
        with tempfile.TemporaryDirectory() as td:
            extra = write(td, "extra.txt", "secret_demo=ExampleSecretWord\n")
            probe = write(td, "p.txt",
                          "A line with ExampleSecretWord inside.\n")
            proc = self._run(probe, extra)
            self.assertNotIn("ExampleSecretWord", proc.stdout + proc.stderr)

    def test_extra_patterns_apply_to_the_repository_scan(self):
        mod = load_checker()
        with tempfile.TemporaryDirectory() as td:
            write(td, "README.md", "# Title\n\nExampleSecretWord here.\n")
            write(td, "CHANGELOG.md",
                  "## [0.1.0] - 2026-12-01\n\n- Added.\n")
            extra = write(td, "extra.txt", "secret_demo=ExampleSecretWord\n")
            old = os.environ.get("PUBLIC_TEXT_EXTRA_PATTERNS")
            os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"] = str(extra)
            try:
                findings, _ = mod.scan_repo(td)
            finally:
                if old is None:
                    del os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"]
                else:
                    os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"] = old
            self.assertEqual([(f[0], f[2]) for f in findings],
                             [("README.md", "secret_demo")])


class Scaffold(unittest.TestCase):
    def test_no_rules_document_is_stored(self):
        for path in REPO.glob("**/*"):
            if ".git" in path.parts:
                continue
            self.assertNotIn("public-text-rules", path.name, str(path))

    def test_checker_lives_in_tools_only(self):
        self.assertTrue(CHECKER.exists())
        self.assertFalse((REPO / "check_public_text.py").exists())
        self.assertTrue((REPO / "tools" /
                         "public_text_baseline.json").exists())

    def test_the_release_workflow_passes_the_extra_patterns_secret(self):
        workflows = REPO / ".github" / "workflows"
        if not workflows.is_dir():
            self.skipTest("workflow files are not part of the sdist")
        text = (workflows / "release.yml").read_text(encoding="utf-8")
        self.assertIn("PUBLIC_TEXT_EXTRA_PATTERNS", text)


if __name__ == "__main__":
    unittest.main()
