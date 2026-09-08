"""Test .NET solution discovery as scopes.

Slice 3.14: Discover .NET solution projects as scopes.

Verifies that a repo with .sln files is partitioned along solution projects,
with identity derived from the project's assembly name where declared, and from
the project filename where it is not.
"""

from __future__ import annotations

from pathlib import Path

from graphify.scopes import plan_scopes


def test_dotnet_solution_produces_manifest_scopes(tmp_path: Path) -> None:
    """A solution referencing three project files produces 3 manifest scopes."""
    # Create a .sln file with three projects
    solution_content = """Microsoft Visual Studio Solution File, Format Version 12.00
# Visual Studio Version 17
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ProjectA", "src\\ProjectA\\ProjectA.csproj", "{11111111-1111-1111-1111-111111111111}"
EndProject
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ProjectB", "src\\ProjectB\\ProjectB.csproj", "{22222222-2222-2222-2222-222222222222}"
EndProject
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ProjectC", "tests\\ProjectC\\ProjectC.csproj", "{33333333-3333-3333-3333-333333333333}"
EndProject
"""
    (tmp_path / "MySolution.sln").write_text(solution_content, encoding="utf-8")

    # Create three project files
    project_a_dir = tmp_path / "src" / "ProjectA"
    project_a_dir.mkdir(parents=True)
    project_a_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
    (project_a_dir / "ProjectA.csproj").write_text(project_a_csproj, encoding="utf-8")
    (project_a_dir / "Class1.cs").write_text("namespace ProjectA {}", encoding="utf-8")

    project_b_dir = tmp_path / "src" / "ProjectB"
    project_b_dir.mkdir(parents=True)
    project_b_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
    (project_b_dir / "ProjectB.csproj").write_text(project_b_csproj, encoding="utf-8")
    (project_b_dir / "Class2.cs").write_text("namespace ProjectB {}", encoding="utf-8")

    project_c_dir = tmp_path / "tests" / "ProjectC"
    project_c_dir.mkdir(parents=True)
    project_c_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
    (project_c_dir / "ProjectC.csproj").write_text(project_c_csproj, encoding="utf-8")
    (project_c_dir / "Test1.cs").write_text("namespace ProjectC.Tests {}", encoding="utf-8")

    # Gather files
    files = [
        Path("MySolution.sln"),
        Path("src/ProjectA/ProjectA.csproj"),
        Path("src/ProjectA/Class1.cs"),
        Path("src/ProjectB/ProjectB.csproj"),
        Path("src/ProjectB/Class2.cs"),
        Path("tests/ProjectC/ProjectC.csproj"),
        Path("tests/ProjectC/Test1.cs"),
    ]

    # Plan scopes
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce exactly 3 manifest scopes (one per project)
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 3, f"Expected 3 manifest scopes, got {len(manifest_scopes)}"

    # Verify scope slugs
    slugs = {s["slug"] for s in manifest_scopes}
    assert "src-projecta" in slugs
    assert "src-projectb" in slugs
    assert "tests-projectc" in slugs


def test_dotnet_solution_identity_from_assembly_name(tmp_path: Path) -> None:
    """Identity comes from the project's assembly name where declared, and from the project filename where it is not."""
    # Create solution
    solution_content = """Microsoft Visual Studio Solution File, Format Version 12.00
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "MyProject", "src\\MyProjectDir\\MyProject.csproj", "{11111111-1111-1111-1111-111111111111}"
EndProject
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "NoAssemblyName", "src\\NoAssemblyName\\NoAssemblyName.csproj", "{22222222-2222-2222-2222-222222222222}"
EndProject
"""
    (tmp_path / "MySolution.sln").write_text(solution_content, encoding="utf-8")

    # Create project with assembly name
    project_with_assembly_dir = tmp_path / "src" / "MyProjectDir"
    project_with_assembly_dir.mkdir(parents=True)
    project_with_assembly_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <AssemblyName>CustomAssemblyName</AssemblyName>
  </PropertyGroup>
</Project>
"""
    (project_with_assembly_dir / "MyProject.csproj").write_text(project_with_assembly_csproj, encoding="utf-8")
    (project_with_assembly_dir / "Class1.cs").write_text("", encoding="utf-8")

    # Create project without assembly name
    project_without_assembly_dir = tmp_path / "src" / "NoAssemblyName"
    project_without_assembly_dir.mkdir(parents=True)
    project_without_assembly_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
    (project_without_assembly_dir / "NoAssemblyName.csproj").write_text(project_without_assembly_csproj, encoding="utf-8")
    (project_without_assembly_dir / "Class2.cs").write_text("", encoding="utf-8")

    files = [
        Path("MySolution.sln"),
        Path("src/MyProjectDir/MyProject.csproj"),
        Path("src/MyProjectDir/Class1.cs"),
        Path("src/NoAssemblyName/NoAssemblyName.csproj"),
        Path("src/NoAssemblyName/Class2.cs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Find manifest scopes
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 2

    # First project should use assembly name
    scope_with_assembly = [s for s in manifest_scopes if "myprojectdir" in s["slug"]][0]
    assert scope_with_assembly["identity"] == "module:CustomAssemblyName"

    # Second project should use project filename (without .csproj)
    scope_without_assembly = [s for s in manifest_scopes if "noassemblyname" in s["slug"]][0]
    assert scope_without_assembly["identity"] == "module:NoAssemblyName"


def test_dotnet_solution_missing_project_skipped_with_warning(tmp_path: Path) -> None:
    """A project referenced by the solution but missing on disk is skipped with a warning rather than raising."""
    # Create solution referencing a missing project
    solution_content = """Microsoft Visual Studio Solution File, Format Version 12.00
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ExistingProject", "src\\Existing\\Existing.csproj", "{11111111-1111-1111-1111-111111111111}"
EndProject
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "MissingProject", "src\\Missing\\Missing.csproj", "{22222222-2222-2222-2222-222222222222}"
EndProject
"""
    (tmp_path / "MySolution.sln").write_text(solution_content, encoding="utf-8")

    # Create only one project (the other is missing)
    existing_dir = tmp_path / "src" / "Existing"
    existing_dir.mkdir(parents=True)
    existing_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
    (existing_dir / "Existing.csproj").write_text(existing_csproj, encoding="utf-8")
    (existing_dir / "Class1.cs").write_text("", encoding="utf-8")

    files = [
        Path("MySolution.sln"),
        Path("src/Existing/Existing.csproj"),
        Path("src/Existing/Class1.cs"),
    ]

    # Should not raise, just skip the missing project
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce only 1 manifest scope (the existing one)
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 1
    assert manifest_scopes[0]["identity"] == "module:Existing"


def test_dotnet_solution_files_outside_projects_get_scope(tmp_path: Path) -> None:
    """Files outside every project still get a scope — total coverage holds."""
    # Create solution with one project
    solution_content = """Microsoft Visual Studio Solution File, Format Version 12.00
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "MyProject", "src\\MyProject\\MyProject.csproj", "{11111111-1111-1111-1111-111111111111}"
EndProject
"""
    (tmp_path / "MySolution.sln").write_text(solution_content, encoding="utf-8")

    # Create project
    project_dir = tmp_path / "src" / "MyProject"
    project_dir.mkdir(parents=True)
    project_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
    (project_dir / "MyProject.csproj").write_text(project_csproj, encoding="utf-8")
    (project_dir / "Class1.cs").write_text("", encoding="utf-8")

    # Create files outside the project
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "README.md").write_text("# Documentation", encoding="utf-8")
    (tmp_path / "build.sh").write_text("#!/bin/bash", encoding="utf-8")

    files = [
        Path("MySolution.sln"),
        Path("src/MyProject/MyProject.csproj"),
        Path("src/MyProject/Class1.cs"),
        Path("docs/README.md"),
        Path("build.sh"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should have at least 2 scopes: 1 manifest (project) + 1+ directory (unassigned files)
    assert len(scopes) >= 2

    # Check that all files are covered
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files), f"Expected {len(files)} total files, got {total_files}"


def test_dotnet_solution_malformed_sln_falls_back(tmp_path: Path) -> None:
    """A malformed .sln file falls back to directory cut without raising."""
    # Create malformed .sln file
    (tmp_path / "Broken.sln").write_text("This is not a valid solution file", encoding="utf-8")

    # Create some files
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Program.cs").write_text("", encoding="utf-8")

    files = [
        Path("Broken.sln"),
        Path("src/Program.cs"),
    ]

    # Should fall back to directory partitioning without raising
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce directory-based scopes, not manifest scopes
    assert len(scopes) >= 1
    # All scopes should be directory-based (no manifest scopes from malformed .sln)
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 0


def test_dotnet_solution_no_sln_file_returns_empty(tmp_path: Path) -> None:
    """A repo without .sln files does not trigger .NET discovery."""
    # Create files without .sln
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Program.cs").write_text("", encoding="utf-8")

    files = [
        Path("src/Program.cs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should fall back to directory partitioning
    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "directory"


def test_dotnet_solution_empty_solution_returns_empty(tmp_path: Path) -> None:
    """A .sln file with no projects does not produce manifest scopes."""
    # Create empty solution
    solution_content = """Microsoft Visual Studio Solution File, Format Version 12.00
# Visual Studio Version 17
"""
    (tmp_path / "Empty.sln").write_text(solution_content, encoding="utf-8")

    (tmp_path / "Program.cs").write_text("", encoding="utf-8")

    files = [
        Path("Empty.sln"),
        Path("Program.cs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should fall back to directory partitioning
    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "directory"


def test_dotnet_solution_deterministic_ordering(tmp_path: Path) -> None:
    """Two calls with the same input return scopes in the same order."""
    # Create solution with three projects
    solution_content = """Microsoft Visual Studio Solution File, Format Version 12.00
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ProjectC", "ProjectC\\ProjectC.csproj", "{33333333-3333-3333-3333-333333333333}"
EndProject
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ProjectA", "ProjectA\\ProjectA.csproj", "{11111111-1111-1111-1111-111111111111}"
EndProject
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ProjectB", "ProjectB\\ProjectB.csproj", "{22222222-2222-2222-2222-222222222222}"
EndProject
"""
    (tmp_path / "Solution.sln").write_text(solution_content, encoding="utf-8")

    # Create three projects
    for name in ["ProjectC", "ProjectA", "ProjectB"]:
        project_dir = tmp_path / name
        project_dir.mkdir(parents=True)
        project_csproj = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <AssemblyName>{name}</AssemblyName>
  </PropertyGroup>
</Project>
"""
        (project_dir / f"{name}.csproj").write_text(project_csproj, encoding="utf-8")
        (project_dir / "Class1.cs").write_text("", encoding="utf-8")

    files = [
        Path("Solution.sln"),
        Path("ProjectC/ProjectC.csproj"),
        Path("ProjectC/Class1.cs"),
        Path("ProjectA/ProjectA.csproj"),
        Path("ProjectA/Class1.cs"),
        Path("ProjectB/ProjectB.csproj"),
        Path("ProjectB/Class1.cs"),
    ]

    scopes1 = plan_scopes(files, tmp_path, target_files_per_scope=1000)
    scopes2 = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should be equal and in the same order
    assert len(scopes1) == len(scopes2)
    for s1, s2 in zip(scopes1, scopes2):
        assert s1["slug"] == s2["slug"]
        assert s1["identity"] == s2["identity"]


def test_dotnet_solution_multiple_sln_files(tmp_path: Path) -> None:
    """Multiple .sln files in one repo are all processed."""
    # Create two solution files
    solution1_content = """Microsoft Visual Studio Solution File, Format Version 12.00
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ProjectA", "src\\ProjectA\\ProjectA.csproj", "{11111111-1111-1111-1111-111111111111}"
EndProject
"""
    (tmp_path / "Solution1.sln").write_text(solution1_content, encoding="utf-8")

    solution2_content = """Microsoft Visual Studio Solution File, Format Version 12.00
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "ProjectB", "src\\ProjectB\\ProjectB.csproj", "{22222222-2222-2222-2222-222222222222}"
EndProject
"""
    (tmp_path / "Solution2.sln").write_text(solution2_content, encoding="utf-8")

    # Create two projects
    project_a_dir = tmp_path / "src" / "ProjectA"
    project_a_dir.mkdir(parents=True)
    project_a_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
    (project_a_dir / "ProjectA.csproj").write_text(project_a_csproj, encoding="utf-8")
    (project_a_dir / "Class1.cs").write_text("", encoding="utf-8")

    project_b_dir = tmp_path / "src" / "ProjectB"
    project_b_dir.mkdir(parents=True)
    project_b_csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
    (project_b_dir / "ProjectB.csproj").write_text(project_b_csproj, encoding="utf-8")
    (project_b_dir / "Class2.cs").write_text("", encoding="utf-8")

    files = [
        Path("Solution1.sln"),
        Path("Solution2.sln"),
        Path("src/ProjectA/ProjectA.csproj"),
        Path("src/ProjectA/Class1.cs"),
        Path("src/ProjectB/ProjectB.csproj"),
        Path("src/ProjectB/Class2.cs"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1000)

    # Should produce 2 manifest scopes (one per project)
    manifest_scopes = [s for s in scopes if s.get("strategy") == "manifest"]
    assert len(manifest_scopes) == 2

    # Verify both projects are included
    identities = {s["identity"] for s in manifest_scopes}
    assert "module:ProjectA" in identities
    assert "module:ProjectB" in identities
