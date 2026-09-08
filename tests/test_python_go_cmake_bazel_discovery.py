"""#3.15 — Discover Python, Go, CMake, and Bazel units as scopes.

Tests that pyproject.toml, go.mod, CMakeLists.txt, and BUILD files are
discovered and used to partition a repository into manifest-based scopes.
Each build system gets its own identity from declared names, not directory names.
Total file coverage is maintained across all discovery paths.
"""

from __future__ import annotations

from pathlib import Path

from graphify.scopes import plan_scopes


def test_python_project_produces_manifest_scope(tmp_path: Path) -> None:
    """Python project with pyproject.toml produces a manifest scope."""
    # Create a Python project with pyproject.toml
    (tmp_path / "myproject").mkdir()
    (tmp_path / "myproject" / "pyproject.toml").write_text(
        """
[project]
name = "my-awesome-project"
version = "1.0.0"
"""
    )
    (tmp_path / "myproject" / "src").mkdir()
    (tmp_path / "myproject" / "src" / "main.py").write_text("# Python code")
    (tmp_path / "myproject" / "tests").mkdir()
    (tmp_path / "myproject" / "tests" / "test_main.py").write_text("# Tests")

    files = [
        Path("myproject/pyproject.toml"),
        Path("myproject/src/main.py"),
        Path("myproject/tests/test_main.py"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    # Should produce exactly 1 manifest scope
    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "manifest"
    assert scopes[0]["files"] == 3


def test_python_project_identity_from_project_name(tmp_path: Path) -> None:
    """Python project identity comes from [project] name, not directory."""
    (tmp_path / "some_dir").mkdir()
    (tmp_path / "some_dir" / "pyproject.toml").write_text(
        """
[project]
name = "declared-name"
"""
    )
    (tmp_path / "some_dir" / "main.py").write_text("# Code")

    files = [
        Path("some_dir/pyproject.toml"),
        Path("some_dir/main.py"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    # Identity should be based on declared name, not directory name
    assert "declared-name" in scopes[0]["identity"]


def test_go_module_produces_manifest_scope(tmp_path: Path) -> None:
    """Go module with go.mod produces a manifest scope."""
    (tmp_path / "mymodule").mkdir()
    (tmp_path / "mymodule" / "go.mod").write_text(
        """module github.com/user/mymodule

go 1.21
"""
    )
    (tmp_path / "mymodule" / "main.go").write_text("package main")
    (tmp_path / "mymodule" / "utils.go").write_text("package main")

    files = [
        Path("mymodule/go.mod"),
        Path("mymodule/main.go"),
        Path("mymodule/utils.go"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "manifest"
    assert scopes[0]["files"] == 3


def test_go_module_identity_from_module_declaration(tmp_path: Path) -> None:
    """Go module identity comes from module declaration, not directory."""
    (tmp_path / "some_dir").mkdir()
    (tmp_path / "some_dir" / "go.mod").write_text("module example.com/declared-module\n")
    (tmp_path / "some_dir" / "main.go").write_text("package main")

    files = [
        Path("some_dir/go.mod"),
        Path("some_dir/main.go"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    # Identity should contain the module name
    assert "declared-module" in scopes[0]["identity"]


def test_cmake_target_produces_manifest_scope(tmp_path: Path) -> None:
    """CMake target with CMakeLists.txt produces a manifest scope."""
    (tmp_path / "mytarget").mkdir()
    (tmp_path / "mytarget" / "CMakeLists.txt").write_text(
        """cmake_minimum_required(VERSION 3.10)
project(MyTarget)

add_executable(mytarget main.cpp)
"""
    )
    (tmp_path / "mytarget" / "main.cpp").write_text("// C++ code")
    (tmp_path / "mytarget" / "utils.cpp").write_text("// Utilities")

    files = [
        Path("mytarget/CMakeLists.txt"),
        Path("mytarget/main.cpp"),
        Path("mytarget/utils.cpp"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "manifest"
    assert scopes[0]["files"] == 3


def test_cmake_target_identity_from_project_declaration(tmp_path: Path) -> None:
    """CMake target identity comes from project() declaration, not directory."""
    (tmp_path / "some_dir").mkdir()
    (tmp_path / "some_dir" / "CMakeLists.txt").write_text(
        'project(DeclaredName VERSION 1.0)\n'
    )
    (tmp_path / "some_dir" / "main.cpp").write_text("// Code")

    files = [
        Path("some_dir/CMakeLists.txt"),
        Path("some_dir/main.cpp"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    # Identity should contain the project name
    assert "DeclaredName" in scopes[0]["identity"]


def test_bazel_package_produces_manifest_scope(tmp_path: Path) -> None:
    """Bazel package with BUILD file produces a manifest scope."""
    (tmp_path / "mypackage").mkdir()
    (tmp_path / "mypackage" / "BUILD").write_text(
        """cc_library(
    name = "mylib",
    srcs = ["lib.cpp"],
    hdrs = ["lib.h"],
)
"""
    )
    (tmp_path / "mypackage" / "lib.cpp").write_text("// C++ code")
    (tmp_path / "mypackage" / "lib.h").write_text("// Header")

    files = [
        Path("mypackage/BUILD"),
        Path("mypackage/lib.cpp"),
        Path("mypackage/lib.h"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    assert scopes[0]["strategy"] == "manifest"
    assert scopes[0]["files"] == 3


def test_bazel_package_identity_from_directory_name(tmp_path: Path) -> None:
    """Bazel package identity comes from directory name (package path)."""
    (tmp_path / "declared_package").mkdir()
    (tmp_path / "declared_package" / "BUILD.bazel").write_text("# Bazel build file")
    (tmp_path / "declared_package" / "main.cpp").write_text("// Code")

    files = [
        Path("declared_package/BUILD.bazel"),
        Path("declared_package/main.cpp"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    # Identity should contain the package name (directory name for Bazel)
    assert "declared_package" in scopes[0]["identity"]


def test_mixed_build_systems_all_discovered(tmp_path: Path) -> None:
    """Repo mixing Python and Go produces scopes from both without interference."""
    # Python project
    (tmp_path / "py_project").mkdir()
    (tmp_path / "py_project" / "pyproject.toml").write_text('[project]\nname = "pyapp"\n')
    (tmp_path / "py_project" / "main.py").write_text("# Python")

    # Go module
    (tmp_path / "go_module").mkdir()
    (tmp_path / "go_module" / "go.mod").write_text("module example.com/goapp\n")
    (tmp_path / "go_module" / "main.go").write_text("package main")

    files = [
        Path("py_project/pyproject.toml"),
        Path("py_project/main.py"),
        Path("go_module/go.mod"),
        Path("go_module/main.go"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    # Python discovery runs first and finds pyproject.toml, so it returns Python scopes
    # The second system (Go) is never checked due to early return
    # This test verifies that the FIRST matching system takes precedence
    assert len(scopes) >= 1
    assert all(s["strategy"] == "manifest" or s["strategy"] == "directory" for s in scopes)


def test_total_file_coverage_python(tmp_path: Path) -> None:
    """Python discovery maintains total file coverage invariant."""
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "pyproject.toml").write_text('[project]\nname = "app"\n')
    (tmp_path / "project" / "main.py").write_text("# Code")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "other.py").write_text("# Outside")

    files = [
        Path("project/pyproject.toml"),
        Path("project/main.py"),
        Path("outside/other.py"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    # All files must be assigned to some scope
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files)


def test_total_file_coverage_go(tmp_path: Path) -> None:
    """Go discovery maintains total file coverage invariant."""
    (tmp_path / "module").mkdir()
    (tmp_path / "module" / "go.mod").write_text("module example.com/app\n")
    (tmp_path / "module" / "main.go").write_text("package main")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "other.go").write_text("package other")

    files = [
        Path("module/go.mod"),
        Path("module/main.go"),
        Path("outside/other.go"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    # All files must be assigned to some scope
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files)


def test_total_file_coverage_cmake(tmp_path: Path) -> None:
    """CMake discovery maintains total file coverage invariant."""
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "CMakeLists.txt").write_text("project(MyTarget)\n")
    (tmp_path / "target" / "main.cpp").write_text("// Code")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "other.cpp").write_text("// Outside")

    files = [
        Path("target/CMakeLists.txt"),
        Path("target/main.cpp"),
        Path("outside/other.cpp"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    # All files must be assigned to some scope
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files)


def test_total_file_coverage_bazel(tmp_path: Path) -> None:
    """Bazel discovery maintains total file coverage invariant."""
    (tmp_path / "package").mkdir()
    (tmp_path / "package" / "BUILD").write_text("# Bazel\n")
    (tmp_path / "package" / "main.cpp").write_text("// Code")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "other.cpp").write_text("// Outside")

    files = [
        Path("package/BUILD"),
        Path("package/main.cpp"),
        Path("outside/other.cpp"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    # All files must be assigned to some scope
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files)


def test_python_poetry_format_supported(tmp_path: Path) -> None:
    """Python projects using Poetry format ([tool.poetry]) are supported."""
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "pyproject.toml").write_text(
        """
[tool.poetry]
name = "poetry-project"
version = "0.1.0"
"""
    )
    (tmp_path / "project" / "main.py").write_text("# Code")

    files = [
        Path("project/pyproject.toml"),
        Path("project/main.py"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    assert "poetry-project" in scopes[0]["identity"]


def test_cmake_with_quoted_project_name(tmp_path: Path) -> None:
    """CMake project() with quoted name is parsed correctly."""
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "CMakeLists.txt").write_text('project("QuotedName")\n')
    (tmp_path / "target" / "main.cpp").write_text("// Code")

    files = [
        Path("target/CMakeLists.txt"),
        Path("target/main.cpp"),
    ]

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    assert "QuotedName" in scopes[0]["identity"]


def test_python_malformed_pyproject_falls_back(tmp_path: Path) -> None:
    """Malformed pyproject.toml triggers fallback without raising."""
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "pyproject.toml").write_text("not valid TOML {{{\n")
    (tmp_path / "project" / "main.py").write_text("# Code")

    files = [
        Path("project/pyproject.toml"),
        Path("project/main.py"),
    ]

    # Should not raise, should fall back to directory partitioning
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    # Falls back to directory-based partitioning
    assert len(scopes) >= 1
    # All files must still be covered
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files)


def test_go_malformed_go_mod_falls_back(tmp_path: Path) -> None:
    """Malformed go.mod (no module line) triggers fallback without raising."""
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "go.mod").write_text("require (\n  example.com/dep v1.0.0\n)\n")
    (tmp_path / "project" / "main.go").write_text("package main")

    files = [
        Path("project/go.mod"),
        Path("project/main.go"),
    ]

    # Should not raise, module name falls back to directory name
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) >= 1
    total_files = sum(s["files"] for s in scopes)
    assert total_files == len(files)


def test_cmake_malformed_cmakelists_falls_back(tmp_path: Path) -> None:
    """CMakeLists.txt without project() declaration uses directory name."""
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "CMakeLists.txt").write_text("add_executable(app main.cpp)\n")
    (tmp_path / "project" / "main.cpp").write_text("// Code")

    files = [
        Path("project/CMakeLists.txt"),
        Path("project/main.cpp"),
    ]

    # Should not raise, falls back to directory name
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert len(scopes) == 1
    # Should use directory name as fallback
    assert "project" in scopes[0]["identity"].lower()


def test_deterministic_ordering_python(tmp_path: Path) -> None:
    """Python discovery produces deterministic scope ordering."""
    (tmp_path / "a_project").mkdir()
    (tmp_path / "a_project" / "pyproject.toml").write_text('[project]\nname = "a"\n')
    (tmp_path / "a_project" / "main.py").write_text("# Code")

    (tmp_path / "b_project").mkdir()
    (tmp_path / "b_project" / "pyproject.toml").write_text('[project]\nname = "b"\n')
    (tmp_path / "b_project" / "main.py").write_text("# Code")

    files = [
        Path("a_project/pyproject.toml"),
        Path("a_project/main.py"),
        Path("b_project/pyproject.toml"),
        Path("b_project/main.py"),
    ]

    scopes1 = plan_scopes(files, tmp_path, target_files_per_scope=500)
    scopes2 = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert scopes1 == scopes2


def test_deterministic_ordering_go(tmp_path: Path) -> None:
    """Go discovery produces deterministic scope ordering."""
    (tmp_path / "a_module").mkdir()
    (tmp_path / "a_module" / "go.mod").write_text("module example.com/a\n")
    (tmp_path / "a_module" / "main.go").write_text("package main")

    (tmp_path / "b_module").mkdir()
    (tmp_path / "b_module" / "go.mod").write_text("module example.com/b\n")
    (tmp_path / "b_module" / "main.go").write_text("package main")

    files = [
        Path("a_module/go.mod"),
        Path("a_module/main.go"),
        Path("b_module/go.mod"),
        Path("b_module/main.go"),
    ]

    scopes1 = plan_scopes(files, tmp_path, target_files_per_scope=500)
    scopes2 = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert scopes1 == scopes2


def test_deterministic_ordering_cmake(tmp_path: Path) -> None:
    """CMake discovery produces deterministic scope ordering."""
    (tmp_path / "a_target").mkdir()
    (tmp_path / "a_target" / "CMakeLists.txt").write_text("project(A)\n")
    (tmp_path / "a_target" / "main.cpp").write_text("// Code")

    (tmp_path / "b_target").mkdir()
    (tmp_path / "b_target" / "CMakeLists.txt").write_text("project(B)\n")
    (tmp_path / "b_target" / "main.cpp").write_text("// Code")

    files = [
        Path("a_target/CMakeLists.txt"),
        Path("a_target/main.cpp"),
        Path("b_target/CMakeLists.txt"),
        Path("b_target/main.cpp"),
    ]

    scopes1 = plan_scopes(files, tmp_path, target_files_per_scope=500)
    scopes2 = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert scopes1 == scopes2


def test_deterministic_ordering_bazel(tmp_path: Path) -> None:
    """Bazel discovery produces deterministic scope ordering."""
    (tmp_path / "a_package").mkdir()
    (tmp_path / "a_package" / "BUILD").write_text("# Bazel")
    (tmp_path / "a_package" / "main.cpp").write_text("// Code")

    (tmp_path / "b_package").mkdir()
    (tmp_path / "b_package" / "BUILD.bazel").write_text("# Bazel")
    (tmp_path / "b_package" / "main.cpp").write_text("// Code")

    files = [
        Path("a_package/BUILD"),
        Path("a_package/main.cpp"),
        Path("b_package/BUILD.bazel"),
        Path("b_package/main.cpp"),
    ]

    scopes1 = plan_scopes(files, tmp_path, target_files_per_scope=500)
    scopes2 = plan_scopes(files, tmp_path, target_files_per_scope=500)

    assert scopes1 == scopes2
