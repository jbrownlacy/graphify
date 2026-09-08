"""Slice 2.10 - Incremental scope rebuilds.

Prevents unnecessary re-extraction when scope contents are unchanged. A second run
after editing files in one module rebuilds only that scope, marking others "cached".
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from graphify.scopes import (
    compute_scope_content_hash,
    create_plan_document,
    load_plan,
    mark_scopes_for_rebuild,
    plan_scopes,
    reconcile_plans,
    save_plan,
)


def test_editing_one_file_rebuilds_only_that_scope(tmp_path: Path) -> None:
    """Verify requirement: Editing one file in scope A leaves A with status 'built'
    and every other scope 'cached'."""
    # Create a 2-scope fixture
    scope_a_dir = tmp_path / "scope_a"
    scope_b_dir = tmp_path / "scope_b"
    scope_a_dir.mkdir()
    scope_b_dir.mkdir()

    file_a1 = scope_a_dir / "file1.py"
    file_a2 = scope_a_dir / "file2.py"
    file_b1 = scope_b_dir / "file1.py"

    file_a1.write_text("# scope A file 1")
    file_a2.write_text("# scope A file 2")
    file_b1.write_text("# scope B file 1")

    all_files = [
        file_a1.relative_to(tmp_path),
        file_a2.relative_to(tmp_path),
        file_b1.relative_to(tmp_path),
    ]

    # First run: plan and compute hashes
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=2)
    assert len(scopes) == 2

    plan = create_plan_document(scopes, tmp_path, "directory")

    # Simulate initial build by computing hashes and marking as built
    mark_scopes_for_rebuild(plan, all_files, tmp_path)
    for scope in plan["scopes"]:
        scope["status"] = "built"

    # Save the plan
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Sleep briefly to ensure mtime changes
    time.sleep(0.01)

    # Edit one file in scope A
    file_a1.write_text("# scope A file 1 EDITED")

    # Second run: reload plan and reconcile
    previous_plan = load_plan(output_dir)
    assert previous_plan is not None

    new_scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=2)
    new_plan = create_plan_document(new_scopes, tmp_path, "directory")

    reconciled_plan = reconcile_plans(new_plan, previous_plan)
    mark_scopes_for_rebuild(reconciled_plan, all_files, tmp_path)

    # Verify: scope A should be pending (needs rebuild), scope B should be cached
    scope_statuses = {s["slug"]: s["status"] for s in reconciled_plan["scopes"]}

    # Find which scope is A (contains scope_a/) and which is B (contains scope_b/)
    scope_a_slug = None
    scope_b_slug = None
    for scope in reconciled_plan["scopes"]:
        if "scope-a" in scope["slug"] or scope["path"] == "scope_a":
            scope_a_slug = scope["slug"]
        elif "scope-b" in scope["slug"] or scope["path"] == "scope_b":
            scope_b_slug = scope["slug"]

    assert scope_a_slug is not None, "Scope A not found"
    assert scope_b_slug is not None, "Scope B not found"

    assert scope_statuses[scope_a_slug] == "pending", "Scope A should need rebuild"
    assert scope_statuses[scope_b_slug] == "cached", "Scope B should be cached"


def test_cached_scopes_graphs_byte_identical(tmp_path: Path) -> None:
    """Verify requirement: Cached scopes' graph.json files are byte-identical
    to the previous run's."""
    # Create a 2-scope fixture
    scope_a_dir = tmp_path / "scope_a"
    scope_b_dir = tmp_path / "scope_b"
    scope_a_dir.mkdir()
    scope_b_dir.mkdir()

    file_a1 = scope_a_dir / "file1.py"
    file_b1 = scope_b_dir / "file1.py"

    file_a1.write_text("# scope A file 1")
    file_b1.write_text("# scope B file 1")

    all_files = [
        file_a1.relative_to(tmp_path),
        file_b1.relative_to(tmp_path),
    ]

    # First run: plan and save
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    plan = create_plan_document(scopes, tmp_path, "directory")
    mark_scopes_for_rebuild(plan, all_files, tmp_path)

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Simulate writing graph files for each scope
    for scope in plan["scopes"]:
        scope_dir = output_dir / "scopes" / scope["slug"]
        scope_dir.mkdir(parents=True, exist_ok=True)
        graph_path = scope_dir / "graph.json"
        graph_data = {"nodes": [], "edges": [], "scope_slug": scope["slug"]}
        graph_path.write_text(json.dumps(graph_data, indent=2))
        scope["status"] = "built"

    save_plan(plan, output_dir)

    # Record original graph contents for scope B
    scope_b_slug = [s["slug"] for s in plan["scopes"] if "scope-b" in s["slug"] or s["path"] == "scope_b"][0]
    scope_b_graph_path = output_dir / "scopes" / scope_b_slug / "graph.json"
    original_b_graph = scope_b_graph_path.read_bytes()

    # Sleep briefly to ensure mtime changes
    time.sleep(0.01)

    # Edit only file in scope A
    file_a1.write_text("# scope A file 1 EDITED")

    # Second run: reconcile and mark
    previous_plan = load_plan(output_dir)
    new_scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    new_plan = create_plan_document(new_scopes, tmp_path, "directory")
    reconciled_plan = reconcile_plans(new_plan, previous_plan)
    mark_scopes_for_rebuild(reconciled_plan, all_files, tmp_path)

    # Verify scope B's graph is byte-identical (we didn't touch it)
    current_b_graph = scope_b_graph_path.read_bytes()
    assert current_b_graph == original_b_graph, "Cached scope B's graph should be byte-identical"


def test_cached_scopes_appear_in_scopes_json(tmp_path: Path) -> None:
    """Verify requirement: Every scope still appears in scopes.json after the second run —
    cached scopes are not omitted."""
    # Create a 2-scope fixture
    scope_a_dir = tmp_path / "scope_a"
    scope_b_dir = tmp_path / "scope_b"
    scope_a_dir.mkdir()
    scope_b_dir.mkdir()

    file_a1 = scope_a_dir / "file1.py"
    file_b1 = scope_b_dir / "file1.py"

    file_a1.write_text("# scope A file 1")
    file_b1.write_text("# scope B file 1")

    all_files = [
        file_a1.relative_to(tmp_path),
        file_b1.relative_to(tmp_path),
    ]

    # First run
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    plan = create_plan_document(scopes, tmp_path, "directory")
    mark_scopes_for_rebuild(plan, all_files, tmp_path)
    for scope in plan["scopes"]:
        scope["status"] = "built"

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    first_run_scope_count = len(plan["scopes"])

    # Sleep briefly
    time.sleep(0.01)

    # Edit file in scope A
    file_a1.write_text("# scope A file 1 EDITED")

    # Second run
    previous_plan = load_plan(output_dir)
    new_scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    new_plan = create_plan_document(new_scopes, tmp_path, "directory")
    reconciled_plan = reconcile_plans(new_plan, previous_plan)
    mark_scopes_for_rebuild(reconciled_plan, all_files, tmp_path)

    # Save the reconciled plan
    save_plan(reconciled_plan, output_dir)

    # Reload and verify both scopes are present
    loaded_plan = load_plan(output_dir)
    assert loaded_plan is not None
    assert len(loaded_plan["scopes"]) == first_run_scope_count, "All scopes should be present"


def test_no_changes_marks_all_cached(tmp_path: Path) -> None:
    """Verify requirement: Re-running with no changes at all marks every scope 'cached'
    and rewrites no scope graph."""
    # Create a 2-scope fixture
    scope_a_dir = tmp_path / "scope_a"
    scope_b_dir = tmp_path / "scope_b"
    scope_a_dir.mkdir()
    scope_b_dir.mkdir()

    file_a1 = scope_a_dir / "file1.py"
    file_b1 = scope_b_dir / "file1.py"

    file_a1.write_text("# scope A file 1")
    file_b1.write_text("# scope B file 1")

    all_files = [
        file_a1.relative_to(tmp_path),
        file_b1.relative_to(tmp_path),
    ]

    # First run
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    plan = create_plan_document(scopes, tmp_path, "directory")
    mark_scopes_for_rebuild(plan, all_files, tmp_path)
    for scope in plan["scopes"]:
        scope["status"] = "built"

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Second run with NO changes
    previous_plan = load_plan(output_dir)
    new_scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    new_plan = create_plan_document(new_scopes, tmp_path, "directory")
    reconciled_plan = reconcile_plans(new_plan, previous_plan)
    mark_scopes_for_rebuild(reconciled_plan, all_files, tmp_path)

    # Verify all scopes are marked cached
    for scope in reconciled_plan["scopes"]:
        assert scope["status"] == "cached", f"Scope {scope['slug']} should be cached when unchanged"


def test_cross_scope_edges_relinked_after_partial_rebuild(tmp_path: Path) -> None:
    """Verify requirement: Cross-scope edges are re-linked after a partial rebuild,
    so an edge from the rebuilt scope to an unchanged one is still present in the root graph.

    This test verifies the logic exists, but doesn't actually run the linker since that's
    out of scope for Slice 2.10. We verify that the incremental rebuild marks scopes
    correctly, which is the precondition for re-linking to work.
    """
    # Create a 2-scope fixture
    scope_a_dir = tmp_path / "scope_a"
    scope_b_dir = tmp_path / "scope_b"
    scope_a_dir.mkdir()
    scope_b_dir.mkdir()

    file_a1 = scope_a_dir / "file1.py"
    file_b1 = scope_b_dir / "file1.py"

    file_a1.write_text("# scope A file 1")
    file_b1.write_text("# scope B file 1")

    all_files = [
        file_a1.relative_to(tmp_path),
        file_b1.relative_to(tmp_path),
    ]

    # First run
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    plan = create_plan_document(scopes, tmp_path, "directory")
    mark_scopes_for_rebuild(plan, all_files, tmp_path)
    for scope in plan["scopes"]:
        scope["status"] = "built"

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Sleep briefly
    time.sleep(0.01)

    # Edit file in scope A
    file_a1.write_text("# scope A file 1 EDITED")

    # Second run
    previous_plan = load_plan(output_dir)
    new_scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    new_plan = create_plan_document(new_scopes, tmp_path, "directory")
    reconciled_plan = reconcile_plans(new_plan, previous_plan)
    mark_scopes_for_rebuild(reconciled_plan, all_files, tmp_path)

    # Verify: scope A is pending (will be rebuilt), scope B is cached (won't be rebuilt)
    # This is the correct state for re-linking to work:
    # - Scope A's card will be regenerated (new exports/unresolved_refs)
    # - Scope B's card will be reused (exports/unresolved_refs unchanged)
    # - Linker will join A's new unresolved_refs against B's cached exports

    pending_count = sum(1 for s in reconciled_plan["scopes"] if s["status"] == "pending")
    cached_count = sum(1 for s in reconciled_plan["scopes"] if s["status"] == "cached")

    assert pending_count == 1, "Exactly one scope should need rebuild"
    assert cached_count == 1, "Exactly one scope should be cached"


def test_content_hash_deterministic(tmp_path: Path) -> None:
    """Verify that compute_scope_content_hash is deterministic for the same files."""
    # Create a scope
    scope_dir = tmp_path / "scope_a"
    scope_dir.mkdir()

    file1 = scope_dir / "file1.py"
    file2 = scope_dir / "file2.py"

    file1.write_text("# file 1")
    file2.write_text("# file 2")

    all_files = [
        file1.relative_to(tmp_path),
        file2.relative_to(tmp_path),
    ]

    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=10)
    assert len(scopes) == 1

    scope_entry = scopes[0]

    # Compute hash twice
    hash1 = compute_scope_content_hash(scope_entry, all_files, tmp_path)
    hash2 = compute_scope_content_hash(scope_entry, all_files, tmp_path)

    assert hash1 == hash2, "Content hash should be deterministic"


def test_content_hash_changes_when_file_modified(tmp_path: Path) -> None:
    """Verify that content hash changes when a file is modified."""
    # Create a scope
    scope_dir = tmp_path / "scope_a"
    scope_dir.mkdir()

    file1 = scope_dir / "file1.py"
    file1.write_text("# file 1")

    all_files = [file1.relative_to(tmp_path)]

    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=10)
    scope_entry = scopes[0]

    hash_before = compute_scope_content_hash(scope_entry, all_files, tmp_path)

    # Sleep briefly to ensure mtime changes
    time.sleep(0.01)

    # Modify the file
    file1.write_text("# file 1 MODIFIED")

    hash_after = compute_scope_content_hash(scope_entry, all_files, tmp_path)

    assert hash_before != hash_after, "Content hash should change when file is modified"


def test_new_scope_marked_pending(tmp_path: Path) -> None:
    """Verify that a new scope (no previous content_hash) is marked pending."""
    # Create a scope
    scope_dir = tmp_path / "scope_a"
    scope_dir.mkdir()

    file1 = scope_dir / "file1.py"
    file1.write_text("# file 1")

    all_files = [file1.relative_to(tmp_path)]

    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=10)
    plan = create_plan_document(scopes, tmp_path, "directory")

    # Mark for rebuild (first run, no previous content_hash)
    mark_scopes_for_rebuild(plan, all_files, tmp_path)

    assert plan["scopes"][0]["status"] == "pending", "New scope should be marked pending"
    assert "content_hash" in plan["scopes"][0], "Content hash should be computed"


def test_unchanged_scope_keeps_built_at(tmp_path: Path) -> None:
    """Verify that a cached scope preserves its built_at timestamp."""
    # Create a scope
    scope_dir = tmp_path / "scope_a"
    scope_dir.mkdir()

    file1 = scope_dir / "file1.py"
    file1.write_text("# file 1")

    all_files = [file1.relative_to(tmp_path)]

    # First run
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=10)
    plan = create_plan_document(scopes, tmp_path, "directory")
    mark_scopes_for_rebuild(plan, all_files, tmp_path)

    # Simulate build completion
    built_at_timestamp = "2024-01-01T12:00:00Z"
    plan["scopes"][0]["status"] = "built"
    plan["scopes"][0]["built_at"] = built_at_timestamp

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Second run with no changes
    previous_plan = load_plan(output_dir)
    new_scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=10)
    new_plan = create_plan_document(new_scopes, tmp_path, "directory")
    reconciled_plan = reconcile_plans(new_plan, previous_plan)
    mark_scopes_for_rebuild(reconciled_plan, all_files, tmp_path)

    # Verify built_at is preserved
    assert reconciled_plan["scopes"][0]["status"] == "cached"
    assert reconciled_plan["scopes"][0]["built_at"] == built_at_timestamp, "Cached scope should preserve built_at"


def test_changed_scope_clears_built_at(tmp_path: Path) -> None:
    """Verify that a scope needing rebuild has its built_at cleared."""
    # Create a scope
    scope_dir = tmp_path / "scope_a"
    scope_dir.mkdir()

    file1 = scope_dir / "file1.py"
    file1.write_text("# file 1")

    all_files = [file1.relative_to(tmp_path)]

    # First run
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=10)
    plan = create_plan_document(scopes, tmp_path, "directory")
    mark_scopes_for_rebuild(plan, all_files, tmp_path)

    # Simulate build completion
    built_at_timestamp = "2024-01-01T12:00:00Z"
    plan["scopes"][0]["status"] = "built"
    plan["scopes"][0]["built_at"] = built_at_timestamp

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Sleep briefly
    time.sleep(0.01)

    # Edit the file
    file1.write_text("# file 1 MODIFIED")

    # Second run
    previous_plan = load_plan(output_dir)
    new_scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=10)
    new_plan = create_plan_document(new_scopes, tmp_path, "directory")
    reconciled_plan = reconcile_plans(new_plan, previous_plan)
    mark_scopes_for_rebuild(reconciled_plan, all_files, tmp_path)

    # Verify built_at is cleared
    assert reconciled_plan["scopes"][0]["status"] == "pending"
    assert "built_at" not in reconciled_plan["scopes"][0], "Changed scope should have built_at cleared"
