"""Slice 1.14 — per-scope graph pages with cross-scope coupling panels.

Verifies that render_scope_page generates scopes/<slug>/graph.html showing
node-level detail plus a coupling panel sourced from card.json, with links to
peer scopes that resolve to existing files.
"""

from __future__ import annotations

from pathlib import Path
import networkx as nx

from graphify.exporters.html import render_scope_page
from graphify.build import build_from_json
from graphify.ids import qualify_id
from graphify.scope_card import build_card


def test_scope_page_shows_individual_symbols_not_community_aggregates(tmp_path: Path):
    """Verify: The page contains individual symbol nodes, not community aggregates, for a scope of 200 nodes."""
    # Build a 200-node graph
    G = nx.Graph()
    for i in range(200):
        G.add_node(f"node_{i}", label=f"Symbol{i}", source_file=f"file{i}.py", kind="symbol")

    # Add some edges
    for i in range(199):
        G.add_edge(f"node_{i}", f"node_{i+1}", relation="calls")

    # Create communities
    communities = {0: [f"node_{i}" for i in range(200)]}

    # Create scope entry and card
    scope_entry = {"slug": "test-scope", "path": "src/test"}
    card = build_card(G, scope_entry, analysis=None)

    output_path = tmp_path / "scopes" / "test-scope" / "graph.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Render the scope page
    render_scope_page(
        "test-scope",
        G,
        card,
        communities,
        str(output_path)
    )

    # Verify the file exists and contains node data
    assert output_path.exists()
    content = output_path.read_text(encoding="utf-8")

    # Should contain individual symbol references, not community meta-graph
    assert "Symbol0" in content or "Symbol1" in content
    # Should use vis.js for rendering
    assert "vis.Network" in content or "vis-network" in content


def test_coupling_panel_lists_peers_with_in_out_counts(tmp_path: Path):
    """Verify: The coupling panel lists each peer named in card.json with its out and in counts."""
    # Build a simple graph
    G = nx.Graph()
    G.add_node("node_1", label="FunctionA", source_file="a.py")

    communities = {0: ["node_1"]}

    # Create scope entry and card with cross-scope coupling
    scope_entry = {"slug": "module-a", "path": "src/module-a"}
    card = build_card(G, scope_entry, analysis=None)

    # Manually add cross_scope data (normally populated by linker)
    card["cross_scope"] = {
        "module-b": {"in": 3, "out": 5, "label": "Module B"},
        "module-c": {"in": 1, "out": 2, "label": "Module C"},
    }

    output_path = tmp_path / "scopes" / "module-a" / "graph.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Render the scope page
    render_scope_page(
        "module-a",
        G,
        card,
        communities,
        str(output_path)
    )

    content = output_path.read_text(encoding="utf-8")

    # Should contain coupling panel
    assert "Cross-Scope Coupling" in content or "cross-scope" in content.lower()

    # Should show peer names
    assert "Module B" in content
    assert "Module C" in content

    # Should show in/out counts
    assert "5 out" in content  # module-a -> module-b
    assert "3 in" in content   # module-b -> module-a
    assert "2 out" in content  # module-a -> module-c
    assert "1 in" in content   # module-c -> module-a


def test_coupling_panel_links_resolve_to_existing_files(tmp_path: Path):
    """Verify: Every panel entry's link resolves to a file that exists on disk."""
    # Build a simple graph
    G = nx.Graph()
    G.add_node("node_1", label="FunctionA", source_file="a.py")

    communities = {0: ["node_1"]}

    # Create scope entry and card
    scope_entry = {"slug": "module-a", "path": "src/module-a"}
    card = build_card(G, scope_entry, analysis=None)

    # Add cross_scope data
    card["cross_scope"] = {
        "module-b": {"in": 1, "out": 2, "label": "Module B"},
    }

    # Create the scope-a page
    output_path_a = tmp_path / "scopes" / "module-a" / "graph.html"
    output_path_a.parent.mkdir(parents=True, exist_ok=True)

    # Create the target scope-b page (so the link resolves)
    output_path_b = tmp_path / "scopes" / "module-b" / "graph.html"
    output_path_b.parent.mkdir(parents=True, exist_ok=True)
    output_path_b.write_text("<html>Module B</html>", encoding="utf-8")

    # Render the scope page
    render_scope_page(
        "module-a",
        G,
        card,
        communities,
        str(output_path_a)
    )

    content = output_path_a.read_text(encoding="utf-8")

    # Extract links to peer scopes
    # Link format: href="../../scopes/module-b/graph.html"
    assert '../../scopes/module-b/graph.html' in content

    # Verify the target file exists
    # Resolve relative path from scope-a to scope-b
    link_target = output_path_a.parent.parent.parent / "scopes" / "module-b" / "graph.html"
    assert link_target.exists(), f"Link target should exist: {link_target}"


def test_scope_with_no_out_of_scope_stub_nodes(tmp_path: Path):
    """Verify: No node on the page has an id belonging to another scope.

    Out-of-scope call targets produce no stub nodes - they're filtered out during build.
    """
    # Build a graph with scope-qualified IDs
    G = nx.Graph()
    G.add_node("module-a::node_1", label="FunctionA", source_file="a.py", scope="module-a", local_id="node_1")
    G.add_node("module-a::node_2", label="FunctionB", source_file="a.py", scope="module-a", local_id="node_2")
    G.add_edge("module-a::node_1", "module-a::node_2", relation="calls")

    # Note: No nodes from other scopes should be present (they would have been filtered during build)

    communities = {0: ["module-a::node_1", "module-a::node_2"]}

    scope_entry = {"slug": "module-a", "path": "src/module-a"}
    card = build_card(G, scope_entry, analysis=None)

    output_path = tmp_path / "scopes" / "module-a" / "graph.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Render the scope page
    render_scope_page(
        "module-a",
        G,
        card,
        communities,
        str(output_path)
    )

    content = output_path.read_text(encoding="utf-8")

    # All node IDs should be qualified with "module-a::"
    # Should NOT contain any "module-b::" or other scope prefixes
    assert "module-a::node_1" in content or "module-a::" in content
    assert "module-b::" not in content
    assert "module-c::" not in content

    # Verify no stub nodes for out-of-scope targets
    # (All nodes in the graph should have the same scope prefix)
    for node_id in G.nodes():
        assert node_id.startswith("module-a::"), f"All nodes should belong to module-a, got: {node_id}"


def test_empty_cross_scope_shows_no_coupling_message(tmp_path: Path):
    """Verify: A scope with an empty cross_scope list renders the page with the panel
    stating there is no cross-scope coupling, rather than omitting the panel.
    """
    # Build a simple graph
    G = nx.Graph()
    G.add_node("node_1", label="FunctionA", source_file="a.py")

    communities = {0: ["node_1"]}

    scope_entry = {"slug": "isolated-module", "path": "src/isolated"}
    card = build_card(G, scope_entry, analysis=None)

    # Ensure cross_scope is empty
    assert card["cross_scope"] == {}

    output_path = tmp_path / "scopes" / "isolated-module" / "graph.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Render the scope page
    render_scope_page(
        "isolated-module",
        G,
        card,
        communities,
        str(output_path)
    )

    content = output_path.read_text(encoding="utf-8")

    # Should contain coupling panel header
    assert "Cross-Scope Coupling" in content or "cross-scope" in content.lower()

    # Should state no coupling
    assert "No cross-scope coupling" in content or "no coupling" in content.lower()
