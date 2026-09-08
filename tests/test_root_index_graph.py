"""Slice 1.11: Assemble the root index graph.

Prevents: partitioned runs from producing a root graph that lacks the
partitioned flag, lacks cross-scope edges, or contains symbol-level nodes.
"""

from __future__ import annotations

from pathlib import Path

import networkx as nx

from graphify.scopes import build_root_index_graph


def test_root_graph_metadata_has_partitioned_fields():
    """The root graph's 'graph' metadata has partitioned: true, scope_index, and levels."""
    scopes = [
        {
            "slug": "module-a",
            "path": "Source/ModuleA",
            "files": 10,
            "status": "built",
            "label": "Module A",
        },
        {
            "slug": "module-b",
            "path": "Source/ModuleB",
            "files": 12,
            "status": "built",
            "label": "Module B",
        },
    ]
    cross_scope_edges = []
    all_files = [Path("Source/ModuleA/file1.cpp"), Path("Source/ModuleB/file2.cpp")]
    scan_root = Path("/fake/repo")

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    assert G.graph["partitioned"] is True
    assert G.graph["scope_index"] == "scopes.json"
    assert G.graph["levels"] == ["domain", "scope", "community"]


def test_root_graph_contains_scope_and_file_nodes_no_symbols():
    """The root graph contains one node per scope and one node per source file, and zero symbol-level nodes."""
    scopes = [
        {
            "slug": "module-a",
            "path": "Source/ModuleA",
            "files": 2,
            "status": "built",
            "label": "Module A",
        },
    ]
    cross_scope_edges = []
    all_files = [
        Path("Source/ModuleA/Public/API.h"),
        Path("Source/ModuleA/Private/Impl.cpp"),
    ]
    scan_root = Path("/fake/repo")

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    # Count nodes by kind
    scope_nodes = [n for n, d in G.nodes(data=True) if d.get("kind") == "scope"]
    file_nodes = [n for n, d in G.nodes(data=True) if d.get("kind") == "file"]
    symbol_nodes = [
        n
        for n, d in G.nodes(data=True)
        if d.get("kind") in ("class", "function", "method", "variable", "constant")
    ]

    assert len(scope_nodes) == 1
    assert len(file_nodes) == 2
    assert len(symbol_nodes) == 0


def test_cross_scope_edges_present_in_root_graph():
    """Every cross-scope edge returned by link_scopes is present in the root graph."""
    scopes = [
        {
            "slug": "renderer",
            "path": "Source/Renderer",
            "files": 5,
            "status": "built",
            "label": "Renderer",
        },
        {
            "slug": "engine",
            "path": "Source/Engine",
            "files": 10,
            "status": "built",
            "label": "Engine",
        },
    ]
    cross_scope_edges = [
        {
            "from_scope": "renderer",
            "to_scope": "engine",
            "symbols": ["FSceneView", "FRenderTarget"],
            "ambiguous": False,
            "provenance": ["symbol_join"],
        },
    ]
    all_files = []
    scan_root = Path("/fake/repo")

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    # Check edge exists
    scope_renderer = "scope::renderer"
    scope_engine = "scope::engine"

    assert G.has_edge(scope_renderer, scope_engine)

    # Check edge attributes
    edge_data = G.get_edge_data(scope_renderer, scope_engine)
    assert edge_data["relation"] == "depends_on"
    assert edge_data["symbols"] == ["FSceneView", "FRenderTarget"]
    assert edge_data["ambiguous"] is False
    assert edge_data["provenance"] == ["symbol_join"]


def test_scope_graphs_do_not_contain_cross_scope_edges(tmp_path: Path):
    """No scope's own graph.json contains any cross-scope edge — the index-only rule holds."""
    # This test verifies that build_scope (from Slice 1.7) does NOT include
    # cross-scope edges in individual scope graphs. Cross-scope edges live
    # ONLY in the root index graph.

    # This is a contract verification test: we check that scope graphs
    # built by build_scope contain only in-scope nodes and edges.

    from graphify.scopes import build_scope
    from graphify.paths import load_node_link_graph

    # Create a simple scope with two files
    scope_entry = {
        "slug": "test-module",
        "path": "Source/TestModule",
        "files": 2,
        "status": "pending",
        "strategy": "manifest",
    }

    # Create fixture files
    module_dir = tmp_path / "Source" / "TestModule" / "Private"
    module_dir.mkdir(parents=True, exist_ok=True)

    (module_dir / "ClassA.cpp").write_text(
        'class ClassA { void foo(); };\nvoid ClassA::foo() { }\n'
    )
    (module_dir / "ClassB.cpp").write_text(
        'class ClassB { void bar(); };\nvoid ClassB::bar() { }\n'
    )

    all_files = [
        Path("Source/TestModule/Private/ClassA.cpp"),
        Path("Source/TestModule/Private/ClassB.cpp"),
    ]

    output_dir = tmp_path / "graphify-out"
    scan_root = tmp_path

    # Build the scope
    build_scope(scope_entry, all_files, scan_root, output_dir)

    # Load the scope graph
    scope_graph_path = output_dir / "scopes" / "test-module" / "graph.json"
    assert scope_graph_path.exists()

    G_scope = load_node_link_graph(scope_graph_path)

    # Verify all node IDs are qualified with this scope's slug
    for node_id in G_scope.nodes():
        # All nodes should be prefixed with "test-module::"
        assert node_id.startswith("test-module::"), (
            f"Node ID {node_id} is not qualified with scope slug"
        )

    # Verify there are no edges to nodes in other scopes
    # (since this is the only scope, all edges should be internal)
    for u, v in G_scope.edges():
        assert u.startswith("test-module::"), (
            f"Edge endpoint {u} is not in this scope"
        )
        assert v.startswith("test-module::"), (
            f"Edge endpoint {v} is not in this scope"
        )


def test_root_graph_loads_via_load_node_link_graph(tmp_path: Path):
    """The root graph loads via graphify.paths.load_node_link_graph without special-casing."""
    from graphify.paths import load_node_link_graph, write_json_atomic
    from networkx.readwrite import node_link_data

    scopes = [
        {
            "slug": "module-x",
            "path": "X",
            "files": 3,
            "status": "built",
            "label": "Module X",
        },
    ]
    cross_scope_edges = []
    all_files = [Path("X/a.cpp")]
    scan_root = Path("/fake/repo")

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    # Write the graph
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir(parents=True, exist_ok=True)
    graph_path = output_dir / "graph.json"

    graph_data = node_link_data(G)
    write_json_atomic(graph_path, graph_data, indent=2)

    # Load it back
    G_loaded = load_node_link_graph(graph_path)

    # Verify metadata survived
    assert G_loaded.graph["partitioned"] is True
    assert G_loaded.graph["scope_index"] == "scopes.json"
    assert G_loaded.graph["levels"] == ["domain", "scope", "community"]


def test_non_partitioned_run_has_no_partitioned_key():
    """A non-partitioned run writes a root graph with no 'partitioned' key, so existing readers see today's document."""
    # This test verifies the ABSENCE of the partitioned key when NOT using
    # build_root_index_graph. We test that regular builds don't set this key.

    from graphify.build import build_from_json

    # Build a regular (non-partitioned) graph
    extraction = {
        "nodes": [
            {"id": "node_a", "label": "A", "source_file": "a.py"},
            {"id": "node_b", "label": "B", "source_file": "b.py"},
        ],
        "edges": [
            {"source": "node_a", "target": "node_b", "relation": "calls"},
        ],
    }

    G = build_from_json(extraction, directed=False)

    # Verify the partitioned key is NOT present
    assert "partitioned" not in G.graph
    assert "scope_index" not in G.graph
    assert "levels" not in G.graph


def test_root_graph_file_nodes_have_relative_paths():
    """File nodes in the root graph have paths relative to scan_root."""
    scopes = [
        {
            "slug": "core",
            "path": "lib/core",
            "files": 1,
            "status": "built",
            "label": "Core",
        },
    ]
    cross_scope_edges = []
    # Absolute paths should be made relative
    scan_root = Path("/repo/myproject")
    all_files = [
        Path("/repo/myproject/lib/core/engine.cpp"),
        Path("lib/util/helper.cpp"),  # Already relative
    ]

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    file_nodes = [
        (n, d) for n, d in G.nodes(data=True) if d.get("kind") == "file"
    ]

    # Both files should be present with relative paths
    file_paths = {d["source_file"] for _, d in file_nodes}
    assert "lib/core/engine.cpp" in file_paths
    assert "lib/util/helper.cpp" in file_paths


def test_multiple_cross_scope_edges():
    """Multiple cross-scope edges are all present in the root graph."""
    scopes = [
        {"slug": "a", "path": "A", "files": 1, "status": "built", "label": "A"},
        {"slug": "b", "path": "B", "files": 1, "status": "built", "label": "B"},
        {"slug": "c", "path": "C", "files": 1, "status": "built", "label": "C"},
    ]
    cross_scope_edges = [
        {
            "from_scope": "a",
            "to_scope": "b",
            "symbols": ["Foo"],
            "ambiguous": False,
            "provenance": ["symbol_join"],
        },
        {
            "from_scope": "b",
            "to_scope": "c",
            "symbols": ["Bar"],
            "ambiguous": False,
            "provenance": ["declared_public"],
        },
        {
            "from_scope": "a",
            "to_scope": "c",
            "symbols": ["Baz"],
            "ambiguous": True,
            "provenance": ["symbol_join"],
        },
    ]
    all_files = []
    scan_root = Path("/repo")

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    # All three edges should be present
    assert G.has_edge("scope::a", "scope::b")
    assert G.has_edge("scope::b", "scope::c")
    assert G.has_edge("scope::a", "scope::c")

    # Check ambiguous flag on the third edge
    edge_ac = G.get_edge_data("scope::a", "scope::c")
    assert edge_ac["ambiguous"] is True


def test_empty_scopes_produces_valid_graph():
    """Zero scopes and zero files produces a valid empty graph with partitioned metadata."""
    scopes = []
    cross_scope_edges = []
    all_files = []
    scan_root = Path("/empty")

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    # Graph should be empty but valid
    assert G.number_of_nodes() == 0
    assert G.number_of_edges() == 0

    # Metadata should still be present
    assert G.graph["partitioned"] is True
    assert G.graph["scope_index"] == "scopes.json"


def test_scope_nodes_have_required_attributes():
    """Scope nodes in the root graph have all required attributes."""
    scopes = [
        {
            "slug": "my-scope",
            "path": "Path/To/Scope",
            "files": 42,
            "status": "built",
            "label": "My Scope",
        },
    ]
    cross_scope_edges = []
    all_files = []
    scan_root = Path("/repo")

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    scope_node_id = "scope::my-scope"
    assert scope_node_id in G.nodes()

    node_data = G.nodes[scope_node_id]
    assert node_data["id"] == scope_node_id
    assert node_data["label"] == "My Scope"
    assert node_data["kind"] == "scope"
    assert node_data["slug"] == "my-scope"
    assert node_data["path"] == "Path/To/Scope"
    assert node_data["files"] == 42
    assert node_data["status"] == "built"


def test_cross_scope_edge_with_declared_provenance():
    """Cross-scope edges from declared dependencies carry declared provenance."""
    scopes = [
        {"slug": "game", "path": "Game", "files": 5, "status": "built", "label": "Game"},
        {"slug": "engine", "path": "Engine", "files": 10, "status": "built", "label": "Engine"},
    ]
    cross_scope_edges = [
        {
            "from_scope": "game",
            "to_scope": "engine",
            "symbols": [],  # Declared edges may have no specific symbols
            "ambiguous": False,
            "provenance": ["declared_public"],
        },
    ]
    all_files = []
    scan_root = Path("/repo")

    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)

    edge_data = G.get_edge_data("scope::game", "scope::engine")
    assert edge_data["provenance"] == ["declared_public"]
    assert edge_data["symbols"] == []
