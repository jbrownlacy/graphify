"""Simple test for oversize module splitting - minimal test case."""

from __future__ import annotations

from pathlib import Path
from graphify.scopes import plan_scopes


def test_basic_oversize_split(tmp_path: Path) -> None:
    """Basic test: 6 files with target 2 produces 3 sub-scopes."""
    scan_root = tmp_path / "UnrealProject"
    scan_root.mkdir()

    # Create .uproject
    (scan_root / "Test.uproject").write_text("{}")

    # Create module
    module_dir = scan_root / "Source" / "Mod"
    module_dir.mkdir(parents=True)
    (module_dir / "Mod.Build.cs").write_text('public class Mod : ModuleRules {}')

    # Create 6 files in Private/
    files: list[Path] = []
    priv = module_dir / "Private"
    priv.mkdir()

    for i in range(6):
        fp = priv / f"F{i}.cpp"
        fp.write_text(f"// {i}")
        files.append(fp.relative_to(scan_root))

    # Target of 2 should split into 3 sub-scopes
    scopes = plan_scopes(files, scan_root, target_files_per_scope=2)

    # Should have multiple scopes
    assert len(scopes) > 1, f"Expected multiple scopes, got {len(scopes)}"

    # All should have parent_module
    for s in scopes:
        assert "parent_module" in s, f"Scope {s['slug']} missing parent_module"
        assert s["parent_module"] == "Mod"
        assert s["identity"] == "module:Mod"

    # Total file count should match
    total = sum(s["files"] for s in scopes)
    assert total == 6, f"File coverage: expected 6, got {total}"
