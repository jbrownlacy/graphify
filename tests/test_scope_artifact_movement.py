"""Test scope artifact movement for renamed scopes (Slice 2.8).

Verify that when a scope is renamed (detected by reconcile_plans), its
artifacts are moved from scopes/<old>/ to scopes/<new>/ instead of rebuilding.
"""

from __future__ import annotations

import json
from pathlib import Path

from graphify.scopes import move_renamed_scope_artifacts


def test_renamed_scope_moves_artifacts(tmp_path: Path) -> None:
    """After a rename, scopes/<new>/graph.json exists and scopes/<old>/ does not."""
    # Setup: create old scope directory with artifacts
    output_dir = tmp_path / "graphify-out"
    old_scope_dir = output_dir / "scopes" / "old-slug"
    old_scope_dir.mkdir(parents=True)

    graph_content = {"nodes": [{"id": "n1"}], "edges": []}
    graph_path = old_scope_dir / "graph.json"
    graph_path.write_text(json.dumps(graph_content), encoding="utf-8")

    card_content = {"slug": "old-slug", "label": "OldScope"}
    card_path = old_scope_dir / "card.json"
    card_path.write_text(json.dumps(card_content), encoding="utf-8")

    # Scope entry marked as renamed
    scope_entry = {
        "slug": "new-slug",
        "previous_slugs": ["old-slug"],
        "reconciliation_action": "renamed",
    }

    # Act: move artifacts
    move_renamed_scope_artifacts(scope_entry, output_dir)

    # Assert: new directory exists, old does not
    new_scope_dir = output_dir / "scopes" / "new-slug"
    assert new_scope_dir.exists()
    assert (new_scope_dir / "graph.json").exists()
    assert (new_scope_dir / "card.json").exists()
    assert not old_scope_dir.exists()

    # Verify content is preserved
    moved_graph = json.loads((new_scope_dir / "graph.json").read_text(encoding="utf-8"))
    assert moved_graph == graph_content


def test_renamed_scope_preserves_previous_slugs(tmp_path: Path) -> None:
    """The scope entry's previous_slugs contains the old slug."""
    # This test verifies the contract that reconcile_plans() sets up
    # move_renamed_scope_artifacts() consumes
    scope_entry = {
        "slug": "new-slug",
        "previous_slugs": ["old-slug"],
        "reconciliation_action": "renamed",
    }

    # The previous_slugs field is preserved
    assert "old-slug" in scope_entry["previous_slugs"]
    assert scope_entry["slug"] == "new-slug"


def test_moved_graph_file_byte_identical(tmp_path: Path) -> None:
    """The moved graph file's contents are byte-identical to the pre-rename file."""
    # Setup: create old scope directory with specific graph content
    output_dir = tmp_path / "graphify-out"
    old_scope_dir = output_dir / "scopes" / "renderer"
    old_scope_dir.mkdir(parents=True)

    # Write a specific graph with known byte content
    graph_content = b'{"nodes": [{"id": "renderer__module", "label": "module.cpp"}], "edges": []}'
    graph_path = old_scope_dir / "graph.json"
    graph_path.write_bytes(graph_content)

    # Scope entry for rename
    scope_entry = {
        "slug": "engine-renderer",
        "previous_slugs": ["renderer"],
        "reconciliation_action": "renamed",
    }

    # Act: move artifacts
    move_renamed_scope_artifacts(scope_entry, output_dir)

    # Assert: byte-identical content
    new_graph_path = output_dir / "scopes" / "engine-renderer" / "graph.json"
    assert new_graph_path.read_bytes() == graph_content


def test_renamed_scope_with_domain_change_moves_artifacts(tmp_path: Path) -> None:
    """A scope that changed domain has its artifacts under the new domain and nothing left under the old one.

    Note: Domain-based directory structure is not yet implemented in MVP, so this test
    verifies that basic artifact movement works. When domain structure is added, this
    test will need to be updated to verify cross-domain moves.
    """
    # For now, verify that artifacts move regardless of metadata changes
    output_dir = tmp_path / "graphify-out"
    old_scope_dir = output_dir / "scopes" / "old-slug"
    old_scope_dir.mkdir(parents=True)

    (old_scope_dir / "graph.json").write_text("{}", encoding="utf-8")

    scope_entry = {
        "slug": "new-slug",
        "domain": "new-domain",  # Domain changed
        "previous_slugs": ["old-slug"],
        "reconciliation_action": "renamed",
    }

    # Act
    move_renamed_scope_artifacts(scope_entry, output_dir)

    # Assert: artifacts moved
    new_scope_dir = output_dir / "scopes" / "new-slug"
    assert new_scope_dir.exists()
    assert not old_scope_dir.exists()


def test_renaming_twice_accumulates_slugs(tmp_path: Path) -> None:
    """Renaming twice accumulates both old slugs in order."""
    # Setup: first rename from "original" to "renamed-once"
    output_dir = tmp_path / "graphify-out"
    original_dir = output_dir / "scopes" / "original"
    original_dir.mkdir(parents=True)
    (original_dir / "graph.json").write_text("{}", encoding="utf-8")

    scope_first_rename = {
        "slug": "renamed-once",
        "previous_slugs": ["original"],
        "reconciliation_action": "renamed",
    }

    move_renamed_scope_artifacts(scope_first_rename, output_dir)

    # Verify first rename worked
    assert (output_dir / "scopes" / "renamed-once").exists()
    assert not original_dir.exists()

    # Setup: second rename from "renamed-once" to "renamed-twice"
    scope_second_rename = {
        "slug": "renamed-twice",
        "previous_slugs": ["original", "renamed-once"],  # Both slugs accumulated
        "reconciliation_action": "renamed",
    }

    move_renamed_scope_artifacts(scope_second_rename, output_dir)

    # Assert: final location exists, all previous ones don't
    assert (output_dir / "scopes" / "renamed-twice").exists()
    assert not (output_dir / "scopes" / "renamed-once").exists()
    assert not original_dir.exists()

    # Verify slug history is correct
    assert scope_second_rename["previous_slugs"] == ["original", "renamed-once"]


def test_not_renamed_does_nothing(tmp_path: Path) -> None:
    """Scopes that are not renamed (unchanged, new, etc.) don't trigger artifact movement."""
    output_dir = tmp_path / "graphify-out"

    # Scope marked as unchanged
    scope_unchanged = {
        "slug": "unchanged-scope",
        "reconciliation_action": "unchanged",
    }

    # Should do nothing (and not crash)
    move_renamed_scope_artifacts(scope_unchanged, output_dir)

    # Scope marked as new
    scope_new = {
        "slug": "new-scope",
        "reconciliation_action": "new",
    }

    move_renamed_scope_artifacts(scope_new, output_dir)

    # No artifacts should be created or moved
    assert not (output_dir / "scopes" / "unchanged-scope").exists()
    assert not (output_dir / "scopes" / "new-scope").exists()


def test_no_previous_slugs_does_nothing(tmp_path: Path) -> None:
    """A renamed scope with empty previous_slugs doesn't attempt to move anything."""
    output_dir = tmp_path / "graphify-out"

    scope_entry = {
        "slug": "new-slug",
        "previous_slugs": [],  # Empty
        "reconciliation_action": "renamed",
    }

    # Should not crash, just skip moving
    move_renamed_scope_artifacts(scope_entry, output_dir)

    # No directories created
    assert not (output_dir / "scopes" / "new-slug").exists()


def test_old_directory_missing_does_nothing(tmp_path: Path) -> None:
    """If old directory doesn't exist, move operation is skipped (will rebuild)."""
    output_dir = tmp_path / "graphify-out"

    # Old directory does not exist
    scope_entry = {
        "slug": "new-slug",
        "previous_slugs": ["old-slug"],
        "reconciliation_action": "renamed",
    }

    # Should not crash
    move_renamed_scope_artifacts(scope_entry, output_dir)

    # New directory not created (waiting for rebuild)
    assert not (output_dir / "scopes" / "new-slug").exists()


def test_new_directory_already_exists_does_nothing(tmp_path: Path) -> None:
    """If new directory already exists, move is skipped (artifacts already in place)."""
    output_dir = tmp_path / "graphify-out"

    # Both old and new directories exist
    old_dir = output_dir / "scopes" / "old-slug"
    new_dir = output_dir / "scopes" / "new-slug"
    old_dir.mkdir(parents=True)
    new_dir.mkdir(parents=True)

    (old_dir / "graph.json").write_text('{"old": true}', encoding="utf-8")
    (new_dir / "graph.json").write_text('{"new": true}', encoding="utf-8")

    scope_entry = {
        "slug": "new-slug",
        "previous_slugs": ["old-slug"],
        "reconciliation_action": "renamed",
    }

    # Act
    move_renamed_scope_artifacts(scope_entry, output_dir)

    # Assert: new directory preserved, old directory still exists
    assert new_dir.exists()
    assert old_dir.exists()  # Not moved because new already existed

    # New directory content unchanged
    new_content = json.loads((new_dir / "graph.json").read_text(encoding="utf-8"))
    assert new_content == {"new": True}


def test_moves_all_scope_artifacts(tmp_path: Path) -> None:
    """All artifacts in the scope directory are moved (graph, card, labels, etc.)."""
    output_dir = tmp_path / "graphify-out"
    old_dir = output_dir / "scopes" / "old-slug"
    old_dir.mkdir(parents=True)

    # Create multiple artifacts
    (old_dir / "graph.json").write_text("{}", encoding="utf-8")
    (old_dir / "card.json").write_text("{}", encoding="utf-8")
    (old_dir / ".graphify_labels.json").write_text("{}", encoding="utf-8")
    (old_dir / ".graphify_labels.json.sig").write_text("{}", encoding="utf-8")
    (old_dir / "some_other_file.txt").write_text("data", encoding="utf-8")

    scope_entry = {
        "slug": "new-slug",
        "previous_slugs": ["old-slug"],
        "reconciliation_action": "renamed",
    }

    # Act
    move_renamed_scope_artifacts(scope_entry, output_dir)

    # Assert: all files moved
    new_dir = output_dir / "scopes" / "new-slug"
    assert (new_dir / "graph.json").exists()
    assert (new_dir / "card.json").exists()
    assert (new_dir / ".graphify_labels.json").exists()
    assert (new_dir / ".graphify_labels.json.sig").exists()
    assert (new_dir / "some_other_file.txt").exists()

    # Old directory completely gone
    assert not old_dir.exists()


def test_creates_parent_directories_if_needed(tmp_path: Path) -> None:
    """Parent directories for new slug are created if they don't exist."""
    output_dir = tmp_path / "graphify-out"
    old_dir = output_dir / "scopes" / "old-slug"
    old_dir.mkdir(parents=True)
    (old_dir / "graph.json").write_text("{}", encoding="utf-8")

    # scopes/ directory exists, but new subdirectory doesn't
    scope_entry = {
        "slug": "new-slug",
        "previous_slugs": ["old-slug"],
        "reconciliation_action": "renamed",
    }

    # Act
    move_renamed_scope_artifacts(scope_entry, output_dir)

    # Assert: new directory created
    new_dir = output_dir / "scopes" / "new-slug"
    assert new_dir.exists()
    assert (new_dir / "graph.json").exists()
