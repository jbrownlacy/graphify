"""Slice 3.20: Add a partitioned project to the global multi-repo graph.

Prevents: partitioned projects from failing to add, removing incorrectly,
or colliding with other projects' scope names.
"""

from __future__ import annotations

import json
from pathlib import Path

import networkx as nx
from networkx.readwrite import node_link_data

from graphify.global_graph import global_add, global_remove, _load_global_graph
from graphify.scopes import build_root_index_graph


def _write_partitioned_graph(output_dir: Path, scopes: list[dict], cross_scope_edges: list[dict], all_files: list[Path], scan_root: Path) -> Path:
    """Helper to create and write a partitioned root graph."""
    G = build_root_index_graph(scopes, cross_scope_edges, all_files, scan_root)
    graph_path = output_dir / "graph.json"
    graph_path.parent.mkdir(parents=True, exist_ok=True)
    with open(graph_path, "w", encoding="utf-8") as f:
        json.dump(node_link_data(G), f, indent=2)
    return graph_path


def test_add_partitioned_project_inserts_scope_file_nodes_and_cross_scope_edges(tmp_path: Path):
    """Adding a partitioned project under a tag inserts its scope-level and file-level nodes and its cross-scope edges."""
    # Create a partitioned project with 2 scopes
    scopes = [
        {
            "slug": "renderer",
            "path": "Source/Renderer",
            "files": 2,
            "status": "built",
            "label": "Renderer",
        },
        {
            "slug": "engine",
            "path": "Source/Engine",
            "files": 3,
            "status": "built",
            "label": "Engine",
        },
    ]
    cross_scope_edges = [
        {
            "from_scope": "renderer",
            "to_scope": "engine",
            "symbols": ["FSceneView"],
            "ambiguous": False,
            "provenance": ["symbol_join"],
        },
    ]
    all_files = [
        Path("Source/Renderer/SceneRenderer.cpp"),
        Path("Source/Renderer/RenderTarget.h"),
        Path("Source/Engine/Engine.cpp"),
        Path("Source/Engine/World.h"),
        Path("Source/Engine/Actor.cpp"),
    ]
    scan_root = tmp_path / "project"
    output_dir = tmp_path / "graphify-out"
    graph_path = _write_partitioned_graph(output_dir, scopes, cross_scope_edges, all_files, scan_root)

    # Add to global graph
    result = global_add(graph_path, "my-game")

    assert result["skipped"] is False
    assert result["nodes_added"] > 0

    # Load global graph and verify contents
    G = _load_global_graph()

    # Check scope nodes exist with repo prefix
    scope_renderer_id = "my-game::scope::renderer"
    scope_engine_id = "my-game::scope::engine"

    assert scope_renderer_id in G.nodes()
    assert scope_engine_id in G.nodes()

    # Verify scope node attributes
    renderer_data = G.nodes[scope_renderer_id]
    assert renderer_data["kind"] == "scope"
    assert renderer_data["slug"] == "renderer"
    assert renderer_data["label"] == "Renderer"
    assert renderer_data["repo"] == "my-game"

    # Check file nodes exist
    file_nodes = [n for n, d in G.nodes(data=True) if d.get("kind") == "file" and d.get("repo") == "my-game"]
    assert len(file_nodes) == 5  # All 5 files should be in the graph

    # Verify cross-scope edge exists
    assert G.has_edge(scope_renderer_id, scope_engine_id)
    edge_data = G.get_edge_data(scope_renderer_id, scope_engine_id)
    assert edge_data["relation"] == "depends_on"
    assert edge_data["symbols"] == ["FSceneView"]


def test_remove_partitioned_project_removes_all_nodes_leaves_others_intact(tmp_path: Path):
    """Removing that tag removes every node it added and leaves other projects' nodes intact."""
    # Add first partitioned project
    scopes1 = [
        {
            "slug": "core",
            "path": "Core",
            "files": 1,
            "status": "built",
            "label": "Core",
        },
    ]
    all_files1 = [Path("Core/CoreModule.cpp")]
    graph_path1 = _write_partitioned_graph(
        tmp_path / "project1-out", scopes1, [], all_files1, tmp_path / "project1"
    )
    global_add(graph_path1, "project-one")

    # Add second partitioned project
    scopes2 = [
        {
            "slug": "utils",
            "path": "Utils",
            "files": 1,
            "status": "built",
            "label": "Utils",
        },
    ]
    all_files2 = [Path("Utils/UtilsModule.cpp")]
    graph_path2 = _write_partitioned_graph(
        tmp_path / "project2-out", scopes2, [], all_files2, tmp_path / "project2"
    )
    global_add(graph_path2, "project-two")

    # Verify both projects are in the graph
    G_before = _load_global_graph()
    project_one_nodes = [n for n, d in G_before.nodes(data=True) if d.get("repo") == "project-one"]
    project_two_nodes = [n for n, d in G_before.nodes(data=True) if d.get("repo") == "project-two"]
    assert len(project_one_nodes) > 0
    assert len(project_two_nodes) > 0

    # Remove first project
    removed_count = global_remove("project-one")
    assert removed_count == len(project_one_nodes)

    # Verify first project is gone but second remains
    G_after = _load_global_graph()
    project_one_after = [n for n, d in G_after.nodes(data=True) if d.get("repo") == "project-one"]
    project_two_after = [n for n, d in G_after.nodes(data=True) if d.get("repo") == "project-two"]

    assert len(project_one_after) == 0  # All project-one nodes removed
    assert len(project_two_after) == len(project_two_nodes)  # project-two untouched


def test_readd_unchanged_partitioned_project_is_skipped(tmp_path: Path):
    """Re-adding an unchanged partitioned project is skipped, as it is today for a flat repo."""
    scopes = [
        {
            "slug": "module-a",
            "path": "ModuleA",
            "files": 1,
            "status": "built",
            "label": "Module A",
        },
    ]
    all_files = [Path("ModuleA/Main.cpp")]
    graph_path = _write_partitioned_graph(
        tmp_path / "out", scopes, [], all_files, tmp_path / "project"
    )

    # First add
    result1 = global_add(graph_path, "my-project")
    assert result1["skipped"] is False
    assert result1["nodes_added"] > 0

    # Second add (unchanged)
    result2 = global_add(graph_path, "my-project")
    assert result2["skipped"] is True
    assert result2["nodes_added"] == 0
    assert result2["nodes_removed"] == 0


def test_two_partitioned_projects_same_module_name_do_not_collide(tmp_path: Path):
    """Two partitioned projects each containing a module with the same name do not collide."""
    # Project 1 has a scope called "renderer"
    scopes1 = [
        {
            "slug": "renderer",
            "path": "Renderer",
            "files": 1,
            "status": "built",
            "label": "Renderer",
        },
    ]
    all_files1 = [Path("Renderer/Render.cpp")]
    graph_path1 = _write_partitioned_graph(
        tmp_path / "game1-out", scopes1, [], all_files1, tmp_path / "game1"
    )

    # Project 2 also has a scope called "renderer"
    scopes2 = [
        {
            "slug": "renderer",
            "path": "Renderer",
            "files": 1,
            "status": "built",
            "label": "Renderer",
        },
    ]
    all_files2 = [Path("Renderer/Draw.cpp")]
    graph_path2 = _write_partitioned_graph(
        tmp_path / "game2-out", scopes2, [], all_files2, tmp_path / "game2"
    )

    # Add both projects
    global_add(graph_path1, "game-one")
    global_add(graph_path2, "game-two")

    # Load global graph and verify both renderer scopes exist with different prefixes
    G = _load_global_graph()

    game1_renderer = "game-one::scope::renderer"
    game2_renderer = "game-two::scope::renderer"

    assert game1_renderer in G.nodes()
    assert game2_renderer in G.nodes()

    # Verify they are distinct nodes
    assert game1_renderer != game2_renderer

    # Verify their repo tags are different
    assert G.nodes[game1_renderer]["repo"] == "game-one"
    assert G.nodes[game2_renderer]["repo"] == "game-two"


def test_partitioned_project_cross_scope_edges_survive_prefix(tmp_path: Path):
    """Cross-scope edges are correctly prefixed and preserved in the global graph."""
    scopes = [
        {
            "slug": "frontend",
            "path": "Frontend",
            "files": 1,
            "status": "built",
            "label": "Frontend",
        },
        {
            "slug": "backend",
            "path": "Backend",
            "files": 1,
            "status": "built",
            "label": "Backend",
        },
    ]
    cross_scope_edges = [
        {
            "from_scope": "frontend",
            "to_scope": "backend",
            "symbols": ["ApiClient"],
            "ambiguous": False,
            "provenance": ["symbol_join"],
        },
    ]
    all_files = [Path("Frontend/UI.cpp"), Path("Backend/API.cpp")]
    graph_path = _write_partitioned_graph(
        tmp_path / "out", scopes, cross_scope_edges, all_files, tmp_path / "app"
    )

    # Add to global graph
    global_add(graph_path, "my-app")

    # Load and verify edge
    G = _load_global_graph()

    frontend_id = "my-app::scope::frontend"
    backend_id = "my-app::scope::backend"

    assert G.has_edge(frontend_id, backend_id)
    edge_data = G.get_edge_data(frontend_id, backend_id)
    assert edge_data["symbols"] == ["ApiClient"]
    assert edge_data["provenance"] == ["symbol_join"]


def test_partitioned_flag_recorded_in_manifest(tmp_path: Path):
    """The manifest records that a project is partitioned."""
    scopes = [
        {
            "slug": "lib",
            "path": "Lib",
            "files": 1,
            "status": "built",
            "label": "Lib",
        },
    ]
    all_files = [Path("Lib/code.cpp")]
    graph_path = _write_partitioned_graph(
        tmp_path / "out", scopes, [], all_files, tmp_path / "proj"
    )

    # Add partitioned project
    global_add(graph_path, "my-lib")

    # Check manifest
    from graphify.global_graph import _load_manifest
    manifest = _load_manifest()

    assert "my-lib" in manifest["repos"]
    assert manifest["repos"]["my-lib"]["partitioned"] is True


def test_flat_project_does_not_have_partitioned_flag_in_manifest(tmp_path: Path):
    """A flat (non-partitioned) project does not get a partitioned flag in the manifest."""
    # Create a simple flat graph (no partitioned metadata)
    G = nx.Graph()
    G.add_node("node1", id="node1", label="Node 1", kind="class", source_file="file.py")
    G.add_node("node2", id="node2", label="Node 2", kind="function", source_file="file.py")
    G.add_edge("node1", "node2", relation="calls")

    # Write it
    graph_path = tmp_path / "graph.json"
    with open(graph_path, "w", encoding="utf-8") as f:
        json.dump(node_link_data(G), f, indent=2)

    # Add to global graph
    global_add(graph_path, "flat-proj")

    # Check manifest - partitioned should NOT be present or should be False
    from graphify.global_graph import _load_manifest
    manifest = _load_manifest()

    assert "flat-proj" in manifest["repos"]
    # Either not present or explicitly False
    assert manifest["repos"]["flat-proj"].get("partitioned", False) is False
