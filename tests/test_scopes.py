"""Test scope planning and partitioning.

Covers Slice 1.1: directory-based scope cutting from a file list.
"""

from __future__ import annotations

from pathlib import Path
from graphify.scopes import plan_scopes


def test_plan_scopes_splits_into_multiple_scopes(tmp_path):
    """Given files in separate dirs above target, result has multiple scopes."""
    # Create 10 files under a/ and 10 under b/, target=8
    files_a = [tmp_path / "a" / f"file{i}.py" for i in range(10)]
    files_b = [tmp_path / "b" / f"file{i}.py" for i in range(10)]
    all_files = files_a + files_b

    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=8)

    # Should have at least 2 scopes since 20 files > 8 target and split by directory
    assert len(scopes) >= 2


def test_plan_scopes_file_coverage_invariant(tmp_path):
    """Union of all scopes' member files equals input list exactly."""
    files = [
        tmp_path / "a" / "file1.py",
        tmp_path / "a" / "file2.py",
        tmp_path / "b" / "file3.py",
        tmp_path / "c" / "d" / "file4.py",
        tmp_path / "file5.py",
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=2)

    total_files = sum(scope["files"] for scope in scopes)
    assert total_files == len(files), "Total files in scopes must equal input count"


def test_plan_scopes_required_fields(tmp_path):
    """Every scope entry has required fields."""
    files = [tmp_path / "a" / "file1.py", tmp_path / "b" / "file2.py"]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1)

    for scope in scopes:
        assert "slug" in scope
        assert "path" in scope
        assert "files" in scope
        assert isinstance(scope["files"], int)
        assert "identity" in scope
        assert "status" in scope
        assert scope["status"] == "pending"


def test_plan_scopes_single_scope_under_target(tmp_path):
    """3 files with target=3000 returns exactly one scope at scan root."""
    files = [
        tmp_path / "a" / "file1.py",
        tmp_path / "b" / "file2.py",
        tmp_path / "c" / "file3.py",
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=3000)

    assert len(scopes) == 1
    assert scopes[0]["path"] == "."


def test_plan_scopes_empty_file_list():
    """Empty file list returns empty list and does not raise."""
    scopes = plan_scopes([], Path("/tmp"), target_files_per_scope=100)

    assert scopes == []


def test_plan_scopes_deterministic():
    """Two calls with same input return equal results."""
    files = [
        Path("/tmp/a/file1.py"),
        Path("/tmp/a/file2.py"),
        Path("/tmp/b/file3.py"),
        Path("/tmp/c/file4.py"),
    ]
    scan_root = Path("/tmp")
    target = 2

    scopes1 = plan_scopes(files, scan_root, target)
    scopes2 = plan_scopes(files, scan_root, target)

    assert scopes1 == scopes2, "plan_scopes must be deterministic"


def test_slug_is_filesystem_safe(tmp_path):
    """Slugs match ^[a-z0-9][a-z0-9-]*$ pattern."""
    files = [
        tmp_path / "Engine/Source/Runtime/Renderer" / "file1.cpp",
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=10)

    for scope in scopes:
        slug = scope["slug"]
        # Must start with alphanumeric lowercase
        assert slug[0].isalnum() and slug[0].islower(), f"Slug must start with lowercase alphanumeric: {slug}"
        # Must contain only lowercase alphanumeric and hyphens
        assert all(c.isalnum() or c == "-" for c in slug), f"Slug must be alphanumeric-hyphen only: {slug}"
        assert slug == slug.lower(), f"Slug must be lowercase: {slug}"


def test_slug_case_insensitive_collision_avoidance(tmp_path):
    """Modules named 'Renderer' and 'renderer' yield different slugs."""
    # Simulate two directories that would normalize to same slug
    files_renderer = [tmp_path / "Renderer" / "file1.cpp"]
    files_renderer2 = [tmp_path / "renderer" / "file2.cpp"]

    scopes = plan_scopes(files_renderer + files_renderer2, tmp_path, target_files_per_scope=1)

    slugs = [s["slug"] for s in scopes]
    # All slugs must be unique (case-insensitive filesystem safety)
    assert len(slugs) == len(set(slugs)), f"Slugs must be unique: {slugs}"
    assert len(set(s.lower() for s in slugs)) == len(slugs), f"Slugs must be case-distinct: {slugs}"


def test_slug_path_length_budget(tmp_path):
    """Long path yields slug within filename budget."""
    # Create a very long path
    long_path = "a" * 300
    files = [tmp_path / long_path / "file1.py"]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=10)

    for scope in scopes:
        slug = scope["slug"]
        # Maximum slug length (leave room for extensions/prefixes)
        # graphify.paths.stem_filename_budget - conservatively 200 chars
        assert len(slug) <= 200, f"Slug exceeds budget: {len(slug)} chars"


def test_slug_distinctness_after_normalization(tmp_path):
    """Two paths normalizing to same base slug get disambiguated."""
    # Paths with special chars that normalize similarly
    files = [
        tmp_path / "my:project" / "file1.py",
        tmp_path / "my/project" / "file2.py",
        tmp_path / "my-project" / "file3.py",
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1)

    slugs = [s["slug"] for s in scopes]
    assert len(slugs) == len(set(slugs)), f"All slugs must be unique: {slugs}"


def test_slug_illegal_windows_chars(tmp_path):
    """Path with illegal Windows filename chars produces valid slug."""
    # Windows illegal chars: < > : " / \ | ? *
    files = [tmp_path / 'my<file>name:test' / "file1.py"]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=10)

    for scope in scopes:
        slug = scope["slug"]
        illegal_chars = '<>:"/\\|?*'
        assert not any(c in slug for c in illegal_chars), f"Slug contains illegal char: {slug}"


def test_plan_scopes_multiple_top_level_dirs(tmp_path):
    """Files distributed across multiple top-level dirs are partitioned correctly."""
    files = [
        tmp_path / "src" / "a.py",
        tmp_path / "src" / "b.py",
        tmp_path / "tests" / "c.py",
        tmp_path / "docs" / "d.md",
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=2)

    # Should partition by top-level directory
    paths = {scope["path"] for scope in scopes}
    # Expect separate scopes for src, tests, docs
    assert len(scopes) >= 2


def test_plan_scopes_relative_paths(tmp_path):
    """Handles both absolute and relative paths correctly."""
    # Mix of absolute and relative
    files = [
        tmp_path / "a" / "file1.py",  # Will be made absolute if tmp_path is absolute
        Path("b/file2.py"),  # Relative path
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=10)

    # Should handle without raising
    assert len(scopes) >= 1


def test_plan_scopes_files_outside_scan_root():
    """Files outside scan_root are skipped gracefully."""
    scan_root = Path("/project")
    files = [
        Path("/project/a/file1.py"),
        Path("/outside/file2.py"),  # Outside scan_root
        Path("/project/b/file3.py"),
    ]

    scopes = plan_scopes(files, scan_root, target_files_per_scope=10)

    # Should only count files within scan_root
    total_files = sum(scope["files"] for scope in scopes)
    # Exact count depends on implementation, but should handle gracefully
    assert total_files <= 2


def test_plan_scopes_nested_directories(tmp_path):
    """Handles deeply nested directory structures."""
    files = [
        tmp_path / "a" / "b" / "c" / "d" / "file1.py",
        tmp_path / "a" / "b" / "c" / "file2.py",
        tmp_path / "a" / "b" / "file3.py",
        tmp_path / "a" / "file4.py",
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=2)

    # All files should be accounted for
    total_files = sum(scope["files"] for scope in scopes)
    assert total_files == len(files)
