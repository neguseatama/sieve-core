"""
Probe for the sieve-core v1.4.0 lane: the installed distribution
(CO4-T11, gated).

The probe builds the wheel from the repository, installs it into a clean
virtual environment with no network and no other packages, and checks
that the installed `sieve-core` command runs the three new commands —
`verify`, `diff` and `explain` — with the same results as the in-tree
command, next to the self-check and the bundled-sample run of the older
probe.

The wheel is built in an isolated build environment, so pip honors the
build-system `requires = setuptools>=77.0` floor on its own.

The probe runs only when the environment variable `CORE_DIST_TESTS` is
`1`; the regular discovery run skips it, and the CI distribution job
sets the variable. Standard Library Only (Zero-Dependencies).
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import sieve_core  # noqa: E402

GATED = os.environ.get("CORE_DIST_TESTS") == "1"


def _console_script(venv_dir):
    """The `sieve-core` console script inside a fresh virtual environment."""
    if os.name == "nt":
        return venv_dir / "Scripts" / "sieve-core.exe"
    return venv_dir / "bin" / "sieve-core"


def _run(script, *args):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [str(script)] + [str(a) for a in args],
        capture_output=True, text=True, encoding="utf-8", env=env,
        timeout=300)


class TestCo4T11InstalledDistribution(unittest.TestCase):
    """CO4-T11: the wheel installs clean and the three commands work from
    it in a separate folder."""

    @unittest.skipUnless(GATED, "runs only with CORE_DIST_TESTS=1")
    def test_co4_t11_wheel_installs_and_the_commands_work(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            dist = work / "dist"
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"

            build = subprocess.run(
                [sys.executable, "-m", "pip", "wheel", "--no-deps",
                 "-w", str(dist), str(REPO_ROOT)],
                capture_output=True, text=True, encoding="utf-8", env=env,
                timeout=600)
            self.assertEqual(build.returncode, 0, build.stderr[-2000:])
            wheels = list(dist.glob("sieve_core_engine-*.whl"))
            self.assertEqual(len(wheels), 1, wheels)

            venv_dir = work / "clean-venv"
            venv.create(str(venv_dir), with_pip=True)
            venv_python = (venv_dir / "Scripts" / "python.exe" if os.name == "nt"
                           else venv_dir / "bin" / "python")
            install = subprocess.run(
                [str(venv_python), "-m", "pip", "install", "--no-index",
                 "--no-deps", str(wheels[0])],
                capture_output=True, text=True, encoding="utf-8", env=env,
                timeout=600)
            self.assertEqual(install.returncode, 0, install.stderr[-2000:])

            script = _console_script(venv_dir)
            self.assertTrue(script.exists(), script)

            check = _run(script, "--self-check")
            self.assertEqual(check.returncode, 0,
                             check.stdout + check.stderr)
            self.assertEqual(check.stdout, "self-check: ok\n")

            src = work / "SAMPLE.jsonl"
            src.write_text(sieve_core._SAMPLE_JSONL, encoding="utf-8")
            out_a = work / "A.json"
            run = _run(script, "run", src, "-o", out_a, "--sync-window", "60")
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(
                run.stdout, "run: 7 items, 2 facts (%s)\n" % out_a)
            self.assertEqual(out_a.read_bytes(),
                             sieve_core._SELF_CHECK_EXPECTED.encode("utf-8"))

            verify = _run(script, "verify", src, out_a)
            self.assertEqual(verify.returncode, 0,
                             verify.stdout + verify.stderr)
            self.assertEqual(verify.stdout, "verify: reproduced\n")

            out_b = work / "B.json"
            run_b = _run(script, "run", src, "-o", out_b,
                         "--sync-window", "10", "--sigmoid-k0", "2.0")
            self.assertEqual(run_b.returncode, 0, run_b.stdout + run_b.stderr)

            difference = _run(script, "diff", out_a, out_b)
            self.assertEqual(difference.returncode, 1,
                             difference.stdout + difference.stderr)
            report = json.loads(difference.stdout)
            self.assertEqual(report["facts"],
                             {"changed": 2, "only_a": 0, "only_b": 0,
                              "same": 0})
            self.assertTrue(report["input_same"])
            # A carries the default thresholds and B the value its run
            # was given, so the params block names both settings that
            # moved — the inflection point and the two windows.
            self.assertEqual(report["params"],
                             {"sigmoid_k0": {"a": 1.5, "b": 2.0},
                              "sync_window": {"a": 60, "b": 10}})

            same = _run(script, "diff", out_a, out_a)
            self.assertEqual(same.returncode, 0, same.stdout + same.stderr)

            story = _run(script, "explain", out_a, "FACT-001",
                         "--input", src)
            self.assertEqual(story.returncode, 0,
                             story.stdout + story.stderr)
            answer = json.loads(story.stdout)
            self.assertEqual(answer["fact_id"], "FACT-001")
            self.assertEqual(answer["independent_sources_count"], 3)
            self.assertEqual(answer["independent_sources_unit"],
                             "author_roles")
            self.assertEqual(answer["confidence_score"], 0.989)

            missing = _run(script, "explain", out_a, "FACT-009",
                           "--input", src)
            self.assertEqual(missing.returncode, 1)
            self.assertEqual(missing.stdout, "")
            self.assertEqual(missing.stderr, "fact_not_found\n")


if __name__ == "__main__":
    unittest.main()
