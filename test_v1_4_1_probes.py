"""
Probes for the sieve-core v1.4.1 lane (CO5-T01..T06, red-first).
Standard Library Only (Zero-Dependencies).

The lane fixes what the result document records. Up to 1.4.0, `run`
wrote the default thresholds into `params` no matter what the command
line or the engine arguments carried (`relation_mode` and `sync_window`
were the only settings that recorded their actual values), so `verify`
could not reproduce a document made with non-default options and `diff`
could not name the threshold that moved. From 1.4.1 on, `params` holds
the values the run actually used, whether they came from the command
line or from the engine arguments.

The expected values are measured against the bundled seven-item sample:
B (`--sync-window 10 --sigmoid-k0 2.0`) scores 0.9526 / 0.5, K
(`--sigmoid-alpha 4.0 --sigmoid-k0 2.5 --density-threshold 0.4`) scores
0.8808 / 0.1192, D (`--density-threshold 0.9`) keeps no item, E
(`--exact-sim-threshold 0.99`) and R (`--relation-mode references`)
keep the default split, J (`--jaccard-merge-threshold 0.9`) splits the
pier fact in two. Every one of those documents verifies as
`reproduced`. The default run keeps the 1.4.0 bytes except for the
engine version label, and a document as 1.4.0 wrote it from non-default
options (its `params` holding the defaults) verifies as `changed`.

The probes reach every name through the module object, so at red time
each probe fails on its own instead of the whole file erroring at import.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import sieve_core  # noqa: E402

SAMPLE_SHA256 = ("312e85c856734b742c00cbb4e5cbc4afc75ae7c33cd435115d4b95"
                 "6ad2d5ee3d")


def _serialize(document):
    """The document as file bytes: keys ascending, two-space indent."""
    return json.dumps(document, ensure_ascii=False, sort_keys=True,
                      indent=2) + "\n"


# The params block of a default run, as 1.4.0 and 1.4.1 both write it.
_DEFAULT_PARAMS = {
    "density_threshold": 0.35,
    "exact_sim_threshold": 0.65,
    "jaccard_merge_threshold": 0.15,
    "relation_mode": "similarity",
    "sigmoid_alpha": 3.0,
    "sigmoid_k0": 1.5,
    "sync_window": None,
}

# Every run of the lane request and the params the document must carry:
# the values the run was given, not the defaults. (CO5-T01 pins them all.)
_REQUEST_RUNS = (
    ("B", ("--sync-window", 10, "--sigmoid-k0", 2.0),
     dict(_DEFAULT_PARAMS, sync_window=10, sigmoid_k0=2.0)),
    ("K", ("--sigmoid-alpha", 4.0, "--sigmoid-k0", 2.5,
           "--density-threshold", 0.4),
     dict(_DEFAULT_PARAMS, sigmoid_alpha=4.0, sigmoid_k0=2.5,
          density_threshold=0.4)),
    ("D", ("--density-threshold", 0.9),
     dict(_DEFAULT_PARAMS, density_threshold=0.9)),
    ("E", ("--exact-sim-threshold", 0.99),
     dict(_DEFAULT_PARAMS, exact_sim_threshold=0.99)),
    ("J", ("--jaccard-merge-threshold", 0.9),
     dict(_DEFAULT_PARAMS, jaccard_merge_threshold=0.9)),
    ("R", ("--relation-mode", "references"),
     dict(_DEFAULT_PARAMS, relation_mode="references")),
)

# The result document of the bundled sample from a plain default run, as
# the 1.4.0 release wrote it. The 1.4.1 tree must reproduce these bytes
# with only the engine version label moved to the release version.
_PINNED_140_RUN = """{
  "engine": {
    "name": "sieve-core",
    "version": "1.4.0"
  },
  "facts": [
    {
      "cites": null,
      "confidence_score": 0.989,
      "cycles": null,
      "fact_id": "FACT-001",
      "independent_sources_count": 3,
      "item_ids": [
        "a1",
        "a2",
        "a3",
        "c1",
        "m1"
      ],
      "representative_content": "Pier road closed till Friday, city says.",
      "synchrony": null
    },
    {
      "cites": null,
      "confidence_score": 0.8176,
      "cycles": null,
      "fact_id": "FACT-002",
      "independent_sources_count": 2,
      "item_ids": [
        "z1",
        "z2"
      ],
      "representative_content": "Ferry adds two night crossings today.",
      "synchrony": null
    }
  ],
  "params": {
    "density_threshold": 0.35,
    "exact_sim_threshold": 0.65,
    "jaccard_merge_threshold": 0.15,
    "relation_mode": "similarity",
    "sigmoid_alpha": 3.0,
    "sigmoid_k0": 1.5,
    "sync_window": null
  },
  "record": {
    "input_items": 7,
    "input_sha256": "312e85c856734b742c00cbb4e5cbc4afc75ae7c33cd435115d4b956ad2d5ee3d"
  },
  "stats": {
    "cycle_count": 0,
    "dropped": [],
    "extracted_facts_count": 2,
    "filtered_input_count": 7,
    "raw_input_count": 7,
    "references_dropped": 0,
    "scc_count": 0,
    "self_references_ignored": 0,
    "sync_window": null,
    "timestamped_items": 7
  }
}
"""


def _run_cli(*args, env_extra=None):
    """Run the module as a script; streams are UTF-8 on every platform."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "sieve_core.py")]
        + [str(a) for a in args],
        capture_output=True, text=True, encoding="utf-8",
        env=env, timeout=300,
    )


def _write_sample(directory, name="SAMPLE.jsonl"):
    """Write the bundled sample corpus as one JSON object per line."""
    rows = []
    for line in sieve_core._SAMPLE_JSONL.splitlines():
        if line.strip():
            rows.append(line)
    path = Path(directory) / name
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(rows) + "\n")
    return path


def _run_request(directory):
    """The plain default document plus every run of the request.

    Returns (input path, {name: document path}) — A from the defaults,
    and one document per entry of _REQUEST_RUNS.
    """
    src = _write_sample(directory)
    outputs = {"A": Path(directory) / "A.json"}
    proc = _run_cli("run", src, "-o", outputs["A"])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for name, opts, _params in _REQUEST_RUNS:
        out = Path(directory) / ("%s.json" % name)
        proc = _run_cli("run", src, "-o", out, *opts)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        outputs[name] = out
    return src, outputs


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _stdout_json(proc):
    """The command's JSON report, parsed from its standard output."""
    return json.loads(proc.stdout)


class TestCo5T01RecordedParams(unittest.TestCase):
    """CO5-T01: `run` records the values it actually used in `params`,
    for every setting and from the command line."""

    def test_co5_t01_params_hold_the_values_the_run_used(self):
        with tempfile.TemporaryDirectory() as td:
            _src, outputs = _run_request(td)
            for name, _opts, params in _REQUEST_RUNS:
                with self.subTest(run=name):
                    document = _read_json(outputs[name])
                    self.assertEqual(document["params"], params)
            # The default run keeps the default values.
            document = _read_json(outputs["A"])
            self.assertEqual(document["params"], _DEFAULT_PARAMS)
            # The thresholds stay numbers (floats), not strings.
            self.assertIsInstance(document["params"]["sigmoid_k0"], float)

    def test_co5_t01_scores_move_with_the_requested_options(self):
        # The measured scores of the request runs: the computation itself
        # was never broken, only the recording.
        scores = {
            "A": [0.989, 0.8176],
            "B": [0.9526, 0.5],
            "K": [0.8808, 0.1192],
            "D": [],
            "E": [0.989, 0.8176],
            "J": [0.8176, 0.8176, 0.1824],
            "R": [0.989, 0.8176],
        }
        with tempfile.TemporaryDirectory() as td:
            _src, outputs = _run_request(td)
            for name, expected in scores.items():
                with self.subTest(run=name):
                    document = _read_json(outputs[name])
                    self.assertEqual(
                        [fact["confidence_score"]
                         for fact in document["facts"]], expected)


class TestCo5T02VerifyReproduces(unittest.TestCase):
    """CO5-T02: every document made with non-default options verifies as
    `reproduced` (exit 0)."""

    def test_co5_t02_verify_reproduces_every_requested_run(self):
        with tempfile.TemporaryDirectory() as td:
            src, outputs = _run_request(td)
            for name in ("B", "K", "D", "E", "J", "R"):
                with self.subTest(run=name):
                    proc = _run_cli("verify", src, outputs[name])
                    self.assertEqual(proc.returncode, 0,
                                     proc.stdout + proc.stderr)
                    self.assertEqual(proc.stdout, "verify: reproduced\n")
                    self.assertEqual(proc.stderr, "")


class TestCo5T03DiffNamesTheThreshold(unittest.TestCase):
    """CO5-T03: `diff A.json B.json` names both settings that moved."""

    def test_co5_t03_diff_params_carry_both_moved_settings(self):
        with tempfile.TemporaryDirectory() as td:
            _src, outputs = _run_request(td)
            proc = _run_cli("diff", outputs["A"], outputs["B"])
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual(proc.stderr, "")
            report = _stdout_json(proc)
            self.assertEqual(report["params"], {
                "sigmoid_k0": {"a": 1.5, "b": 2.0},
                "sync_window": {"a": None, "b": 10},
            })
            self.assertTrue(report["input_same"])
            self.assertEqual(report["facts"],
                             {"changed": 2, "only_a": 0, "only_b": 0,
                              "same": 0})

    def test_co5_t03_diff_a_a_stays_empty_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as td:
            _src, outputs = _run_request(td)
            proc = _run_cli("diff", outputs["A"], outputs["A"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(_stdout_json(proc), {
                "changed": [],
                "facts": {"changed": 0, "only_a": 0, "only_b": 0, "same": 2},
                "input_same": True,
                "params": {},
            })


class TestCo5T04ApiMatchesCli(unittest.TestCase):
    """CO5-T04: the engine arguments and the command line record the same
    `params` — the same run through both paths writes the same bytes."""

    def test_co5_t04_api_and_cli_record_the_same_params(self):
        engine = sieve_core.SieveCoreEngine(
            density_threshold=0.35, exact_sim_threshold=0.65,
            jaccard_merge_threshold=0.15, sigmoid_alpha=3.0,
            sigmoid_k0=2.0)
        document_text, issues, document = sieve_core._run_pipeline(
            sieve_core._SAMPLE_JSONL, engine, "similarity", 10)
        self.assertIsNone(issues)
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "B.json"
            proc = _run_cli("run", src, "-o", out,
                            "--sync-window", 10, "--sigmoid-k0", 2.0)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            cli_text = out.read_text(encoding="utf-8")
            cli_document = _read_json(out)
        self.assertEqual(document["params"]["sigmoid_k0"], 2.0)
        self.assertEqual(document["params"]["sync_window"], 10)
        self.assertEqual(document["params"], cli_document["params"])
        self.assertEqual(document, cli_document)
        self.assertEqual(_serialize(document), cli_text)


class TestCo5T05DefaultRunKeepsThe140Bytes(unittest.TestCase):
    """CO5-T05: the default-run document keeps its 1.4.0 bytes except for
    the engine version label, and the self-check stays green."""

    def test_co5_t05_document_matches_140_except_the_version(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            document = _read_json(out)
            document["engine"]["version"] = "1.4.0"
            self.assertEqual(_serialize(document), _PINNED_140_RUN)

    def test_co5_t05_self_check_stays_green(self):
        proc = _run_cli("--self-check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout, "self-check: ok\n")
        self.assertEqual(proc.stderr, "")


class TestCo5T06OldDocumentsVerifyChanged(unittest.TestCase):
    """CO5-T06: a document as 1.4.0 wrote it from non-default options —
    its `params` holding the defaults instead of the values used —
    verifies as `changed` with `engine_version_changed` and
    `facts_changed`. The mis-recording is what the cause words report."""

    def test_co5_t06_document_written_the_140_way_verifies_changed(self):
        with tempfile.TemporaryDirectory() as td:
            src, outputs = _run_request(td)
            # B as 1.4.1 writes it records sigmoid_k0 2.0; putting the
            # default back and stamping the 1.4.0 label yields the bytes
            # the 1.4.0 release wrote for the same run.
            document = _read_json(outputs["B"])
            document["params"]["sigmoid_k0"] = 1.5
            document["engine"]["version"] = "1.4.0"
            old = Path(td) / "OLD.json"
            old.write_text(_serialize(document), encoding="utf-8")
            proc = _run_cli("verify", src, old)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual(proc.stdout,
                             "verify: changed\nengine_version_changed\n"
                             "facts_changed\n")
            self.assertEqual(proc.stderr, "")


if __name__ == "__main__":
    unittest.main()
