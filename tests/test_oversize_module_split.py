"""Test oversize module splitting (Slice 2.4).

Verifies that Unreal modules exceeding the target size are split into sub-scopes,
each sub-scope inherits the parent module's identity and dependencies, and the
file coverage invariant holds.
"""

from __future__ import annotations

from pathlib import Path
from graphify.scopes import plan_scopes


def test_oversize_module_produces_multiple_subscopes(tmp_path: Path) -> None:
    """A module of 12,000 files with target 3,000 produces multiple sub-scopes."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()

    # Create .uproject to mark as Unreal
    (scan_root / "MyProject.uproject").write_text("{}")

    # Create a large module
    module_dir = scan_root / "Source" / "BigModule"
    module_dir.mkdir(parents=True)

    # Create .Build.cs
    (module_dir / "BigModule.Build.cs").write_text(
        'public class BigModule : ModuleRules {}'
    )

    # Create 12,000 files across Public/ and Private/
    public_dir = module_dir / "Public"
    public_dir.mkdir()
    private_dir = module_dir / "Private"
    private_dir.mkdir()

    files: list[Path] = []

    # 6,000 in Public/
    for i in range(6000):
        file_path = public_dir / f"Header{i}.h"
        file_path.write_text(f"// Header {i}")
        files.append(file_path.relative_to(scan_root))

    # 6,000 in Private/
    for i in range(6000):
        file_path = private_dir / f"Source{i}.cpp"
        file_path.write_text(f"// Source {i}")
        files.append(file_path.relative_to(scan_root))

    # Plan with target of 3,000 files per scope
    scopes = plan_scopes(files, scan_root, target_files_per_scope=3000)

    # Should produce multiple sub-scopes
    subscopes = [s for s in scopes if "parent_module" in s]
    assert len(subscopes) > 1, "Expected multiple sub-scopes for oversize module"

    # None should exceed the target
    for scope in subscopes:
        assert scope["files"] <= 3000, f"Sub-scope {scope['slug']} exceeds target"


def test_subscope_slug_derived_from_parent(tmp_path: Path) -> None:
    """Each sub-scope's slug is derived from the parent module's slug."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    module_dir = scan_root / "Source" / "Renderer"
    module_dir.mkdir(parents=True)
    (module_dir / "Renderer.Build.cs").write_text(
        'public class Renderer : ModuleRules {}'
    )

    # Create 5,000 files
    files: list[Path] = []
    private_dir = module_dir / "Private"
    private_dir.mkdir()

    for i in range(5000):
        file_path = private_dir / f"File{i}.cpp"
        file_path.write_text(f"// File {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=2000)

    subscopes = [s for s in scopes if "parent_module" in s]
    assert len(subscopes) > 0

    # All sub-scope slugs should start with the base module slug
    base_slug = "source-renderer"
    for scope in subscopes:
        slug = scope["slug"]
        assert slug.startswith(base_slug), (
            f"Sub-scope slug '{slug}' should be derived from '{base_slug}'"
        )


def test_subscope_records_parent_identity(tmp_path: Path) -> None:
    """Every sub-scope records the parent module as its identity ancestor."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    module_dir = scan_root / "Source" / "Engine"
    module_dir.mkdir(parents=True)
    (module_dir / "Engine.Build.cs").write_text(
        'public class Engine : ModuleRules {}'
    )

    # Create 6,000 files
    files: list[Path] = []
    classes_dir = module_dir / "Classes"
    classes_dir.mkdir()

    for i in range(6000):
        file_path = classes_dir / f"Class{i}.h"
        file_path.write_text(f"// Class {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=2000)

    subscopes = [s for s in scopes if "parent_module" in s]
    assert len(subscopes) > 0

    # All sub-scopes should reference "Engine" as parent
    for scope in subscopes:
        assert scope["parent_module"] == "Engine", (
            f"Sub-scope should reference parent module 'Engine'"
        )
        # Identity should also reference the parent module
        assert scope["identity"] == "module:Engine", (
            f"Sub-scope identity should reference module:Engine"
        )


def test_file_coverage_invariant_holds(tmp_path: Path) -> None:
    """Splitting drops no file and duplicates none."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    module_dir = scan_root / "Source" / "BigModule"
    module_dir.mkdir(parents=True)
    (module_dir / "BigModule.Build.cs").write_text(
        'public class BigModule : ModuleRules {}'
    )

    # Create 4,500 files
    files: list[Path] = []
    src_dir = module_dir / "Src"
    src_dir.mkdir()

    for i in range(4500):
        file_path = src_dir / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=1500)

    # Count total files across all scopes
    total_files_in_scopes = sum(s["files"] for s in scopes)

    assert total_files_in_scopes == len(files), (
        f"File coverage invariant violated: {total_files_in_scopes} != {len(files)}"
    )


def test_module_at_target_not_split(tmp_path: Path) -> None:
    """A module at or below the target is not split."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    module_dir = scan_root / "Source" / "SmallModule"
    module_dir.mkdir(parents=True)
    (module_dir / "SmallModule.Build.cs").write_text(
        'public class SmallModule : ModuleRules {}'
    )

    # Create exactly 3,000 files (at target)
    files: list[Path] = []
    priv_dir = module_dir / "Private"
    priv_dir.mkdir()

    for i in range(3000):
        file_path = priv_dir / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=3000)

    # Should produce exactly one scope (not split)
    assert len(scopes) == 1
    assert "parent_module" not in scopes[0], (
        "Module at target should not be split into sub-scopes"
    )


def test_split_is_deterministic(tmp_path: Path) -> None:
    """The split is deterministic across two runs."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    module_dir = scan_root / "Source" / "TestModule"
    module_dir.mkdir(parents=True)
    (module_dir / "TestModule.Build.cs").write_text(
        'public class TestModule : ModuleRules {}'
    )

    # Create 5,000 files
    files: list[Path] = []
    code_dir = module_dir / "Code"
    code_dir.mkdir()

    for i in range(5000):
        file_path = code_dir / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    # Run twice
    scopes1 = plan_scopes(files, scan_root, target_files_per_scope=2000)
    scopes2 = plan_scopes(files, scan_root, target_files_per_scope=2000)

    # Should produce identical results
    assert len(scopes1) == len(scopes2)

    for s1, s2 in zip(scopes1, scopes2):
        assert s1["slug"] == s2["slug"]
        assert s1["files"] == s2["files"]
        assert s1["identity"] == s2["identity"]
        assert s1.get("parent_module") == s2.get("parent_module")


def test_subscopes_inherit_dependencies(tmp_path: Path) -> None:
    """Sub-scopes inherit the parent module's dependencies."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    module_dir = scan_root / "Source" / "RenderCore"
    module_dir.mkdir(parents=True)

    # .Build.cs with dependencies
    (module_dir / "RenderCore.Build.cs").write_text("""
public class RenderCore : ModuleRules
{
    public RenderCore(ReadOnlyTargetRules Target) : base(Target)
    {
        PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject" });
        PrivateDependencyModuleNames.AddRange(new string[] { "RHI" });
    }
}
""")

    # Create 5,000 files
    files: list[Path] = []
    src_dir = module_dir / "Private"
    src_dir.mkdir()

    for i in range(5000):
        file_path = src_dir / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=2000)

    subscopes = [s for s in scopes if "parent_module" in s]
    assert len(subscopes) > 1

    # All sub-scopes should inherit dependencies
    for scope in subscopes:
        assert "public_deps" in scope
        assert "Core" in scope["public_deps"]
        assert "CoreUObject" in scope["public_deps"]

        assert "private_deps" in scope
        assert "RHI" in scope["private_deps"]


def test_subscopes_inherit_plugin_info(tmp_path: Path) -> None:
    """Sub-scopes belonging to a plugin inherit the plugin name."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    # Create a plugin with a large module
    plugin_dir = scan_root / "Plugins" / "MyPlugin"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "MyPlugin.uplugin").write_text("{}")

    module_dir = plugin_dir / "Source" / "PluginModule"
    module_dir.mkdir(parents=True)
    (module_dir / "PluginModule.Build.cs").write_text(
        'public class PluginModule : ModuleRules {}'
    )

    # Create 4,000 files
    files: list[Path] = []
    src_dir = module_dir / "Private"
    src_dir.mkdir()

    for i in range(4000):
        file_path = src_dir / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=1500)

    subscopes = [s for s in scopes if "parent_module" in s]
    assert len(subscopes) > 1

    # All sub-scopes should reference the plugin
    for scope in subscopes:
        assert "plugin" in scope
        assert scope["plugin"] == "MyPlugin"


def test_multiple_modules_some_oversize(tmp_path: Path) -> None:
    """Multiple modules, some oversize and some normal, are handled correctly."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    # Small module (500 files)
    small_module = scan_root / "Source" / "SmallModule"
    small_module.mkdir(parents=True)
    (small_module / "SmallModule.Build.cs").write_text(
        'public class SmallModule : ModuleRules {}'
    )

    files: list[Path] = []
    small_priv = small_module / "Private"
    small_priv.mkdir()

    for i in range(500):
        file_path = small_priv / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    # Large module (4,000 files)
    large_module = scan_root / "Source" / "LargeModule"
    large_module.mkdir(parents=True)
    (large_module / "LargeModule.Build.cs").write_text(
        'public class LargeModule : ModuleRules {}'
    )

    large_priv = large_module / "Private"
    large_priv.mkdir()

    for i in range(4000):
        file_path = large_priv / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=1500)

    # Small module should produce 1 scope (not split)
    small_scopes = [s for s in scopes if "SmallModule" in s.get("identity", "")]
    assert len(small_scopes) == 1
    assert "parent_module" not in small_scopes[0]

    # Large module should produce multiple sub-scopes
    large_scopes = [s for s in scopes if s.get("parent_module") == "LargeModule"]
    assert len(large_scopes) > 1

    # File coverage invariant
    total = sum(s["files"] for s in scopes)
    assert total == len(files)


def test_single_large_subdirectory_split_correctly(tmp_path: Path) -> None:
    """A module with one subdirectory exceeding target is split properly."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    module_dir = scan_root / "Source" / "BigModule"
    module_dir.mkdir(parents=True)
    (module_dir / "BigModule.Build.cs").write_text(
        'public class BigModule : ModuleRules {}'
    )

    # Create one subdirectory with 5,000 files
    files: list[Path] = []
    priv_dir = module_dir / "Private"
    priv_dir.mkdir()

    for i in range(5000):
        file_path = priv_dir / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=1500)

    # Should produce multiple sub-scopes
    subscopes = [s for s in scopes if "parent_module" in s]
    assert len(subscopes) > 1

    # CRITICAL: None should exceed the target
    for scope in subscopes:
        assert scope["files"] <= 1500, (
            f"Sub-scope {scope['slug']} has {scope['files']} files, exceeds target 1500"
        )


def test_subscope_has_subscope_index(tmp_path: Path) -> None:
    """Each sub-scope has a subscope_index field for ordering."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()
    (scan_root / "MyProject.uproject").write_text("{}")

    module_dir = scan_root / "Source" / "BigModule"
    module_dir.mkdir(parents=True)
    (module_dir / "BigModule.Build.cs").write_text(
        'public class BigModule : ModuleRules {}'
    )

    # Create 6,000 files
    files: list[Path] = []
    src_dir = module_dir / "Src"
    src_dir.mkdir()

    for i in range(6000):
        file_path = src_dir / f"File{i}.cpp"
        file_path.write_text(f"// {i}")
        files.append(file_path.relative_to(scan_root))

    scopes = plan_scopes(files, scan_root, target_files_per_scope=2000)

    subscopes = [s for s in scopes if "parent_module" in s]
    assert len(subscopes) > 1

    # All sub-scopes should have a subscope_index
    for scope in subscopes:
        assert "subscope_index" in scope
        assert isinstance(scope["subscope_index"], int)
        assert scope["subscope_index"] >= 1

    # Indices should be sequential
    indices = sorted(s["subscope_index"] for s in subscopes)
    expected = list(range(1, len(subscopes) + 1))
    assert indices == expected
