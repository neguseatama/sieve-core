"""
Probes for the sieve-core v1.4.0 lane (CO4-T01..T12, red-first).
Standard Library Only (Zero-Dependencies).

The lane turns the v1.3.0 result document into a tool surface:

  - `sieve-core verify INPUT.jsonl RESULT.json` re-runs the input with the
    recorded params and compares the rebuilt document with the record:
    `reproduced` (exit 0) when the bytes match, `changed` (exit 1) with
    the cause words `input_changed`, `engine_version_changed` and
    `facts_changed` (all that apply, no duplicates, in this order).
  - `sieve-core diff A.json B.json` compares two result documents as
    JSON: facts match by their `item_ids` sets, `fact_id` is not
    compared, and item content never leaves the documents.
  - `sieve-core explain RESULT.json FACT_ID --input INPUT.jsonl` shows
    how one fact's confidence was reached: the items with their roles
    and densities, the counted source unit, the sigmoid inputs, the
    exponent and the score before and after rounding.

The expected values are the ones measured against the real engine on
the bundled seven-item sample: FACT-001 with k=3 scores 0.989 (0.9526
with k0=2.0) and FACT-002 with k=2 scores 0.8176 (0.5 with k0=2.0);
the input fingerprint is 312e85c8...d5ee3d. `run` itself keeps the
1.3.0 document except for the engine version label, which the release
bump moves to 1.4.0.

The probes reach every name through the module object, so at red time
each probe fails on its own instead of the whole file erroring at import.
"""

import json
import math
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

EXPECTED_CAUSE_WORDS = (
    "input_changed", "engine_version_changed", "facts_changed",
)
EXPECTED_RECORD_ERROR_WORDS = (
    "record_mismatch", "fact_not_found", "bad_record",
)

# The bundled sample corpus (the same seven items the command ships with).
_SAMPLE_CONTENT = {
    "a1": ("bot_1", "bot", "Pier road closed until Friday."),
    "a2": ("bot_2", "bot", "PSA: Pier road closed until Friday."),
    "a3": ("bot_3", "bot", "Pier road closed until Friday!!"),
    "c1": ("cit_1", "citizen", "Pier road closed till Friday, city says."),
    "m1": ("media_1", "media", "City: pier road closed until Friday."),
    "z1": ("media_2", "media", "Ferry adds two night crossings."),
    "z2": ("cit_2", "citizen", "Ferry adds two night crossings today."),
}
_SAMPLE_ORDER = ("a1", "a2", "a3", "c1", "m1", "z1", "z2")
_SAMPLE_TIMES = {"a1": 1000, "a2": 1002, "a3": 1003, "c1": 5000,
                 "m1": 9000, "z1": 2000, "z2": 2060}

# The B-side synchrony records (run with --sync-window 10 --sigmoid-k0 2.0).
_B_FACT1_SYNC = {
    "first": 1000, "last": 9000, "span": 8000, "timestamped": 5,
    "window": 10, "window_count": 3, "window_roles": 1, "window_start": 1000,
}
_B_FACT2_SYNC = {
    "first": 2000, "last": 2060, "span": 60, "timestamped": 2,
    "window": 10, "window_count": 1, "window_roles": 1, "window_start": 2000,
}

# The default density of each sample item (unique-character ratio).
_DENSITY = {
    "a1": 0.5666666666666667,
    "a2": 0.5714285714285714,
    "a3": 0.5483870967741935,
    "c1": 0.4,
    "m1": 0.5277777777777778,
    "z1": 0.5483870967741935,
    "z2": 0.4594594594594595,
}

_EXPECTED_DIFF_AB = {
    "changed": [
        {
            "confidence_score": {"a": 0.989, "b": 0.9526},
            "item_ids": ["a1", "a2", "a3", "c1", "m1"],
            "synchrony": {"a": None, "b": _B_FACT1_SYNC},
        },
        {
            "confidence_score": {"a": 0.8176, "b": 0.5},
            "item_ids": ["z1", "z2"],
            "synchrony": {"a": None, "b": _B_FACT2_SYNC},
        },
    ],
    "facts": {"changed": 2, "only_a": 0, "only_b": 0, "same": 0},
    "input_same": True,
    # The measured A and B documents: A carries the default thresholds
    # and B the values its run was given, so the params block names both
    # settings that moved — the inflection point and the window.
    "params": {"sigmoid_k0": {"a": 1.5, "b": 2.0},
               "sync_window": {"a": None, "b": 10}},
}

_EXPECTED_EXPLAIN_FACT1 = {
    "confidence_score": 0.989,
    "exponent": 4.5,
    "fact_id": "FACT-001",
    "independent_sources_count": 3,
    "independent_sources_unit": "author_roles",
    "items": [
        {"author_id": "bot_1", "author_role": "bot",
         "density": _DENSITY["a1"], "item_id": "a1"},
        {"author_id": "bot_2", "author_role": "bot",
         "density": _DENSITY["a2"], "item_id": "a2"},
        {"author_id": "bot_3", "author_role": "bot",
         "density": _DENSITY["a3"], "item_id": "a3"},
        {"author_id": "cit_1", "author_role": "citizen",
         "density": _DENSITY["c1"], "item_id": "c1"},
        {"author_id": "media_1", "author_role": "media",
         "density": _DENSITY["m1"], "item_id": "m1"},
    ],
    "params": {"sigmoid_alpha": 3.0, "sigmoid_k0": 1.5},
}

_EXPECTED_EXPLAIN_FACT2 = {
    "confidence_score": 0.8176,
    "exponent": 1.5,
    "fact_id": "FACT-002",
    "independent_sources_count": 2,
    "independent_sources_unit": "author_roles",
    "items": [
        {"author_id": "media_2", "author_role": "media",
         "density": _DENSITY["z1"], "item_id": "z1"},
        {"author_id": "cit_2", "author_role": "citizen",
         "density": _DENSITY["z2"], "item_id": "z2"},
    ],
    "params": {"sigmoid_alpha": 3.0, "sigmoid_k0": 1.5},
}

# The result document of the bundled sample at 1.3.0 with --sync-window 60,
# as the 1.3.0 release wrote it. The 1.4.0 tree must reproduce these bytes
# with only the engine version label moved to the release version.
_PINNED_130_SELF_CHECK = """{
  "engine": {
    "name": "sieve-core",
    "version": "1.3.0"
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
      "synchrony": {
        "first": 1000,
        "last": 9000,
        "span": 8000,
        "timestamped": 5,
        "window": 60,
        "window_count": 3,
        "window_roles": 1,
        "window_start": 1000
      }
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
      "synchrony": {
        "first": 2000,
        "last": 2060,
        "span": 60,
        "timestamped": 2,
        "window": 60,
        "window_count": 2,
        "window_roles": 2,
        "window_start": 2000
      }
    }
  ],
  "params": {
    "density_threshold": 0.35,
    "exact_sim_threshold": 0.65,
    "jaccard_merge_threshold": 0.15,
    "relation_mode": "similarity",
    "sigmoid_alpha": 3.0,
    "sigmoid_k0": 1.5,
    "sync_window": 60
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
    "sync_window": 60,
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


def _write_sample(directory, name="SAMPLE.jsonl", times=None, line_map=None):
    """Write a JSONL corpus built from the sample rows.

    `line_map` replaces whole lines (1-based line number -> text).
    """
    rows = []
    stamps = dict(_SAMPLE_TIMES)
    if times:
        stamps.update(times)
    for item_id in _SAMPLE_ORDER:
        author_id, role, content = _SAMPLE_CONTENT[item_id]
        stamp = stamps[item_id]
        rows.append(json.dumps(
            {"item_id": item_id, "author_id": author_id,
             "author_role": role, "content": content, "timestamp": stamp},
            ensure_ascii=False, sort_keys=True))
    if line_map:
        for lineno, text in line_map.items():
            rows[lineno - 1] = text
    path = Path(directory) / name
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(rows) + "\n")
    return path


def _write_corpus(directory, item_ids, name="CORPUS.jsonl"):
    """Write a JSONL corpus that keeps only the named sample rows, in the
    given order."""
    rows = []
    for item_id in item_ids:
        author_id, role, content = _SAMPLE_CONTENT[item_id]
        rows.append(json.dumps(
            {"item_id": item_id, "author_id": author_id,
             "author_role": role, "content": content,
             "timestamp": _SAMPLE_TIMES[item_id]},
            ensure_ascii=False, sort_keys=True))
    path = Path(directory) / name
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(rows) + "\n")
    return path


def _run_both(directory, sample_name="SAMPLE.jsonl", line_map=None):
    """Write the sample corpus and produce the A and B documents of the
    lane request: A with the defaults, B with --sync-window 10
    --sigmoid-k0 2.0."""
    src = _write_sample(directory, name=sample_name, line_map=line_map)
    out_a = Path(directory) / "A.json"
    out_b = Path(directory) / "B.json"
    proc_a = _run_cli("run", src, "-o", out_a)
    assert proc_a.returncode == 0, proc_a.stdout + proc_a.stderr
    proc_b = _run_cli("run", src, "-o", out_b,
                      "--sync-window", 10, "--sigmoid-k0", 2.0)
    assert proc_b.returncode == 0, proc_b.stdout + proc_b.stderr
    return src, out_a, out_b


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _stdout_json(proc):
    """The command's JSON report, parsed from its standard output."""
    return json.loads(proc.stdout)


def _rewritten_record(path, **changes):
    """A copy of a result document with whole keys replaced (a hand-edited
    record), serialized the way the command serializes documents."""
    document = _read_json(path)
    document.update(changes)
    return json.dumps(document, ensure_ascii=False, sort_keys=True,
                      indent=2) + "\n"


class TestCo4T01Verify(unittest.TestCase):
    """CO4-T01: `verify` re-runs the recorded params and compares."""

    def test_co4_t01_reproduced_exit_zero(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            proc = _run_cli("verify", src, out_a)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(proc.stdout, "verify: reproduced\n")
            self.assertEqual(proc.stderr, "")

    def test_co4_t01_changed_input_content_lists_two_causes(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            changed = _write_sample(
                td, name="CHANGED.jsonl",
                line_map={7: json.dumps(
                    {"item_id": "z2", "author_id": "cit_2",
                     "author_role": "citizen",
                     "content": "Ferry adds two extra night crossings today.",
                     "timestamp": 2060}, sort_keys=True)})
            proc = _run_cli("verify", changed, out_a)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual(
                proc.stdout, "verify: changed\ninput_changed\nfacts_changed\n")
            self.assertEqual(proc.stderr, "")

    def test_co4_t01_changed_input_timestamp_lists_one_cause(self):
        # A timestamp alone never takes part in edges, clusters or scores,
        # so the facts stay identical: only the fingerprint cause applies.
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            changed = _write_sample(td, name="LATER.jsonl",
                                    times={"z2": 9999})
            proc = _run_cli("verify", changed, out_a)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual(proc.stdout,
                             "verify: changed\ninput_changed\n")
            self.assertEqual(proc.stderr, "")

    def test_co4_t01_engine_version_changed_cause(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            old = Path(td) / "OLD.json"
            old.write_text(_rewritten_record(
                out_a, engine={"name": "sieve-core", "version": "1.2.0"}),
                encoding="utf-8")
            proc = _run_cli("verify", src, old)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual(
                proc.stdout, "verify: changed\nengine_version_changed\n")
            self.assertEqual(proc.stderr, "")

    def test_co4_t01_broken_input_line_reports_facts_changed(self):
        # The rebuild cannot produce facts from a broken line, so the
        # recorded facts count as changed on top of the fingerprint.
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            broken = _write_sample(td, name="BROKEN.jsonl",
                                   line_map={3: "{"})
            proc = _run_cli("verify", broken, out_a)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual(
                proc.stdout, "verify: changed\ninput_changed\nfacts_changed\n")
            self.assertEqual(proc.stderr, "")


class TestCo4T02VerifyGuards(unittest.TestCase):
    """CO4-T02: unreadable files and unusable records exit 2 with the
    closed words, and no stream carries item content."""

    MARKERS = ("Pier road", "Ferry", "bot_1", "cit_1", "media_1", "PSA")

    def _assert_no_markers(self, proc):
        for stream in (proc.stdout, proc.stderr):
            for marker in self.MARKERS:
                self.assertNotIn(marker, stream)

    def test_co4_t02_unreadable_files_exit_two(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            missing = Path(td) / "MISSING.jsonl"
            proc = _run_cli("verify", missing, out_a)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(
                proc.stderr, "sieve-core: cannot read %s\n" % missing)
            self.assertEqual(proc.stdout, "")
            proc = _run_cli("verify", src, Path(td) / "MISSING.json")
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(
                proc.stderr, "sieve-core: cannot read %s\n"
                % (Path(td) / "MISSING.json"))
            self.assertEqual(proc.stdout, "")

    def test_co4_t02_unusable_records_exit_two_with_bad_record(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            cases = {
                "NOT-JSON.json": "not json at all\n",
                "EMPTY-OBJECT.json": "{}\n",
                "ARRAY.json": "[1, 2]\n",
            }
            for name, text in cases.items():
                path = Path(td) / name
                path.write_text(text, encoding="utf-8")
                proc = _run_cli("verify", src, path)
                self.assertEqual(proc.returncode, 2, name)
                self.assertEqual(proc.stderr, "bad_record\n", name)
                self.assertEqual(proc.stdout, "")
                self._assert_no_markers(proc)

    def test_co4_t02_incomplete_or_out_of_range_params_exit_two(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            document = _read_json(out_a)
            missing = dict(document)
            params = dict(document["params"])
            del params["sigmoid_k0"]
            missing["params"] = params
            path = Path(td) / "NO-K0.json"
            path.write_text(_serialize(missing), encoding="utf-8")
            proc = _run_cli("verify", src, path)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "bad_record\n")

            beyond = dict(document)
            params = dict(document["params"])
            params["sigmoid_alpha"] = 0
            beyond["params"] = params
            path = Path(td) / "ALPHA-0.json"
            path.write_text(_serialize(beyond), encoding="utf-8")
            proc = _run_cli("verify", src, path)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "bad_record\n")

    def test_co4_t02_reproduced_verify_leaks_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            proc = _run_cli("verify", src, out_a)
            self.assertEqual(proc.returncode, 0)
            self._assert_no_markers(proc)


class TestCo4T03NoFilesWritten(unittest.TestCase):
    """CO4-T03: the three commands read only — every input and record file
    keeps its bytes and no file appears in the working folder."""

    def test_co4_t03_commands_leave_the_folder_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, out_b = _run_both(td)
            changed = _write_sample(td, name="CHANGED.jsonl",
                                    times={"z2": 9999})
            tampered = Path(td) / "TAMPERED.json"
            document = _read_json(out_a)
            fact = dict(document["facts"][0])
            fact["confidence_score"] = 0.1234
            document["facts"] = [fact] + document["facts"][1:]
            tampered.write_text(_serialize(document), encoding="utf-8")
            before = {path.name: path.read_bytes()
                      for path in sorted(Path(td).iterdir())}

            runs = [
                _run_cli("verify", src, out_a),
                _run_cli("verify", changed, out_a),
                _run_cli("diff", out_a, out_b),
                _run_cli("diff", out_a, out_a),
                _run_cli("explain", out_a, "FACT-001", "--input", src),
                _run_cli("explain", out_a, "FACT-009", "--input", src),
                _run_cli("explain", tampered, "FACT-001", "--input", src),
            ]
            for proc in runs:
                self.assertIn(proc.returncode, (0, 1),
                              proc.stdout + proc.stderr)
            after = {path.name: path.read_bytes()
                     for path in sorted(Path(td).iterdir())}
            self.assertEqual(after, before)


class TestCo4T04Diff(unittest.TestCase):
    """CO4-T04: `diff A.json B.json` reports the lane request's numbers."""

    def test_co4_t04_diff_a_b_matches_the_request(self):
        with tempfile.TemporaryDirectory() as td:
            _, out_a, out_b = _run_both(td)
            proc = _run_cli("diff", out_a, out_b)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertEqual(_stdout_json(proc), _EXPECTED_DIFF_AB)
            self.assertEqual(proc.stdout, _serialize(_EXPECTED_DIFF_AB))

    def test_co4_t04_diff_a_a_is_empty_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as td:
            _, out_a, _ = _run_both(td)
            proc = _run_cli("diff", out_a, out_a)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(_stdout_json(proc), {
                "changed": [],
                "facts": {"changed": 0, "only_a": 0, "only_b": 0, "same": 2},
                "input_same": True,
                "params": {},
            })

    def test_co4_t04_unmatched_facts_count_only_a_and_only_b(self):
        with tempfile.TemporaryDirectory() as td:
            _, out_a, _ = _run_both(td)
            src = _write_corpus(td, ["a1", "a2"])
            out_c = Path(td) / "C.json"
            proc = _run_cli("run", src, "-o", out_c)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            proc = _run_cli("diff", out_a, out_c)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(_stdout_json(proc), {
                "changed": [],
                "facts": {"changed": 0, "only_a": 2, "only_b": 1, "same": 0},
                "input_same": False,
                "params": {},
            })

    def test_co4_t04_guards_exit_two(self):
        with tempfile.TemporaryDirectory() as td:
            _, out_a, _ = _run_both(td)
            garbage = Path(td) / "GARBAGE.json"
            garbage.write_text("}}}", encoding="utf-8")
            for left, right in ((garbage, out_a), (out_a, garbage)):
                proc = _run_cli("diff", left, right)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stderr, "bad_record\n")
                self.assertEqual(proc.stdout, "")
            missing = Path(td) / "MISSING.json"
            proc = _run_cli("diff", missing, out_a)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(
                proc.stderr, "sieve-core: cannot read %s\n" % missing)


class TestCo4T05DiffOrderIndependent(unittest.TestCase):
    """CO4-T05: with the item_ids sets unchanged, reordering the input
    lines leaves the diff output unchanged."""

    def test_co4_t05_reversed_lines_same_diff_stdout(self):
        with tempfile.TemporaryDirectory() as td:
            _, out_a, out_b = _run_both(td)
            lines = Path(_write_sample(td)).read_text(
                encoding="utf-8").splitlines()
            reversed_src = Path(td) / "REVERSED.jsonl"
            reversed_src.write_text(
                "\n".join(reversed(lines)) + "\n", encoding="utf-8")
            out_a2 = Path(td) / "A2.json"
            out_b2 = Path(td) / "B2.json"
            self.assertEqual(_run_cli(
                "run", reversed_src, "-o", out_a2).returncode, 0)
            self.assertEqual(_run_cli(
                "run", reversed_src, "-o", out_b2,
                "--sync-window", 10, "--sigmoid-k0", 2.0).returncode, 0)
            first = _run_cli("diff", out_a, out_b)
            second = _run_cli("diff", out_a2, out_b2)
            self.assertEqual(first.returncode, 1)
            self.assertEqual(second.returncode, 1)
            self.assertEqual(second.stdout, first.stdout)


class TestCo4T06Explain(unittest.TestCase):
    """CO4-T06: `explain` shows how one confidence was reached."""

    def test_co4_t06_explain_fact_001(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            proc = _run_cli("explain", out_a, "FACT-001", "--input", src)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(proc.stderr, "")
            expected = dict(_EXPECTED_EXPLAIN_FACT1)
            expected["confidence_score_raw"] = 1.0 / (1.0 + math.exp(-4.5))
            self.assertEqual(_stdout_json(proc), expected)

    def test_co4_t06_explain_fact_002(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            proc = _run_cli("explain", out_a, "FACT-002", "--input", src)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            expected = dict(_EXPECTED_EXPLAIN_FACT2)
            expected["confidence_score_raw"] = 1.0 / (1.0 + math.exp(-1.5))
            self.assertEqual(_stdout_json(proc), expected)

    def test_co4_t06_explain_output_carries_no_item_content(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            proc = _run_cli("explain", out_a, "FACT-001", "--input", src)
            self.assertEqual(proc.returncode, 0)
            for marker in ("Pier road", "Ferry", "PSA"):
                self.assertNotIn(marker, proc.stdout)

    def test_co4_t06_explain_errors(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            proc = _run_cli("explain", out_a, "FACT-009", "--input", src)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(proc.stderr, "fact_not_found\n")

            changed = _write_sample(td, name="CHANGED.jsonl",
                                    times={"z2": 9999})
            proc = _run_cli("explain", out_a, "FACT-001",
                            "--input", changed)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(proc.stderr, "input_changed\n")

            tampered = Path(td) / "TAMPERED.json"
            document = _read_json(out_a)
            document["facts"][0]["confidence_score"] = 0.1234
            tampered.write_text(_serialize(document), encoding="utf-8")
            proc = _run_cli("explain", tampered, "FACT-001",
                            "--input", src)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(proc.stderr, "record_mismatch\n")

    def test_co4_t06_explain_guards_exit_two(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, _ = _run_both(td)
            garbage = Path(td) / "GARBAGE.json"
            garbage.write_text("not json", encoding="utf-8")
            proc = _run_cli("explain", garbage, "FACT-001", "--input", src)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "bad_record\n")
            self.assertEqual(proc.stdout, "")
            missing = Path(td) / "MISSING.jsonl"
            proc = _run_cli("explain", out_a, "FACT-001",
                            "--input", missing)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(
                proc.stderr, "sieve-core: cannot read %s\n" % missing)
            proc = _run_cli("explain", out_a, "FACT-001")
            self.assertEqual(proc.returncode, 2)


class TestCo4T07Determinism(unittest.TestCase):
    """CO4-T07: the three commands print the same bytes under different
    hash seeds."""

    def test_co4_t07_same_stdout_under_two_hash_seeds(self):
        with tempfile.TemporaryDirectory() as td:
            src, out_a, out_b = _run_both(td)
            tampered = Path(td) / "OLD.json"
            tampered.write_text(_rewritten_record(
                out_a, engine={"name": "sieve-core", "version": "1.2.0"}),
                encoding="utf-8")
            cases = [
                ("verify", src, out_a),
                ("verify", src, tampered),
                ("diff", out_a, out_b),
                ("explain", out_a, "FACT-001"),
            ]
            for case in cases:
                first = _run_cli(*case, env_extra={"PYTHONHASHSEED": "1"})
                second = _run_cli(*case, env_extra={"PYTHONHASHSEED": "12345"})
                self.assertEqual(first.returncode, second.returncode, case)
                self.assertEqual(second.stdout, first.stdout, case)


class TestCo4T08Vocabulary(unittest.TestCase):
    """CO4-T08: the new words hold the closed surface together — the
    module constants, both READMEs and the CHANGELOG section agree."""

    def test_co4_t08_constants_match_the_pinned_tuples(self):
        self.assertEqual(sieve_core.CAUSE_WORDS, EXPECTED_CAUSE_WORDS)
        self.assertEqual(sieve_core.RECORD_ERROR_WORDS,
                         EXPECTED_RECORD_ERROR_WORDS)

    def test_co4_t08_words_listed_in_both_readmes_in_order(self):
        for name in ("README.md", "README.ja.md"):
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            with self.subTest(readme=name):
                for words in (EXPECTED_CAUSE_WORDS,
                              EXPECTED_RECORD_ERROR_WORDS):
                    positions = [text.index(word) for word in words]
                    self.assertEqual(positions, sorted(positions))

    def test_co4_t08_changelog_names_the_new_words(self):
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        lines = changelog.split("\n")
        starts = [i for i, line in enumerate(lines) if line.startswith("## [")]
        self.assertTrue(starts, "CHANGELOG.md has no release section")
        end = starts[1] if len(starts) > 1 else len(lines)
        section = "\n".join(lines[starts[0]:end])
        for word in EXPECTED_CAUSE_WORDS + EXPECTED_RECORD_ERROR_WORDS:
            self.assertIn(word, section, word)

    def test_co4_t08_api_functions_share_the_command_names(self):
        for name in ("verify", "diff", "explain"):
            self.assertTrue(callable(getattr(sieve_core, name)), name)


class TestCo4T09RunUnchanged(unittest.TestCase):
    """CO4-T09: `run` keeps the 1.3.0 document except for the engine
    version label, and the command surface keeps its exit codes."""

    def test_co4_t09_document_matches_130_except_the_version(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out, "--sync-window", 60)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            document = _read_json(out)
            self.assertEqual(document["engine"],
                             {"name": "sieve-core", "version": "1.4.0"})
            document["engine"]["version"] = "1.3.0"
            self.assertEqual(
                json.dumps(document, ensure_ascii=False, sort_keys=True,
                           indent=2) + "\n",
                _PINNED_130_SELF_CHECK)

    def test_co4_t09_self_check_and_usage_stay_the_same(self):
        proc = _run_cli("--self-check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout, "self-check: ok\n")
        self.assertEqual(proc.stderr, "")

        proc = _run_cli()
        self.assertEqual(proc.returncode, 2)
        self.assertNotEqual(proc.stderr, "")

        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "OUT.json"
            out.write_bytes(b"OLD\n")
            proc = _run_cli("run", src, "-o", out)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "output_exists\n")
            self.assertEqual(out.read_bytes(), b"OLD\n")


class TestCo4T10Api(unittest.TestCase):
    """CO4-T10: the module functions behind the three commands return the
    same structures the command prints, and raise the closed words."""

    def _records(self, td):
        src, out_a, out_b = _run_both(td)
        return (src.read_text(encoding="utf-8"),
                Path(out_a).read_text(encoding="utf-8"),
                Path(out_b).read_text(encoding="utf-8"))

    def test_co4_t10_verify_returns_the_outcome(self):
        with tempfile.TemporaryDirectory() as td:
            input_text, record_a, _ = self._records(td)
            self.assertEqual(sieve_core.verify(input_text, record_a),
                             {"result": "reproduced", "causes": ()})
            changed = _write_sample(td, name="CHANGED.jsonl",
                                    times={"z2": 9999})
            outcome = sieve_core.verify(
                changed.read_text(encoding="utf-8"), record_a)
            self.assertEqual(outcome,
                             {"result": "changed",
                              "causes": ("input_changed",)})
            with self.assertRaises(ValueError) as raised:
                sieve_core.verify(input_text, "{}")
            self.assertEqual(str(raised.exception), "bad_record")

    def test_co4_t10_diff_returns_the_report(self):
        with tempfile.TemporaryDirectory() as td:
            _, record_a, record_b = self._records(td)
            document_a = json.loads(record_a)
            document_b = json.loads(record_b)
            self.assertEqual(sieve_core.diff(document_a, document_b),
                             _EXPECTED_DIFF_AB)
            self.assertEqual(sieve_core.diff(document_a, document_a), {
                "changed": [],
                "facts": {"changed": 0, "only_a": 0, "only_b": 0, "same": 2},
                "input_same": True,
                "params": {},
            })
            with self.assertRaises(ValueError) as raised:
                sieve_core.diff({}, document_a)
            self.assertEqual(str(raised.exception), "bad_record")

    def test_co4_t10_explain_returns_the_report(self):
        with tempfile.TemporaryDirectory() as td:
            input_text, record_a, _ = self._records(td)
            document = json.loads(record_a)
            expected = dict(_EXPECTED_EXPLAIN_FACT1)
            expected["confidence_score_raw"] = 1.0 / (1.0 + math.exp(-4.5))
            self.assertEqual(
                sieve_core.explain(document, input_text, "FACT-001"),
                expected)
            with self.assertRaises(ValueError) as raised:
                sieve_core.explain(document, input_text, "FACT-009")
            self.assertEqual(str(raised.exception), "fact_not_found")
            document["facts"][0]["confidence_score"] = 0.1234
            with self.assertRaises(ValueError) as raised:
                sieve_core.explain(document, input_text, "FACT-001")
            self.assertEqual(str(raised.exception), "record_mismatch")
            with self.assertRaises(ValueError) as raised:
                sieve_core.explain({}, input_text, "FACT-001")
            self.assertEqual(str(raised.exception), "bad_record")


if __name__ == "__main__":
    unittest.main()
