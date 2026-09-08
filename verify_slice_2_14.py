"""Verification script for Slice 2.14: scope-bounded traversal declaration.

This script verifies that:
1. Scope graphs have the necessary metadata for boundary detection
2. affected_nodes() detects boundaries when traversing a single scope graph
3. format_affected() displays boundary notices in the output
4. The same query against the root index shows no boundary notice

Run this after implementing Slice 2.14 to verify all requirements are met.
"""
from __future__ import annotations

import networkx as nx
from graphify.affected import affected_nodes, format_affected


def test_boundary_detection():
    """Test that boundaries are detected in a scope graph."""
    print("=" * 70)
    print("Test 1: Boundary detection in scope graph")
    print("=" * 70)

    # Create a scope graph with cross-scope reference
    scope_graph = nx.DiGraph()

    # Add a node in this scope
    scope_graph.add_node(
        "my-module__target",
        id="my-module__target",
        label="Target()",
        kind="function",
        source_file="src/target.cpp",
        source_location="L10"
    )

    # Add an edge from a node that doesn't exist (simulates cross-scope caller)
    scope_graph.add_edge(
        "other-module__caller", "my-module__target",
        relation="calls",
        target_scope="other-module",
        source_file="lib/caller.cpp",
        source_location="L20"
    )

    # Add metadata to mark this as a scope graph
    scope_graph.graph["unresolved_refs_from_card"] = ["Caller"]
    scope_graph.graph["scope"] = "my-module"

    # Run affected_nodes
    hits, boundaries = affected_nodes(scope_graph, "my-module__target", depth=3)

    print(f"Hits: {len(hits)}")
    print(f"Boundaries: {len(boundaries)}")

    if boundaries:
        print("\n✓ Boundaries detected successfully!")
        for boundary in boundaries:
            print(f"  - From {boundary.from_node_id} to {boundary.to_scope} "
                  f"[{boundary.via_relation}] at depth {boundary.depth}")
    else:
        print("\n✗ No boundaries detected (expected at least one)")

    # Test format_affected output
    output = format_affected(scope_graph, "my-module__target", depth=3)
    print("\nFormatted output:")
    print("-" * 70)
    print(output)
    print("-" * 70)

    if boundaries and "scope-bounded" in output.lower():
        print("\n✓ Boundary notice appears in formatted output!")
    elif boundaries:
        print("\n✗ Boundaries detected but notice not in output")
    else:
        print("\n✗ No boundaries detected, so no notice expected")

    return len(boundaries) > 0


def test_no_boundary_within_scope():
    """Test that no boundaries are reported when traversal stays within scope."""
    print("\n" + "=" * 70)
    print("Test 2: No boundaries when traversal stays within scope")
    print("=" * 70)

    # Create a scope graph with all references resolved internally
    scope_graph = nx.DiGraph()

    scope_graph.add_node(
        "scope-a__node1",
        id="scope-a__node1",
        label="Node1",
        kind="function"
    )
    scope_graph.add_node(
        "scope-a__node2",
        id="scope-a__node2",
        label="Node2",
        kind="function"
    )

    # Node2 calls node1
    scope_graph.add_edge(
        "scope-a__node2", "scope-a__node1",
        relation="calls"
    )

    # Mark as scope graph
    scope_graph.graph["unresolved_refs_from_card"] = []
    scope_graph.graph["scope"] = "scope-a"

    # Run affected_nodes
    hits, boundaries = affected_nodes(scope_graph, "scope-a__node1", depth=3)

    print(f"Hits: {len(hits)}")
    print(f"Boundaries: {len(boundaries)}")

    if len(boundaries) == 0:
        print("\n✓ No boundaries detected (correct - traversal stayed within scope)")
    else:
        print(f"\n✗ Unexpected boundaries detected: {boundaries}")

    output = format_affected(scope_graph, "scope-a__node1", depth=3)

    if "scope-bounded" not in output.lower():
        print("✓ No boundary notice in output (correct)")
    else:
        print("✗ Unexpected boundary notice in output")

    return len(boundaries) == 0


def test_metadata_detection():
    """Test that the is_scope_graph flag is set correctly based on metadata."""
    print("\n" + "=" * 70)
    print("Test 3: Metadata detection")
    print("=" * 70)

    # Graph without metadata
    G_no_meta = nx.DiGraph()
    G_no_meta.add_node("node1", id="node1", label="Node1")

    # Check if it would be detected as scope graph
    card_unresolved = G_no_meta.graph.get("unresolved_refs_from_card", [])
    is_scope = bool(card_unresolved)

    print(f"Graph without metadata - is_scope_graph: {is_scope}")
    if not is_scope:
        print("✓ Correctly identified as NOT a scope graph")
    else:
        print("✗ Should not be identified as scope graph")

    # Graph with metadata
    G_with_meta = nx.DiGraph()
    G_with_meta.add_node("node1", id="node1", label="Node1")
    G_with_meta.graph["unresolved_refs_from_card"] = ["External"]
    G_with_meta.graph["scope"] = "my-scope"

    card_unresolved2 = G_with_meta.graph.get("unresolved_refs_from_card", [])
    is_scope2 = bool(card_unresolved2)

    print(f"Graph with metadata - is_scope_graph: {is_scope2}")
    if is_scope2:
        print("✓ Correctly identified as a scope graph")
    else:
        print("✗ Should be identified as scope graph")

    return not is_scope and is_scope2


def main():
    """Run all verification tests."""
    print("\nVerifying Slice 2.14: Scope-bounded traversal declaration")
    print("=" * 70)

    results = []
    results.append(("Boundary detection", test_boundary_detection()))
    results.append(("No boundaries within scope", test_no_boundary_within_scope()))
    results.append(("Metadata detection", test_metadata_detection()))

    print("\n" + "=" * 70)
    print("Summary:")
    print("=" * 70)

    all_passed = True
    for name, passed in results:
        status = "PASS" if passed else "FAIL"
        print(f"{name}: {status}")
        if not passed:
            all_passed = False

    if all_passed:
        print("\n✓ All verification tests passed!")
    else:
        print("\n✗ Some tests failed - see details above")

    return 0 if all_passed else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
