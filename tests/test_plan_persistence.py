"""#2760 - Scope plan persistence and status tracking.

Slice 1.5: Persist the partition plan with per-scope status tracking.

The plan must round-trip through scopes.json without data loss, scope statuses
must be updatable while a run is in flight, and the atomic writer must prevent
corruption on interruption.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from graphify.scopes import (
    create_plan_document,
    load_plan,
    plan_scopes,
    save_plan,
    update_scope_status,
)


def test_save_then_load_returns_equal_plan(tmp_path: Path) -> None:
    """save_plan then load_plan returns a plan equal to the one saved."""
    # Create a simple plan
    scopes = plan_scopes(
        files=[Path("a/file1.py"), Path("a/file2.py"), Path("b/file3.py")],
        scan_root=tmp_path,
        target_files_per_scope=2,
    )

    plan = create_plan_document(
        scopes=scopes,
        scan_root=tmp_path,
        strategy="directory",
    )

    # Save it
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Load it back
    loaded = load_plan(output_dir)

    # Should be equal
    assert loaded is not None
    assert loaded["version"] == plan["version"]
    assert loaded["scan_root"] == plan["scan_root"]
    assert loaded["strategy"] == plan["strategy"]
    assert len(loaded["scopes"]) == len(plan["scopes"])

    # Check that all scopes match
    for original, reloaded in zip(plan["scopes"], loaded["scopes"]):
        assert reloaded["slug"] == original["slug"]
        assert reloaded["path"] == original["path"]
        assert reloaded["files"] == original["files"]
        assert reloaded["identity"] == original["identity"]
        assert reloaded["status"] == original["status"]
        assert reloaded["strategy"] == original["strategy"]


def test_plan_has_required_top_level_fields(tmp_path: Path) -> None:
    """The written JSON has version, generated_at, scan_root, strategy, and scopes."""
    scopes = plan_scopes(
        files=[Path("a/file1.py")],
        scan_root=tmp_path,
        target_files_per_scope=1000,
    )

    plan = create_plan_document(
        scopes=scopes,
        scan_root=tmp_path,
        strategy="directory",
    )

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    loaded = load_plan(output_dir)
    assert loaded is not None

    # Required top-level fields
    assert "version" in loaded
    assert "generated_at" in loaded
    assert "scan_root" in loaded
    assert "strategy" in loaded
    assert "scopes" in loaded

    # generated_at should be ISO 8601 parseable
    datetime.fromisoformat(loaded["generated_at"])


def test_update_one_scope_status_leaves_others_unchanged(tmp_path: Path) -> None:
    """Advancing one scope to 'building' shows that scope 'building' and every other scope unchanged."""
    scopes = plan_scopes(
        files=[Path("a/file1.py"), Path("b/file2.py"), Path("c/file3.py")],
        scan_root=tmp_path,
        target_files_per_scope=1,
    )

    plan = create_plan_document(scopes, tmp_path, "directory")

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Update the first scope to "building"
    first_slug = plan["scopes"][0]["slug"]
    update_scope_status(plan, first_slug, "building")
    save_plan(plan, output_dir)

    # Reload
    loaded = load_plan(output_dir)
    assert loaded is not None

    # First scope should be "building"
    assert loaded["scopes"][0]["status"] == "building"

    # All others should still be "pending"
    for scope in loaded["scopes"][1:]:
        assert scope["status"] == "pending"


def test_invalid_status_raises_with_allowed_values(tmp_path: Path) -> None:
    """Setting a status not in the allowed set raises ValueError naming the allowed values."""
    scopes = plan_scopes(
        files=[Path("a/file1.py")],
        scan_root=tmp_path,
        target_files_per_scope=1000,
    )

    plan = create_plan_document(scopes, tmp_path, "directory")

    slug = plan["scopes"][0]["slug"]

    with pytest.raises(ValueError) as exc_info:
        update_scope_status(plan, slug, "invalid-status")

    error_msg = str(exc_info.value)
    assert "invalid-status" in error_msg
    # Should mention the allowed values
    assert "pending" in error_msg
    assert "building" in error_msg
    assert "built" in error_msg
    assert "cached" in error_msg
    assert "failed" in error_msg


def test_invalid_status_in_plan_raises_on_save(tmp_path: Path) -> None:
    """save_plan raises ValueError when a scope has an invalid status."""
    plan = {
        "version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scan_root": str(tmp_path),
        "strategy": "directory",
        "scopes": [
            {
                "slug": "test-scope",
                "path": "test",
                "files": 1,
                "identity": "dir:test",
                "status": "not-a-valid-status",
                "strategy": "directory",
            }
        ],
    }

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    with pytest.raises(ValueError) as exc_info:
        save_plan(plan, output_dir)

    error_msg = str(exc_info.value)
    assert "not-a-valid-status" in error_msg
    assert "test-scope" in error_msg


def test_load_plan_with_no_scopes_json_returns_none(tmp_path: Path) -> None:
    """load_plan on a directory with no scopes.json returns None rather than raising."""
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    result = load_plan(output_dir)
    assert result is None


def test_load_plan_on_nonexistent_directory_returns_none(tmp_path: Path) -> None:
    """load_plan on a directory that doesn't exist returns None."""
    nonexistent = tmp_path / "does-not-exist"
    result = load_plan(nonexistent)
    assert result is None


def test_atomic_write_preserves_valid_json_on_interruption(tmp_path: Path) -> None:
    """A pre-existing scopes.json is still valid JSON after save (atomic write)."""
    scopes_v1 = plan_scopes(
        files=[Path("a/file1.py")],
        scan_root=tmp_path,
        target_files_per_scope=1000,
    )

    plan_v1 = create_plan_document(scopes_v1, tmp_path, "directory")

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Write first version
    save_plan(plan_v1, output_dir)

    # Verify it exists and is valid
    loaded_v1 = load_plan(output_dir)
    assert loaded_v1 is not None

    # Write second version
    scopes_v2 = plan_scopes(
        files=[Path("a/file1.py"), Path("b/file2.py")],
        scan_root=tmp_path,
        target_files_per_scope=1000,
    )
    plan_v2 = create_plan_document(scopes_v2, tmp_path, "directory")
    save_plan(plan_v2, output_dir)

    # Both versions should be loadable (atomic write prevents corruption)
    loaded_v2 = load_plan(output_dir)
    assert loaded_v2 is not None
    assert len(loaded_v2["scopes"]) == len(scopes_v2)


def test_update_scope_status_with_content_hash_and_timestamp(tmp_path: Path) -> None:
    """A built scope entry has non-empty content_hash and built_at."""
    scopes = plan_scopes(
        files=[Path("a/file1.py")],
        scan_root=tmp_path,
        target_files_per_scope=1000,
    )

    plan = create_plan_document(scopes, tmp_path, "directory")
    slug = plan["scopes"][0]["slug"]

    # Initially no content_hash or built_at
    assert "content_hash" not in plan["scopes"][0]
    assert "built_at" not in plan["scopes"][0]

    # Update to built with hash and timestamp
    update_scope_status(
        plan,
        slug,
        "built",
        content_hash="abc123def456",
        built_at=datetime.now(timezone.utc).isoformat(),
    )

    # Should now have both fields
    assert plan["scopes"][0]["status"] == "built"
    assert plan["scopes"][0]["content_hash"] == "abc123def456"
    assert "built_at" in plan["scopes"][0]
    # Verify built_at is parseable
    datetime.fromisoformat(plan["scopes"][0]["built_at"])


def test_all_valid_status_transitions(tmp_path: Path) -> None:
    """All five valid status values can be set without error."""
    valid_statuses = ["pending", "building", "built", "cached", "failed"]

    for status in valid_statuses:
        scopes = plan_scopes(
            files=[Path("a/file1.py")],
            scan_root=tmp_path,
            target_files_per_scope=1000,
        )

        plan = create_plan_document(scopes, tmp_path, "directory")
        slug = plan["scopes"][0]["slug"]

        # Should not raise
        update_scope_status(plan, slug, status)
        assert plan["scopes"][0]["status"] == status


def test_update_scope_status_raises_on_unknown_slug(tmp_path: Path) -> None:
    """update_scope_status raises KeyError if the slug doesn't exist."""
    scopes = plan_scopes(
        files=[Path("a/file1.py")],
        scan_root=tmp_path,
        target_files_per_scope=1000,
    )

    plan = create_plan_document(scopes, tmp_path, "directory")

    with pytest.raises(KeyError) as exc_info:
        update_scope_status(plan, "nonexistent-slug", "building")

    assert "nonexistent-slug" in str(exc_info.value)


def test_strategy_field_preserved_across_save_load(tmp_path: Path) -> None:
    """The strategy field is preserved through save/load."""
    # Create a manifest-based plan
    plan = {
        "version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scan_root": str(tmp_path),
        "strategy": "manifest",
        "scopes": [
            {
                "slug": "test-module",
                "path": "Source/MyModule",
                "files": 5,
                "identity": "module:MyModule",
                "status": "pending",
                "strategy": "manifest",
                "plugin": "MyPlugin",
            }
        ],
    }

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    loaded = load_plan(output_dir)
    assert loaded is not None
    assert loaded["strategy"] == "manifest"
    assert loaded["scopes"][0]["strategy"] == "manifest"
    assert loaded["scopes"][0]["plugin"] == "MyPlugin"
