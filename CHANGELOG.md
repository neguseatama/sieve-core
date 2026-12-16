# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.4.1] - 2026-12-16

### Fixed
- **`run` records the settings it actually used in `params`**: the five
  thresholds used to be echoed from the defaults no matter what the
  command line or the engine arguments carried (`relation_mode` and
  `sync_window` already recorded their actual values), so `verify`
  reported `changed` with `facts_changed` for a document made with
  non-default options; such documents now verify as `reproduced`, and
  `diff` reports the threshold that moved.

### Changed
- **Documents that 1.3.0 or 1.4.0 wrote from non-default options verify
  as `changed`**: those versions recorded the default thresholds in
  `params` instead of the values used, so the rebuild reports
  `engine_version_changed` and `facts_changed`;
  `docs/verify-diff-explain.md` describes the reading.
- **The word surface is unchanged**: `verify` and `diff` keep the cause
  words `input_changed`, `engine_version_changed`, `facts_changed` and
  the record error words `record_mismatch`, `fact_not_found`,
  `bad_record`; `run` keeps the issue words `bad_json`, `not_object`,
  `missing_field`, `bad_type`, `unknown_field`, `bad_timestamp`,
  `duplicate_id`, `unknown_reference` and the usage word
  `output_exists`; the `synchrony` keys `timestamped`, `first`, `last`,
  `span`, `window`, `window_start`, `window_count`, `window_roles` and
  the `stats` keys `timestamped_items` and `sync_window` keep their
  meaning and order.
- **Version bumped to 1.4.1**; the module docstring's version label
  follows the READMEs. The default-run document keeps its 1.4.0 bytes
  except for the engine version label, which now reads `1.4.1`.

## [1.4.0] - 2026-12-15

### Added
- **`sieve-core verify INPUT.jsonl RESULT.json`** (the module function
  `verify(input_text, recorded_text)` behind it): re-runs the input with
  the `params` recorded in the result document and compares the rebuilt
  document with the record byte for byte. The outcome is
  `verify: reproduced` (exit 0) when the bytes match, otherwise
  `verify: changed` (exit 1) followed by the cause words `input_changed`
  (the input fingerprint differs from `record.input_sha256`),
  `engine_version_changed` (`engine.version` differs from this version)
  and `facts_changed` (the re-run facts differ from the recorded ones) —
  every cause that applies, no duplicates, in this order. Usage errors
  and records that cannot serve as a result document exit 2 with
  `bad_record`. The command writes no files and keeps the input and the
  record byte for byte.
- **`sieve-core diff A.json B.json`** (the module function
  `diff(record_a, record_b)`): lines two result documents up and prints
  the report as JSON on standard output, keys ascending. Facts match by
  their `item_ids` sets — `fact_id` is not compared — and item content
  never enters the report. The report carries the `facts` counts
  (`same`, `changed`, `only_a`, `only_b`), one `changed` entry per
  changed fact (ordered by `item_ids` ascending, with both values of
  every differing field among `independent_sources_count`,
  `confidence_score`, `cycles` and `synchrony`), both values of every
  differing `params` entry, and `input_same`. Exit codes: 0 = no
  difference, 1 = difference, 2 = usage (including `bad_record`).
- **`sieve-core explain RESULT.json FACT_ID --input INPUT.jsonl`** (the
  module function `explain(record, input_text, fact_id)`): shows how
  one fact's confidence was reached, as JSON. The input must carry the
  fingerprint the record recorded, otherwise the word is
  `input_changed` (exit 1) and nothing is printed. The report lists
  each of the fact's items (`item_id`, `author_id`, `author_role` and
  the default density of the content), the independent source count `k`
  with the unit it was counted in (`author_roles` — the distinct
  `author_role` values of the fact's items; authors and items are not
  counted), the sigmoid inputs (`sigmoid_alpha`, `sigmoid_k0`), the
  exponent `alpha*(k-k0)`, and the score before rounding
  (`confidence_score_raw`) and as the record holds it
  (`confidence_score`). An unknown FACT_ID is `fact_not_found` (exit
  1); when the recomputed score disagrees with the recorded
  `confidence_score`, nothing is printed and the word is
  `record_mismatch` (exit 1). Item content is never part of the report.
- **New closed words** in the vocabulary table (both READMEs and the
  structure probes keep the three sources in the same order): the cause
  words `input_changed`, `engine_version_changed`, `facts_changed` and
  the record error words `record_mismatch`, `fact_not_found`,
  `bad_record`. The words `run` already reports (`bad_json`,
  `not_object`, `missing_field`, `bad_type`, `unknown_field`,
  `bad_timestamp`, `duplicate_id`, `unknown_reference`, and
  `output_exists`) and the `synchrony` keys they accompany
  (`timestamped`, `first`, `last`, `span`, `window`, `window_start`,
  `window_count`, `window_roles`, with the `stats` keys
  `timestamped_items` and `sync_window`) keep their meaning and order.
- **`docs/verify-diff-explain.md`**: one page (English and Japanese) on
  the three commands, with a section on how `k` is counted.
- **CI**: the distribution job also builds the wheel, installs it into
  a clean virtual environment and runs `verify`, `diff` and `explain`
  from there.

### Changed
- **Version bumped to 1.4.0**; the module docstring's version label
  follows the READMEs. The result document keeps its 1.3.0 bytes except
  for the engine version label, which now reads `1.4.0`: for the same
  input and settings, the facts, `params`, `record` and `stats` are
  byte-identical to the 1.3.0 release.

## [1.3.0] - 2026-12-08

### Added
- **Timeline observation**: `GenericItemInput` accepts an optional
  `timestamp` argument (appended after the existing arguments) — None
  (no time is known) or a non-negative integer of seconds on the epoch
  the caller decides. Validation is fail-closed and batched: a bad
  timestamp raises `ValueError` listing the offending item IDs ascending
  (`invalid timestamp for items: a1, c1`), never item content. Times are
  observation data only: they never take part in edges, clusters or
  scores, and the fact split and the confidence scores are identical
  with and without them.
- **`sync_window` argument on `SieveCoreEngine.process()`** (appended
  after the existing arguments, default `None`): an integer of one
  second or more. When given, every fact carries a `synchrony` record
  (appended to `FactClusterOutput` with a default of `None`, so
  positional construction is preserved). The record's keys are
  `timestamped` (how many of the fact's items carry a time), `first`,
  `last` and `span` (the earliest time, the latest time and their
  difference), `window` (the width that was passed in), and
  `window_start`, `window_count` and `window_roles` (the fullest window
  of that width, bounds included — the items and the distinct roles
  inside it). A tie goes to the earliest start. A fact with no timed
  items gets the bare record `{"timestamped": 0}`. Without a
  `sync_window` every record is None and the output matches the older
  engine byte for byte. The pure function behind the record,
  `synchrony_record(timestamped, window)`, is public; neither it nor the
  engine ever reads a clock.
- **The `sieve-core` command** (entry point `sieve_core:main`; the module
  stays a single file). `sieve-core run INPUT.jsonl -o OUT.json` reads
  one JSON object per line (UTF-8; `item_id`, `author_id`, `author_role`
  and `content` are required, `references` and `timestamp` are optional)
  and writes the result document: the engine name and version, the
  facts, the settings (`params`), the input record (`record.input_items`
  and `record.input_sha256`, the SHA-256 of the input bytes after
  `\r\n` is normalized to `\n`), and the `stats` with two appended keys
  (`timestamped_items`, the items that kept a time after the density
  filter, and `sync_window`). The same input therefore reproduces the
  same document byte for byte. The output file is a new file only: an
  existing path exits 2 with the word `output_exists` and the file
  stays untouched. A broken line is reported as one closed word per
  line (`lineno: word`) — `bad_json`, `not_object`, `missing_field`,
  `bad_type`, `unknown_field`, `bad_timestamp`, `duplicate_id` and, in
  the "references" relation mode, `unknown_reference` — and the command
  exits 1 without writing the file. Exit codes: 0 = the document is
  written, 1 = input issues, 2 = usage (unknown options, out-of-range
  values, `output_exists`, unreadable input). Standard output carries
  the count line and the issue words only; item content and author IDs
  never reach any output stream. `sieve-core --self-check` runs the
  bundled seven-item sample and compares the result document with the
  fixed expectation.
- **Wider CI matrix**: the tests now also run on Windows and macOS
  alongside Ubuntu for Python 3.8 through 3.12, and a gated distribution
  job builds the wheel, installs it into a clean virtual environment and
  runs the command from there.
- **Release workflow**: a tag push builds the wheel and the sdist,
  checks them against the tag version, extracts the CHANGELOG section as
  the release body, runs the public text check on it, stages
  `SHA256SUMS.txt`, attests build provenance and prepares a draft
  GitHub Release with the wheel, the sdist and the checksums attached. A
  manual run rehearses the same steps and creates no Release and no
  attestation.

### Changed
- **Version bumped to 1.3.0**; the module docstring's version label
  follows the READMEs.

## [1.2.0] - 2026-11-08

### Added
- **Directed reference relations**: `GenericItemInput` accepts an optional
  `references` argument (appended after the existing arguments) — a list or
  tuple of `item_id` strings this item cites, replies to, or reposts.
  Validation is fail-closed and raises `ValueError` for non list/tuple values,
  non-string elements, and references to unknown `item_id`s (listed ascending,
  never item content). Duplicate references collapse to their first
  occurrence; self references are ignored and counted.
- **`relation_mode` argument on `SieveCoreEngine.process()`** (appended after
  the existing arguments, default `"similarity"`):
  - `"similarity"` keeps the v1.1.1 behavior byte for byte; the
    `references` argument is never read.
  - `"references"` builds directed edges `A -> B` ("A cites B") from the
    reference lists and runs Tarjan SCC in its strict sense. Similarity is
    not consulted for edges in this mode (`exact_sim_threshold` is unused
    there); the average-linkage merge still works on the detected SCCs as
    units, by similarity, exactly as before. Inputs without any `references`
    yield single-item SCCs and merge purely by similarity.
- **`cycles` / `cites` output fields** (appended to `FactClusterOutput` with
  defaults, so positional construction is preserved): `cycles` lists the
  size >= 2 SCCs (mutually citing cycles) contained in each fact, in input
  appearance order — `None` in "similarity" mode. `cites` lists the
  `fact_id`s of the other facts this fact's items cite, ascending, excluding
  citations inside a merged fact; facts linked by citations in both
  directions stay separate facts — `None` in "similarity" mode.
- **Four new `stats` keys**, always present (0 in "similarity" mode):
  `scc_count`, `cycle_count`, `references_dropped` (references targeting
  density-filtered items are not edges and are counted here), and
  `self_references_ignored`.

### Changed
- **Docs terminology aligned with the two modes**: the `_tarjan_scc`
  docstring, the class/module descriptions and both READMEs now state that
  "similarity" mode detects undirected connected components (its edge set is
  symmetric), while "references" mode detects strongly connected components
  of directed citation edges. The default-mode code behavior is unchanged.
- **Version bumped to 1.2.0**.

### Notes
- Determinism rules are unchanged: neighbor traversal, cluster ordering and
  fact ordering keep following input appearance order, and outputs are
  byte-identical across `PYTHONHASHSEED` values in both modes. Item content
  and `payload` never appear in the new fields, `stats`, or error messages.

## [1.1.1] - 2026-11-07

### Changed
- **Packaging metadata migrated to the PEP 639 (SPDX) form**:
  `project.license` is now the plain SPDX expression `"MIT"` with
  `license-files = ["LICENSE"]`, and the deprecated
  `License :: OSI Approved :: MIT License` classifier was removed (the
  SPDX expression carries the licensing information). The `build-system`
  requirement is now `setuptools>=77.0`, the first release that
  understands PEP 639. This eliminates both setuptools deprecation
  warnings emitted since the 1.1.0 builds (`project.license` as a TOML
  table / License classifiers), whose announced removal deadline is
  2027-02-18. The packaging form mirrors sieve-referee.
- **Version bumped to 1.1.1**. A packaging-metadata-only release: no
  runtime code changes, the whole existing suite passes unchanged. PyPI
  artifacts are immutable, so the corrected metadata ships as a new
  version rather than a rebuild of 1.1.0.

## [1.1.0] - 2026-11-07

### Added
- **Deterministic output order**: `item_ids` are ordered by first appearance
  in the input, and the representative (longest content) is the
  earliest-appearing item among ties. Every remaining dependence on Python's
  set iteration order (graph-traversal neighbor order, cluster ordering, and
  fact ordering on confidence ties) is resolved by the same
  input-appearance rule. Outputs for the same input are byte-identical
  across processes and `PYTHONHASHSEED` values (pinned regression tests).
- **`dropped` list in `stats`**: every item removed from the results is
  reported as `{"item_id": ..., "reason": ...}` in input appearance order.
  The reason comes from a closed vocabulary — `low_density` is the only
  removal stage in the current pipeline (density filter). The key is always
  present and is an empty list when nothing was dropped. Item content and
  exception messages are never included.

### Changed
- **Duplicate `item_id`s are now rejected before the density filter.**
  Inputs whose duplicate-ID items would all have been filtered out previously
  slipped through; they now raise `ValueError` like any other input error.
  Inputs with a single occurrence of each ID behave exactly as before.
- **Version bumped to 1.1.0**, and the `pyproject.toml` development-status
  classifier corrected to `Development Status :: 3 - Alpha` to match the
  README's own MVP description.

### Fixed
- **Docs terminology**: the graph-reduction stage was documented as "Tarjan
  strongly connected components", but the code builds an undirected graph
  (edges are added in both directions), so the detected groups are undirected
  connected components. The documents now describe this accurately; the code
  itself is unchanged.
