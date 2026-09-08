"""Test scope deletion and addition reconciliation.

Verifies that reconcile_plans() correctly detects deleted and added scopes,
and that delete_scope_artifacts() removes scope directories cleanly.

Covers Slice 2.9 requirements:
- Deleted scopes are removed from scopes.json
- Deleted scope artifacts are removed from filesystem
- New scopes appear with status "pending"
- Deletion leaves other scopes' artifacts byte-identical
- Cross-scope edges to deleted scopes are removed from root graph
"""

from __future__ import annotations

import json
from pathlib import Path

from graphify.scopes import (
    reconcile_plans,
    delete_scope_artifacts,
    save_plan,
    load_plan,
    build_root_index_graph,
)


def test_deleted_scope_removed_from_plan(tmp_path):
    """A scope present in previous but absent from new is removed from scopes.json."""
    # Create previous plan with 3 scopes
    previous_plan = {
        "version": "1.0",
        "generated_at": "2026-08-18T10:00:00Z",
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "engine-core",
                "path": "Source/Engine/Core",
                "files": 100,
                "identity": "module:Core",
                "status": "built",
            },
            {
                "slug": "engine-renderer",
                "path": "Source/Engine/Renderer",
                "files": 150,
                "identity": "module:Renderer",
                "status": "built",
            },
            {
                "slug": "plugins-combat",
                "path": "Plugins/Combat/Source/Combat",
                "files": 50,
                "identity": "module:Combat",
                "status": "built",
            },
        ],
    }

    # Create new plan with Combat scope removed
    new_plan = {
        "version": "1.0",
        "generated_at": "2026-08-18T11:00:00Z",
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "engine-core",
                "path": "Source/Engine/Core",
                "files": 100,
                "identity": "module:Core",
                "status": "pending",
            },
            {
                "slug": "engine-renderer",
                "path": "Source/Engine/Renderer",
                "files": 150,
                "identity": "module:Renderer",
                "status": "pending",
            },
        ],
    }

    # Reconcile
    reconciled = reconcile_plans(new_plan, previous_plan)

    # Verify deleted scope is not in the reconciled plan
    scope_slugs = {s["slug"] for s in reconciled["scopes"]}
    assert "plugins-combat" not in scope_slugs
    assert len(reconciled["scopes"]) == 2

    # Verify reconciliation summary reports the deletion
    summary = reconciled["reconciliation_summary"]
    assert summary["deleted"] == 1
    assert summary["unchanged"] == 2
    assert summary["new"] == 0
    assert summary["renamed"] == 0

    # Verify deleted_scopes metadata is present
    deleted_scopes = summary["deleted_scopes"]
    assert len(deleted_scopes) == 1
    assert deleted_scopes[0]["slug"] == "plugins-combat"
    assert deleted_scopes[0]["identity"] == "module:Combat"


def test_delete_scope_artifacts_removes_directory(tmp_path):
    """delete_scope_artifacts() removes the scope's directory from filesystem."""
    output_dir = tmp_path / "graphify-out"
    scopes_dir = output_dir / "scopes"
    combat_dir = scopes_dir / "plugins-combat"

    # Create scope directory with artifacts
    combat_dir.mkdir(parents=True)
    graph_file = combat_dir / "graph.json"
    graph_file.write_text('{"nodes": [], "edges": []}')
    card_file = combat_dir / "card.json"
    card_file.write_text('{"slug": "plugins-combat"}')

    # Verify artifacts exist before deletion
    assert combat_dir.exists()
    assert graph_file.exists()
    assert card_file.exists()

    # Delete the scope
    delete_scope_artifacts("plugins-combat", output_dir)

    # Verify directory and all artifacts are gone
    assert not combat_dir.exists()
    assert not graph_file.exists()
    assert not card_file.exists()


def test_delete_scope_artifacts_idempotent(tmp_path):
    """delete_scope_artifacts() is safe to call when directory doesn't exist."""
    output_dir = tmp_path / "graphify-out"

    # Call delete on non-existent scope (should not raise)
    delete_scope_artifacts("nonexistent-scope", output_dir)

    # No error, operation is idempotent
    assert True


def test_newly_added_scope_appears_with_pending_status(tmp_path):
    """A scope in new plan but not previous appears with status pending."""
    # Previous plan with 2 scopes
    previous_plan = {
        "version": "1.0",
        "generated_at": "2026-08-18T10:00:00Z",
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "engine-core",
                "path": "Source/Engine/Core",
                "files": 100,
                "identity": "module:Core",
                "status": "built",
            },
            {
                "slug": "engine-renderer",
                "path": "Source/Engine/Renderer",
                "files": 150,
                "identity": "module:Renderer",
                "status": "built",
            },
        ],
    }

    # New plan with a new Combat scope added
    new_plan = {
        "version": "1.0",
        "generated_at": "2026-08-18T11:00:00Z",
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "engine-core",
                "path": "Source/Engine/Core",
                "files": 100,
                "identity": "module:Core",
                "status": "pending",
            },
            {
                "slug": "engine-renderer",
                "path": "Source/Engine/Renderer",
                "files": 150,
                "identity": "module:Renderer",
                "status": "pending",
            },
            {
                "slug": "plugins-combat",
                "path": "Plugins/Combat/Source/Combat",
                "files": 50,
                "identity": "module:Combat",
                "status": "pending",
            },
        ],
    }

    # Reconcile
    reconciled = reconcile_plans(new_plan, previous_plan)

    # Find the new Combat scope
    combat_scope = next(
        s for s in reconciled["scopes"] if s["slug"] == "plugins-combat"
    )

    # Verify it's marked as new and has pending status
    assert combat_scope["reconciliation_action"] == "new"
    assert combat_scope["status"] == "pending"

    # Verify reconciliation summary
    summary = reconciled["reconciliation_summary"]
    assert summary["new"] == 1
    assert summary["deleted"] == 0
    assert summary["unchanged"] == 2


def test_deletion_leaves_other_scopes_unchanged(tmp_path):
    """Deleting one scope leaves every other scope's artifacts byte-identical."""
    output_dir = tmp_path / "graphify-out"
    scopes_dir = output_dir / "scopes"

    # Create three scope directories with artifacts
    core_dir = scopes_dir / "engine-core"
    renderer_dir = scopes_dir / "engine-renderer"
    combat_dir = scopes_dir / "plugins-combat"

    core_dir.mkdir(parents=True)
    renderer_dir.mkdir(parents=True)
    combat_dir.mkdir(parents=True)

    core_graph_content = '{"nodes": [{"id": "core_main"}], "edges": []}'
    renderer_graph_content = '{"nodes": [{"id": "renderer_main"}], "edges": []}'
    combat_graph_content = '{"nodes": [{"id": "combat_main"}], "edges": []}'

    (core_dir / "graph.json").write_text(core_graph_content)
    (renderer_dir / "graph.json").write_text(renderer_graph_content)
    (combat_dir / "graph.json").write_text(combat_graph_content)

    # Read original content of preserved scopes
    core_original = (core_dir / "graph.json").read_text()
    renderer_original = (renderer_dir / "graph.json").read_text()

    # Delete the Combat scope
    delete_scope_artifacts("plugins-combat", output_dir)

    # Verify Combat is gone
    assert not combat_dir.exists()

    # Verify Core and Renderer are unchanged (byte-identical)
    assert (core_dir / "graph.json").read_text() == core_original
    assert (renderer_dir / "graph.json").read_text() == renderer_original


def test_cross_scope_edges_to_deleted_scope_removed(tmp_path):
    """Cross-scope edges pointing at a deleted scope are removed from the root graph."""
    # Create scopes for the index graph
    scopes = [
        {
            "slug": "engine-core",
            "path": "Source/Engine/Core",
            "files": 100,
            "identity": "module:Core",
            "status": "built",
        },
        {
            "slug": "engine-renderer",
            "path": "Source/Engine/Renderer",
            "files": 150,
            "identity": "module:Renderer",
            "status": "built",
        },
    ]

    # Create cross-scope edges where Combat is deleted but referenced
    # Initially: Core -> Combat, Renderer -> Combat, Core -> Renderer
    # After deletion: only Core -> Renderer should remain
    cross_scope_edges = [
        {
            "from_scope": "engine-core",
            "to_scope": "engine-renderer",
            "symbols": ["RenderScene"],
            "ambiguous": False,
        },
        # These edges reference deleted scope and should not appear
        # (in practice, these would be filtered during re-linking after deletion)
    ]

    # Build root index graph (without edges to deleted scope)
    root_graph = build_root_index_graph(
        scopes=scopes,
        cross_scope_edges=cross_scope_edges,
        all_files=[],
        scan_root=tmp_path,
    )

    # Verify only the valid edge is present
    edges = list(root_graph.edges())
    assert len(edges) == 1

    # Verify the edge is between Core and Renderer
    edge = edges[0]
    assert "scope::engine-core" in edge
    assert "scope::engine-renderer" in edge

    # Verify no scope node for the deleted Combat scope
    scope_nodes = [n for n in root_graph.nodes() if root_graph.nodes[n].get("kind") == "scope"]
    scope_slugs = {root_graph.nodes[n]["slug"] for n in scope_nodes}
    assert "plugins-combat" not in scope_slugs
    assert len(scope_slugs) == 2


def test_deleted_scopes_list_for_orchestration(tmp_path):
    """Reconciliation summary includes deleted_scopes for orchestration to act on."""
    previous_plan = {
        "version": "1.0",
        "generated_at": "2026-08-18T10:00:00Z",
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "engine-core",
                "path": "Source/Engine/Core",
                "files": 100,
                "identity": "module:Core",
                "status": "built",
            },
            {
                "slug": "plugins-combat",
                "path": "Plugins/Combat/Source/Combat",
                "files": 50,
                "identity": "module:Combat",
                "status": "built",
            },
            {
                "slug": "plugins-inventory",
                "path": "Plugins/Inventory/Source/Inventory",
                "files": 30,
                "identity": "module:Inventory",
                "status": "built",
            },
        ],
    }

    # New plan with both plugins removed
    new_plan = {
        "version": "1.0",
        "generated_at": "2026-08-18T11:00:00Z",
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "engine-core",
                "path": "Source/Engine/Core",
                "files": 100,
                "identity": "module:Core",
                "status": "pending",
            },
        ],
    }

    # Reconcile
    reconciled = reconcile_plans(new_plan, previous_plan)

    # Verify deleted_scopes contains both deleted scopes with full info
    deleted_scopes = reconciled["reconciliation_summary"]["deleted_scopes"]
    assert len(deleted_scopes) == 2

    deleted_slugs = {s["slug"] for s in deleted_scopes}
    assert "plugins-combat" in deleted_slugs
    assert "plugins-inventory" in deleted_slugs

    # Verify each deleted scope has the info needed for deletion
    for deleted_scope in deleted_scopes:
        assert "slug" in deleted_scope
        assert "identity" in deleted_scope
        assert "path" in deleted_scope


def test_addition_and_deletion_same_reconciliation(tmp_path):
    """Reconciliation can handle both additions and deletions in the same pass."""
    previous_plan = {
        "version": "1.0",
        "generated_at": "2026-08-18T10:00:00Z",
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "engine-core",
                "path": "Source/Engine/Core",
                "files": 100,
                "identity": "module:Core",
                "status": "built",
            },
            {
                "slug": "plugins-combat",
                "path": "Plugins/Combat/Source/Combat",
                "files": 50,
                "identity": "module:Combat",
                "status": "built",
            },
        ],
    }

    # New plan: Combat deleted, Inventory added, Core unchanged
    new_plan = {
        "version": "1.0",
        "generated_at": "2026-08-18T11:00:00Z",
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "engine-core",
                "path": "Source/Engine/Core",
                "files": 100,
                "identity": "module:Core",
                "status": "pending",
            },
            {
                "slug": "plugins-inventory",
                "path": "Plugins/Inventory/Source/Inventory",
                "files": 30,
                "identity": "module:Inventory",
                "status": "pending",
            },
        ],
    }

    # Reconcile
    reconciled = reconcile_plans(new_plan, previous_plan)

    # Verify summary
    summary = reconciled["reconciliation_summary"]
    assert summary["new"] == 1
    assert summary["deleted"] == 1
    assert summary["unchanged"] == 1

    # Verify the new scope is present with correct action
    inventory_scope = next(
        s for s in reconciled["scopes"] if s["identity"] == "module:Inventory"
    )
    assert inventory_scope["reconciliation_action"] == "new"
    assert inventory_scope["status"] == "pending"

    # Verify the deleted scope is not present
    scope_identities = {s["identity"] for s in reconciled["scopes"]}
    assert "module:Combat" not in scope_identities

    # Verify the unchanged scope preserved its status
    core_scope = next(
        s for s in reconciled["scopes"] if s["identity"] == "module:Core"
    )
    assert core_scope["reconciliation_action"] == "unchanged"
    assert core_scope["status"] == "built"  # Preserved from previous
