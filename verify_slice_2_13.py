#!/usr/bin/env python
"""Verify Slice 2.13 implementation logic."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

import networkx as nx
from networkx.readwrite import json_graph

from graphify.affected import affected_nodes_partitioned


def verify_cross_scope_traversal():
    """Verify that cross-scope edge traversal works correctly."""
    print("=== Verifying Cross-Scope Traversal ===")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        out_dir = tmp_path / "graphify-out"
        out_dir.mkdir()
        scopes_dir = out_dir / "scopes"
        scopes_dir.mkdir()

        # Create scope A
        scope_a_dir = scopes_dir / "scope-a"
        scope_a_dir.mkdir()
        scope_a = nx.DiGraph()
        scope_a.add_node(
            "scope-a__header_a",
            label="header_a.h",
            source_file="src/module_a/header_a.h",
            scope="scope-a"
        )
        (scope_a_dir / "graph.json").write_text(
            json.dumps(json_graph.node_link_data(scope_a, edges="links")),
            encoding="utf-8"
        )
        print("  Created scope-a with header_a.h")

        # Create scope B
        scope_b_dir = scopes_dir / "scope-b"
        scope_b_dir.mkdir()
        scope_b = nx.DiGraph()
        scope_b.add_node(
            "scope-b__caller_b",
            label="caller_b.cpp",
            source_file="src/module_b/caller_b.cpp",
            scope="scope-b"
        )
        (scope_b_dir / "graph.json").write_text(
            json.dumps(json_graph.node_link_data(scope_b, edges="links")),
            encoding="utf-8"
        )
        print("  Created scope-b with caller_b.cpp")

        # Create root graph with cross-scope edge
        root_graph = nx.DiGraph()
        root_graph.graph["partitioned"] = True
        root_graph.add_node(
            "scope-a__header_a",
            label="header_a.h",
            source_file="src/module_a/header_a.h",
            scope="scope-a"
        )
        root_graph.add_node(
            "scope-b__caller_b",
            label="caller_b.cpp",
            source_file="src/module_b/caller_b.cpp",
            scope="scope-b"
        )
        # Cross-scope edge: caller_b includes header_a
        root_graph.add_edge(
            "scope-b__caller_b",
            "scope-a__header_a",
            relation="includes"
        )
        print("  Created root graph with cross-scope edge: caller_b -> header_a")

        # Run affected analysis
        seed = "scope-a__header_a"
        print(f"\n  Running affected analysis from seed: {seed}")
        hits, scopes_loaded = affected_nodes_partitioned(
            root_graph,
            seed,
            out_dir,
            relations=["includes"],
            depth=2
        )

        print(f"\n  Results:")
        print(f"    Scopes loaded: {scopes_loaded}")
        print(f"    Affected nodes: {[h.node_id for h in hits]}")

        # Verify expectations
        hit_ids = [h.node_id for h in hits]
        if "scope-b__caller_b" in hit_ids:
            print("  ✓ PASS: caller_b.cpp found in affected set")
        else:
            print(f"  ✗ FAIL: caller_b.cpp NOT found in affected set: {hit_ids}")
            return False

        if scopes_loaded == 1:
            print("  ✓ PASS: Loaded exactly 1 scope (scope-b)")
        else:
            print(f"  ✗ FAIL: Expected 1 scope loaded, got {scopes_loaded}")
            return False

    return True


def verify_minimal_scope_loading():
    """Verify that we only load scopes that are needed."""
    print("\n=== Verifying Minimal Scope Loading ===")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        out_dir = tmp_path / "graphify-out"
        out_dir.mkdir()
        scopes_dir = out_dir / "scopes"
        scopes_dir.mkdir()

        # Create 5 scopes
        scope_slugs = ["scope-a", "scope-b", "scope-c", "scope-d", "scope-e"]
        for slug in scope_slugs:
            scope_dir = scopes_dir / slug
            scope_dir.mkdir()
            scope_graph = nx.DiGraph()
            scope_graph.add_node(
                f"{slug}__file",
                label=f"{slug}_file.cpp",
                source_file=f"src/{slug}/file.cpp",
                scope=slug
            )
            (scope_dir / "graph.json").write_text(
                json.dumps(json_graph.node_link_data(scope_graph, edges="links")),
                encoding="utf-8"
            )
        print(f"  Created 5 scopes: {scope_slugs}")

        # Create root graph with only A->B connection
        root_graph = nx.DiGraph()
        root_graph.graph["partitioned"] = True
        for slug in scope_slugs:
            root_graph.add_node(
                f"{slug}__file",
                label=f"{slug}_file.cpp",
                source_file=f"src/{slug}/file.cpp",
                scope=slug
            )
        # Only connect A and B
        root_graph.add_edge("scope-b__file", "scope-a__file", relation="calls")
        print("  Created root graph with single edge: scope-b -> scope-a")

        # Run affected analysis
        seed = "scope-a__file"
        print(f"\n  Running affected analysis from seed: {seed}")
        hits, scopes_loaded = affected_nodes_partitioned(
            root_graph,
            seed,
            out_dir,
            relations=["calls"],
            depth=2
        )

        print(f"\n  Results:")
        print(f"    Scopes loaded: {scopes_loaded}")
        print(f"    Affected nodes: {[h.node_id for h in hits]}")

        # Verify expectations
        if scopes_loaded < 5:
            print(f"  ✓ PASS: Loaded fewer than 5 scopes ({scopes_loaded})")
        else:
            print(f"  ✗ FAIL: Expected fewer than 5 scopes, got {scopes_loaded}")
            return False

        if scopes_loaded <= 2:
            print(f"  ✓ PASS: Loaded at most 2 scopes ({scopes_loaded})")
        else:
            print(f"  ✗ FAIL: Expected at most 2 scopes, got {scopes_loaded}")
            return False

    return True


def main():
    print("Verifying Slice 2.13 Implementation\n")

    all_passed = True

    if not verify_cross_scope_traversal():
        all_passed = False

    if not verify_minimal_scope_loading():
        all_passed = False

    print("\n" + "=" * 50)
    if all_passed:
        print("✓ All verification checks passed!")
        return 0
    else:
        print("✗ Some verification checks failed")
        return 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
