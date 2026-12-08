"""
Probes for the sieve-core v1.3.0 lane (CO3-T01..T08 and T10, red-first).
Standard Library Only (Zero-Dependencies).

The lane adds the time observation and the command line:

  - `GenericItemInput` accepts an optional `timestamp` argument (appended
    after the existing arguments): None or a non-negative integer of
    seconds. Validation is fail-closed and batched: the message lists the
    offending item IDs ascending and never item content.
  - `process(..., sync_window=None)` fills the appended `synchrony` field
    of each fact through the pure function `synchrony_record`. Without a
    window every field stays None and the run matches the older engine
    byte for byte. Times never take part in edges, clusters or scores.
  - `sieve-core run INPUT.jsonl -o OUT.json` reads one JSON object per
    line and writes the result document (engine version, settings, input
    fingerprint); `--self-check` compares the bundled sample with the
    fixed expectation. Issue words and exit codes form a closed surface.

The probes reach every name through the module object, so at red time
each probe fails on its own instead of the whole file erroring at import.

The expected values are the ones measured against the real engine on the
bundled seven-item sample: five items crowd into the pier-road fact, the
ferry fact carries two reports with two roles, and the confidence scores
are 0.989 and 0.8176.
"""

import hashlib
import json
import os
import re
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

EXPECTED_ISSUE_WORDS = (
    "bad_json", "not_object", "missing_field", "bad_type", "unknown_field",
    "bad_timestamp", "duplicate_id", "unknown_reference",
)
EXPECTED_USAGE_WORDS = ("output_exists",)
EXPECTED_SYNCHRONY_KEYS = (
    "timestamped", "first", "last", "span", "window", "window_start",
    "window_count", "window_roles",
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

_FACT1_SYNC_60 = {
    "timestamped": 5, "first": 1000, "last": 9000, "span": 8000,
    "window": 60, "window_start": 1000, "window_count": 3, "window_roles": 1,
}
_FACT2_SYNC_60 = {
    "timestamped": 2, "first": 2000, "last": 2060, "span": 60,
    "window": 60, "window_start": 2000, "window_count": 2, "window_roles": 2,
}


def _sample_items(times=None):
    """The seven sample items; `times` overrides the bundled timestamps."""
    stamps = dict(_SAMPLE_TIMES)
    if times:
        stamps.update(times)
    items = []
    for item_id in _SAMPLE_ORDER:
        author_id, role, content = _SAMPLE_CONTENT[item_id]
        items.append(sieve_core.GenericItemInput(
            item_id, author_id, role, content, None, None, stamps[item_id]))
    return items


def _visible_blob(results):
    """The older-engine-visible surface of a run (no new fields)."""
    facts = [
        {
            "confidence_score": r.confidence_score,
            "cycles": r.cycles,
            "cites": r.cites,
            "fact_id": r.fact_id,
            "independent_sources_count": r.independent_sources_count,
            "item_ids": list(r.item_ids),
            "representative_content": r.representative_content,
        }
        for r in results
    ]
    return json.dumps(facts, ensure_ascii=False, sort_keys=True)


def _run_cli(*args):
    """Run the module as a script; streams are UTF-8 on every platform."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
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


class TestCo3T01SynchronyRecord(unittest.TestCase):
    """CO3-T01: `synchrony_record` is pure and follows the window rule."""

    def test_co3_t01_record_values_follow_the_window_rule(self):
        record = sieve_core.synchrony_record(
            [(1000, "bot"), (1002, "bot"), (1003, "bot"),
             (5000, "citizen"), (9000, "media")], 60)
        self.assertEqual(record, _FACT1_SYNC_60)

        record = sieve_core.synchrony_record(
            [(1000, "bot"), (1002, "bot"), (1003, "bot"),
             (5000, "citizen"), (9000, "media")], 5000)
        self.assertEqual(record["window_start"], 1000)
        self.assertEqual(record["window_count"], 4)
        self.assertEqual(record["window_roles"], 2)

        record = sieve_core.synchrony_record(
            [(2000, "media"), (2060, "citizen")], 60)
        self.assertEqual(record, _FACT2_SYNC_60)

    def test_co3_t01_ties_boundaries_and_empty(self):
        # Same fullest window at start 0 and start 10: the earliest start
        # wins, so the window keeps one role.
        record = sieve_core.synchrony_record(
            [(0, "bot"), (10, "bot"), (20, "citizen")], 10)
        self.assertEqual(record["window_start"], 0)
        self.assertEqual(record["window_count"], 2)
        self.assertEqual(record["window_roles"], 1)

        # Bounds are included: an item exactly `window` away is inside.
        record = sieve_core.synchrony_record(
            [(0, "bot"), (10, "bot"), (20, "citizen")], 20)
        self.assertEqual(record["window_count"], 3)

        # Items sharing an instant all sit in that instant's window.
        record = sieve_core.synchrony_record(
            [(5, "bot"), (5, "citizen"), (7, "media")], 2)
        self.assertEqual(record["window_start"], 5)
        self.assertEqual(record["window_count"], 3)
        self.assertEqual(record["window_roles"], 3)

        # No timed items: the bare record, nothing else.
        self.assertEqual(sieve_core.synchrony_record([], 60),
                         {"timestamped": 0})

        # One item: a window of one.
        record = sieve_core.synchrony_record([(42, "bot")], 60)
        self.assertEqual(record, {
            "timestamped": 1, "first": 42, "last": 42, "span": 0,
            "window": 60, "window_start": 42, "window_count": 1,
            "window_roles": 1,
        })


class TestCo3T02TimestampValidation(unittest.TestCase):
    """CO3-T02: timestamps are validated fail-closed, batched, without
    item content, and they never change the facts."""

    def test_co3_t02_invalid_timestamps_raise(self):
        engine = sieve_core.SieveCoreEngine()
        for bad in (True, -1, 1.5, "1000"):
            with self.subTest(bad=bad):
                items = _sample_items(times={"a1": bad})
                with self.assertRaises(ValueError) as ctx:
                    engine.process(items)
                self.assertEqual(
                    str(ctx.exception), "invalid timestamp for items: a1")

    def test_co3_t02_batch_lists_ids_ascending_without_content(self):
        engine = sieve_core.SieveCoreEngine()
        times = dict(_SAMPLE_TIMES)
        times["c1"] = "1000"
        times["a1"] = True
        with self.assertRaises(ValueError) as ctx:
            engine.process(_sample_items(times=times))
        self.assertEqual(str(ctx.exception),
                         "invalid timestamp for items: a1, c1")
        for marker in ("Pier road", "Ferry", "bot_1", "cit_1"):
            self.assertNotIn(marker, str(ctx.exception))

    def test_co3_t02_valid_times_change_no_fact(self):
        engine = sieve_core.SieveCoreEngine()
        none_times = {item_id: None for item_id in _SAMPLE_ORDER}
        zero_times = {item_id: 0 for item_id in _SAMPLE_ORDER}
        for mode in ("similarity", "references"):
            with self.subTest(mode=mode):
                plain, _ = engine.process(
                    _sample_items(times=none_times), relation_mode=mode)
                stamped, _ = engine.process(_sample_items(),
                                            relation_mode=mode)
                zeroed, _ = engine.process(
                    _sample_items(times=zero_times), relation_mode=mode)
                self.assertEqual(_visible_blob(plain), _visible_blob(stamped))
                self.assertEqual(_visible_blob(plain), _visible_blob(zeroed))


class TestCo3T03SynchronyOutput(unittest.TestCase):
    """CO3-T03: the per-fact records on the bundled sample (the request's
    chapter-4 expectations, measured against the real engine)."""

    def test_co3_t03_sample_records_with_window_60(self):
        engine = sieve_core.SieveCoreEngine()
        results, stats = engine.process(_sample_items(), sync_window=60)
        by_id = {r.fact_id: r for r in results}
        self.assertEqual(by_id["FACT-001"].item_ids,
                         ["a1", "a2", "a3", "c1", "m1"])
        self.assertEqual(by_id["FACT-001"].synchrony, _FACT1_SYNC_60)
        self.assertEqual(by_id["FACT-002"].item_ids, ["z1", "z2"])
        self.assertEqual(by_id["FACT-002"].synchrony, _FACT2_SYNC_60)
        self.assertEqual(stats["raw_input_count"], 7)
        self.assertEqual(stats["filtered_input_count"], 7)
        self.assertEqual(stats["extracted_facts_count"], 2)
        self.assertEqual(stats["dropped"], [])

    def test_co3_t03_sample_records_with_window_5000(self):
        engine = sieve_core.SieveCoreEngine()
        results, _ = engine.process(_sample_items(), sync_window=5000)
        by_id = {r.fact_id: r for r in results}
        first = by_id["FACT-001"].synchrony
        self.assertEqual(first["window_start"], 1000)
        self.assertEqual(first["window_count"], 4)
        self.assertEqual(first["window_roles"], 2)
        self.assertEqual(first["window"], 5000)
        # The ferry fact keeps its observations; only the echoed window
        # width follows the argument.
        second = by_id["FACT-002"].synchrony
        self.assertEqual(
            {k: second[k] for k in ("timestamped", "first", "last", "span",
                                    "window_start", "window_count",
                                    "window_roles")},
            {k: _FACT2_SYNC_60[k]
             for k in ("timestamped", "first", "last", "span",
                       "window_start", "window_count", "window_roles")})
        self.assertEqual(second["window"], 5000)

    def test_co3_t03_missing_and_absent_times(self):
        engine = sieve_core.SieveCoreEngine()
        times = dict(_SAMPLE_TIMES)
        times["m1"] = None
        results, _ = engine.process(_sample_items(times=times),
                                    sync_window=60)
        by_id = {r.fact_id: r for r in results}
        self.assertEqual(by_id["FACT-001"].synchrony, {
            "timestamped": 4, "first": 1000, "last": 5000, "span": 4000,
            "window": 60, "window_start": 1000, "window_count": 3,
            "window_roles": 1,
        })
        none_times = {item_id: None for item_id in _SAMPLE_ORDER}
        results, _ = engine.process(_sample_items(times=none_times),
                                    sync_window=60)
        for fact in results:
            self.assertEqual(fact.synchrony, {"timestamped": 0})

    def test_co3_t03_invalid_sync_window_raises(self):
        engine = sieve_core.SieveCoreEngine()
        for bad, text in ((0, "invalid sync_window: 0"),
                          ("60", "invalid sync_window: '60'"),
                          (True, "invalid sync_window: True"),
                          (1.5, "invalid sync_window: 1.5"),
                          (-3, "invalid sync_window: -3")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    engine.process(_sample_items(), sync_window=bad)
                self.assertEqual(str(ctx.exception), text)


class TestCo3T04NoWindowCompatibility(unittest.TestCase):
    """CO3-T04: without `sync_window` the run matches the older engine,
    with and without timestamps; both features coexist in references mode."""

    def test_co3_t04_no_window_matches_the_older_output(self):
        engine = sieve_core.SieveCoreEngine()
        none_times = {item_id: None for item_id in _SAMPLE_ORDER}
        results_stamped, stats_stamped = engine.process(_sample_items())
        results_plain, stats_plain = engine.process(
            _sample_items(times=none_times))
        self.assertEqual(_visible_blob(results_stamped),
                         _visible_blob(results_plain))
        self.assertEqual(stats_stamped, stats_plain)
        for fact in results_stamped:
            self.assertIsNone(fact.synchrony)
        for fact in results_plain:
            self.assertIsNone(fact.synchrony)

    def test_co3_t04_references_mode_keeps_cycles_and_cites(self):
        engine = sieve_core.SieveCoreEngine()

        def corpus(times_value):
            post = sieve_core.GenericItemInput(
                "post", "bot_a", "bot",
                "Bridge inspection closes the old pier road until Friday.",
                None, ["reply"], times_value)
            reply = sieve_core.GenericItemInput(
                "reply", "bot_b", "bot",
                "PSA: bridge inspection closes the old pier road until "
                "Friday.", None, ["post"], times_value)
            news = sieve_core.GenericItemInput(
                "news", "media_x", "media",
                "Harbor ferry adds two night crossings this month.",
                None, ["post"], times_value)
            return [post, reply, news]

        plain, _ = engine.process(corpus(None), relation_mode="references")
        stamped, _ = engine.process(corpus(7), relation_mode="references",
                                    sync_window=3)
        self.assertEqual(_visible_blob(plain), _visible_blob(stamped))
        self.assertEqual(stamped[0].cycles, [["post", "reply"]])
        self.assertEqual(stamped[0].cites, [])
        self.assertEqual(stamped[1].cites, ["FACT-001"])
        self.assertIsNotNone(stamped[0].synchrony)
        self.assertEqual(stamped[0].synchrony["timestamped"], 2)


class TestCo3T05NoLeak(unittest.TestCase):
    """CO3-T05: records carry counts and IDs only, never text."""

    def test_co3_t05_no_content_or_identity_in_records(self):
        engine = sieve_core.SieveCoreEngine()
        items = [
            sieve_core.GenericItemInput(
                "s1", "SECRET_AUTHOR_ONE", "bot",
                "SECRET_CONTENT_ALPHA pier road report", {"p": 1}, None, 10),
            sieve_core.GenericItemInput(
                "s2", "u2", "media", "SECRET_CONTENT_BETA pier road report",
                None, None, 12),
            sieve_core.GenericItemInput(
                "s3", "u3", "citizen",
                "SECRET_CONTENT_GAMMA pier road report", None, None, 5000),
        ]
        results, stats = engine.process(items, sync_window=5)
        blobs = [json.dumps(f.synchrony, ensure_ascii=False)
                 for f in results]
        blobs.append(json.dumps(stats, ensure_ascii=False))
        for blob in blobs:
            for marker in ("SECRET_CONTENT", "SECRET_AUTHOR", '"p"'):
                self.assertNotIn(marker, blob)

    def test_co3_t05_record_values_are_integers(self):
        engine = sieve_core.SieveCoreEngine()
        results, _ = engine.process(_sample_items(), sync_window=60)
        for fact in results:
            record = fact.synchrony
            self.assertEqual(list(record.keys()),
                             list(sieve_core.SYNCHRONY_KEYS))
            for value in record.values():
                self.assertIs(type(value), int)
        none_times = {item_id: None for item_id in _SAMPLE_ORDER}
        results, _ = engine.process(_sample_items(times=none_times),
                                    sync_window=60)
        for fact in results:
            self.assertEqual(list(fact.synchrony.keys()), ["timestamped"])
            self.assertIs(type(fact.synchrony["timestamped"]), int)


class TestCo3T06CommandLineRun(unittest.TestCase):
    """CO3-T06: the command reads JSONL, records the fingerprint and the
    settings, and reproduces the same document byte for byte."""

    def test_co3_t06_run_success_prints_one_count_line(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out, "--sync-window", 60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertEqual(proc.stdout,
                             "run: 7 items, 2 facts (%s)\n" % out)
            self.assertTrue(out.exists())

    def test_co3_t06_record_and_params_echo(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out, "--sync-window", 60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(doc["engine"],
                             {"name": "sieve-core", "version": "1.3.0"})
            self.assertEqual(doc["record"], {
                "input_items": 7, "input_sha256": SAMPLE_SHA256})
            self.assertEqual(doc["params"], {
                "density_threshold": 0.35,
                "exact_sim_threshold": 0.65,
                "jaccard_merge_threshold": 0.15,
                "relation_mode": "similarity",
                "sigmoid_alpha": 3.0,
                "sigmoid_k0": 1.5,
                "sync_window": 60,
            })

    def test_co3_t06_document_matches_the_engine_output(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out, "--sync-window", 60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = out.read_text(encoding="utf-8")
            doc = json.loads(text)
            self.assertEqual(doc["facts"], [
                {
                    "fact_id": "FACT-001",
                    "representative_content":
                        "Pier road closed till Friday, city says.",
                    "item_ids": ["a1", "a2", "a3", "c1", "m1"],
                    "independent_sources_count": 3,
                    "confidence_score": 0.989,
                    "cycles": None,
                    "cites": None,
                    "synchrony": _FACT1_SYNC_60,
                },
                {
                    "fact_id": "FACT-002",
                    "representative_content":
                        "Ferry adds two night crossings today.",
                    "item_ids": ["z1", "z2"],
                    "independent_sources_count": 2,
                    "confidence_score": 0.8176,
                    "cycles": None,
                    "cites": None,
                    "synchrony": _FACT2_SYNC_60,
                },
            ])
            self.assertEqual(doc["stats"], {
                "raw_input_count": 7,
                "filtered_input_count": 7,
                "extracted_facts_count": 2,
                "dropped": [],
                "scc_count": 0,
                "cycle_count": 0,
                "references_dropped": 0,
                "self_references_ignored": 0,
                "timestamped_items": 7,
                "sync_window": 60,
            })
            self.assertEqual(
                text,
                json.dumps(doc, ensure_ascii=False, sort_keys=True,
                           indent=2) + "\n")

    def test_co3_t06_two_runs_are_byte_identical(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out_a = Path(td) / "OUT-A.json"
            out_b = Path(td) / "OUT-B.json"
            _run_cli("run", src, "-o", out_a, "--sync-window", 60)
            _run_cli("run", src, "-o", out_b, "--sync-window", 60)
            self.assertEqual(out_a.read_bytes(), out_b.read_bytes())

    def test_co3_t06_crlf_and_lf_share_the_record(self):
        with tempfile.TemporaryDirectory() as td:
            src_lf = _write_sample(td, "SAMPLE-LF.jsonl")
            text = src_lf.read_text(encoding="utf-8")
            src_crlf = Path(td) / "SAMPLE-CRLF.jsonl"
            with open(src_crlf, "w", encoding="utf-8", newline="") as handle:
                handle.write(text.replace("\n", "\r\n"))
            out_lf = Path(td) / "OUT-LF.json"
            out_crlf = Path(td) / "OUT-CRLF.json"
            _run_cli("run", src_lf, "-o", out_lf, "--sync-window", 60)
            _run_cli("run", src_crlf, "-o", out_crlf, "--sync-window", 60)
            self.assertEqual(out_lf.read_bytes(), out_crlf.read_bytes())
            doc = json.loads(out_crlf.read_text(encoding="utf-8"))
            self.assertEqual(doc["record"]["input_sha256"], SAMPLE_SHA256)


class TestCo3T07InputIssues(unittest.TestCase):
    """CO3-T07: one closed word per broken line, no result file."""

    def _broken(self, line_map, extra=()):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td, line_map=line_map)
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out, *extra)
            return proc, out

    def test_co3_t07_bad_json_and_not_object(self):
        proc, out = self._broken({3: "{"})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "3: bad_json\n")
        self.assertFalse(out.exists())

        proc, out = self._broken({2: "[1, 2]"})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "2: not_object\n")
        self.assertFalse(out.exists())

    def test_co3_t07_missing_field_and_bad_type(self):
        broken = json.dumps({"item_id": "x1", "author_id": "u",
                             "content": "An extra line without a role."},
                            sort_keys=True)
        proc, out = self._broken({3: broken})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "3: missing_field\n")
        self.assertFalse(out.exists())

        broken = json.dumps({"item_id": "x1", "author_id": "u",
                             "author_role": "bot", "content": 12},
                            sort_keys=True)
        proc, out = self._broken({3: broken})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "3: bad_type\n")
        self.assertFalse(out.exists())

        broken = json.dumps({"item_id": "x1", "author_id": "u",
                             "author_role": "bot", "content": "text",
                             "references": "y1"}, sort_keys=True)
        proc, out = self._broken({3: broken})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "3: bad_type\n")

    def test_co3_t07_unknown_field_and_bad_timestamp(self):
        broken = json.dumps({"item_id": "x1", "author_id": "u",
                             "author_role": "bot", "content": "text",
                             "mood": "calm"}, sort_keys=True)
        proc, out = self._broken({3: broken})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "3: unknown_field\n")
        self.assertFalse(out.exists())

        for bad in ("1000", -1, 1.5, True):
            broken = json.dumps({"item_id": "x1", "author_id": "u",
                                 "author_role": "bot", "content": "text",
                                 "timestamp": bad}, sort_keys=True)
            proc, out = self._broken({3: broken})
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertEqual(proc.stdout, "3: bad_timestamp\n")

    def test_co3_t07_duplicate_id(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            lines = src.read_text(encoding="utf-8").splitlines()
            lines.append(lines[0])
            src.write_text("\n".join(lines) + "\n", encoding="utf-8")
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "8: duplicate_id\n")
            self.assertFalse(out.exists())

    def test_co3_t07_unknown_reference_only_in_references_mode(self):
        broken = json.dumps({"item_id": "x1", "author_id": "u",
                             "author_role": "bot", "content": "text",
                             "references": ["ghost"]}, sort_keys=True)
        proc, out = self._broken({3: broken},
                                 extra=("--relation-mode", "references"))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "3: unknown_reference\n")
        self.assertFalse(out.exists())

        # The same line is fine in the default mode: references are never
        # read there.
        proc, out = self._broken({3: broken})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_co3_t07_words_are_the_closed_vocabulary(self):
        cases = [
            ({3: "{"}, ()),
            ({2: "[1, 2]"}, ()),
            ({3: json.dumps({"item_id": "x1", "author_id": "u",
                             "content": "text"}, sort_keys=True)}, ()),
            ({3: json.dumps({"item_id": "x1", "author_id": "u",
                             "author_role": "bot", "content": 1},
                            sort_keys=True)}, ()),
            ({3: json.dumps({"item_id": "x1", "author_id": "u",
                             "author_role": "bot", "content": "text",
                             "extra": 1}, sort_keys=True)}, ()),
            ({3: json.dumps({"item_id": "x1", "author_id": "u",
                             "author_role": "bot", "content": "text",
                             "timestamp": "1"}, sort_keys=True)}, ()),
        ]
        seen = []
        for line_map, extra in cases:
            proc, _ = self._broken(line_map, extra=extra)
            self.assertEqual(proc.returncode, 1)
            for line in proc.stdout.splitlines():
                match = re.fullmatch(r"(\d+): ([a-z_]+)", line)
                self.assertIsNotNone(match, line)
                seen.append(match.group(2))
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            lines = src.read_text(encoding="utf-8").splitlines()
            lines.append(lines[0])
            src.write_text("\n".join(lines) + "\n", encoding="utf-8")
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "8: duplicate_id\n")
            seen.append("duplicate_id")
        proc, _ = self._broken(
            {3: json.dumps({"item_id": "x1", "author_id": "u",
                            "author_role": "bot", "content": "text",
                            "references": ["ghost"]}, sort_keys=True)},
            extra=("--relation-mode", "references"))
        seen.append("unknown_reference")
        self.assertEqual(sorted(set(seen)),
                         sorted(EXPECTED_ISSUE_WORDS))
        self.assertEqual(sieve_core.INPUT_ISSUE_WORDS,
                         EXPECTED_ISSUE_WORDS)


class TestCo3T08Streams(unittest.TestCase):
    """CO3-T08: item text and author IDs never reach any output stream,
    whatever the exit code."""

    MARKERS = ("Pier road", "Ferry", "bot_1", "cit_1", "media_1",
               "PSA", "night crossings")

    def _assert_no_markers(self, proc):
        for stream in (proc.stdout, proc.stderr):
            for marker in self.MARKERS:
                self.assertNotIn(marker, stream)

    def test_co3_t08_success_run_leaks_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out, "--sync-window", 60)
            self.assertEqual(proc.returncode, 0)
            self._assert_no_markers(proc)

    def test_co3_t08_issue_run_leaks_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td, line_map={3: "{"})
            out = Path(td) / "OUT.json"
            proc = _run_cli("run", src, "-o", out)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "3: bad_json\n")
            self._assert_no_markers(proc)

    def test_co3_t08_output_exists_and_value_range_exit_two(self):
        with tempfile.TemporaryDirectory() as td:
            src = _write_sample(td)
            out = Path(td) / "OUT.json"
            out.write_bytes(b"OLD\n")
            proc = _run_cli("run", src, "-o", out)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr, "output_exists\n")
            self.assertEqual(out.read_bytes(), b"OLD\n")
            self._assert_no_markers(proc)

            proc = _run_cli("run", src, "-o", Path(td) / "NEW.json",
                            "--sync-window", 0)
            self.assertEqual(proc.returncode, 2)
            self.assertFalse((Path(td) / "NEW.json").exists())
            self._assert_no_markers(proc)

            proc = _run_cli("run", src, "-o", Path(td) / "NEW2.json",
                            "--density-threshold", 7)
            self.assertEqual(proc.returncode, 2)
            self._assert_no_markers(proc)

    def test_co3_t08_self_check_is_green_and_quiet(self):
        proc = _run_cli("--self-check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout, "self-check: ok\n")
        self.assertEqual(proc.stderr, "")
        self._assert_no_markers(proc)


class TestCo3T10Structure(unittest.TestCase):
    """CO3-T10: the closed vocabulary, the changelog, the entry point and
    the clock ban hold the lane's public surface together."""

    def test_co3_t10_constants_match_the_pinned_tuples(self):
        self.assertEqual(sieve_core.INPUT_ISSUE_WORDS, EXPECTED_ISSUE_WORDS)
        self.assertEqual(sieve_core.USAGE_WORDS, EXPECTED_USAGE_WORDS)
        self.assertEqual(sieve_core.SYNCHRONY_KEYS, EXPECTED_SYNCHRONY_KEYS)

    def test_co3_t10_issue_words_listed_in_both_readmes_in_order(self):
        for name in ("README.md", "README.ja.md"):
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            with self.subTest(readme=name):
                positions = [text.index(word) for word in EXPECTED_ISSUE_WORDS]
                self.assertEqual(positions, sorted(positions))

    def test_co3_t10_usage_word_listed_in_both_readmes(self):
        for name in ("README.md", "README.ja.md"):
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            self.assertIn("output_exists", text, name)

    def test_co3_t10_changelog_names_the_words(self):
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        lines = changelog.split("\n")
        starts = [i for i, line in enumerate(lines) if line.startswith("## [")]
        self.assertTrue(starts, "CHANGELOG.md has no release section")
        end = starts[1] if len(starts) > 1 else len(lines)
        section = "\n".join(lines[starts[0]:end])
        words = (EXPECTED_ISSUE_WORDS + EXPECTED_USAGE_WORDS
                 + EXPECTED_SYNCHRONY_KEYS
                 + ("timestamped_items", "sync_window"))
        for word in words:
            self.assertIn(word, section, word)

    def test_co3_t10_engine_reads_no_clock(self):
        source = (REPO_ROOT / "sieve_core.py").read_text(encoding="utf-8")
        for banned in ("import time", "from time", "import datetime",
                       "from datetime"):
            self.assertNotIn(banned, source)

    def test_co3_t10_console_entry_point_declared(self):
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("[project.scripts]", pyproject)
        self.assertIn('sieve-core = "sieve_core:main"', pyproject)

    def test_co3_t10_record_keys_follow_the_pinned_order(self):
        record = sieve_core.synchrony_record(
            [(1000, "bot"), (1002, "bot")], 60)
        self.assertEqual(list(record.keys()),
                         list(sieve_core.SYNCHRONY_KEYS))
        bare = sieve_core.synchrony_record([], 60)
        self.assertEqual(list(bare.keys()), ["timestamped"])


if __name__ == "__main__":
    unittest.main()
