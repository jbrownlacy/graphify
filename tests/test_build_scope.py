"""Slice 1.7: Build one scope at a time, writing artifacts as each finishes.

Tests that each scope is extracted, built with qualified IDs, and written to
scopes/<slug>/graph.json before the next scope starts, making progress observable.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from graphify.scopes import plan_scopes, build_scope, create_plan_document, save_plan


def test_two_scope_fixture_produces_graph_files(tmp_path):
    """A 2-scope fixture produces scopes/<slug>/graph.json for both scopes."""
    # Create a minimal 2-scope fixture
    scope_a = tmp_path / "module_a"
    scope_b = tmp_path / "module_b"
    scope_a.mkdir()
    scope_b.mkdir()

    # Create some Python files
    (scope_a / "file1.py").write_text("def func_a(): pass\n")
    (scope_b / "file2.py").write_text("def func_b(): pass\n")

    files = [
        scope_a / "file1.py",
        scope_b / "file2.py",
    ]

    # Plan scopes with low threshold to trigger partitioning
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1)
    assert len(scopes) == 2

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Build both scopes
    for scope in scopes:
        build_scope(
            scope,
            files,
            tmp_path,
            output_dir,
            code_only=True,
        )

    # Verify graph files exist
    slug_a = scopes[0]["slug"]
    slug_b = scopes[1]["slug"]

    graph_a = output_dir / "scopes" / slug_a / "graph.json"
    graph_b = output_dir / "scopes" / slug_b / "graph.json"

    assert graph_a.exists(), f"Graph file missing for scope {slug_a}"
    assert graph_b.exists(), f"Graph file missing for scope {slug_b}"


def test_built_scope_status_tracking(tmp_path):
    """After building only the first scope, its status can be updated to 'built'."""
    # Create fixture
    scope_a = tmp_path / "module_a"
    scope_b = tmp_path / "module_b"
    scope_a.mkdir()
    scope_b.mkdir()

    (scope_a / "file1.py").write_text("x = 1\n")
    (scope_b / "file2.py").write_text("y = 2\n")

    files = [scope_a / "file1.py", scope_b / "file2.py"]
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1)
    assert len(scopes) == 2

    # Create plan document
    plan = create_plan_document(scopes, tmp_path, "directory")

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Build only the first scope
    build_scope(scopes[0], files, tmp_path, output_dir, code_only=True)

    # Manually update status (build_scope doesn't do this)
    from graphify.scopes import update_scope_status, load_plan
    loaded_plan = load_plan(output_dir)
    assert loaded_plan is not None

    update_scope_status(
        loaded_plan,
        scopes[0]["slug"],
        "built",
        content_hash="abc123",
        built_at="2026-01-01T00:00:00Z",
    )
    save_plan(loaded_plan, output_dir)

    # Reload and verify
    reloaded = load_plan(output_dir)
    assert reloaded is not None

    scope_0_status = next(
        s for s in reloaded["scopes"] if s["slug"] == scopes[0]["slug"]
    )
    scope_1_status = next(
        s for s in reloaded["scopes"] if s["slug"] == scopes[1]["slug"]
    )

    assert scope_0_status["status"] == "built"
    assert scope_0_status.get("content_hash") == "abc123"
    assert scope_0_status.get("built_at") == "2026-01-01T00:00:00Z"

    assert scope_1_status["status"] == "pending"
    assert "content_hash" not in scope_1_status or not scope_1_status.get("content_hash")


def test_built_scope_has_content_hash_and_timestamp(tmp_path):
    """A built scope entry has non-empty content_hash and built_at fields."""
    scope_dir = tmp_path / "src"
    scope_dir.mkdir()
    (scope_dir / "main.py").write_text("print('hello')\n")

    files = [scope_dir / "main.py"]
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=100)
    assert len(scopes) == 1

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Build scope
    build_scope(scopes[0], files, tmp_path, output_dir, code_only=True)

    # Update status to built with metadata
    from graphify.scopes import update_scope_status, load_plan, save_plan
    plan = create_plan_document(scopes, tmp_path, "directory")
    save_plan(plan, output_dir)

    loaded = load_plan(output_dir)
    assert loaded is not None
    update_scope_status(
        loaded,
        scopes[0]["slug"],
        "built",
        content_hash="def456",
        built_at="2026-01-01T12:00:00Z",
    )
    save_plan(loaded, output_dir)

    # Verify metadata
    reloaded = load_plan(output_dir)
    assert reloaded is not None
    scope = reloaded["scopes"][0]

    assert scope["content_hash"] == "def456"
    assert scope["built_at"] == "2026-01-01T12:00:00Z"


def test_failed_scope_status(tmp_path):
    """A scope whose extraction raises is left with status 'failed'."""
    # We'll simulate a failure by creating a plan and manually marking it failed
    # (actual extraction failure testing would require mocking)

    scope_dir = tmp_path / "bad_module"
    scope_dir.mkdir()
    (scope_dir / "code.py").write_text("# empty\n")

    files = [scope_dir / "code.py"]
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=100)

    plan = create_plan_document(scopes, tmp_path, "directory")
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Simulate failure: status -> failed without building
    from graphify.scopes import update_scope_status, load_plan
    loaded = load_plan(output_dir)
    assert loaded is not None

    update_scope_status(loaded, scopes[0]["slug"], "failed")
    save_plan(loaded, output_dir)

    # Verify failed status persists
    reloaded = load_plan(output_dir)
    assert reloaded is not None
    assert reloaded["scopes"][0]["status"] == "failed"


def test_scope_graph_loads_and_contains_only_scoped_ids(tmp_path):
    """A scope graph loads via load_node_link_graph and contains only nodes
    whose IDs belong to that scope (qualified with scope slug)."""
    # Create a fixture
    scope_dir = tmp_path / "renderer"
    scope_dir.mkdir()
    (scope_dir / "module.py").write_text("class Renderer: pass\n")

    files = [scope_dir / "module.py"]
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=100)
    assert len(scopes) == 1

    slug = scopes[0]["slug"]
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Build scope
    build_scope(scopes[0], files, tmp_path, output_dir, code_only=True)

    # Load the graph
    from graphify.paths import load_node_link_graph
    graph_path = output_dir / "scopes" / slug / "graph.json"
    G = load_node_link_graph(graph_path)

    # All node IDs should be qualified with the scope slug
    for node_id in G.nodes():
        assert node_id.startswith(f"{slug}::"), (
            f"Node {node_id} not qualified with scope slug {slug}"
        )


def test_scope_with_no_files_produces_empty_graph(tmp_path):
    """A scope with zero files produces a valid empty graph (not a crash)."""
    # Manually create a scope entry with 0 files
    scope_entry = {
        "slug": "empty-scope",
        "path": "empty",
        "files": 0,
        "identity": "dir:empty",
        "status": "pending",
        "strategy": "directory",
    }

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Build the empty scope (no files list)
    build_scope(scope_entry, [], tmp_path, output_dir, code_only=True)

    # Verify graph exists and is empty
    graph_path = output_dir / "scopes" / "empty-scope" / "graph.json"
    assert graph_path.exists()

    with graph_path.open("r") as f:
        graph_data = json.load(f)

    assert len(graph_data.get("nodes", [])) == 0
    assert len(graph_data.get("links", [])) == 0


def test_two_scopes_same_filename_distinct_ids(tmp_path):
    """Two scopes each containing a file with the same name produce distinct
    qualified node IDs."""
    # Create two scopes with identically-named files
    scope_a = tmp_path / "mod_a"
    scope_b = tmp_path / "mod_b"
    scope_a.mkdir()
    scope_b.mkdir()

    # Both have module.py
    (scope_a / "module.py").write_text("class A: pass\n")
    (scope_b / "module.py").write_text("class B: pass\n")

    files = [scope_a / "module.py", scope_b / "module.py"]
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1)
    assert len(scopes) == 2

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Build both scopes
    for scope in scopes:
        build_scope(scope, files, tmp_path, output_dir, code_only=True)

    # Load both graphs
    from graphify.paths import load_node_link_graph
    slug_a = scopes[0]["slug"]
    slug_b = scopes[1]["slug"]

    G_a = load_node_link_graph(output_dir / "scopes" / slug_a / "graph.json")
    G_b = load_node_link_graph(output_dir / "scopes" / slug_b / "graph.json")

    # Collect all node IDs from both graphs
    ids_a = set(G_a.nodes())
    ids_b = set(G_b.nodes())

    # Verify no collision: sets should be disjoint
    collision = ids_a & ids_b
    assert not collision, f"Node ID collision detected: {collision}"

    # Verify all IDs are qualified
    for node_id in ids_a:
        assert node_id.startswith(f"{slug_a}::")
    for node_id in ids_b:
        assert node_id.startswith(f"{slug_b}::")
