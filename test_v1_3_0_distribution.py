"""
Probe for the sieve-core v1.3.0 lane: the installed distribution
(CO3-T09, gated).

The probe builds the wheel from the repository, installs it into a clean
virtual environment with no network and no other packages, and checks
that the installed `sieve-core` command runs the self-check and produces
the same result document as the in-tree command for the bundled sample.

The wheel is built in an isolated build environment, so pip honors the
build-system `requires = setuptools>=77.0` floor on its own; building
with the environment setuptools instead would fail on the SPDX license
string of pyproject when the environment carries an older setuptools.

The probe runs only when the environment variable `CORE_DIST_TESTS` is
`1`; the regular discovery run skips it, and the CI distribution job
sets the variable. Standard Library Only (Zero-Dependencies).
"""

import json
import os
import shutil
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


class TestCo3T09InstalledDistribution(unittest.TestCase):
    """CO3-T09: the wheel installs clean and the command works from it."""

    @unittest.skipUnless(GATED, "runs only with CORE_DIST_TESTS=1")
    def test_co3_t09_wheel_installs_and_self_checks(self):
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

            check = subprocess.run(
                [str(script), "--self-check"],
                capture_output=True, text=True, encoding="utf-8", env=env,
                timeout=300)
            self.assertEqual(check.returncode, 0,
                             check.stdout + check.stderr)
            self.assertEqual(check.stdout, "self-check: ok\n")

            src = work / "SAMPLE.jsonl"
            src.write_text(sieve_core._SAMPLE_JSONL, encoding="utf-8")
            out = work / "OUT.json"
            run = subprocess.run(
                [str(script), "run", str(src), "-o", str(out),
                 "--sync-window", "60"],
                capture_output=True, text=True, encoding="utf-8", env=env,
                timeout=300)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout,
                             "run: 7 items, 2 facts (%s)\n" % out)
            self.assertEqual(out.read_bytes(),
                             sieve_core._SELF_CHECK_EXPECTED.encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
