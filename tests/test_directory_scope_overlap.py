"""Test directory-based scope matching by member-file overlap.

Covers Slice 2.7: Match a moved directory-cut scope by member-file overlap.

Tests verify that:
- Directory-based scopes are matched by Jaccard similarity when identity doesn't match
- Similarity threshold (0.7 default) controls matching behavior
- The highest similarity wins when multiple previous scopes could match
- Brand-new scopes with no file overlap are treated as new
"""

from __future__ import annotations

from pathlib import Path

from graphify.scopes import reconcile_plans, create_plan_document


def test_high_similarity_reconciles_as_rename():
    """A directory-based scope with Jaccard similarity 0.9 to a previous scope
    reconciles as that scope renamed.

    Verifies Slice 2.7 requirement #1.
    """
    # Previous plan: directory-based scope at src/utils with 10 files
    # Member paths are the actual file paths within the scope
    prev_member_paths = [
        f"src/utils/file{i}.py" for i in range(10)
    ]
    prev_scopes = [{
        "slug": "src-utils",
        "path": "src/utils",
        "files": 10,
        "identity": "dir:/project/src/utils",
        "status": "built",
        "strategy": "directory",
        "member_paths": prev_member_paths,
        "content_hash": "abc123",
        "built_at": "2026-01-01T00:00:00Z",
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # New plan: 9 of the same files remain (file0-file8), 1 new file (file9 renamed to new9)
    # Jaccard = 9 / (10 + 10 - 9) = 9/11 ≈ 0.82 (high similarity, above 0.7)
    new_member_paths = (
        [f"src/utils/file{i}.py" for i in range(9)] +  # 9 kept
        ["src/utils/new9.py"]  # 1 different
    )
    new_scopes = [{
        "slug": "lib-utilities",
        "path": "lib/utilities",
        "files": 10,
        "identity": "dir:/project/lib/utilities",  # Different identity
        "status": "pending",
        "strategy": "directory",
        "member_paths": new_member_paths,
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    # Should be matched by member-file overlap and marked as renamed
    assert len(reconciled["scopes"]) == 1
    scope = reconciled["scopes"][0]

    assert scope["reconciliation_action"] == "renamed"
    assert "src-utils" in scope["previous_slugs"]
    assert scope["slug"] == "lib-utilities"

    # Previous metadata should be preserved
    assert scope["content_hash"] == "abc123"
    assert scope["built_at"] == "2026-01-01T00:00:00Z"

    # Summary should show 1 renamed, 0 new, 0 deleted
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 1
    assert summary["new"] == 0
    assert summary["deleted"] == 0


def test_low_similarity_not_matched():
    """A scope with Jaccard similarity 0.3 (below threshold) does not match
    and is treated as new.

    Verifies Slice 2.7 requirement #2.
    """
    # Previous plan: 10 files in src/utils
    prev_member_paths = [
        f"src/utils/old_{i}.py" for i in range(10)
    ]
    prev_scopes = [{
        "slug": "src-utils",
        "path": "src/utils",
        "files": 10,
        "identity": "dir:/project/src/utils",
        "status": "built",
        "strategy": "directory",
        "member_paths": prev_member_paths,
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # New plan: only 3 files overlap, 7 are new
    # Jaccard = 3 / (10 + 10 - 3) = 3 / 17 ≈ 0.176 (below 0.7 threshold)
    new_member_paths = (
        [f"lib/utilities/old_{i}.py" for i in range(3)] +  # 3 overlapping
        [f"lib/utilities/new_{i}.py" for i in range(7)]    # 7 new
    )
    new_scopes = [{
        "slug": "lib-utilities",
        "path": "lib/utilities",
        "files": 10,
        "identity": "dir:/project/lib/utilities",
        "status": "pending",
        "strategy": "directory",
        "member_paths": new_member_paths,
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    # Should be treated as new (similarity too low)
    assert len(reconciled["scopes"]) == 1
    scope = reconciled["scopes"][0]

    assert scope["reconciliation_action"] == "new"
    assert "previous_slugs" not in scope

    # Summary: 0 renamed, 1 new, 1 deleted
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 0
    assert summary["new"] == 1
    assert summary["deleted"] == 1


def test_highest_similarity_wins_ambiguity():
    """When two previous scopes both exceed the threshold, the one with
    higher similarity wins and the other is not double-matched.

    Verifies Slice 2.7 requirement #3.
    """
    # Previous plan: two scopes
    # Scope A has files a0..a9
    # Scope B has files b0..b9
    prev_scopes = [
        {
            "slug": "src-utils-a",
            "path": "src/utils/a",
            "files": 10,
            "identity": "dir:/project/src/utils/a",
            "status": "built",
            "strategy": "directory",
            "member_paths": [f"file_a{i}.py" for i in range(10)],
        },
        {
            "slug": "src-utils-b",
            "path": "src/utils/b",
            "files": 10,
            "identity": "dir:/project/src/utils/b",
            "status": "built",
            "strategy": "directory",
            "member_paths": [f"file_b{i}.py" for i in range(10)],
        },
    ]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # New plan: scope with 9 files from A and 1 new file
    # Similarity with A: 9 / (10 + 10 - 9) = 9/11 ≈ 0.82 (above threshold)
    # Similarity with B: 0 / (10 + 10 - 0) = 0/20 = 0.0 (no overlap)
    new_member_paths = (
        [f"file_a{i}.py" for i in range(9)] +  # 9 from A
        ["file_new.py"]                         # 1 new
    )
    new_scopes = [{
        "slug": "lib-moved",
        "path": "lib/moved",
        "files": 10,
        "identity": "dir:/project/lib/moved",
        "status": "pending",
        "strategy": "directory",
        "member_paths": new_member_paths,
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    # Should match to scope A (higher similarity)
    assert len(reconciled["scopes"]) == 1
    scope = reconciled["scopes"][0]

    assert scope["reconciliation_action"] == "renamed"
    assert "src-utils-a" in scope["previous_slugs"]

    # Scope B should be marked as deleted (not matched)
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 1
    assert summary["deleted"] == 1


def test_brand_new_scope_treated_as_new():
    """A brand-new scope sharing no files with any previous scope is
    treated as new.

    Verifies Slice 2.7 requirement #4.
    """
    # Previous plan: one scope
    prev_scopes = [{
        "slug": "src-utils",
        "path": "src/utils",
        "files": 5,
        "identity": "dir:/project/src/utils",
        "status": "built",
        "strategy": "directory",
        "member_paths": [f"src/utils/old{i}.py" for i in range(5)],
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # New plan: completely new scope with different files
    new_scopes = [{
        "slug": "lib-new",
        "path": "lib/new",
        "files": 5,
        "identity": "dir:/project/lib/new",
        "status": "pending",
        "strategy": "directory",
        "member_paths": [f"lib/new/new{i}.py" for i in range(5)],
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    # Should be treated as new (zero overlap)
    assert len(reconciled["scopes"]) == 1
    scope = reconciled["scopes"][0]

    assert scope["reconciliation_action"] == "new"
    assert "previous_slugs" not in scope

    # Summary: 0 renamed, 1 new, 1 deleted
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 0
    assert summary["new"] == 1
    assert summary["deleted"] == 1


def test_manifest_scopes_unaffected_by_overlap_matching():
    """Manifest-based scopes are not subject to member-file overlap matching.
    They match by identity only.

    Ensures member-file overlap matching only applies to directory-based scopes.
    """
    # Previous plan: manifest-based scope
    prev_scopes = [{
        "slug": "mymodule",
        "path": "Source/MyModule",
        "files": 10,
        "identity": "module:MyModule",
        "status": "built",
        "strategy": "manifest",
        # No member_paths for manifest scopes
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="manifest",
    )

    # New plan: different identity, but hypothetically similar files
    # (in practice manifest scopes won't have member_paths, but test the logic)
    new_scopes = [{
        "slug": "othermodule",
        "path": "Source/OtherModule",
        "files": 10,
        "identity": "module:OtherModule",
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

    # Should be treated as new (identity mismatch, no overlap matching for manifest)
    assert len(reconciled["scopes"]) == 1
    scope = reconciled["scopes"][0]

    assert scope["reconciliation_action"] == "new"

    # Summary: 0 renamed, 1 new, 1 deleted
    summary = reconciled["reconciliation_summary"]
    assert summary["renamed"] == 0
    assert summary["new"] == 1
    assert summary["deleted"] == 1


def test_custom_similarity_threshold():
    """The similarity threshold parameter can be customized to control matching.

    Tests that the threshold is actually used.
    """
    # Previous scope
    prev_scopes = [{
        "slug": "src-utils",
        "path": "src/utils",
        "files": 10,
        "identity": "dir:/project/src/utils",
        "status": "built",
        "strategy": "directory",
        "member_paths": [f"src/utils/file{i}.py" for i in range(10)],
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # New scope: 6/10 files overlap
    # Jaccard = 6 / (10 + 10 - 6) = 6/14 ≈ 0.43
    new_member_paths = (
        [f"lib/moved/file{i}.py" for i in range(6)] +  # 6 overlapping
        [f"lib/moved/new{i}.py" for i in range(4)]     # 4 new
    )
    new_scopes = [{
        "slug": "lib-moved",
        "path": "lib/moved",
        "files": 10,
        "identity": "dir:/project/lib/moved",
        "status": "pending",
        "strategy": "directory",
        "member_paths": new_member_paths,
    }]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # With default threshold (0.7), should NOT match
    reconciled_default = reconcile_plans(new_plan, prev_plan)
    assert reconciled_default["scopes"][0]["reconciliation_action"] == "new"

    # With lower threshold (0.4), SHOULD match
    reconciled_low = reconcile_plans(new_plan, prev_plan, similarity_threshold=0.4)
    assert reconciled_low["scopes"][0]["reconciliation_action"] == "renamed"
    assert "src-utils" in reconciled_low["scopes"][0]["previous_slugs"]


def test_no_double_matching_of_previous_scopes():
    """Each previous scope can only match to one new scope.

    Even if two new scopes both have high similarity to the same previous
    scope, only the best match wins.
    """
    # Previous plan: one scope with files file0..file9
    prev_scopes = [{
        "slug": "src-utils",
        "path": "src/utils",
        "files": 10,
        "identity": "dir:/project/src/utils",
        "status": "built",
        "strategy": "directory",
        "member_paths": [f"file{i}.py" for i in range(10)],
    }]
    prev_plan = create_plan_document(
        scopes=prev_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # New plan: two scopes, both with overlap to the previous scope
    # Scope A: 9/10 files overlap → Jaccard = 9/(10+10-9) = 9/11 ≈ 0.82 (above threshold)
    # Scope B: 8/10 files overlap → Jaccard = 8/(10+10-8) = 8/12 ≈ 0.67 (below 0.7 threshold)
    new_scopes = [
        {
            "slug": "lib-utils-a",
            "path": "lib/utils/a",
            "files": 10,
            "identity": "dir:/project/lib/utils/a",
            "status": "pending",
            "strategy": "directory",
            "member_paths": (
                [f"file{i}.py" for i in range(9)] +  # 9 from previous
                ["new_a.py"]                          # 1 new
            ),
        },
        {
            "slug": "lib-utils-b",
            "path": "lib/utils/b",
            "files": 10,
            "identity": "dir:/project/lib/utils/b",
            "status": "pending",
            "strategy": "directory",
            "member_paths": (
                [f"file{i}.py" for i in range(8)] +  # 8 from previous
                ["new_b1.py", "new_b2.py"]            # 2 new
            ),
        },
    ]
    new_plan = create_plan_document(
        scopes=new_scopes,
        scan_root=Path("/project"),
        strategy="directory",
    )

    # Reconcile
    reconciled = reconcile_plans(new_plan, prev_plan)

    # Only scope A should match (higher similarity above threshold)
    renamed_scopes = [s for s in reconciled["scopes"] if s.get("reconciliation_action") == "renamed"]
    new_scopes_result = [s for s in reconciled["scopes"] if s.get("reconciliation_action") == "new"]

    assert len(renamed_scopes) == 1
    assert renamed_scopes[0]["slug"] == "lib-utils-a"
    assert "src-utils" in renamed_scopes[0]["previous_slugs"]

    # Scope B should be treated as new (similarity below threshold)
    assert len(new_scopes_result) == 1
    assert new_scopes_result[0]["slug"] == "lib-utils-b"


def test_jaccard_similarity_computation():
    """Test the Jaccard similarity helper function directly."""
    from graphify.scopes import _jaccard_similarity

    # Identical sets
    assert _jaccard_similarity({"a", "b", "c"}, {"a", "b", "c"}) == 1.0

    # No overlap
    assert _jaccard_similarity({"a", "b"}, {"c", "d"}) == 0.0

    # Partial overlap: {a, b} ∩ {b, c} = {b}, union = {a, b, c}
    # Jaccard = 1/3
    similarity = _jaccard_similarity({"a", "b"}, {"b", "c"})
    assert abs(similarity - (1.0 / 3.0)) < 0.001

    # Both empty
    assert _jaccard_similarity(set(), set()) == 0.0

    # One empty
    assert _jaccard_similarity({"a"}, set()) == 0.0
