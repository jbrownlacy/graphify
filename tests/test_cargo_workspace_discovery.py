"""Test Cargo workspace discovery as scopes.

Slice 3.13: Discover Cargo workspace members as scopes.

Verifies that a repo with a root Cargo.toml declaring a workspace is
partitioned along those workspace members, with identity derived from the
crate's declared package name (not its directory).
"""

from __future__ import annotations

from pathlib import Path

from graphify.scopes import plan_scopes


def test_cargo_workspace_produces_manifest_scopes(tmp_path: Path) -> None:
    """A workspace Cargo.toml with two members produces exactly 2 manifest scopes."""
    # Create root Cargo.toml with workspace declaration
    root_cargo = """[workspace]
members = ["crates/*"]
"""
    (tmp_path / "Cargo.toml").write_text(root_cargo, encoding="utf-8")

    # Create two workspace members
    crate_a_dir = tmp_path / "crates" / "crate-a"
    crate_a_dir.mkdir(parents=True)
    crate_a_cargo = """[package]
name = "crate-a"
version = "0.1.0"
"""
    (crate_a_dir / "Cargo.toml").write_text(crate_a_cargo, encoding="utf-8")
    (crate_a_dir / "lib.rs").write_text("pub fn foo() {}", encoding="utf-8")

    crate_b_dir = tmp_path / "crates" / "crate-b"
    crate_b_dir.mkdir(parents=True)
    crate_b_cargo = """[package]
name = "crate-b"
version = "0.2.0"
"""
    (crate_b_dir / "Cargo.toml").write_text(crate_b_cargo, encoding="utf-8")
    (crate_b_dir / "main.rs").write_text("fn main() {}", encoding="utf-8")

    # Gather files
    files = [
        Path("Cargo.toml"),
        Path("crates/crate-a/Cargo.toml"),
        Path("crates/crate-a/lib.rs"),
        Path("crates/crate-b/Cargo.toml"),
        Path("crates/crate-b/main.rs"),
    ]

    # Plan scopes
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce exactly 2 manifest scopes (one per workspace member)
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 2, f"Expected 2 manifest scopes, got {len(manifest_scopes)}"

    # Verify scope slugs and identities
    slugs = {s["slug"] for s in manifest_scopes}
    assert "crates-crate-a" in slugs
    assert "crates-crate-b" in slugs


def test_cargo_workspace_identity_from_package_name(tmp_path: Path) -> None:
    """Identity comes from the crate's declared [package] name, not its directory."""
    # Create root Cargo.toml
    root_cargo = """[workspace]
members = ["crates/*"]
"""
    (tmp_path / "Cargo.toml").write_text(root_cargo, encoding="utf-8")

    # Create workspace member with name different from directory
    crate_dir = tmp_path / "crates" / "my-crate-dir"
    crate_dir.mkdir(parents=True)
    crate_cargo = """[package]
name = "different-name"
version = "1.0.0"
"""
    (crate_dir / "Cargo.toml").write_text(crate_cargo, encoding="utf-8")
    (crate_dir / "lib.rs").write_text("", encoding="utf-8")

    files = [
        Path("Cargo.toml"),
        Path("crates/my-crate-dir/Cargo.toml"),
        Path("crates/my-crate-dir/lib.rs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Find the manifest scope
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 1

    scope = manifest_scopes[0]
    # Identity should be based on package name, not directory
    assert scope["identity"] == "module:different-name"


def test_cargo_workspace_files_outside_members_get_scope(tmp_path: Path) -> None:
    """Files outside every workspace member still get a scope — total coverage holds."""
    # Create root Cargo.toml
    root_cargo = """[workspace]
members = ["crates/*"]
"""
    (tmp_path / "Cargo.toml").write_text(root_cargo, encoding="utf-8")

    # Create one workspace member
    crate_dir = tmp_path / "crates" / "my-crate"
    crate_dir.mkdir(parents=True)
    crate_cargo = """[package]
name = "my-crate"
version = "0.1.0"
"""
    (crate_dir / "Cargo.toml").write_text(crate_cargo, encoding="utf-8")
    (crate_dir / "lib.rs").write_text("", encoding="utf-8")

    # Create files outside the workspace
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "build.sh").write_text("#!/bin/bash", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Readme", encoding="utf-8")

    files = [
        Path("Cargo.toml"),
        Path("crates/my-crate/Cargo.toml"),
        Path("crates/my-crate/lib.rs"),
        Path("scripts/build.sh"),
        Path("README.md"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should have at least 2 scopes: 1 manifest (crate) + 1+ directory (unassigned files)
    assert len(scopes) >= 2

    # Check that all files are covered
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files), f"Expected {len(files)} total files, got {total_files}"


def test_cargo_workspace_malformed_cargo_toml_falls_back(tmp_path: Path) -> None:
    """A malformed Cargo.toml falls back to directory cut without raising."""
    # Create malformed Cargo.toml (invalid TOML)
    (tmp_path / "Cargo.toml").write_text("[malformed toml", encoding="utf-8")

    # Create some files
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.rs").write_text("", encoding="utf-8")

    files = [
        Path("Cargo.toml"),
        Path("src/main.rs"),
    ]

    # Should fall back to directory partitioning without raising
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce directory-based scopes, not manifest scopes
    assert len(scopes) >= 1
    # All scopes should be directory-based (no manifest scopes from malformed TOML)
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 0


def test_cargo_workspace_no_workspace_section_returns_empty(tmp_path: Path) -> None:
    """A Cargo.toml without [workspace] section does not trigger Cargo discovery."""
    # Create Cargo.toml without workspace section
    root_cargo = """[package]
name = "single-crate"
version = "1.0.0"
"""
    (tmp_path / "Cargo.toml").write_text(root_cargo, encoding="utf-8")

    (tmp_path / "lib.rs").write_text("", encoding="utf-8")

    files = [
        Path("Cargo.toml"),
        Path("lib.rs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should fall back to directory partitioning (single scope)
    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "directory"


def test_cargo_workspace_empty_members_returns_empty(tmp_path: Path) -> None:
    """A Cargo.toml with empty members array does not produce manifest scopes."""
    # Create Cargo.toml with empty members
    root_cargo = """[workspace]
members = []
"""
    (tmp_path / "Cargo.toml").write_text(root_cargo, encoding="utf-8")

    (tmp_path / "lib.rs").write_text("", encoding="utf-8")

    files = [
        Path("Cargo.toml"),
        Path("lib.rs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should fall back to directory partitioning
    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "directory"


def test_cargo_workspace_member_without_name_uses_dirname(tmp_path: Path) -> None:
    """If a workspace member's Cargo.toml has no 'name', use directory name."""
    # Create root Cargo.toml
    root_cargo = """[workspace]
members = ["crates/*"]
"""
    (tmp_path / "Cargo.toml").write_text(root_cargo, encoding="utf-8")

    # Create workspace member without package name
    crate_dir = tmp_path / "crates" / "unnamed-crate"
    crate_dir.mkdir(parents=True)
    crate_cargo = """[package]
version = "1.0.0"
"""  # No name field
    (crate_dir / "Cargo.toml").write_text(crate_cargo, encoding="utf-8")
    (crate_dir / "lib.rs").write_text("", encoding="utf-8")

    files = [
        Path("Cargo.toml"),
        Path("crates/unnamed-crate/Cargo.toml"),
        Path("crates/unnamed-crate/lib.rs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 1

    scope = manifest_scopes[0]
    # Should use directory name as fallback
    assert scope["identity"] == "module:unnamed-crate"


def test_cargo_workspace_deterministic_ordering(tmp_path: Path) -> None:
    """Two calls with the same input return scopes in the same order."""
    # Create root Cargo.toml
    root_cargo = """[workspace]
members = ["crates/*"]
"""
    (tmp_path / "Cargo.toml").write_text(root_cargo, encoding="utf-8")

    # Create three workspace members
    for name in ["crate-c", "crate-a", "crate-b"]:
        crate_dir = tmp_path / "crates" / name
        crate_dir.mkdir(parents=True)
        crate_cargo = f"""[package]
name = "{name}"
version = "0.1.0"
"""
        (crate_dir / "Cargo.toml").write_text(crate_cargo, encoding="utf-8")
        (crate_dir / "lib.rs").write_text("", encoding="utf-8")

    files = [
        Path("Cargo.toml"),
        Path("crates/crate-c/Cargo.toml"),
        Path("crates/crate-c/lib.rs"),
        Path("crates/crate-a/Cargo.toml"),
        Path("crates/crate-a/lib.rs"),
        Path("crates/crate-b/Cargo.toml"),
        Path("crates/crate-b/lib.rs"),
    ]

    scopes1 = plan_scopes(files, tmp_path, target_files_per_scope=1000)
    scopes2 = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should be equal and in the same order
    assert len(scopes1) == len(scopes2)
    for s1, s2 in zip(scopes1, scopes2):
        assert s1["slug"] == s2["slug"]
        assert s1["identity"] == s2["identity"]


def test_cargo_workspace_with_specific_members(tmp_path: Path) -> None:
    """Workspace members can be specific paths, not just globs."""
    # Create root Cargo.toml with specific member paths
    root_cargo = """[workspace]
members = ["foo", "bar/baz"]
"""
    (tmp_path / "Cargo.toml").write_text(root_cargo, encoding="utf-8")

    # Create workspace members at specific paths
    foo_dir = tmp_path / "foo"
    foo_dir.mkdir(parents=True)
    foo_cargo = """[package]
name = "foo"
version = "1.0.0"
"""
    (foo_dir / "Cargo.toml").write_text(foo_cargo, encoding="utf-8")
    (foo_dir / "lib.rs").write_text("", encoding="utf-8")

    baz_dir = tmp_path / "bar" / "baz"
    baz_dir.mkdir(parents=True)
    baz_cargo = """[package]
name = "baz"
version = "1.0.0"
"""
    (baz_dir / "Cargo.toml").write_text(baz_cargo, encoding="utf-8")
    (baz_dir / "lib.rs").write_text("", encoding="utf-8")

    files = [
        Path("Cargo.toml"),
        Path("foo/Cargo.toml"),
        Path("foo/lib.rs"),
        Path("bar/baz/Cargo.toml"),
        Path("bar/baz/lib.rs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce exactly 2 manifest scopes
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 2

    # Verify identities
    identities = {s["identity"] for s in manifest_scopes}
    assert "module:foo" in identities
    assert "module:baz" in identities
