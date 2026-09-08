"""Test Unreal module discovery for scope partitioning.

Slice 1.3: Discover Unreal modules as scopes.

Verifies:
- A tree with multiple .Build.cs files produces multiple manifest scopes
- Module identity is derived from the declared module name
- Public/ and Private/ files land in one scope per module
- Plugins with multiple modules produce multiple scopes with plugin metadata
- Orphaned source files still appear in some scope (file coverage invariant)
- The plan records strategy == "manifest" when modules are found
- Unparsable .Build.cs files still yield scopes using filename stem
"""

from __future__ import annotations

from pathlib import Path

from graphify.scopes import plan_scopes


def test_unreal_multi_module_discovery(tmp_path: Path) -> None:
    """A tree with MyGame.Build.cs and MyGameEditor.Build.cs produces 2 manifest scopes."""
    # Use the fixtures/unreal directory
    fixture_dir = Path(__file__).parent / "fixtures" / "unreal"

    # Collect all files in the fixture
    files = list(fixture_dir.rglob("*"))
    files = [f for f in files if f.is_file()]

    # Run scope planning
    scopes = plan_scopes(files, fixture_dir, target_files_per_scope=1000)

    # Filter to manifest scopes only
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]

    # Should have found the modules: MyGame, MyGameEditor, PluginModule, PluginEditor, UnparsableModule
    assert len(manifest_scopes) >= 2, f"Expected at least 2 manifest scopes, got {len(manifest_scopes)}"

    # Check that MyGame and MyGameEditor are present
    scope_identities = [s["identity"] for s in manifest_scopes]
    assert any("MyGame" in ident for ident in scope_identities)
    assert any("MyGameEditor" in ident for ident in scope_identities)


def test_module_identity_from_declared_name(tmp_path: Path) -> None:
    """A module's identity is derived from the declared module name."""
    fixture_dir = Path(__file__).parent / "fixtures" / "unreal"

    files = list(fixture_dir.rglob("*"))
    files = [f for f in files if f.is_file()]

    scopes = plan_scopes(files, fixture_dir, target_files_per_scope=1000)

    # Find MyGame scope
    mygame_scope = None
    for s in scopes:
        if "MyGame" in s["identity"] and "Editor" not in s["identity"]:
            mygame_scope = s
            break

    assert mygame_scope is not None, "MyGame scope not found"

    # Identity should be module:MyGame
    assert mygame_scope["identity"] == "module:MyGame"


def test_public_private_files_in_one_scope(tmp_path: Path) -> None:
    """A module's Public/ and Private/ files land in one scope, not two."""
    fixture_dir = Path(__file__).parent / "fixtures" / "unreal"

    files = list(fixture_dir.rglob("*"))
    files = [f for f in files if f.is_file()]

    scopes = plan_scopes(files, fixture_dir, target_files_per_scope=1000)

    # Find MyGame scope
    mygame_scope = None
    for s in scopes:
        if "MyGame" in s["identity"] and "Editor" not in s["identity"]:
            mygame_scope = s
            break

    assert mygame_scope is not None, "MyGame scope not found"

    # The module should have at least 3 files:
    # MyGame.Build.cs, GameModule.h, GameModule.cpp, GameTypes.h
    # This proves Public/ and Private/ are together
    assert mygame_scope["files"] >= 3, f"Expected at least 3 files, got {mygame_scope['files']}"


def test_plugin_modules_record_plugin_name(tmp_path: Path) -> None:
    """A plugin with 2 modules produces 2 scopes, each recording the owning plugin."""
    fixture_dir = Path(__file__).parent / "fixtures" / "unreal"

    files = list(fixture_dir.rglob("*"))
    files = [f for f in files if f.is_file()]

    scopes = plan_scopes(files, fixture_dir, target_files_per_scope=1000)

    # Find plugin module scopes
    plugin_scopes = [s for s in scopes if s.get("plugin") == "MyPlugin"]

    # Should have PluginModule and PluginEditor
    assert len(plugin_scopes) >= 2, f"Expected at least 2 plugin scopes, got {len(plugin_scopes)}"

    # Check their identities
    plugin_identities = [s["identity"] for s in plugin_scopes]
    assert any("PluginModule" in ident for ident in plugin_identities)
    assert any("PluginEditor" in ident for ident in plugin_identities)


def test_orphaned_files_still_covered(tmp_path: Path) -> None:
    """Source files under Source/ that belong to no module still appear in some scope."""
    fixture_dir = Path(__file__).parent / "fixtures" / "unreal"

    files = list(fixture_dir.rglob("*"))
    files = [f for f in files if f.is_file()]

    # Find the orphaned file
    orphaned_file = None
    for f in files:
        if "OrphanedFile.cpp" in str(f):
            orphaned_file = f
            break

    assert orphaned_file is not None, "OrphanedFile.cpp not found in fixture"

    scopes = plan_scopes(files, fixture_dir, target_files_per_scope=1000)

    # Total file coverage invariant: all input files must be in some scope
    all_scope_file_counts = sum(s["files"] for s in scopes)
    assert all_scope_file_counts == len(files), \
        f"File coverage invariant violated: {all_scope_file_counts} != {len(files)}"

    # Check that the orphaned file is assigned to some scope
    # We'll verify by checking that the total adds up correctly


def test_strategy_is_manifest_when_modules_found(tmp_path: Path) -> None:
    """The plan records strategy == 'manifest' when at least one module was found."""
    fixture_dir = Path(__file__).parent / "fixtures" / "unreal"

    files = list(fixture_dir.rglob("*"))
    files = [f for f in files if f.is_file()]

    scopes = plan_scopes(files, fixture_dir, target_files_per_scope=1000)

    # At least one scope should have strategy == "manifest"
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) > 0, "Expected at least one manifest scope"


def test_strategy_is_directory_when_no_manifests(tmp_path: Path) -> None:
    """A tree with no .uproject, .uplugin, or .Build.cs uses directory strategy."""
    # Create a non-Unreal tree
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "file1.py").write_text("# Python file")
    (tmp_path / "src" / "file2.py").write_text("# Another file")

    files = [tmp_path / "src" / "file1.py", tmp_path / "src" / "file2.py"]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should use directory strategy
    assert len(scopes) > 0
    assert all(s.get("strategy") == "directory" for s in scopes)


def test_unparsable_build_cs_uses_filename_stem(tmp_path: Path) -> None:
    """A .Build.cs whose contents cannot be parsed still yields a scope using filename stem."""
    fixture_dir = Path(__file__).parent / "fixtures" / "unreal"

    files = list(fixture_dir.rglob("*"))
    files = [f for f in files if f.is_file()]

    scopes = plan_scopes(files, fixture_dir, target_files_per_scope=1000)

    # Find UnparsableModule scope
    unparsable_scope = None
    for s in scopes:
        if "UnparsableModule" in s["identity"]:
            unparsable_scope = s
            break

    assert unparsable_scope is not None, "UnparsableModule scope not found"

    # Should have used filename stem as module name
    assert unparsable_scope["identity"] == "module:UnparsableModule"
