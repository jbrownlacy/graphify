"""Test Unreal Engine directory exclusions (#slice-1.4).

Verifies that Unreal-specific generated and vendored directories (Intermediate/,
Binaries/, Saved/, DerivedDataCache/, ThirdParty/) are excluded from scans when
an Unreal project is detected, and that non-Unreal trees are unaffected.
"""
from __future__ import annotations

from pathlib import Path

from graphify.detect import detect


def test_unreal_intermediate_excluded(tmp_path: Path) -> None:
    """Files under Intermediate/ excluded in Unreal projects."""
    # Create a minimal Unreal project structure
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create files in Intermediate/
    intermediate_dir = tmp_path / "Intermediate" / "Build"
    intermediate_dir.mkdir(parents=True)
    (intermediate_dir / "generated.cpp").write_text("// generated", encoding="utf-8")
    (intermediate_dir / "Module.gen.cpp").write_text("// generated", encoding="utf-8")

    # Create a legitimate source file
    source_dir = tmp_path / "Source"
    source_dir.mkdir()
    (source_dir / "Main.cpp").write_text("// real source", encoding="utf-8")

    result = detect(tmp_path)

    # Intermediate/ files should be excluded
    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    assert not any("Intermediate" in f for f in all_files), \
        "Intermediate/ files should be excluded from Unreal projects"
    assert any("Main.cpp" in f for f in all_files), \
        "Legitimate source files should be included"

    # Intermediate/ should appear in pruned_noise_dirs
    pruned = result["pruned_noise_dirs"]
    assert any("Intermediate" in d for d in pruned), \
        "Intermediate/ should be listed in pruned_noise_dirs"


def test_unreal_binaries_excluded(tmp_path: Path) -> None:
    """Files under Binaries/ excluded in Unreal projects."""
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create files in Binaries/
    binaries_dir = tmp_path / "Binaries" / "Win64"
    binaries_dir.mkdir(parents=True)
    (binaries_dir / "MyProject.exe").write_text("binary", encoding="utf-8")
    (binaries_dir / "MyProject.dll").write_text("binary", encoding="utf-8")

    # Create a legitimate source file
    (tmp_path / "Source").mkdir()
    (tmp_path / "Source" / "Main.cpp").write_text("// source", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    assert not any("Binaries" in f for f in all_files), \
        "Binaries/ files should be excluded from Unreal projects"
    assert any("Main.cpp" in f for f in all_files), \
        "Source files should be included"


def test_unreal_saved_excluded(tmp_path: Path) -> None:
    """Files under Saved/ excluded in Unreal projects."""
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create files in Saved/
    saved_dir = tmp_path / "Saved" / "Logs"
    saved_dir.mkdir(parents=True)
    (saved_dir / "MyProject.log").write_text("log", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    assert not any("Saved" in f for f in all_files), \
        "Saved/ files should be excluded from Unreal projects"


def test_unreal_ddc_excluded(tmp_path: Path) -> None:
    """Files under DerivedDataCache/ excluded in Unreal projects."""
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create files in DerivedDataCache/
    ddc_dir = tmp_path / "DerivedDataCache"
    ddc_dir.mkdir()
    (ddc_dir / "cache.bin").write_text("cache", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    assert not any("DerivedDataCache" in f for f in all_files), \
        "DerivedDataCache/ files should be excluded from Unreal projects"


def test_unreal_thirdparty_excluded(tmp_path: Path) -> None:
    """Files under ThirdParty/ excluded in Unreal projects."""
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create files in ThirdParty/
    thirdparty_dir = tmp_path / "ThirdParty" / "SomeLib"
    thirdparty_dir.mkdir(parents=True)
    (thirdparty_dir / "lib.cpp").write_text("// vendored", encoding="utf-8")

    # Create a legitimate source file
    (tmp_path / "Source").mkdir()
    (tmp_path / "Source" / "Main.cpp").write_text("// source", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    assert not any("ThirdParty" in f for f in all_files), \
        "ThirdParty/ files should be excluded from Unreal projects"
    assert any("Main.cpp" in f for f in all_files), \
        "Source files should be included"


def test_unreal_intermediate_substring_not_matched(tmp_path: Path) -> None:
    """File named IntermediateResult.cpp outside excluded dirs is NOT excluded."""
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create a file with "Intermediate" in the name, but outside Intermediate/ dir
    source_dir = tmp_path / "Source"
    source_dir.mkdir()
    (source_dir / "IntermediateResult.cpp").write_text("// real source", encoding="utf-8")
    (source_dir / "BinaryTree.cpp").write_text("// real source", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    # Both files should be included - the match is on directory name, not substring
    assert any("IntermediateResult.cpp" in f for f in all_files), \
        "File with 'Intermediate' substring should be included when not in Intermediate/ dir"
    assert any("BinaryTree.cpp" in f for f in all_files), \
        "File with 'Binary' substring should be included when not in Binaries/ dir"


def test_non_unreal_binaries_dir_included(tmp_path: Path) -> None:
    """Non-Unreal tree with Binaries/ directory is unaffected."""
    # No .uproject or .uplugin file - not an Unreal project

    # Create a directory called "Binaries" in a non-Unreal project
    binaries_dir = tmp_path / "Binaries"
    binaries_dir.mkdir()
    (binaries_dir / "script.py").write_text("# python script", encoding="utf-8")

    # Create another source file
    (tmp_path / "main.py").write_text("# main", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    # In a non-Unreal tree, Binaries/ should NOT be excluded
    assert any("Binaries" in f and "script.py" in f for f in all_files), \
        "Binaries/ directory should be included in non-Unreal projects"
    assert any("main.py" in f for f in all_files), \
        "Other files should be included"


def test_unreal_plugin_project_detection(tmp_path: Path) -> None:
    """Unreal plugin projects (.uplugin) also trigger exclusions."""
    # Use .uplugin instead of .uproject
    (tmp_path / "MyPlugin.uplugin").write_text("{}", encoding="utf-8")

    # Create files in excluded directories
    (tmp_path / "Intermediate").mkdir()
    (tmp_path / "Intermediate" / "generated.cpp").write_text("// gen", encoding="utf-8")

    (tmp_path / "Source").mkdir()
    (tmp_path / "Source" / "Plugin.cpp").write_text("// source", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    # Plugin projects should also exclude Intermediate/
    assert not any("Intermediate" in f for f in all_files), \
        "Intermediate/ should be excluded in Unreal plugin projects"
    assert any("Plugin.cpp" in f for f in all_files), \
        "Source files should be included"


def test_unreal_exclusions_nested_directories(tmp_path: Path) -> None:
    """Unreal exclusions work at any depth."""
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create deeply nested files in excluded directories
    deep_intermediate = tmp_path / "Intermediate" / "Build" / "Win64" / "MyProject" / "Inc"
    deep_intermediate.mkdir(parents=True)
    (deep_intermediate / "deep.gen.cpp").write_text("// deep generated", encoding="utf-8")

    deep_binaries = tmp_path / "Binaries" / "Win64" / "Debug"
    deep_binaries.mkdir(parents=True)
    (deep_binaries / "MyProject-Win64-Debug.exe").write_text("binary", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    # Files at any depth under excluded dirs should be excluded
    assert not any("deep.gen.cpp" in f for f in all_files), \
        "Files at any depth under Intermediate/ should be excluded"
    assert not any("MyProject-Win64-Debug.exe" in f for f in all_files), \
        "Files at any depth under Binaries/ should be excluded"


def test_unreal_exclusions_reported_in_pruned_dirs(tmp_path: Path) -> None:
    """Excluded Unreal directories appear in pruned_noise_dirs."""
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create multiple excluded directories
    (tmp_path / "Intermediate").mkdir()
    (tmp_path / "Binaries").mkdir()
    (tmp_path / "Saved").mkdir()
    (tmp_path / "ThirdParty").mkdir()

    result = detect(tmp_path)

    pruned = result["pruned_noise_dirs"]

    # All excluded directories should be reported
    assert any("Intermediate" in d for d in pruned), \
        "Intermediate/ should be in pruned_noise_dirs"
    assert any("Binaries" in d for d in pruned), \
        "Binaries/ should be in pruned_noise_dirs"
    assert any("Saved" in d for d in pruned), \
        "Saved/ should be in pruned_noise_dirs"
    assert any("ThirdParty" in d for d in pruned), \
        "ThirdParty/ should be in pruned_noise_dirs"


def test_mixed_unreal_and_regular_source(tmp_path: Path) -> None:
    """Unreal project with both excluded and included directories."""
    (tmp_path / "MyProject.uproject").write_text("{}", encoding="utf-8")

    # Create Unreal project structure
    # Excluded directories
    (tmp_path / "Intermediate" / "Build").mkdir(parents=True)
    (tmp_path / "Intermediate" / "Build" / "gen.cpp").write_text("// gen", encoding="utf-8")

    (tmp_path / "Binaries" / "Win64").mkdir(parents=True)
    (tmp_path / "Binaries" / "Win64" / "Game.exe").write_text("binary", encoding="utf-8")

    # Included directories
    source_dir = tmp_path / "Source" / "MyGame"
    source_dir.mkdir(parents=True)
    (source_dir / "GameMode.cpp").write_text("// game code", encoding="utf-8")
    (source_dir / "GameMode.h").write_text("// header", encoding="utf-8")

    content_dir = tmp_path / "Content"
    content_dir.mkdir()
    (content_dir / "README.md").write_text("# Content", encoding="utf-8")

    config_dir = tmp_path / "Config"
    config_dir.mkdir()
    (config_dir / "DefaultEngine.ini").write_text("[/Script/Engine]", encoding="utf-8")

    result = detect(tmp_path)

    all_files = []
    for file_list in result["files"].values():
        all_files.extend(file_list)

    # Excluded files should NOT be present
    assert not any("gen.cpp" in f for f in all_files)
    assert not any("Game.exe" in f for f in all_files)

    # Included files SHOULD be present
    assert any("GameMode.cpp" in f for f in all_files)
    assert any("GameMode.h" in f for f in all_files)
    assert any("README.md" in f for f in all_files)
    assert any("DefaultEngine.ini" in f for f in all_files)
