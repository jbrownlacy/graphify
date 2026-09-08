"""Test scope plan reconciliation across runs.

Covers Slice 2.6: Match a moved module to its previous scope by declared name.

Tests verify that:
- Modules moved to a different directory but keeping the same declared name
  are recognized as renamed (not deletion + addition)
- Content edits without moves are not marked as renamed
- Modules that both moved and had files edited still match by identity
- Two different modules never reconcile to the same previous scope
- Content hash changes alone do not produce a rename
"""

from __future__ import annotations

from pathlib import Path

from graphify.scopes import reconcile_plans, create_plan_document


def test_module_moved_directory_recognized_as_rename():
    """A module moved to a different directory but keeping its declared name
    reconciles as renamed, not as deletion + addition.

    Verifies Slice 2.6 requirement #1.
    """
    # Previous plan: Combat module at Source/Combat
    prev_scopes = [{
        "slug": "combat",
        "path": "Source/Combat",
        "files": 10,
        "identity": "module:Combat",
        "status": "built",
        "strategy": "manifest",
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # New plan: Combat module moved to Plugins/Combat/Source/Combat
    new_scopes = [{
        "slug": "plugins-combat-source-combat",
        "path": "Plugins/Combat/Source/Combat",
        "files": 10,
        "identity": "module:Combat",  # Same declared name
        "status": "pending",
        "strategy": "manifest",
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    # Should be marked as renamed, not new
    assert len(reconciled["scopes"]) == 1
    scope = reconciled["scopes"][0]

    assert scope["reconciliation_action"] == "renamed"
    assert "combat" in scope["previous_slugs"]
    assert scope["slug"] == "plugins-combat-source-combat"

    # Summary should show 1 renamed, 0 new, 0 deleted
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 1
    assert summary["new"] == 0
    assert summary["deleted"] == 0


def test_content_edit_without_move_not_renamed():
    """A module with all source files edited but not moved reconciles as
    unchanged identity and is not marked as renamed.

    Verifies Slice 2.6 requirement #2.
    """
    # Previous plan
    prev_scopes = [{
        "slug": "mymodule",
        "path": "Source/MyModule",
        "files": 10,
        "identity": "module:MyModule",
        "status": "built",
        "strategy": "manifest",
        "content_hash": "abc123",
        "built_at": "2026-01-01T00:00:00Z",
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # New plan: same path, same identity, different content hash
    new_scopes = [{
        "slug": "mymodule",
        "path": "Source/MyModule",  # Same path
        "files": 10,
        "identity": "module:MyModule",  # Same identity
        "status": "pending",
        "strategy": "manifest",
        # Note: content_hash will differ after reconciliation triggers rebuild
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    scope = reconciled["scopes"][0]

    # Should be marked as unchanged, not renamed
    assert scope["reconciliation_action"] == "unchanged"
    assert "previous_slugs" not in scope or scope["previous_slugs"] == []
    assert scope["slug"] == "mymodule"
    assert scope["path"] == "Source/MyModule"

    # Summary should show 0 renamed
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 0
    assert summary["unchanged"] == 1


def test_moved_and_edited_module_still_matched():
    """A module that both moved and had files edited is still matched by identity.

    Verifies Slice 2.6 requirement #3.
    """
    # Previous plan
    prev_scopes = [{
        "slug": "renderer",
        "path": "Source/Renderer",
        "files": 50,
        "identity": "module:Renderer",
        "status": "built",
        "strategy": "manifest",
        "content_hash": "old_hash",
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # New plan: moved AND edited
    new_scopes = [{
        "slug": "engine-source-renderer",
        "path": "Engine/Source/Renderer",  # Moved
        "files": 55,  # File count changed (files added/removed)
        "identity": "module:Renderer",  # Same identity
        "status": "pending",
        "strategy": "manifest",
        # content_hash will differ
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    scope = reconciled["scopes"][0]

    # Should still be recognized as the same module (renamed)
    assert scope["reconciliation_action"] == "renamed"
    assert "renderer" in scope["previous_slugs"]
    assert scope["identity"] == "module:Renderer"

    # Summary
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 1
    assert summary["new"] == 0


def test_two_modules_never_match_same_previous_scope():
    """Two different modules never reconcile to the same previous scope.

    Verifies Slice 2.6 requirement #4.
    """
    # Previous plan: one module
    prev_scopes = [{
        "slug": "core",
        "path": "Source/Core",
        "files": 100,
        "identity": "module:Core",
        "status": "built",
        "strategy": "manifest",
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # New plan: two different modules
    new_scopes = [
        {
            "slug": "core",
            "path": "Source/Core",
            "files": 100,
            "identity": "module:Core",
            "status": "pending",
            "strategy": "manifest",
        },
        {
            "slug": "utilities",
            "path": "Source/Utilities",
            "files": 50,
            "identity": "module:Utilities",
            "status": "pending",
            "strategy": "manifest",
        },
    ]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    # Core should match previous, Utilities should be new
    core_scope = next(s for s in reconciled["scopes"] if s["identity"] == "module:Core")
    util_scope = next(s for s in reconciled["scopes"] if s["identity"] == "module:Utilities")

    assert core_scope["reconciliation_action"] == "unchanged"
    assert util_scope["reconciliation_action"] == "new"

    # Only one scope should reference the previous Core module
    scopes_with_prev = [s for s in reconciled["scopes"] if s.get("reconciliation_action") == "unchanged"]
    assert len(scopes_with_prev) == 1


def test_content_hash_change_alone_not_rename():
    """A scope with differing content_hash between runs but same path and identity
    does not count as a rename.

    Verifies Slice 2.6 requirement #5.
    """
    # Previous plan
    prev_scopes = [{
        "slug": "gameplay",
        "path": "Source/Gameplay",
        "files": 30,
        "identity": "module:Gameplay",
        "status": "built",
        "strategy": "manifest",
        "content_hash": "hash_v1",
        "built_at": "2026-01-01T00:00:00Z",
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # New plan: same everything except content_hash
    new_scopes = [{
        "slug": "gameplay",
        "path": "Source/Gameplay",
        "files": 30,
        "identity": "module:Gameplay",
        "status": "pending",
        "strategy": "manifest",
        # No content_hash in new plan (will be computed after build)
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    scope = reconciled["scopes"][0]

    # Should be unchanged, not renamed
    assert scope["reconciliation_action"] == "unchanged"
    assert scope.get("previous_slugs", []) == []
    assert scope["slug"] == "gameplay"
    assert scope["path"] == "Source/Gameplay"

    # Summary
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 0
    assert summary["unchanged"] == 1


def test_renamed_module_preserves_previous_slugs_across_multiple_renames():
    """A module renamed twice accumulates both old slugs in previous_slugs.

    Additional coverage beyond Slice 2.6 requirements.
    """
    # First run
    run1_scopes = [{
        "slug": "combat-v1",
        "path": "Source/Combat",
        "files": 10,
        "identity": "module:Combat",
        "status": "built",
        "strategy": "manifest",
    }]
    run1_plan = create_plan_document(
        scopes=run1_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # Second run: module moved to Plugins
    run2_scopes = [{
        "slug": "combat-v2",
        "path": "Plugins/Combat/Source/Combat",
        "files": 10,
        "identity": "module:Combat",
        "status": "pending",
        "strategy": "manifest",
    }]
    run2_plan = create_plan_document(
        scopes=run2_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    reconciled2 = reconcile_plans(run2_plan, run1_plan)

    # Should have combat-v1 in previous_slugs
    scope2 = reconciled2["scopes"][0]
    assert "combat-v1" in scope2["previous_slugs"]
    assert len(scope2["previous_slugs"]) == 1

    # Third run: module moved again
    run3_scopes = [{
        "slug": "combat-v3",
        "path": "NewLocation/Combat/Source/Combat",
        "files": 10,
        "identity": "module:Combat",
        "status": "pending",
        "strategy": "manifest",
    }]
    run3_plan = create_plan_document(
        scopes=run3_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # Reconcile run3 against run2 (which already has previous_slugs)
    # First, update run2_plan to include reconciliation result
    run2_plan_updated = dict(run2_plan)
    run2_plan_updated["scopes"] = reconciled2["scopes"]

    reconciled3 = reconcile_plans(run3_plan, run2_plan_updated)

    scope3 = reconciled3["scopes"][0]

    # Should have both combat-v1 and combat-v2 in previous_slugs
    assert "combat-v1" in scope3["previous_slugs"]
    assert "combat-v2" in scope3["previous_slugs"]
    assert len(scope3["previous_slugs"]) == 2
    # Order: older slugs first
    assert scope3["previous_slugs"] == ["combat-v1", "combat-v2"]


def test_reconciliation_summary_counts_correct():
    """Reconciliation summary correctly counts renamed, new, deleted, and unchanged scopes.

    Additional coverage for summary metadata.
    """
    # Previous plan: 3 modules
    prev_scopes = [
        {
            "slug": "core",
            "path": "Source/Core",
            "files": 100,
            "identity": "module:Core",
            "status": "built",
            "strategy": "manifest",
        },
        {
            "slug": "renderer",
            "path": "Source/Renderer",
            "files": 50,
            "identity": "module:Renderer",
            "status": "built",
            "strategy": "manifest",
        },
        {
            "slug": "deprecated",
            "path": "Source/Deprecated",
            "files": 20,
            "identity": "module:Deprecated",
            "status": "built",
            "strategy": "manifest",
        },
    ]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # New plan: Core unchanged, Renderer moved, Deprecated deleted, Utilities added
    new_scopes = [
        {
            "slug": "core",
            "path": "Source/Core",
            "files": 100,
            "identity": "module:Core",
            "status": "pending",
            "strategy": "manifest",
        },
        {
            "slug": "engine-renderer",
            "path": "Engine/Source/Renderer",  # Moved
            "files": 50,
            "identity": "module:Renderer",
            "status": "pending",
            "strategy": "manifest",
        },
        {
            "slug": "utilities",
            "path": "Source/Utilities",  # New
            "files": 30,
            "identity": "module:Utilities",
            "status": "pending",
            "strategy": "manifest",
        },
    ]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    summary = reconciled["reconciliation_summary"]

    assert summary["unchanged"] == 1  # Core
    assert summary["renamed"] == 1     # Renderer
    assert summary["new"] == 1         # Utilities
    assert summary["deleted"] == 1     # Deprecated


def test_directory_based_scope_reconciliation():
    """Directory-based scopes (no manifest) also reconcile correctly by their dir: identity.

    Ensures reconciliation works for both manifest and directory strategies.
    """
    # Previous plan: directory-based scopes
    prev_scopes = [
        {
            "slug": "src-components",
            "path": "src/components",
            "files": 50,
            "identity": "dir:src/components",
            "status": "built",
            "strategy": "directory",
        },
    ]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # New plan: same directory unchanged
    new_scopes = [
        {
            "slug": "src-components",
            "path": "src/components",
            "files": 55,  # Files added
            "identity": "dir:src/components",
            "status": "pending",
            "strategy": "directory",
        },
    ]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    scope = reconciled["scopes"][0]

    # Should be unchanged
    assert scope["reconciliation_action"] == "unchanged"
    assert scope["identity"] == "dir:src/components"

    summary = reconciled["reconciliation_summary"]
    assert summary["unchanged"] == 1
    assert summary["renamed"] == 0
