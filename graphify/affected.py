from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
import unicodedata

import networkx as nx


DEFAULT_AFFECTED_RELATIONS = (
    "calls",
    "indirect_call",
    "references",
    "imports",
    "imports_from",
    # `import('…')` — emitted by the Svelte/Astro/Vue rescue passes and (since
    # #2575) by plain JS/TS too. Omitting it made every dynamic import
    # invisible to blast-radius traversal even where the edge WAS in the
    # graph, and dynamic import is precisely how codebases break require
    # cycles, so the missing edges sat under the most load-bearing modules.
    "dynamic_import",
    "re_exports",
    "inherits",
    "extends",
    "implements",
    "uses",
    "mixes_in",
    "embeds",
    "requires",
)


@dataclass(frozen=True)
class AffectedHit:
    node_id: str
    depth: int
    via_relation: str
    # The traversed edge's location — the actual call/import/reference SITE in
    # this node's file, not the node's own definition line (#BUG1). Defaults keep
    # existing constructors/tests working; None falls back to the node's def line.
    via_file: "str | None" = None
    via_location: "str | None" = None


@dataclass(frozen=True)
class ScopeBoundary:
    """Records a traversal that crossed into another scope but couldn't continue."""
    from_node_id: str
    to_scope: str
    via_relation: str
    depth: int


class AffectedResult(list):
    """The hits of a traversal, carrying the scope boundaries it stopped at.

    ``affected_nodes`` has always returned a plain sequence of ``AffectedHit``
    and every caller — the CLI, the cross-scope comparison in slice 2.13, and a
    dozen extractor tests — iterates it directly (``{h.node_id for h in
    affected_nodes(...)}``). Slice 2.14 needs the boundaries as well; returning
    a ``(hits, boundaries)`` tuple to get them silently changed the arity of the
    published return value, so every one of those call sites started iterating a
    2-tuple and unpacking a ``list`` where an ``AffectedHit`` was expected.

    Riding the boundaries along as an attribute keeps both readings honest: the
    result still *is* the list of hits, and ``result.boundaries`` is the extra
    channel slice 2.14 reports from. Slicing/copying degrades to a plain list,
    which is correct — a subset of the hits carries no boundary claim.
    """

    __slots__ = ("boundaries",)

    def __init__(
        self,
        hits: "Iterable[AffectedHit]" = (),
        boundaries: "Iterable[ScopeBoundary]" = (),
    ) -> None:
        super().__init__(hits)
        self.boundaries: list[ScopeBoundary] = list(boundaries)


def _node_label(graph: nx.Graph, node_id: str) -> str:
    data = graph.nodes[node_id]
    return str(data.get("label") or node_id)


def _format_location(data: dict) -> str:
    source_file = data.get("source_file") or "-"
    source_location = data.get("source_location")
    if source_location:
        return f"{source_file}:{source_location}"
    return str(source_file)


def _bare_name(label: str) -> str:
    """Lowercased label with the callable decoration (trailing "()") removed."""
    label = _normalize_label(label)
    return label[:-2] if label.endswith("()") else label


def _normalize_label(label: str) -> str:
    return unicodedata.normalize("NFC", label).casefold()


def _as_repo_relative(query: str, root: Path | None = None) -> str:
    """Repo-relative form of a path query, for matching a stored `source_file`.

    The graph stores repo-relative paths, so `./src/x.py` and
    `/abs/repo/src/x.py` name the same file as `src/x.py` and yet matched
    nothing. `affected` then printed an empty list and exited 0 — a blast-radius
    tool answering "nothing depends on this" about a file with sixteen
    dependents, and indistinguishable from a genuine zero or a typo.

    An absolute path is anchored to `root` when given — the repo root derived
    from the graph's own location — so a seed resolves regardless of the caller's
    working directory (#2706: an absolute-path seed previously only matched when
    cwd happened to be the analysed repo root, which no editor or script can
    guarantee). `root` falls back to the current directory to preserve the prior
    behaviour when a caller has no graph location to derive it from.

    Non-path queries pass through unchanged: `Path("myFunc()").as_posix()` is
    `"myFunc()"`, so label resolution is untouched. An absolute path rooted
    outside `root` is left alone — no basename guessing.
    """
    path = Path(query)
    if path.is_absolute():
        anchor = root if root is not None else Path.cwd()
        try:
            return path.relative_to(anchor).as_posix()
        except ValueError:
            # Rooted outside the repo: nothing here can make it repo-relative,
            # so leave it alone rather than guess at a basename that would match
            # some unrelated file with the same name.
            return query
    return path.as_posix()


def _prefer_file_node(
    graph: nx.Graph,
    node_ids: list[str],
    query: str,
) -> str | None:
    """Return the file-level node when a source_file query matches many nodes."""
    query_basename = _normalize_label(Path(query).name)
    exact_file_nodes = [
        node_id
        for node_id in node_ids
        if str(graph.nodes[node_id].get("source_location", "")) == "L1"
        and _normalize_label(str(graph.nodes[node_id].get("label", ""))) == query_basename
    ]
    if len(exact_file_nodes) == 1:
        return exact_file_nodes[0]

    l1_nodes = [
        node_id
        for node_id in node_ids
        if str(graph.nodes[node_id].get("source_location", "")) == "L1"
    ]
    if len(l1_nodes) == 1:
        return l1_nodes[0]

    basename_nodes = [
        node_id
        for node_id in node_ids
        if _normalize_label(str(graph.nodes[node_id].get("label", ""))) == query_basename
    ]
    if len(basename_nodes) == 1:
        return basename_nodes[0]

    return None


def resolve_seed(graph: nx.Graph, query: str, root: Path | None = None) -> str | None:
    # A trailing path separator must not change a source-file match — serve's
    # _find_node tokenizes the path (which drops it), so strip it here for parity
    # (otherwise `affected "src/x.ts/"` returned None while `explain` resolved it).
    query = query.rstrip("/\\") or query
    if query in graph:
        return query
    query_lower = _normalize_label(query)
    exact_label_matches = [
        str(node_id)
        for node_id, data in graph.nodes(data=True)
        if _normalize_label(str(data.get("label", ""))) == query_lower
    ]
    if len(exact_label_matches) == 1:
        return exact_label_matches[0]
    # Callable labels are decorated ("name()"), so a bare "name" query falls
    # through exact matching and then ties with any "name*" sibling in the
    # contains pass. Match on the undecorated name before giving up.
    query_bare = _bare_name(query_lower)
    bare_name_matches = [
        str(node_id)
        for node_id, data in graph.nodes(data=True)
        if _bare_name(str(data.get("label", ""))) == query_bare
    ]
    if len(bare_name_matches) == 1:
        return bare_name_matches[0]
    # Compare paths in repo-relative form. Only this branch is path-shaped; the
    # label branches above keep the query verbatim.
    query_path = _normalize_label(_as_repo_relative(query, root))
    exact_source_matches = [
        str(node_id)
        for node_id, data in graph.nodes(data=True)
        if _normalize_label(str(data.get("source_file", ""))) in (query_lower, query_path)
    ]
    if len(exact_source_matches) == 1:
        return exact_source_matches[0]
    if exact_source_matches:
        preferred_file_node = _prefer_file_node(
            graph, exact_source_matches, _as_repo_relative(query, root)
        )
        if preferred_file_node is not None:
            return preferred_file_node
    contains_matches = [
        str(node_id)
        for node_id, data in graph.nodes(data=True)
        if query_lower in _normalize_label(str(data.get("label", "")))
    ]
    if len(contains_matches) == 1:
        return contains_matches[0]
    return None


def affected_nodes(
    graph: nx.Graph,
    seed: str,
    *,
    relations: Iterable[str] = DEFAULT_AFFECTED_RELATIONS,
    depth: int = 2,
) -> AffectedResult:
    """Find affected nodes with scope boundary tracking.

    Returns:
        The affected hits, as a list. Any scope boundaries the traversal stopped
        at hang off the result as ``.boundaries``; that list is empty for
        unpartitioned graphs and whenever the traversal stays inside one scope.
    """
    relation_set = set(relations)
    seen = {seed}
    queue: deque[tuple[str, int]] = deque([(seed, 0)])
    hits: list[AffectedHit] = []
    boundaries: list[ScopeBoundary] = []

    # Check if this is a scope-level graph (has unresolved_refs_from_card metadata)
    # indicating it's a single scope with known cross-scope boundaries
    card_unresolved = graph.graph.get("unresolved_refs_from_card", [])
    is_scope_graph = bool(card_unresolved)

    # #1669: seed the reverse walk with the root's own member nodes (one outward
    # `method`/`contains` hop). A caller can bind to a class's method node rather
    # than the class node itself (e.g. `Service.call` resolves to the `def
    # self.call` node, #1634), so those callers are unreachable from the class
    # otherwise. The member nodes are seeds only (not reported as hits), and
    # `method`/`contains` stay out of the general relation-filtered walk, so this
    # adds no forward noise anywhere else.
    if hasattr(graph, "out_edges"):
        member_edges = graph.out_edges(seed, data=True)
    else:
        member_edges = (
            (s, t, d) for s, t, d in graph.edges(data=True) if s == seed
        )
    for _s, member, data in member_edges:
        if str(data.get("relation", "")) not in ("method", "contains"):
            continue
        member = str(member)
        if member not in seen:
            seen.add(member)
            queue.append((member, 0))

    while queue:
        current, current_depth = queue.popleft()
        if current_depth >= depth:
            continue
        if hasattr(graph, "in_edges"):
            incoming = graph.in_edges(current, data=True)
        else:
            incoming = (
                (source, target, data)
                for source, target, data in graph.edges(data=True)
                if target == current
            )
        for source, _target, data in incoming:
            relation = str(data.get("relation", ""))
            if relation not in relation_set:
                continue
            source = str(source)
            if source in seen:
                continue

            # Check if source exists in this graph
            if source not in graph:
                # This edge points to a node not in this scope
                if is_scope_graph:
                    # Determine target scope from edge metadata or node label
                    target_scope = data.get("target_scope", "unknown scope")
                    boundaries.append(ScopeBoundary(
                        from_node_id=current,
                        to_scope=target_scope,
                        via_relation=relation,
                        depth=current_depth + 1
                    ))
                continue

            seen.add(source)
            # Carry the matched edge's location (taken from the SAME edge dict
            # whose relation passed the filter, so relation and location stay
            # consistent) — that is the call/import/reference site in `source`'s
            # own file, which is where the user should click (#BUG1).
            hit = AffectedHit(
                source, current_depth + 1, relation,
                via_file=str(data.get("source_file") or "") or None,
                via_location=str(data.get("source_location") or "") or None,
            )
            hits.append(hit)
            queue.append((source, current_depth + 1))

    return AffectedResult(hits, boundaries)


def affected_nodes_partitioned(
    root_graph: nx.Graph,
    seed: str,
    graph_dir: Path,
    *,
    relations: Iterable[str] = DEFAULT_AFFECTED_RELATIONS,
    depth: int = 2,
) -> tuple[list[AffectedHit], int]:
    """Find affected nodes across a partitioned graph by loading only needed scopes.

    Performs file-level traversal on the root index graph to identify which scopes
    are involved in the dependency chain, then loads only those scope graphs.
    Returns file-level hits matching what the root index knows about.

    Args:
        root_graph: The root index graph containing files, scopes, and cross-scope edges
        seed: The node ID to start from (must exist in root_graph)
        graph_dir: Directory containing the graph.json (scopes/ is a subdirectory)
        relations: Edge relations to traverse
        depth: Maximum traversal depth

    Returns:
        Tuple of (list of affected nodes, number of scope graphs loaded)
    """
    relation_set = set(relations)
    scopes_dir = graph_dir / "scopes"
    loaded_scopes: dict[str, nx.Graph] = {}

    def load_scope_graph(scope_slug: str) -> nx.Graph | None:
        """Load a scope graph if not already loaded."""
        if scope_slug in loaded_scopes:
            return loaded_scopes[scope_slug]

        scope_graph_path = scopes_dir / scope_slug / "graph.json"
        if not scope_graph_path.exists():
            return None

        try:
            scope_graph = load_graph(scope_graph_path)
            loaded_scopes[scope_slug] = scope_graph
            return scope_graph
        except Exception:
            return None

    def get_scope_for_node(node_id: str) -> str | None:
        """Get the scope slug that owns a node."""
        # Check node data first
        node_data = root_graph.nodes.get(node_id, {})
        scope_slug = node_data.get("scope")
        if scope_slug:
            return scope_slug

        # Fallback: qualified node IDs are like "scope-slug__node_id"
        if "__" in node_id:
            return node_id.split("__", 1)[0]

        return None

    # Verify seed exists in root graph
    if seed not in root_graph:
        return [], 0

    # BFS traversal on root graph to find affected nodes
    seen = {seed}
    queue: deque[tuple[str, int]] = deque([(seed, 0)])
    hits: list[AffectedHit] = []

    # Seed member nodes (same logic as affected_nodes)
    if hasattr(root_graph, "out_edges"):
        member_edges = root_graph.out_edges(seed, data=True)
    else:
        member_edges = (
            (s, t, d) for s, t, d in root_graph.edges(data=True) if s == seed
        )
    for _s, member, data in member_edges:
        if str(data.get("relation", "")) not in ("method", "contains"):
            continue
        member = str(member)
        if member not in seen:
            seen.add(member)
            queue.append((member, 0))

    while queue:
        current, current_depth = queue.popleft()
        if current_depth >= depth:
            continue

        # Get incoming edges
        if hasattr(root_graph, "in_edges"):
            incoming = root_graph.in_edges(current, data=True)
        else:
            incoming = (
                (source, target, data)
                for source, target, data in root_graph.edges(data=True)
                if target == current
            )

        for source, _target, data in incoming:
            relation = str(data.get("relation", ""))
            if relation not in relation_set:
                continue
            source = str(source)
            if source in seen:
                continue

            # Skip scope nodes - they're metadata, not traversable entities
            source_data = root_graph.nodes.get(source, {})
            if source_data.get("kind") == "scope":
                continue

            seen.add(source)

            # Record the hit
            hit = AffectedHit(
                source,
                current_depth + 1,
                relation,
                via_file=str(data.get("source_file") or "") or None,
                via_location=str(data.get("source_location") or "") or None,
            )
            hits.append(hit)
            queue.append((source, current_depth + 1))

            # Track which scope this node belongs to for lazy loading
            scope = get_scope_for_node(source)
            if scope:
                # Load scope graph on demand (might be needed for future enhancements)
                load_scope_graph(scope)

    # Return the hits and the number of scopes we loaded
    # (We only load affected scopes, not the seed's scope, to minimize I/O)
    return hits, len(loaded_scopes)


def format_affected(
    graph: nx.Graph,
    query: str,
    *,
    relations: Iterable[str] = DEFAULT_AFFECTED_RELATIONS,
    depth: int = 2,
    root: Path | None = None,
) -> str:
    relation_list = tuple(relations)
    seed = resolve_seed(graph, query, root)
    if seed is None:
        return f"No unique node match for {query}"

    # Check if this is a partitioned graph
    is_partitioned = graph.graph.get("partitioned", False)
    boundaries: list[ScopeBoundary] = []

    if is_partitioned and root:
        # Use cross-scope traversal
        hits, scopes_loaded = affected_nodes_partitioned(
            graph, seed, root, relations=relation_list, depth=depth
        )
    else:
        # Use standard single-graph traversal
        result = affected_nodes(graph, seed, relations=relation_list, depth=depth)
        hits, boundaries = result, result.boundaries
        scopes_loaded = 0

    lines = [
        f"Affected nodes for {_node_label(graph, seed)}",
        f"Relations: {', '.join(relation_list)}",
        f"Depth: {depth}",
    ]

    # Report scope boundaries if traversal was bounded
    if boundaries:
        lines.append("")
        lines.append("Notice: Traversal was scope-bounded at the following edges:")
        for boundary in boundaries:
            from_label = _node_label(graph, boundary.from_node_id)
            lines.append(
                f"  - From {from_label} to {boundary.to_scope} "
                f"[{boundary.via_relation}] at depth {boundary.depth}"
            )
        lines.append("Run this query against the root index graph to see the full dependency chain.")
        lines.append("")

    if not hits:
        lines.append("No affected nodes found.")
        return "\n".join(lines)

    for hit in hits:
        data = graph.nodes.get(hit.node_id, {})
        if hit.via_location:
            # The relation SITE in this node's file (call/import/reference line),
            # labeled by [via_relation] so it's never mistaken for a def line.
            location = f"{hit.via_file or data.get('source_file') or '-'}:{hit.via_location}"
        else:
            location = _format_location(data)  # honest fallback: the node's own def line
        lines.append(
            f"- {_node_label(graph, hit.node_id)} [{hit.via_relation}] {location}"
        )
    return "\n".join(lines)


def load_graph(path: Path) -> nx.Graph:
    import json
    from networkx.readwrite import json_graph

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(
            f"Cannot read graph file {path}: {exc}. "
            "Re-run 'graphify extract' to regenerate it."
        ) from exc
    # Force directed so stored caller→callee direction survives the round-trip;
    # mirrors serve.py and __main__.py (#1174).
    raw = {**raw, "directed": True}
    # Normalize the edge key: graphify's `extract` output uses "edges" while
    # networkx's node_link_data default is "links". Without this, an edges-keyed
    # graph.json raises an uncaught KeyError: 'links' here — every other loader
    # (__main__.py) already normalizes this (#738; same class as #1198).
    if "links" not in raw and "edges" in raw:
        raw = dict(raw, links=raw["edges"])
    try:
        return json_graph.node_link_graph(raw, edges="links")
    except TypeError:
        return json_graph.node_link_graph(raw)
