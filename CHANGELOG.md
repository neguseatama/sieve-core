# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
