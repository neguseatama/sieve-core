"""
Sieve-Core (v1.4.0-MVP)
Deterministic Fact-Checking & Extraction Engine

Author: Kai IWASAKI
License: MIT
Description:
    A core engine that, in response to the flood of misinformation, copy-paste,
    and spin control driven by AI (generative AI and black-box judgments),
    deliberately avoids using AI and instead extracts only verified facts using
    a fully deterministic mathematical model and graph theory
    (Tarjan SCC / average-linkage Jaccard). Tarjan's SCC runs over a symmetric
    similarity-edge graph in the default "similarity" mode — where the SCCs
    therefore coincide with undirected connected components — and over a
    directed citation-edge graph in the "references" mode.

    Timeline observation: items may carry an optional integer `timestamp`.
    With `sync_window`, every fact reports — through the pure function
    `synchrony_record` — when its timed items start and end, and how many
    items and roles fall inside the fullest window of that width. The
    observation turns "one bot posted three times at once" and "three roles
    reported at different times" into different numbers; it never judges
    them. Times never take part in edges, clusters or scores, and the engine
    never reads a clock.

    Command line: `sieve-core run INPUT.jsonl -o OUT.json` reads one JSON
    object per line and writes the result document (engine version,
    settings, input fingerprint), and `sieve-core --self-check` compares
    the bundled sample with its fixed expectation. Three commands read
    result documents back without touching any file: `sieve-core verify
    INPUT.jsonl RESULT.json` re-runs the recorded params and compares,
    `sieve-core diff A.json B.json` lines two documents up, and
    `sieve-core explain RESULT.json FACT_ID --input INPUT.jsonl` shows
    how one fact's confidence was reached. Item content never reaches
    the output streams of any command; `explain` reports the author IDs
    of a fact's items alongside their roles and densities.
"""

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Callable, List, Dict, Set, Tuple, Any

__version__ = "1.4.0"

# ------------------------------------------------------------- vocabulary
# Closed vocabularies of the command line and the observation record.
# The READMEs list these words in the same order; the structure probes
# keep the three sources in sync.
INPUT_ISSUE_WORDS = (
    "bad_json", "not_object", "missing_field", "bad_type", "unknown_field",
    "bad_timestamp", "duplicate_id", "unknown_reference",
)
USAGE_WORDS = ("output_exists",)
CAUSE_WORDS = (
    "input_changed", "engine_version_changed", "facts_changed",
)
RECORD_ERROR_WORDS = ("record_mismatch", "fact_not_found", "bad_record")
SYNCHRONY_KEYS = (
    "timestamped", "first", "last", "span", "window", "window_start",
    "window_count", "window_roles",
)

_REQUIRED_FIELDS = ("item_id", "author_id", "author_role", "content")
_INPUT_FIELDS = _REQUIRED_FIELDS + ("references", "timestamp")

# The default settings, used as the command-line defaults. They match
# the SieveCoreEngine constructor; the result document records the
# values the engine instance actually carries.
DEFAULTS = {
    "density_threshold": 0.35,
    "exact_sim_threshold": 0.65,
    "jaccard_merge_threshold": 0.15,
    "sigmoid_alpha": 3.0,
    "sigmoid_k0": 1.5,
}


class GenericItemInput:
    """
    A single input data element to feed into the Sieve-Core Engine.

    Attributes:
        item_id (str): unique identifier for this item
        author_id (str): identifier of the poster/source
        author_role (str): the poster's independent attribute (e.g. "citizen", "media", "official")
        content (str): the text content to analyze
        payload (Any): arbitrary metadata (optional)
        references (Optional[List[str]]|Optional[Tuple[str, ...]]): item_ids this
            item cites, replies to, or reposts from (optional). Used only in
            the "references" relation mode; never read in the default mode.
        timestamp (Optional[int]): the moment of the post in seconds, on the
            epoch the caller decides (optional). None means "no time is
            known". Validated when `process` runs; never used for edges,
            clusters or scores — only for the `synchrony` observation.
    """
    def __init__(
        self,
        item_id: str,
        author_id: str,
        author_role: str,
        content: str,
        payload: Any = None,
        references: Any = None,
        timestamp: Any = None
    ):
        self.item_id = item_id
        self.author_id = author_id
        self.author_role = author_role
        self.content = content
        self.payload = payload
        self.references = references
        self.timestamp = timestamp


class FactClusterOutput:
    """
    A cluster of facts verified and extracted by the Sieve-Core Engine.

    Attributes:
        fact_id (str): ID of the extracted fact
        representative_content (str): the representative (longest) text in the cluster
        item_ids (List[str]): the input item IDs aggregated into this fact
        independent_sources_count (int): number of independent verifying sources (roles)
        confidence_score (float): confidence score computed by the sigmoid function (0.0-1.0)
        cycles (Optional[List[List[str]]]): size >= 2 strongly connected
            components (citation cycles) contained in this fact, in input
            appearance order; None in the default "similarity" mode.
        cites (Optional[List[str]]): fact_ids of other facts this fact's
            items cite, ascending; None in the default "similarity" mode.
        synchrony (Optional[Dict[str, int]]): the busiest-window record of
            this fact's timed items (see `synchrony_record`), or None when
            the run carried no `sync_window`.
    """
    def __init__(
        self,
        fact_id: str,
        representative_content: str,
        item_ids: List[str],
        independent_sources_count: int,
        confidence_score: float,
        cycles: Any = None,
        cites: Any = None,
        synchrony: Any = None
    ):
        self.fact_id = fact_id
        self.representative_content = representative_content
        self.item_ids = item_ids
        self.independent_sources_count = independent_sources_count
        self.confidence_score = confidence_score
        self.cycles = cycles
        self.cites = cites
        self.synchrony = synchrony


# ---------------------------------------------------------------- synchrony
def _check_sync_window(sync_window: Any) -> None:
    """`sync_window` is None or an integer of one second or more (bool
    excluded, like the other fail-closed checks)."""
    if sync_window is None:
        return
    if (isinstance(sync_window, bool) or not isinstance(sync_window, int)
            or sync_window < 1):
        raise ValueError("invalid sync_window: %r" % (sync_window,))


def synchrony_record(
    timestamped: List[Tuple[int, str]], window: int
) -> Dict[str, int]:
    """
    The busiest-window record of one fact's timed items; a pure function.

    `timestamped` is a list of (time, role) pairs in input appearance
    order (items without a time are not in the list); `window` is an
    integer of one second or more. The pairs are ordered by (time,
    appearance order); a window starts at every distinct time and covers
    the items whose times fall between its start and its start plus the
    window, bounds included. The fullest window wins; a tie goes to the
    earliest start. The keys follow `SYNCHRONY_KEYS`:

    - `timestamped`: how many of the fact's items carry a time (an empty
      list gives `{"timestamped": 0}` and nothing else),
    - `first` / `last` / `span`: the earliest time, the latest time and
      their difference,
    - `window`: the window width that was passed in,
    - `window_start`: the start time of the fullest window,
    - `window_count`: how many items fall inside it,
    - `window_roles`: how many distinct roles fall inside it.

    All values are integers. The function reads no clock and depends on
    nothing but its arguments, so the same input gives the same record on
    every run.
    """
    pairs = sorted(
        ((time, index, role) for index, (time, role) in enumerate(timestamped)),
        key=lambda pair: (pair[0], pair[1]),
    )
    if not pairs:
        return {"timestamped": 0}
    total = len(pairs)
    times = [pair[0] for pair in pairs]
    best_count = -1
    best_index = 0
    best_right = 0
    right = 0
    for start_index, (start, _, _) in enumerate(pairs):
        if start_index and times[start_index] == times[start_index - 1]:
            # The same start time gives the same window; keep the first.
            continue
        if right < start_index:
            right = start_index
        while right < total and times[right] <= start + window:
            right += 1
        count = right - start_index
        if count > best_count:
            best_count = count
            best_index = start_index
            best_right = right
    roles = {pair[2] for pair in pairs[best_index:best_right]}
    return {
        "timestamped": total,
        "first": times[0],
        "last": times[-1],
        "span": times[-1] - times[0],
        "window": window,
        "window_start": times[best_index],
        "window_count": best_count,
        "window_roles": len(roles),
    }


class SieveCoreEngine:
    """
    A fully deterministic fact-checking / extraction core engine.

    Two relation modes share the same 4-stage pipeline: the default
    "similarity" mode builds symmetric similarity edges (as since v1.0.0,
    so the detected SCCs equal undirected connected components), while the
    "references" mode builds directed citation edges A -> B ("A cites B")
    from the items' optional `references` lists, collapses mutually citing
    cycles (strongly connected components) into single facts, and reports
    the cycles and the citation flow between merged facts (`cycles` and
    `cites` on FactClusterOutput, plus four new `stats` keys).
    """
    def __init__(
        self,
        density_threshold: float = 0.35,
        exact_sim_threshold: float = 0.65,
        jaccard_merge_threshold: float = 0.15,
        sigmoid_alpha: float = 3.0,
        sigmoid_k0: float = 1.5
    ):
        """
        Initialize the engine's various thresholds.

        Args:
            density_threshold (float): minimum information density; removes low-density
                text (filler expressions, smokescreen noise).
            exact_sim_threshold (float): similarity threshold above which Tarjan SCC treats
                two items as identical wording / a copy-paste cycle.
            jaccard_merge_threshold (float): threshold at which clusters are merged to
                account for paraphrasing/variation.
            sigmoid_alpha (float): the steepness of the confidence sigmoid curve.
            sigmoid_k0 (float): the inflection point (independent role count) at which
                confidence crosses 0.5.
        """
        self.density_threshold = density_threshold
        self.exact_sim_threshold = exact_sim_threshold
        self.jaccard_merge_threshold = jaccard_merge_threshold
        self.sigmoid_alpha = sigmoid_alpha
        self.sigmoid_k0 = sigmoid_k0

    def _default_density_fn(self, text: str) -> float:
        """Default information-density calculation, based on the ratio of unique characters."""
        if not text:
            return 0.0
        return len(set(text)) / len(text)

    def _ngram_extract(self, text: str, n: int = 2) -> Set[str]:
        """Extract n-gram features."""
        if len(text) < n:
            return {text}
        return {text[i:i + n] for i in range(len(text) - n + 1)}

    def _jaccard_similarity(self, set_a: Set[str], set_b: Set[str]) -> float:
        """Exact Jaccard similarity computation (O(1)-O(N))."""
        intersection = len(set_a & set_b)
        union = len(set_a | set_b)
        return intersection / union if union > 0 else 0.0

    def calculate_confidence(self, k_roles: int) -> float:
        """
        Compute a confidence score (0.0-1.0) from the independent source count (k_roles).

        Formula:
            f(k) = 1 / (1 + exp(-alpha * (k - k0)))

        This is factored out as its own method rather than inlined in process() so
        that the sigmoid curve's mathematical properties (monotonic increase, point
        symmetry around the inflection point, saturating behavior at the extremes)
        can be unit-tested directly, without going through an end-to-end run.
        """
        confidence = 1.0 / (1.0 + math.exp(-self.sigmoid_alpha * (k_roles - self.sigmoid_k0)))
        return round(confidence, 4)

    def _tarjan_scc(self, nodes: List[str], adj_list: Dict[str, Set[str]]) -> List[List[str]]:
        """
        Tarjan's strongly connected components (SCC) algorithm, implemented
        iteratively (an explicit call-stack simulation) instead of recursively,
        to avoid hitting Python's recursion limit on deep input graphs.

        Terminology follows the relation mode: in the default "similarity"
        mode the edge set is symmetric (every edge is added in both
        directions), so the detected SCCs coincide with undirected connected
        components. In the "references" mode the edges are directed citation
        edges (A -> B means "A cites B"), so the detected SCCs are strongly
        connected components in the strict sense.
        """
        index = 0
        stack: List[str] = []
        indices: Dict[str, int] = {}
        lowlink: Dict[str, int] = {}
        on_stack: Dict[str, bool] = {node: False for node in nodes}
        sccs: List[List[str]] = []

        for node in nodes:
            if node not in indices:
                work_stack = [(node, 0, list(adj_list.get(node, [])))]
                indices[node] = index
                lowlink[node] = index
                index += 1
                stack.append(node)
                on_stack[node] = True

                while work_stack:
                    v, i, neighbors = work_stack[-1]
                    if i < len(neighbors):
                        w = neighbors[i]
                        work_stack[-1] = (v, i + 1, neighbors)
                        if w not in indices:
                            indices[w] = index
                            lowlink[w] = index
                            index += 1
                            stack.append(w)
                            on_stack[w] = True
                            work_stack.append((w, 0, list(adj_list.get(w, []))))
                        elif on_stack[w]:
                            lowlink[v] = min(lowlink[v], indices[w])
                    else:
                        work_stack.pop()
                        if work_stack:
                            parent = work_stack[-1][0]
                            lowlink[parent] = min(lowlink[parent], lowlink[v])

                        if lowlink[v] == indices[v]:
                            scc = []
                            while True:
                                w = stack.pop()
                                on_stack[w] = False
                                scc.append(w)
                                if w == v:
                                    break
                            sccs.append(scc)
        return sccs

    def process(
        self,
        items: List[GenericItemInput],
        density_fn: Callable[[str], float] = None,
        similarity_fn: Callable[[str, str], float] = None,
        relation_mode: str = "similarity",
        sync_window: Any = None
    ) -> Tuple[List[FactClusterOutput], Dict[str, Any]]:
        """
        Run the 4-stage pipeline to extract and score facts.

        Args:
            items: the input items.
            density_fn: optional density evaluator (default: unique-char
                ratio).
            similarity_fn: optional similarity evaluator (default: 2-gram
                Jaccard). Feeds the similarity edges in "similarity" mode
                and the average-linkage merge in both modes.
            relation_mode: "similarity" (default) builds symmetric
                similarity edges exactly as before (the items' `references`
                are never read); "references" builds directed edges
                A -> B ("A cites B") from the items' `references` lists,
                and reports `cycles` / `cites`. Any other value raises
                ValueError.
            sync_window: optional observation width in seconds (an integer
                of 1 or more). When given, every fact carries its
                `synchrony` record (see `synchrony_record`); without it the
                records are None and the output matches the older engine
                byte for byte. The times never take part in edges,
                clusters or scores — the fact split and the confidence
                scores are the same with and without a window.
        """
        if relation_mode not in ("similarity", "references"):
            raise ValueError(
                f"Unknown relation_mode: {relation_mode!r}. "
                'Allowed values are "similarity" (default) and "references".'
            )
        _check_sync_window(sync_window)
        references_mode = relation_mode == "references"
        if density_fn is None:
            density_fn = self._default_density_fn
        if similarity_fn is None:
            similarity_fn = lambda a, b: self._jaccard_similarity(
                self._ngram_extract(a), self._ngram_extract(b)
            )

        # 0. Input validation: duplicate item_ids are rejected BEFORE any
        # filtering, so duplicates among items that would later be filtered
        # out are also caught (previously they slipped through).
        seen_ids: Set[str] = set()
        duplicate_ids: Set[str] = set()
        for item in items:
            if item.item_id in seen_ids:
                duplicate_ids.add(item.item_id)
            seen_ids.add(item.item_id)
        if duplicate_ids:
            raise ValueError(
                f"Duplicate item_id(s) found: {sorted(duplicate_ids)}."
                " item_id must be unique across all input items."
            )

        # 0b. Timestamp validation, fail-closed and batched like the
        # reference relations: every timestamp is None or a non-negative
        # integer (bool excluded). The message lists the offending item
        # IDs ascending and never item content. The check runs over the
        # raw input in both modes; times are observation data only.
        bad_timestamps = [
            item.item_id for item in items
            if item.timestamp is not None
            and (isinstance(item.timestamp, bool)
                 or not isinstance(item.timestamp, int)
                 or item.timestamp < 0)
        ]
        if bad_timestamps:
            raise ValueError(
                "invalid timestamp for items: "
                f"{', '.join(sorted(bad_timestamps))}"
            )

        # 1. Density score filter. Dropped items are recorded as
        # (item_id, reason) pairs in input appearance order, with a closed
        # vocabulary reason and no item content.
        filtered_items: List[GenericItemInput] = []
        dropped: List[Dict[str, str]] = []
        for item in items:
            if density_fn(item.content) >= self.density_threshold:
                filtered_items.append(item)
            else:
                dropped.append({"item_id": item.item_id, "reason": "low_density"})

        item_map = {item.item_id: item for item in filtered_items}
        node_ids = list(item_map.keys())
        # Input appearance order is the global tie-breaking order.
        order_index: Dict[str, int] = {nid: pos for pos, nid in enumerate(node_ids)}

        # 2. Build edges. In the default "similarity" mode the edge set is
        # symmetric (an edge is added in both directions), so the detected
        # SCCs coincide with undirected connected components. In the
        # "references" mode the edges are directed citation edges built
        # from the items' reference lists, so Tarjan SCC works in its
        # strict sense; similarity is not consulted for edges in this mode.
        adj_list: Dict[str, List[str]] = {nid: [] for nid in node_ids}

        if references_mode:
            # 2a. Fail-closed validation of the reference relations on the
            # raw input (surviving and density-filtered items alike).
            # Messages carry only item IDs, never item content.
            known_ids = {item.item_id for item in items}
            for item in items:
                refs = item.references
                if refs is None:
                    continue
                if not isinstance(refs, (list, tuple)) or not all(
                    isinstance(ref, str) for ref in refs
                ):
                    raise ValueError(
                        f"Invalid references for item '{item.item_id}':"
                        " references must be None or a list/tuple of"
                        " item_id strings."
                    )
                unknown = sorted({ref for ref in refs if ref not in known_ids})
                if unknown:
                    raise ValueError(
                        f"Unknown reference item_id(s) for item"
                        f" '{item.item_id}': {unknown}. Each reference must"
                        " name an item_id that exists in the input."
                    )

            # 2b. Directed edges A -> B ("A cites B") from the normalized
            # reference lists (duplicates collapse to their first
            # occurrence). Self references are ignored and counted;
            # references targeting density-filtered items are not edges and
            # are counted; references issued by filtered items are not
            # edges either (their source is not a node of the graph).
            dropped_ids = {entry["item_id"] for entry in dropped}
            reference_edges: List[Tuple[str, str]] = []
            self_references_ignored = 0
            references_dropped = 0
            for item in items:
                refs = item.references
                if refs is None:
                    continue
                seen_refs: Set[str] = set()
                for ref in refs:
                    if ref in seen_refs:
                        continue
                    seen_refs.add(ref)
                    if ref == item.item_id:
                        self_references_ignored += 1
                    elif ref in dropped_ids:
                        references_dropped += 1
                    elif item.item_id not in dropped_ids:
                        reference_edges.append((item.item_id, ref))

            for src, dst in reference_edges:
                adj_list[src].append(dst)
        else:
            for i in range(len(node_ids)):
                for j in range(i + 1, len(node_ids)):
                    id_a, id_b = node_ids[i], node_ids[j]
                    sim = similarity_fn(item_map[id_a].content, item_map[id_b].content)
                    if sim >= self.exact_sim_threshold:
                        adj_list[id_a].append(id_b)
                        adj_list[id_b].append(id_a)

        # Enumerate neighbors in input appearance order so the traversal (and
        # therefore the detected-component order and result assembly) is fully
        # deterministic across runs and PYTHONHASHSEED values.
        ordered_adj_list: Dict[str, List[str]] = {
            nid: sorted(neighbors, key=order_index.__getitem__)
            for nid, neighbors in adj_list.items()
        }

        scc_clusters = self._tarjan_scc(node_ids, ordered_adj_list)

        # 3. Deterministic cluster merging (average-linkage, to mitigate chaining).
        # Each cluster is kept sorted in input appearance order, and the cluster
        # list itself is ordered by each cluster's earliest input position.
        clusters: List[List[str]] = [
            sorted(scc, key=lambda nid: order_index[nid]) for scc in scc_clusters
        ]
        clusters.sort(key=lambda cl: order_index[cl[0]])
        merged = True
        while merged:
            merged = False
            new_clusters: List[List[str]] = []
            visited = [False] * len(clusters)

            for i in range(len(clusters)):
                if visited[i]:
                    continue
                current_cluster = list(clusters[i])
                for j in range(i + 1, len(clusters)):
                    if visited[j]:
                        continue
                    total_sim = sum(
                        similarity_fn(item_map[id_a].content, item_map[id_b].content)
                        for id_a in current_cluster
                        for id_b in clusters[j]
                    )
                    avg_sim = total_sim / (len(current_cluster) * len(clusters[j]))
                    if avg_sim >= self.jaccard_merge_threshold:
                        current_cluster = sorted(
                            current_cluster + clusters[j],
                            key=order_index.__getitem__,
                        )
                        visited[j] = True
                        merged = True

                visited[i] = True
                new_clusters.append(current_cluster)
            clusters = new_clusters

        # 4. Sigmoid confidence scoring and result assembly
        if references_mode:
            # cycles: the size >= 2 SCCs contained in each fact, listed in
            # input appearance order (inside each SCC and across SCCs).
            ordered_sccs = [
                sorted(scc, key=lambda nid: order_index[nid])
                for scc in scc_clusters
            ]
            ordered_sccs.sort(key=lambda cl: order_index[cl[0]])
            cluster_pos: Dict[str, int] = {}
            for pos, cluster in enumerate(clusters):
                for nid in cluster:
                    cluster_pos[nid] = pos
            cycles_by_pos: Dict[int, List[List[str]]] = {}
            for scc in ordered_sccs:
                if len(scc) >= 2:
                    cycles_by_pos.setdefault(cluster_pos[scc[0]], []).append(scc)
            # cites: the citation flow between merged facts (the
            # condensation of the reference graph), expressed with the
            # final fact IDs. Citations inside a merged fact are excluded;
            # facts linked by citations in both directions stay two facts.
            fact_id_by_pos = {
                pos: f"FACT-{pos+1:03d}" for pos in range(len(clusters))
            }
            cites_by_pos: Dict[int, Set[str]] = {
                pos: set() for pos in range(len(clusters))
            }
            for src, dst in reference_edges:
                src_pos = cluster_pos[src]
                dst_pos = cluster_pos[dst]
                if src_pos != dst_pos:
                    cites_by_pos[src_pos].add(fact_id_by_pos[dst_pos])

        results: List[FactClusterOutput] = []
        for idx, cluster in enumerate(clusters):
            # cluster is already sorted by input appearance order: item_ids and
            # the representative tie-break below follow that order.
            cluster_items = [item_map[nid] for nid in cluster]
            unique_roles = {item.author_role for item in cluster_items}
            k_roles = len(unique_roles)

            confidence = self.calculate_confidence(k_roles)
            rep_item = max(cluster_items, key=lambda x: len(x.content))

            synchrony = None
            if sync_window is not None:
                synchrony = synchrony_record(
                    [
                        (item.timestamp, item.author_role)
                        for item in cluster_items
                        if item.timestamp is not None
                    ],
                    sync_window,
                )

            results.append(
                FactClusterOutput(
                    fact_id=f"FACT-{idx+1:03d}",
                    representative_content=rep_item.content,
                    item_ids=[item.item_id for item in cluster_items],
                    independent_sources_count=k_roles,
                    confidence_score=round(confidence, 4),
                    cycles=(
                        cycles_by_pos.get(idx, [])
                        if references_mode else None
                    ),
                    cites=(
                        sorted(cites_by_pos[idx]) if references_mode else None
                    ),
                    synchrony=synchrony,
                )
            )

        # Deterministic result order: confidence descending; ties keep facts
        # ordered by their earliest input appearance (stable sort).
        results.sort(key=lambda x: order_index[x.item_ids[0]])
        results.sort(key=lambda x: x.confidence_score, reverse=True)

        if references_mode:
            scc_count_value = len(scc_clusters)
            cycle_count_value = sum(
                1 for scc in scc_clusters if len(scc) >= 2
            )
            refs_dropped_value = references_dropped
            self_refs_value = self_references_ignored
        else:
            # The default mode has no directed relations, so the four new
            # stats keys are always present and zero.
            scc_count_value = 0
            cycle_count_value = 0
            refs_dropped_value = 0
            self_refs_value = 0

        stats = {
            "raw_input_count": len(items),
            "filtered_input_count": len(filtered_items),
            "extracted_facts_count": len(results),
            "dropped": dropped,
            "scc_count": scc_count_value,
            "cycle_count": cycle_count_value,
            "references_dropped": refs_dropped_value,
            "self_references_ignored": self_refs_value,
        }

        return results, stats

# ------------------------------------------------------------ command line
_SAMPLE_JSONL = """{"author_id": "bot_1", "author_role": "bot", "content": "Pier road closed until Friday.", "item_id": "a1", "timestamp": 1000}
{"author_id": "bot_2", "author_role": "bot", "content": "PSA: Pier road closed until Friday.", "item_id": "a2", "timestamp": 1002}
{"author_id": "bot_3", "author_role": "bot", "content": "Pier road closed until Friday!!", "item_id": "a3", "timestamp": 1003}
{"author_id": "cit_1", "author_role": "citizen", "content": "Pier road closed till Friday, city says.", "item_id": "c1", "timestamp": 5000}
{"author_id": "media_1", "author_role": "media", "content": "City: pier road closed until Friday.", "item_id": "m1", "timestamp": 9000}
{"author_id": "media_2", "author_role": "media", "content": "Ferry adds two night crossings.", "item_id": "z1", "timestamp": 2000}
{"author_id": "cit_2", "author_role": "citizen", "content": "Ferry adds two night crossings today.", "item_id": "z2", "timestamp": 2060}
"""


def _line_issue(obj, seen):
    """The first closed word for one input line, or None."""
    if not isinstance(obj, dict):
        return "not_object"
    for key in obj:
        if key not in _INPUT_FIELDS:
            return "unknown_field"
    for key in _REQUIRED_FIELDS:
        if key not in obj:
            return "missing_field"
    for key in _REQUIRED_FIELDS:
        if not isinstance(obj[key], str):
            return "bad_type"
    refs = obj.get("references")
    if refs is not None:
        if (isinstance(refs, str) or not isinstance(refs, list)
                or not all(isinstance(ref, str) for ref in refs)):
            return "bad_type"
    stamp = obj.get("timestamp")
    if (stamp is not None and (isinstance(stamp, bool)
                               or not isinstance(stamp, int)
                               or stamp < 0)):
        return "bad_timestamp"
    if obj["item_id"] in seen:
        return "duplicate_id"
    return None


def _read_jsonl(text, relation_mode):
    """Parse one JSON object per line; returns (records, issues).

    `records` holds (line number, object or None) for every non-blank
    line; `issues` holds (line number, word) with at most one word per
    line, in line order. Blank lines are skipped and keep no number.
    """
    issues = []
    records = []
    seen = set()
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for lineno, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            issues.append((lineno, "bad_json"))
            records.append((lineno, None))
            continue
        word = _line_issue(obj, seen)
        if word:
            issues.append((lineno, word))
            records.append((lineno, None))
            continue
        seen.add(obj["item_id"])
        records.append((lineno, obj))
    if relation_mode == "references":
        for lineno, obj in records:
            if obj is None:
                continue
            refs = obj.get("references") or ()
            if any(ref not in seen for ref in refs):
                issues.append((lineno, "unknown_reference"))
    return records, issues


def _result_document(results, stats, items, relation_mode, sync_window,
                     digest, engine):
    """The result document: engine, facts, params, record, stats.

    The `params` block echoes the settings this run actually used: the
    relation mode and window that were passed in, and the thresholds the
    engine instance carries (which the command line and the engine
    arguments alike flow into)."""
    dropped_ids = {entry["item_id"] for entry in stats["dropped"]}
    timestamped_items = sum(
        1 for item in items
        if item.timestamp is not None and item.item_id not in dropped_ids
    )
    facts = []
    for fact in results:
        facts.append({
            "fact_id": fact.fact_id,
            "representative_content": fact.representative_content,
            "item_ids": list(fact.item_ids),
            "independent_sources_count": fact.independent_sources_count,
            "confidence_score": round(fact.confidence_score, 6),
            "cycles": fact.cycles,
            "cites": (list(fact.cites) if fact.cites is not None else None),
            "synchrony": (dict(fact.synchrony)
                          if fact.synchrony is not None else None),
        })
    params = {
        "relation_mode": relation_mode,
        "sync_window": sync_window,
        "density_threshold": engine.density_threshold,
        "exact_sim_threshold": engine.exact_sim_threshold,
        "jaccard_merge_threshold": engine.jaccard_merge_threshold,
        "sigmoid_alpha": engine.sigmoid_alpha,
        "sigmoid_k0": engine.sigmoid_k0,
    }
    return {
        "engine": {"name": "sieve-core", "version": __version__},
        "facts": facts,
        "params": params,
        "record": {"input_items": len(items), "input_sha256": digest},
        "stats": dict(stats,
                      timestamped_items=timestamped_items,
                      sync_window=sync_window),
    }


def _serialize(document):
    """The document as file bytes: keys ascending, two-space indent."""
    return json.dumps(document, ensure_ascii=False, sort_keys=True,
                      indent=2) + "\n"


def _input_digest(text):
    """The input fingerprint recorded in `record.input_sha256`: the SHA-256
    of the input bytes after CRLF is normalized to LF."""
    normalized = text.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _run_pipeline(text, engine, relation_mode, sync_window):
    """Everything between the input text and the result document.

    Returns (document_text, issues, document); exactly one of
    document_text and issues is None, and document is None whenever
    issues is not None.
    """
    records, issues = _read_jsonl(text, relation_mode)
    if issues:
        return None, issues, None
    items = [
        GenericItemInput(
            obj["item_id"], obj["author_id"], obj["author_role"],
            obj["content"], None, obj.get("references"),
            obj.get("timestamp"))
        for _, obj in records
    ]
    digest = _input_digest(text)
    results, stats = engine.process(
        items, relation_mode=relation_mode, sync_window=sync_window)
    document = _result_document(results, stats, items, relation_mode,
                                sync_window, digest, engine)
    return _serialize(document), None, document


def _self_check():
    """Run the bundled sample and compare with the fixed expectation."""
    document, issues, _ = _run_pipeline(
        _SAMPLE_JSONL, SieveCoreEngine(), "similarity", 60)
    if issues or document != _SELF_CHECK_EXPECTED:
        sys.stderr.write("self-check: mismatch\n")
        return 1
    sys.stdout.write("self-check: ok\n")
    return 0


_SELF_CHECK_EXPECTED = _run_pipeline(
    _SAMPLE_JSONL, SieveCoreEngine(), "similarity", 60)[0]


# -------------------------------------------------------- result documents
# Reading a result document back: verify re-runs and compares, diff lines
# two documents up, explain shows how one confidence was reached. All three
# write no files and never put item content on any stream.

_RESULT_PARAM_KEYS = (
    "relation_mode", "sync_window", "density_threshold",
    "exact_sim_threshold", "jaccard_merge_threshold",
    "sigmoid_alpha", "sigmoid_k0",
)
_FACT_KEYS = ("fact_id", "representative_content", "item_ids",
              "independent_sources_count", "confidence_score",
              "cycles", "cites", "synchrony")
# The fact fields `diff` compares; `fact_id` and the representative text
# are not compared (the fact identity is the item_ids set).
_DIFF_FACT_FIELDS = ("independent_sources_count", "confidence_score",
                     "cycles", "synchrony")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_result_document(document):
    """Raise ValueError('bad_record') when the value cannot serve as a
    result document: not the document shape, a broken fact entry, or
    params the engine would reject. The check reads only what verify,
    diff and explain need; it never looks at item content."""
    if not isinstance(document, dict):
        raise ValueError("bad_record")
    if set(document) != {"engine", "facts", "params", "record", "stats"}:
        raise ValueError("bad_record")
    engine = document["engine"]
    if (not isinstance(engine, dict)
            or engine.get("name") != "sieve-core"
            or not isinstance(engine.get("version"), str)
            or not engine["version"]):
        raise ValueError("bad_record")
    facts = document["facts"]
    if not isinstance(facts, list):
        raise ValueError("bad_record")
    for fact in facts:
        if not isinstance(fact, dict) or set(fact) != set(_FACT_KEYS):
            raise ValueError("bad_record")
        if not isinstance(fact["fact_id"], str) or not fact["fact_id"]:
            raise ValueError("bad_record")
        if not isinstance(fact["representative_content"], str):
            raise ValueError("bad_record")
        item_ids = fact["item_ids"]
        if (not isinstance(item_ids, list) or not item_ids
                or not all(isinstance(v, str) for v in item_ids)):
            raise ValueError("bad_record")
        count = fact["independent_sources_count"]
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise ValueError("bad_record")
        if not _is_number(fact["confidence_score"]):
            raise ValueError("bad_record")
        for key in ("cycles", "cites"):
            if fact[key] is not None and not isinstance(fact[key], list):
                raise ValueError("bad_record")
        if (fact["synchrony"] is not None
                and not isinstance(fact["synchrony"], dict)):
            raise ValueError("bad_record")
    params = document["params"]
    if not isinstance(params, dict) or set(params) != set(_RESULT_PARAM_KEYS):
        raise ValueError("bad_record")
    if params["relation_mode"] not in ("similarity", "references"):
        raise ValueError("bad_record")
    window = params["sync_window"]
    if (window is not None and (isinstance(window, bool)
                                or not isinstance(window, int)
                                or window < 1)):
        raise ValueError("bad_record")
    for key in ("density_threshold", "exact_sim_threshold",
                "jaccard_merge_threshold"):
        if not _is_number(params[key]) or not 0.0 <= params[key] <= 1.0:
            raise ValueError("bad_record")
    if not _is_number(params["sigmoid_alpha"]) or params["sigmoid_alpha"] <= 0:
        raise ValueError("bad_record")
    if not _is_number(params["sigmoid_k0"]) or params["sigmoid_k0"] < 0:
        raise ValueError("bad_record")
    record = document["record"]
    if (not isinstance(record, dict)
            or set(record) != {"input_items", "input_sha256"}
            or not isinstance(record["input_sha256"], str)
            or not record["input_sha256"]):
        raise ValueError("bad_record")
    items = record["input_items"]
    if not isinstance(items, int) or isinstance(items, bool) or items < 0:
        raise ValueError("bad_record")
    if not isinstance(document["stats"], dict):
        raise ValueError("bad_record")


def verify(input_text, recorded_text):
    """Re-run INPUT with the recorded params and compare with the record.

    `input_text` is the JSONL input, `recorded_text` the result document
    as it was written. Returns {"result": "reproduced", "causes": ()}
    when the rebuilt document matches the record byte for byte, and
    {"result": "changed", "causes": (...)} otherwise, with every cause
    word that applies, in CAUSE_WORDS order, without duplicates. The
    cause words name what moved: `input_changed` (the input fingerprint
    differs from `record.input_sha256`), `engine_version_changed`
    (`engine.version` differs from this version), `facts_changed` (the
    re-run facts differ from the recorded ones). Raises
    ValueError('bad_record') when the record cannot serve as a result
    document. Writes no files.
    """
    try:
        recorded = json.loads(recorded_text)
    except ValueError:
        raise ValueError("bad_record")
    _check_result_document(recorded)
    params = recorded["params"]
    engine = SieveCoreEngine(
        density_threshold=params["density_threshold"],
        exact_sim_threshold=params["exact_sim_threshold"],
        jaccard_merge_threshold=params["jaccard_merge_threshold"],
        sigmoid_alpha=params["sigmoid_alpha"],
        sigmoid_k0=params["sigmoid_k0"],
    )
    rebuilt, issues, _ = _run_pipeline(
        input_text, engine, params["relation_mode"], params["sync_window"])
    if (rebuilt is not None
            and rebuilt.encode("utf-8") == recorded_text.encode("utf-8")):
        return {"result": "reproduced", "causes": ()}
    causes = []
    if _input_digest(input_text) != recorded["record"]["input_sha256"]:
        causes.append("input_changed")
    if recorded["engine"]["version"] != __version__:
        causes.append("engine_version_changed")
    if rebuilt is None:
        # The recorded input was valid, so a rebuild that fails means the
        # input moved away from what the record was built from.
        causes.append("facts_changed")
    elif json.loads(rebuilt)["facts"] != recorded["facts"]:
        causes.append("facts_changed")
    return {"result": "changed", "causes": tuple(causes)}


def diff(record_a, record_b):
    """Compare two result documents.

    Facts match by their `item_ids` sets; `fact_id` is not compared (it
    can move), and the representative text is not part of the report.
    Returns the report with the keys `facts` (the `same`, `changed`,
    `only_a` and `only_b` counts), `changed` (one entry per changed
    fact, ordered by the fact's `item_ids` ascending, carrying the names
    and both values of every differing field among
    `independent_sources_count`, `confidence_score`, `cycles` and
    `synchrony`), `params` (the names and both values of every differing
    setting) and `input_same` (whether the two input fingerprints
    agree). Raises ValueError('bad_record') when either document cannot
    serve as a result document.
    """
    _check_result_document(record_a)
    _check_result_document(record_b)
    facts_a = {frozenset(f["item_ids"]): f for f in record_a["facts"]}
    facts_b = {frozenset(f["item_ids"]): f for f in record_b["facts"]}
    same = changed = only_a = only_b = 0
    changed_entries = []
    for key, fact_a in facts_a.items():
        fact_b = facts_b.get(key)
        if fact_b is None:
            only_a += 1
            continue
        entry = {}
        for field in _DIFF_FACT_FIELDS:
            if fact_a[field] != fact_b[field]:
                entry[field] = {"a": fact_a[field], "b": fact_b[field]}
        if entry:
            changed += 1
            entry["item_ids"] = sorted(key)
            changed_entries.append(entry)
        else:
            same += 1
    for key in facts_b:
        if key not in facts_a:
            only_b += 1
    changed_entries.sort(key=lambda entry: entry["item_ids"])
    params = {}
    for key in sorted(_RESULT_PARAM_KEYS):
        value_a = record_a["params"][key]
        value_b = record_b["params"][key]
        if value_a != value_b:
            params[key] = {"a": value_a, "b": value_b}
    return {
        "changed": changed_entries,
        "facts": {"changed": changed, "only_a": only_a,
                  "only_b": only_b, "same": same},
        "input_same": (record_a["record"]["input_sha256"]
                       == record_b["record"]["input_sha256"]),
        "params": params,
    }


def explain(record, input_text, fact_id):
    """Show how one fact's confidence was reached, as numbers.

    `input_text` must carry the same fingerprint the record recorded,
    or the word `input_changed` is raised. Returns the report: the
    fact's items (item_id, author_id, author_role and the default
    density of the content), the independent source count `k` with the
    unit it was counted in, the sigmoid inputs and exponent, and the
    score before rounding and as the record holds it. Raises
    ValueError('fact_not_found') for a FACT_ID the record does not
    carry, and ValueError('record_mismatch') — with no report — when
    the recomputed score disagrees with the recorded one. Item content
    is never part of the report.
    """
    _check_result_document(record)
    if _input_digest(input_text) != record["record"]["input_sha256"]:
        raise ValueError("input_changed")
    fact = None
    for entry in record["facts"]:
        if entry["fact_id"] == fact_id:
            fact = entry
            break
    if fact is None:
        raise ValueError("fact_not_found")
    records, issues = _read_jsonl(input_text, "similarity")
    if issues:
        # A matching fingerprint leaves no room for a broken line; treat
        # it as a record that does not match its input.
        raise ValueError("record_mismatch")
    by_id = {obj["item_id"]: obj for _, obj in records}
    items = []
    roles = set()
    for item_id in fact["item_ids"]:
        obj = by_id.get(item_id)
        if obj is None:
            raise ValueError("record_mismatch")
        roles.add(obj["author_role"])
        items.append({
            "item_id": item_id,
            "author_id": obj["author_id"],
            "author_role": obj["author_role"],
            "density": SieveCoreEngine()._default_density_fn(obj["content"]),
        })
    alpha = record["params"]["sigmoid_alpha"]
    k0 = record["params"]["sigmoid_k0"]
    k = len(roles)
    exponent = alpha * (k - k0)
    raw = 1.0 / (1.0 + math.exp(-exponent))
    score = round(round(raw, 4), 6)
    if score != fact["confidence_score"]:
        raise ValueError("record_mismatch")
    return {
        "fact_id": fact["fact_id"],
        "items": items,
        "independent_sources_count": k,
        "independent_sources_unit": "author_roles",
        "params": {"sigmoid_alpha": alpha, "sigmoid_k0": k0},
        "exponent": exponent,
        "confidence_score_raw": raw,
        "confidence_score": fact["confidence_score"],
    }


def _read_recorded_text(path):
    """The recorded document file as text, or a line for the error
    stream: the cannot-read line for an unreadable path, the closed word
    for bytes no document can be read from."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None, "sieve-core: cannot read %s\n" % path
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "bad_record\n"


def _read_input_text(path):
    """The input file as text, or a line for the error stream."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None, "sieve-core: cannot read %s\n" % path
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "sieve-core: cannot read %s\n" % path


def _parse_recorded(text):
    """Parse and validate one recorded document (bad_record on failure)."""
    try:
        document = json.loads(text)
    except ValueError:
        raise ValueError("bad_record")
    _check_result_document(document)
    return document


def _build_parser():
    parser = argparse.ArgumentParser(
        prog="sieve-core",
        description="Group submitted items into facts and score them.")
    parser.add_argument("--self-check", action="store_true",
                        help="run the bundled sample and compare it with "
                             "the fixed expectation")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="read INPUT.jsonl, write OUT.json")
    run.add_argument("input", metavar="INPUT.jsonl")
    run.add_argument("-o", "--output", required=True, metavar="OUT.json",
                     help="the result document (a new file only)")
    run.add_argument("--relation-mode", choices=["similarity", "references"],
                     default="similarity")
    run.add_argument("--sync-window", type=int, default=None,
                     help="observation window in seconds (1 or more)")
    run.add_argument("--density-threshold", type=float,
                     default=DEFAULTS["density_threshold"])
    run.add_argument("--exact-sim-threshold", type=float,
                     default=DEFAULTS["exact_sim_threshold"])
    run.add_argument("--jaccard-merge-threshold", type=float,
                     default=DEFAULTS["jaccard_merge_threshold"])
    run.add_argument("--sigmoid-alpha", type=float,
                     default=DEFAULTS["sigmoid_alpha"])
    run.add_argument("--sigmoid-k0", type=float,
                     default=DEFAULTS["sigmoid_k0"])
    verify_cmd = sub.add_parser(
        "verify",
        help="re-run INPUT.jsonl with the recorded params and compare")
    verify_cmd.add_argument("input", metavar="INPUT.jsonl")
    verify_cmd.add_argument("record", metavar="RESULT.json")
    diff_cmd = sub.add_parser(
        "diff", help="compare two result documents as JSON")
    diff_cmd.add_argument("record_a", metavar="A.json")
    diff_cmd.add_argument("record_b", metavar="B.json")
    explain_cmd = sub.add_parser(
        "explain",
        help="show how one fact's confidence was reached, as JSON")
    explain_cmd.add_argument("record", metavar="RESULT.json")
    explain_cmd.add_argument("fact_id", metavar="FACT_ID")
    explain_cmd.add_argument("--input", required=True, metavar="INPUT.jsonl",
                             help="the input the record was built from")
    return parser


def _check_run_options(args):
    """A usage message for the values argparse accepts but the engine
    rejects, or None."""
    if args.sync_window is not None and args.sync_window < 1:
        return "--sync-window must be an integer of 1 or more"
    for name in ("density_threshold", "exact_sim_threshold",
                 "jaccard_merge_threshold"):
        if not 0.0 <= getattr(args, name) <= 1.0:
            return "--%s must be between 0 and 1" % name.replace("_", "-")
    if not args.sigmoid_alpha > 0.0:
        return "--sigmoid-alpha must be greater than 0"
    if not args.sigmoid_k0 >= 0.0:
        return "--sigmoid-k0 must be 0 or more"
    return None


def _cmd_run(args):
    problem = _check_run_options(args)
    if problem:
        sys.stderr.write("sieve-core: %s\n" % problem)
        return 2
    if Path(args.output).exists():
        sys.stderr.write("output_exists\n")
        return 2
    try:
        text = Path(args.input).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        sys.stderr.write("sieve-core: cannot read %s\n" % args.input)
        return 2
    engine = SieveCoreEngine(
        density_threshold=args.density_threshold,
        exact_sim_threshold=args.exact_sim_threshold,
        jaccard_merge_threshold=args.jaccard_merge_threshold,
        sigmoid_alpha=args.sigmoid_alpha,
        sigmoid_k0=args.sigmoid_k0,
    )
    document, issues, summary = _run_pipeline(text, engine,
                                              args.relation_mode,
                                              args.sync_window)
    if issues:
        for lineno, word in issues:
            sys.stdout.write("%d: %s\n" % (lineno, word))
        return 1
    try:
        with open(args.output, "xb") as handle:
            handle.write(document.encode("utf-8"))
    except OSError:
        sys.stderr.write("sieve-core: cannot write %s\n" % args.output)
        return 2
    sys.stdout.write("run: %d items, %d facts (%s)\n"
                     % (summary["stats"]["raw_input_count"],
                        len(summary["facts"]), args.output))
    return 0


def _cmd_verify(args):
    recorded_text, problem = _read_recorded_text(args.record)
    if problem:
        sys.stderr.write(problem)
        return 2
    input_text, problem = _read_input_text(args.input)
    if problem:
        sys.stderr.write(problem)
        return 2
    try:
        outcome = verify(input_text, recorded_text)
    except ValueError as exc:
        if str(exc) == "bad_record":
            sys.stderr.write("bad_record\n")
            return 2
        raise
    if outcome["result"] == "reproduced":
        sys.stdout.write("verify: reproduced\n")
        return 0
    sys.stdout.write("verify: changed\n")
    for word in outcome["causes"]:
        sys.stdout.write("%s\n" % word)
    return 1


def _cmd_diff(args):
    text_a, problem = _read_recorded_text(args.record_a)
    if problem:
        sys.stderr.write(problem)
        return 2
    text_b, problem = _read_recorded_text(args.record_b)
    if problem:
        sys.stderr.write(problem)
        return 2
    try:
        record_a = _parse_recorded(text_a)
        record_b = _parse_recorded(text_b)
        report = diff(record_a, record_b)
    except ValueError as exc:
        if str(exc) == "bad_record":
            sys.stderr.write("bad_record\n")
            return 2
        raise
    sys.stdout.write(_serialize(report))
    counts = report["facts"]
    differing = (bool(report["changed"]) or bool(report["params"])
                 or counts["changed"] or counts["only_a"] or counts["only_b"]
                 or not report["input_same"])
    return 1 if differing else 0


def _cmd_explain(args):
    recorded_text, problem = _read_recorded_text(args.record)
    if problem:
        sys.stderr.write(problem)
        return 2
    input_text, problem = _read_input_text(args.input)
    if problem:
        sys.stderr.write(problem)
        return 2
    try:
        record = _parse_recorded(recorded_text)
        report = explain(record, input_text, args.fact_id)
    except ValueError as exc:
        word = str(exc)
        if word == "bad_record":
            sys.stderr.write("bad_record\n")
            return 2
        if word in CAUSE_WORDS + RECORD_ERROR_WORDS:
            sys.stderr.write("%s\n" % word)
            return 1
        raise
    sys.stdout.write(_serialize(report))
    return 0


def main(argv=None):
    """The console entry point of the sieve-core command."""
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.self_check:
        return _self_check()
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "verify":
        return _cmd_verify(args)
    if args.command == "diff":
        return _cmd_diff(args)
    if args.command == "explain":
        return _cmd_explain(args)
    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
