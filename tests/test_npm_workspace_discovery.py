"""Test npm workspace discovery as scopes.

Slice 3.12: Discover npm workspace members as scopes.

Verifies that a repo with a root package.json declaring workspaces is
partitioned along those workspace members, with identity derived from the
package's declared name (not its directory).
"""

from __future__ import annotations

import json
from pathlib import Path

from graphify.scopes import plan_scopes


def test_npm_workspace_produces_manifest_scopes(tmp_path: Path) -> None:
    """A root package.json with workspaces produces exactly 2 manifest scopes."""
    # Create root package.json with workspaces declaration
    root_pkg = {
        "name": "my-monorepo",
        "workspaces": ["packages/*"]
    }
    (tmp_path / "package.json").write_text(json.dumps(root_pkg), encoding="utf-8")

    # Create two workspace members
    pkg_a_dir = tmp_path / "packages" / "pkg-a"
    pkg_a_dir.mkdir(parents=True)
    pkg_a = {"name": "@monorepo/pkg-a"}
    (pkg_a_dir / "package.json").write_text(json.dumps(pkg_a), encoding="utf-8")
    (pkg_a_dir / "index.js").write_text("console.log('a')", encoding="utf-8")

    pkg_b_dir = tmp_path / "packages" / "pkg-b"
    pkg_b_dir.mkdir(parents=True)
    pkg_b = {"name": "@monorepo/pkg-b"}
    (pkg_b_dir / "package.json").write_text(json.dumps(pkg_b), encoding="utf-8")
    (pkg_b_dir / "index.ts").write_text("console.log('b')", encoding="utf-8")

    # Gather files
    files = [
        Path("package.json"),
        Path("packages/pkg-a/package.json"),
        Path("packages/pkg-a/index.js"),
        Path("packages/pkg-b/package.json"),
        Path("packages/pkg-b/index.ts"),
    ]

    # Plan scopes
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce exactly 2 manifest scopes (one per workspace member)
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 2, f"Expected 2 manifest scopes, got {len(manifest_scopes)}"

    # Verify scope slugs and identities
    slugs = {s["slug"] for s in manifest_scopes}
    assert "packages-pkg-a" in slugs
    assert "packages-pkg-b" in slugs


def test_npm_workspace_identity_from_package_name(tmp_path: Path) -> None:
    """Identity comes from the package's declared name, not its directory."""
    # Create root package.json
    root_pkg = {"name": "root", "workspaces": ["packages/*"]}
    (tmp_path / "package.json").write_text(json.dumps(root_pkg), encoding="utf-8")

    # Create workspace member with name different from directory
    pkg_dir = tmp_path / "packages" / "my-package-dir"
    pkg_dir.mkdir(parents=True)
    pkg = {"name": "@scope/different-name"}
    (pkg_dir / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    (pkg_dir / "index.js").write_text("", encoding="utf-8")

    files = [
        Path("package.json"),
        Path("packages/my-package-dir/package.json"),
        Path("packages/my-package-dir/index.js"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Find the manifest scope
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 1

    scope = manifest_scopes[0]
    # Identity should be based on package name, not directory
    assert scope["identity"] == "module:@scope/different-name"


def test_npm_workspace_files_outside_members_get_scope(tmp_path: Path) -> None:
    """Files outside every workspace member still get a scope — total coverage holds."""
    # Create root package.json
    root_pkg = {"name": "root", "workspaces": ["packages/*"]}
    (tmp_path / "package.json").write_text(json.dumps(root_pkg), encoding="utf-8")

    # Create one workspace member
    pkg_dir = tmp_path / "packages" / "pkg"
    pkg_dir.mkdir(parents=True)
    pkg = {"name": "pkg"}
    (pkg_dir / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    (pkg_dir / "index.js").write_text("", encoding="utf-8")

    # Create files outside the workspace
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "build.sh").write_text("#!/bin/bash", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Readme", encoding="utf-8")

    files = [
        Path("package.json"),
        Path("packages/pkg/package.json"),
        Path("packages/pkg/index.js"),
        Path("scripts/build.sh"),
        Path("README.md"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should have at least 2 scopes: 1 manifest (pkg) + 1+ directory (unassigned files)
    assert len(scopes) >= 2

    # Check that all files are covered
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files), f"Expected {len(files)} total files, got {total_files}"


def test_npm_workspace_malformed_package_json_falls_back(tmp_path: Path) -> None:
    """A malformed package.json falls back to directory cut without raising."""
    # Create malformed package.json (invalid JSON)
    (tmp_path / "package.json").write_text("{malformed json", encoding="utf-8")

    # Create some files
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.js").write_text("", encoding="utf-8")

    files = [
        Path("package.json"),
        Path("src/main.js"),
    ]

    # Should fall back to directory partitioning without raising
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce directory-based scopes, not manifest scopes
    assert len(scopes) >= 1
    # All scopes should be directory-based (no manifest scopes from malformed JSON)
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 0


def test_npm_workspace_with_packages_object_syntax(tmp_path: Path) -> None:
    """workspaces can be an object with 'packages' key."""
    # Create root package.json with object-style workspaces
    root_pkg = {
        "name": "my-monorepo",
        "workspaces": {
            "packages": ["libs/*", "apps/*"]
        }
    }
    (tmp_path / "package.json").write_text(json.dumps(root_pkg), encoding="utf-8")

    # Create workspace members in different directories
    lib_dir = tmp_path / "libs" / "lib1"
    lib_dir.mkdir(parents=True)
    lib = {"name": "lib1"}
    (lib_dir / "package.json").write_text(json.dumps(lib), encoding="utf-8")
    (lib_dir / "index.js").write_text("", encoding="utf-8")

    app_dir = tmp_path / "apps" / "app1"
    app_dir.mkdir(parents=True)
    app = {"name": "app1"}
    (app_dir / "package.json").write_text(json.dumps(app), encoding="utf-8")
    (app_dir / "main.js").write_text("", encoding="utf-8")

    files = [
        Path("package.json"),
        Path("libs/lib1/package.json"),
        Path("libs/lib1/index.js"),
        Path("apps/app1/package.json"),
        Path("apps/app1/main.js"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce exactly 2 manifest scopes
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 2


def test_npm_workspace_no_workspaces_field_returns_empty(tmp_path: Path) -> None:
    """A package.json without workspaces field does not trigger npm discovery."""
    # Create package.json without workspaces
    root_pkg = {"name": "single-package", "version": "1.0.0"}
    (tmp_path / "package.json").write_text(json.dumps(root_pkg), encoding="utf-8")

    (tmp_path / "index.js").write_text("", encoding="utf-8")

    files = [
        Path("package.json"),
        Path("index.js"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should fall back to directory partitioning (single scope)
    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "directory"


def test_npm_workspace_empty_workspaces_returns_empty(tmp_path: Path) -> None:
    """A package.json with empty workspaces array does not produce manifest scopes."""
    # Create package.json with empty workspaces
    root_pkg = {"name": "root", "workspaces": []}
    (tmp_path / "package.json").write_text(json.dumps(root_pkg), encoding="utf-8")

    (tmp_path / "index.js").write_text("", encoding="utf-8")

    files = [
        Path("package.json"),
        Path("index.js"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should fall back to directory partitioning
    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "directory"


def test_npm_workspace_member_without_name_uses_dirname(tmp_path: Path) -> None:
    """If a workspace member's package.json has no 'name', use directory name."""
    # Create root package.json
    root_pkg = {"name": "root", "workspaces": ["packages/*"]}
    (tmp_path / "package.json").write_text(json.dumps(root_pkg), encoding="utf-8")

    # Create workspace member without name field
    pkg_dir = tmp_path / "packages" / "unnamed-pkg"
    pkg_dir.mkdir(parents=True)
    pkg = {"version": "1.0.0"}  # No name field
    (pkg_dir / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    (pkg_dir / "index.js").write_text("", encoding="utf-8")

    files = [
        Path("package.json"),
        Path("packages/unnamed-pkg/package.json"),
        Path("packages/unnamed-pkg/index.js"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 1

    scope = manifest_scopes[0]
    # Should use directory name as fallback
    assert scope["identity"] == "module:unnamed-pkg"


def test_npm_workspace_deterministic_ordering(tmp_path: Path) -> None:
    """Two calls with the same input return scopes in the same order."""
    # Create root package.json
    root_pkg = {"name": "root", "workspaces": ["packages/*"]}
    (tmp_path / "package.json").write_text(json.dumps(root_pkg), encoding="utf-8")

    # Create three workspace members
    for name in ["pkg-c", "pkg-a", "pkg-b"]:
        pkg_dir = tmp_path / "packages" / name
        pkg_dir.mkdir(parents=True)
        pkg = {"name": name}
        (pkg_dir / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
        (pkg_dir / "index.js").write_text("", encoding="utf-8")

    files = [
        Path("package.json"),
        Path("packages/pkg-c/package.json"),
        Path("packages/pkg-c/index.js"),
        Path("packages/pkg-a/package.json"),
        Path("packages/pkg-a/index.js"),
        Path("packages/pkg-b/package.json"),
        Path("packages/pkg-b/index.js"),
    ]

    scopes1 = plan_scopes(files, tmp_path, target_files_per_scope=1000)
    scopes2 = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should be equal and in the same order
    assert len(scopes1) == len(scopes2)
    for s1, s2 in zip(scopes1, scopes2):
        assert s1["slug"] == s2["slug"]
        assert s1["identity"] == s2["identity"]
