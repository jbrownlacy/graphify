"""Slice 2.13: cross-scope impact analysis tests

Tests that affected() resolves across scope boundaries by loading the root index
first and faulting in only the scope graphs needed for the traversal.
"""
from __future__ import annotations

import json
from pathlib import Path

import networkx as nx
from networkx.readwrite import json_graph

from graphify.affected import affected_nodes_partitioned, format_affected


def _build_partitioned_fixture(tmp_path: Path) -> Path:
    """Build a synthetic 2-scope partitioned repository for testing.

    Scope A contains:
      - header_a.h (exports FooClass)
      - impl_a.cpp (defines FooClass)

    Scope B contains:
      - caller_b.cpp (calls FooClass methods)

    Cross-scope edge: caller_b.cpp → header_a.h (includes/references)
    """
    out_dir = tmp_path / "graphify-out"
    out_dir.mkdir()
    scopes_dir = out_dir / "scopes"
    scopes_dir.mkdir()

    # Build scope A graph
    scope_a = nx.DiGraph()
    scope_a.add_node(
        "scope-a__header_a",
        id="scope-a__header_a",
        label="header_a.h",
        kind="file",
        source_file="src/module_a/header_a.h",
        source_location="L1",
    )
    scope_a.add_node(
        "scope-a__impl_a",
        id="scope-a__impl_a",
        label="impl_a.cpp",
        kind="file",
        source_file="src/module_a/impl_a.cpp",
        source_location="L1",
    )
    scope_a.add_node(
        "scope-a__FooClass",
        id="scope-a__FooClass",
        label="FooClass",
        kind="class",
        source_file="src/module_a/header_a.h",
        source_location="L5",
    )
    scope_a.add_edge("scope-a__impl_a", "scope-a__header_a", relation="includes")
    scope_a.add_edge("scope-a__impl_a", "scope-a__FooClass", relation="implements")

    scope_a_dir = scopes_dir / "scope-a"
    scope_a_dir.mkdir()
    scope_a_graph_path = scope_a_dir / "graph.json"
    scope_a_graph_path.write_text(
        json.dumps(json_graph.node_link_data(scope_a, edges="links")),
        encoding="utf-8",
    )

    # Build scope B graph
    scope_b = nx.DiGraph()
    scope_b.add_node(
        "scope-b__caller_b",
        id="scope-b__caller_b",
        label="caller_b.cpp",
        kind="file",
        source_file="src/module_b/caller_b.cpp",
        source_location="L1",
    )
    scope_b.add_node(
        "scope-b__UseFoo",
        id="scope-b__UseFoo",
        label="UseFoo()",
        kind="function",
        source_file="src/module_b/caller_b.cpp",
        source_location="L10",
    )
    scope_b.add_edge("scope-b__UseFoo", "scope-b__caller_b", relation="contains")

    scope_b_dir = scopes_dir / "scope-b"
    scope_b_dir.mkdir()
    scope_b_graph_path = scope_b_dir / "graph.json"
    scope_b_graph_path.write_text(
        json.dumps(json_graph.node_link_data(scope_b, edges="links")),
        encoding="utf-8",
    )

    # Build root index graph with cross-scope edge
    root_graph = nx.DiGraph()
    root_graph.graph["partitioned"] = True
    root_graph.graph["scope_index"] = "scopes.json"

    # Scope nodes
    root_graph.add_node(
        "scope::scope-a",
        id="scope::scope-a",
        label="Module A",
        kind="scope",
        slug="scope-a",
        path="src/module_a",
        files=2,
        status="built",
    )
    root_graph.add_node(
        "scope::scope-b",
        id="scope::scope-b",
        label="Module B",
        kind="scope",
        slug="scope-b",
        path="src/module_b",
        files=1,
        status="built",
    )

    # File nodes in root index
    root_graph.add_node(
        "scope-a__header_a",
        id="scope-a__header_a",
        label="header_a.h",
        kind="file",
        source_file="src/module_a/header_a.h",
        scope="scope-a",
    )
    root_graph.add_node(
        "scope-a__impl_a",
        id="scope-a__impl_a",
        label="impl_a.cpp",
        kind="file",
        source_file="src/module_a/impl_a.cpp",
        scope="scope-a",
    )
    root_graph.add_node(
        "scope-b__caller_b",
        id="scope-b__caller_b",
        label="caller_b.cpp",
        kind="file",
        source_file="src/module_b/caller_b.cpp",
        scope="scope-b",
    )

    # Cross-scope edge: caller_b includes header_a
    root_graph.add_edge(
        "scope-b__caller_b",
        "scope-a__header_a",
        relation="includes",
    )

    root_graph_path = out_dir / "graph.json"
    root_graph_path.write_text(
        json.dumps(json_graph.node_link_data(root_graph, edges="links")),
        encoding="utf-8",
    )

    return out_dir


def test_cross_scope_ref_appears_in_affected_set(tmp_path):
    """A header in scope A included from scope B reports the scope B caller."""
    out_dir = _build_partitioned_fixture(tmp_path)
    root_graph_path = out_dir / "graph.json"

    # Load root graph
    root_graph_raw = json.loads(root_graph_path.read_text(encoding="utf-8"))
    root_graph_raw["directed"] = True
    if "links" not in root_graph_raw and "edges" in root_graph_raw:
        root_graph_raw["links"] = root_graph_raw["edges"]
    root_graph = json_graph.node_link_graph(root_graph_raw, edges="links")

    # Query: what is affected by header_a.h?
    seed = "scope-a__header_a"
    hits, scopes_loaded = affected_nodes_partitioned(
        root_graph, seed, out_dir, relations=["includes"], depth=2
    )

    # Verify scope B caller is in the affected set
    hit_ids = [h.node_id for h in hits]
    assert "scope-b__caller_b" in hit_ids, f"Expected caller_b in {hit_ids}"

    # Verify relation is correct
    caller_hit = next(h for h in hits if h.node_id == "scope-b__caller_b")
    assert caller_hit.via_relation == "includes"


def test_partitioned_loads_fewer_scopes_than_total(tmp_path):
    """Running against a 5-scope partition loads fewer than 5 when only 2 are needed."""
    # Build a 5-scope fixture where only 2 scopes are on the traversal path
    out_dir = tmp_path / "graphify-out"
    out_dir.mkdir()
    scopes_dir = out_dir / "scopes"
    scopes_dir.mkdir()

    # Create 5 scopes, but only A and B are connected
    scope_slugs = ["scope-a", "scope-b", "scope-c", "scope-d", "scope-e"]
    for slug in scope_slugs:
        scope_graph = nx.DiGraph()
        scope_graph.add_node(
            f"{slug}__file",
            id=f"{slug}__file",
            label=f"{slug}_file.cpp",
            kind="file",
            source_file=f"src/{slug}/file.cpp",
            source_location="L1",
        )
        scope_dir = scopes_dir / slug
        scope_dir.mkdir()
        scope_graph_path = scope_dir / "graph.json"
        scope_graph_path.write_text(
            json.dumps(json_graph.node_link_data(scope_graph, edges="links")),
            encoding="utf-8",
        )

    # Root index: only A and B are connected
    root_graph = nx.DiGraph()
    root_graph.graph["partitioned"] = True

    for slug in scope_slugs:
        root_graph.add_node(
            f"scope::{slug}",
            kind="scope",
            slug=slug,
            path=f"src/{slug}",
        )
        root_graph.add_node(
            f"{slug}__file",
            kind="file",
            source_file=f"src/{slug}/file.cpp",
            scope=slug,
        )

    # Only A→B edge exists
    root_graph.add_edge("scope-b__file", "scope-a__file", relation="calls")

    root_graph_path = out_dir / "graph.json"
    root_graph_path.write_text(
        json.dumps(json_graph.node_link_data(root_graph, edges="links")),
        encoding="utf-8",
    )

    # Load and query
    root_graph_raw = json.loads(root_graph_path.read_text(encoding="utf-8"))
    root_graph_raw["directed"] = True
    if "links" not in root_graph_raw:
        root_graph_raw["links"] = root_graph_raw.get("edges", [])
    root_graph = json_graph.node_link_graph(root_graph_raw, edges="links")

    hits, scopes_loaded = affected_nodes_partitioned(
        root_graph, "scope-a__file", out_dir, relations=["calls"], depth=2
    )

    # Should load only scopes A and B (2 scopes), not all 5
    assert scopes_loaded < 5
    assert scopes_loaded == 1  # Only scope-b is affected (scope-a is the seed)


def test_partitioned_matches_unpartitioned_result(tmp_path):
    """Result is identical to equivalent unpartitioned graph for same project."""
    # Build both partitioned and flat versions of same project
    out_dir = _build_partitioned_fixture(tmp_path)

    # Build equivalent unpartitioned graph (all nodes in one graph)
    flat_graph = nx.DiGraph()
    flat_graph.add_node(
        "scope-a__header_a",
        label="header_a.h",
        source_file="src/module_a/header_a.h",
    )
    flat_graph.add_node(
        "scope-b__caller_b",
        label="caller_b.cpp",
        source_file="src/module_b/caller_b.cpp",
    )
    flat_graph.add_edge("scope-b__caller_b", "scope-a__header_a", relation="includes")

    # Get partitioned result
    root_graph_path = out_dir / "graph.json"
    root_graph_raw = json.loads(root_graph_path.read_text(encoding="utf-8"))
    root_graph_raw["directed"] = True
    if "links" not in root_graph_raw:
        root_graph_raw["links"] = root_graph_raw.get("edges", [])
    root_graph = json_graph.node_link_graph(root_graph_raw, edges="links")

    from graphify.affected import affected_nodes

    partitioned_hits, _ = affected_nodes_partitioned(
        root_graph, "scope-a__header_a", out_dir, relations=["includes"], depth=2
    )

    # Get unpartitioned result
    flat_hits = affected_nodes(
        flat_graph, "scope-a__header_a", relations=["includes"], depth=2
    )

    # Results should match (same node IDs found)
    partitioned_ids = {h.node_id for h in partitioned_hits}
    flat_ids = {h.node_id for h in flat_hits}
    assert partitioned_ids == flat_ids


def test_file_with_no_cross_scope_callers_same_as_today(tmp_path):
    """A file with no cross-scope callers reports same set as non-partitioned."""
    # Build a partitioned fixture where scope A has internal calls only
    out_dir = tmp_path / "graphify-out"
    out_dir.mkdir()
    scopes_dir = out_dir / "scopes"
    scopes_dir.mkdir()

    # Scope A with internal-only dependencies
    scope_a = nx.DiGraph()
    scope_a.add_node(
        "scope-a__file1", label="file1.cpp", source_file="src/a/file1.cpp"
    )
    scope_a.add_node(
        "scope-a__file2", label="file2.cpp", source_file="src/a/file2.cpp"
    )
    scope_a.add_edge("scope-a__file2", "scope-a__file1", relation="calls")

    scope_a_dir = scopes_dir / "scope-a"
    scope_a_dir.mkdir()
    (scope_a_dir / "graph.json").write_text(
        json.dumps(json_graph.node_link_data(scope_a, edges="links")),
        encoding="utf-8",
    )

    # Root index (no cross-scope edges for file1)
    root_graph = nx.DiGraph()
    root_graph.graph["partitioned"] = True
    root_graph.add_node("scope::scope-a", kind="scope", slug="scope-a")
    root_graph.add_node(
        "scope-a__file1", source_file="src/a/file1.cpp", scope="scope-a"
    )
    root_graph.add_node(
        "scope-a__file2", source_file="src/a/file2.cpp", scope="scope-a"
    )
    # Internal edge also in root graph (file-level)
    root_graph.add_edge("scope-a__file2", "scope-a__file1", relation="calls")

    root_graph_path = out_dir / "graph.json"
    root_graph_path.write_text(
        json.dumps(json_graph.node_link_data(root_graph, edges="links")),
        encoding="utf-8",
    )

    # Load and query
    root_graph_raw = json.loads(root_graph_path.read_text(encoding="utf-8"))
    root_graph_raw["directed"] = True
    if "links" not in root_graph_raw:
        root_graph_raw["links"] = root_graph_raw.get("edges", [])
    root_graph = json_graph.node_link_graph(root_graph_raw, edges="links")

    from graphify.affected import affected_nodes

    partitioned_hits, _ = affected_nodes_partitioned(
        root_graph, "scope-a__file1", out_dir, relations=["calls"], depth=2
    )
    flat_hits = affected_nodes(
        scope_a, "scope-a__file1", relations=["calls"], depth=2
    )

    # Should have same results
    assert len(partitioned_hits) == len(flat_hits)
    partitioned_ids = {h.node_id for h in partitioned_hits}
    flat_ids = {h.node_id for h in flat_hits}
    assert partitioned_ids == flat_ids
