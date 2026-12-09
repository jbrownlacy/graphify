"""Partition planning and scope management for large repositories.

Divides a file list into scopes (partitions) by directory hierarchy, assigns
each scope a stable identity and filesystem-safe slug, and manages the
partition plan across runs.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def plan_scopes(
    files: list[Path],
    scan_root: Path,
    target_files_per_scope: int,
) -> list[dict[str, Any]]:
    """Partition a file list into manifest-based or directory-based scopes.

    Args:
        files: List of absolute or relative paths to partition
        scan_root: Root directory for the scan; paths are made relative to this
        target_files_per_scope: Target number of files per scope

    Returns:
        Ordered list of scope entries, each with:
            - slug: filesystem-safe unique identifier
            - path: relative path from scan_root to the scope directory
            - files: count of member files
            - identity: stable identifier for reconciliation
            - status: one of "pending", "building", "built", "cached", "failed"
            - strategy: "manifest" or "directory"
            - plugin: plugin name if this module belongs to a plugin (Unreal only)

    First attempts manifest-based discovery (Unreal modules via .Build.cs).
    Falls back to directory-based partitioning if no manifests are found.
    """
    if not files:
        return []

    # Normalize all paths relative to scan_root
    scan_root = scan_root.resolve()
    normalized: list[Path] = []
    for f in files:
        try:
            if f.is_absolute():
                normalized.append(f.resolve().relative_to(scan_root))
            else:
                normalized.append(f)
        except ValueError:
            # File is outside scan_root; skip it
            continue

    if not normalized:
        return []

    # Try Unreal module discovery first
    unreal_scopes = _discover_unreal_modules(
        scan_root, normalized, target_files_per_scope
    )
    if unreal_scopes:
        return unreal_scopes

    # Try npm workspace discovery
    npm_scopes = _discover_npm_workspaces(
        scan_root, normalized, target_files_per_scope
    )
    if npm_scopes:
        return npm_scopes

    # Try Cargo workspace discovery
    cargo_scopes = _discover_cargo_workspaces(
        scan_root, normalized, target_files_per_scope
    )
    if cargo_scopes:
        return cargo_scopes

    # Try .NET solution discovery
    dotnet_scopes = _discover_dotnet_solutions(
        scan_root, normalized, target_files_per_scope
    )
    if dotnet_scopes:
        return dotnet_scopes

    # Try Python project discovery
    python_scopes = _discover_python_projects(
        scan_root, normalized, target_files_per_scope
    )
    if python_scopes:
        return python_scopes

    # Try Go module discovery
    go_scopes = _discover_go_modules(
        scan_root, normalized, target_files_per_scope
    )
    if go_scopes:
        return go_scopes

    # Try CMake target discovery
    cmake_scopes = _discover_cmake_targets(
        scan_root, normalized, target_files_per_scope
    )
    if cmake_scopes:
        return cmake_scopes

    # Try Bazel package discovery
    bazel_scopes = _discover_bazel_packages(
        scan_root, normalized, target_files_per_scope
    )
    if bazel_scopes:
        return bazel_scopes

    # Fall back to directory-based partitioning
    return _partition_by_directory(
        scan_root, normalized, target_files_per_scope
    )


def _partition_by_directory(
    scan_root: Path,
    normalized: list[Path],
    target_files_per_scope: int,
) -> list[dict[str, Any]]:
    """Partition files by directory hierarchy.

    This is the original directory-based partitioning logic.
    """
    # If total files fit within target, return a single scope at the root
    if len(normalized) <= target_files_per_scope:
        scope_slug = _make_slug(scan_root.name or "root")
        scope_identity = _make_identity(scan_root, None)
        return [{
            "slug": scope_slug,
            "path": ".",
            "files": len(normalized),
            "identity": scope_identity,
            "status": "pending",
            "strategy": "directory",
        }]

    # Group files by top-level directory
    by_dir: dict[str, list[Path]] = defaultdict(list)
    for path in normalized:
        if len(path.parts) > 1:
            top_dir = path.parts[0]
            by_dir[top_dir].append(path)
        else:
            # File at root level
            by_dir["."].append(path)

    # Build scopes, splitting large directories if needed
    scopes: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    for dir_name in sorted(by_dir.keys()):
        dir_files = by_dir[dir_name]
        dir_path = Path(dir_name) if dir_name != "." else Path(".")

        # If this directory is small enough, make it one scope
        if len(dir_files) <= target_files_per_scope:
            scope = _make_scope_entry(
                scan_root, dir_path, dir_files, seen_slugs, strategy="directory"
            )
            scopes.append(scope)
        else:
            # Split the directory into sub-scopes
            sub_scopes = _split_directory(
                scan_root, dir_path, dir_files, target_files_per_scope, seen_slugs
            )
            scopes.extend(sub_scopes)

    return scopes


def _split_directory(
    scan_root: Path,
    dir_path: Path,
    files: list[Path],
    target_size: int,
    seen_slugs: set[str],
) -> list[dict[str, Any]]:
    """Split a large directory into multiple sub-scopes.

    Groups files by their next subdirectory level under dir_path.
    If no subdirectories exist (files are directly in dir_path),
    splits into batches of target_size.
    """
    # Group by next subdirectory level
    by_subdir: dict[str, list[Path]] = defaultdict(list)

    for path in files:
        # path is relative to scan_root, dir_path is the top-level dir we're splitting
        if dir_path == Path("."):
            # Splitting root - group by first component
            if len(path.parts) > 0:
                subdir = path.parts[0] if len(path.parts) > 1 else "."
                by_subdir[subdir].append(path)
            else:
                by_subdir["."].append(path)
        else:
            # Get path relative to the directory we're splitting
            try:
                rel_to_dir = path.relative_to(dir_path)
            except ValueError:
                # Path is not under dir_path
                by_subdir["."].append(path)
                continue

            if len(rel_to_dir.parts) > 1:
                # Has subdirectories under dir_path
                subdir = rel_to_dir.parts[0]
                by_subdir[subdir].append(path)
            else:
                # File directly in dir_path
                by_subdir["."].append(path)

    # If all files are directly in this directory (no subdirs to split by)
    if len(by_subdir) == 1 and "." in by_subdir:
        # Split into batches
        all_files = by_subdir["."]
        scopes: list[dict[str, Any]] = []

        # Calculate number of batches needed
        num_batches = (len(all_files) + target_size - 1) // target_size

        for batch_idx in range(num_batches):
            start = batch_idx * target_size
            end = min(start + target_size, len(all_files))
            batch_files = all_files[start:end]

            # Create scope for this batch
            base_slug = _make_slug(str(dir_path))
            if num_batches > 1:
                slug = f"{base_slug}-part{batch_idx + 1}"
            else:
                slug = base_slug

            # Ensure uniqueness
            counter = 2
            original_slug = slug
            while slug in seen_slugs:
                slug = f"{original_slug}-alt{counter}"
                counter += 1
            seen_slugs.add(slug)

            full_path = scan_root / dir_path
            identity = _make_identity(full_path, None)

            scopes.append({
                "slug": slug,
                "path": str(dir_path),
                "files": len(batch_files),
                # Batched parts share dir_path, so membership must be explicit
                # or each part would claim the whole directory.
                "member_paths": sorted(str(_p) for _p in batch_files),
                "identity": identity,
                "status": "pending",
                "strategy": "directory",
            })
        return scopes

    # Create one scope per subdirectory
    scopes = []
    for subdir_name in sorted(by_subdir.keys()):
        subdir_files = by_subdir[subdir_name]
        if subdir_name == ".":
            subdir_path = dir_path
        else:
            subdir_path = dir_path / subdir_name

        scope = _make_scope_entry(
            scan_root, subdir_path, subdir_files, seen_slugs, strategy="directory"
        )
        scopes.append(scope)

    return scopes


def _split_oversize_module(
    scan_root: Path,
    module_dir: Path,
    module_info: dict[str, Any],
    target_size: int,
    seen_slugs: set[str],
) -> list[dict[str, Any]]:
    """Split an oversize Unreal module into multiple sub-scopes.

    Args:
        scan_root: Root directory for the scan
        module_dir: Path to the module directory (relative to scan_root)
        module_info: Module information dict with files, module_name, etc.
        target_size: Target files per scope
        seen_slugs: Set of already-used slugs for collision avoidance

    Returns:
        List of sub-scope entries, each derived from the parent module
    """
    module_files = module_info["files"]
    module_name = module_info["module_name"]
    plugin = module_info.get("plugin")
    public_deps = module_info.get("public_deps", [])
    private_deps = module_info.get("private_deps", [])

    # Group files by subdirectory within the module
    # Common Unreal structure: Public/, Private/, Classes/, etc.
    by_subdir: dict[str, list[Path]] = defaultdict(list)

    for file_path in module_files:
        try:
            # Get path relative to module directory
            rel_to_module = file_path.relative_to(module_dir)
        except ValueError:
            # File not under module_dir (shouldn't happen, but be safe)
            by_subdir["."].append(file_path)
            continue

        # Group by first subdirectory under module (e.g., Public, Private)
        if len(rel_to_module.parts) > 1:
            subdir = rel_to_module.parts[0]
            by_subdir[subdir].append(file_path)
        else:
            # File directly in module root
            by_subdir["."].append(file_path)

    # Create sub-scopes
    sub_scopes: list[dict[str, Any]] = []

    # Calculate how many sub-scopes we'll need
    total_files = len(module_files)
    num_subscopes_needed = (total_files + target_size - 1) // target_size

    # Base slug for sub-scopes derived from module slug
    base_slug = _make_slug(str(module_dir))

    # If we have natural subdirectories, try to use them first
    subdirs_sorted = sorted(by_subdir.keys())

    if len(subdirs_sorted) > 1 or (len(subdirs_sorted) == 1 and subdirs_sorted[0] != "."):
        # We have subdirectories to work with
        # Batch subdirectories together until reaching target size
        current_batch_files: list[Path] = []
        subscope_idx = 1

        for subdir_name in subdirs_sorted:
            subdir_files = by_subdir[subdir_name]

            # If this single subdir exceeds target, we need to split it into batches
            if len(subdir_files) > target_size:
                # First, flush any accumulated batch
                if current_batch_files:
                    subscope_slug = f"{base_slug}-sub{subscope_idx}"
                    counter = 2
                    original_slug = subscope_slug
                    while subscope_slug in seen_slugs:
                        subscope_slug = f"{original_slug}-alt{counter}"
                        counter += 1
                    seen_slugs.add(subscope_slug)

                    sub_scope = {
                        "slug": subscope_slug,
                        "path": str(module_dir),
                        "files": len(current_batch_files),
                        # A split sub-scope shares its parent module's "path", so path-prefix
                        # matching cannot tell the batches apart and would make every
                        # sub-scope rebuild the entire module. Record the batch explicitly.
                        "member_paths": sorted(str(_p) for _p in current_batch_files),
                        "identity": f"module:{module_name}",
                        "status": "pending",
                        "strategy": "manifest",
                        "parent_module": module_name,
                        "subscope_index": subscope_idx,
                    }
                    if plugin:
                        sub_scope["plugin"] = plugin
                    if public_deps:
                        sub_scope["public_deps"] = public_deps
                    if private_deps:
                        sub_scope["private_deps"] = private_deps

                    sub_scopes.append(sub_scope)
                    current_batch_files = []
                    subscope_idx += 1

                # Now split this large subdir into batches
                sorted_subdir_files = sorted(subdir_files, key=str)
                num_batches = (len(subdir_files) + target_size - 1) // target_size

                for batch_idx in range(num_batches):
                    start = batch_idx * target_size
                    end = min(start + target_size, len(subdir_files))
                    batch = sorted_subdir_files[start:end]

                    subscope_slug = f"{base_slug}-sub{subscope_idx}"
                    counter = 2
                    original_slug = subscope_slug
                    while subscope_slug in seen_slugs:
                        subscope_slug = f"{original_slug}-alt{counter}"
                        counter += 1
                    seen_slugs.add(subscope_slug)

                    sub_scope = {
                        "slug": subscope_slug,
                        "path": str(module_dir),
                        "files": len(batch),
                        # A split sub-scope shares its parent module's "path", so path-prefix
                        # matching cannot tell the batches apart and would make every
                        # sub-scope rebuild the entire module. Record the batch explicitly.
                        "member_paths": sorted(str(_p) for _p in batch),
                        "identity": f"module:{module_name}",
                        "status": "pending",
                        "strategy": "manifest",
                        "parent_module": module_name,
                        "subscope_index": subscope_idx,
                    }
                    if plugin:
                        sub_scope["plugin"] = plugin
                    if public_deps:
                        sub_scope["public_deps"] = public_deps
                    if private_deps:
                        sub_scope["private_deps"] = private_deps

                    sub_scopes.append(sub_scope)
                    subscope_idx += 1

            else:
                # This subdir fits within target; try to batch it
                current_batch_files.extend(subdir_files)

                # If current batch reaches or exceeds target, create a sub-scope
                if len(current_batch_files) >= target_size:
                    subscope_slug = f"{base_slug}-sub{subscope_idx}"
                    counter = 2
                    original_slug = subscope_slug
                    while subscope_slug in seen_slugs:
                        subscope_slug = f"{original_slug}-alt{counter}"
                        counter += 1
                    seen_slugs.add(subscope_slug)

                    sub_scope = {
                        "slug": subscope_slug,
                        "path": str(module_dir),
                        "files": len(current_batch_files),
                        # A split sub-scope shares its parent module's "path", so path-prefix
                        # matching cannot tell the batches apart and would make every
                        # sub-scope rebuild the entire module. Record the batch explicitly.
                        "member_paths": sorted(str(_p) for _p in current_batch_files),
                        "identity": f"module:{module_name}",
                        "status": "pending",
                        "strategy": "manifest",
                        "parent_module": module_name,
                        "subscope_index": subscope_idx,
                    }
                    if plugin:
                        sub_scope["plugin"] = plugin
                    if public_deps:
                        sub_scope["public_deps"] = public_deps
                    if private_deps:
                        sub_scope["private_deps"] = private_deps

                    sub_scopes.append(sub_scope)
                    current_batch_files = []
                    subscope_idx += 1

        # Handle any remaining files in the final batch
        if current_batch_files:
            subscope_slug = f"{base_slug}-sub{subscope_idx}"
            counter = 2
            original_slug = subscope_slug
            while subscope_slug in seen_slugs:
                subscope_slug = f"{original_slug}-alt{counter}"
                counter += 1
            seen_slugs.add(subscope_slug)

            sub_scope = {
                "slug": subscope_slug,
                "path": str(module_dir),
                "files": len(current_batch_files),
                # A split sub-scope shares its parent module's "path", so path-prefix
                # matching cannot tell the batches apart and would make every
                # sub-scope rebuild the entire module. Record the batch explicitly.
                "member_paths": sorted(str(_p) for _p in current_batch_files),
                "identity": f"module:{module_name}",
                "status": "pending",
                "strategy": "manifest",
                "parent_module": module_name,
                "subscope_index": subscope_idx,
            }
            if plugin:
                sub_scope["plugin"] = plugin
            if public_deps:
                sub_scope["public_deps"] = public_deps
            if private_deps:
                sub_scope["private_deps"] = private_deps

            sub_scopes.append(sub_scope)

    else:
        # All files are in one flat directory; split into equal-sized batches
        all_files_sorted = sorted(module_files, key=str)

        for batch_idx in range(num_subscopes_needed):
            start = batch_idx * target_size
            end = min(start + target_size, total_files)
            batch_files = all_files_sorted[start:end]

            subscope_slug = f"{base_slug}-sub{batch_idx + 1}"

            counter = 2
            original_slug = subscope_slug
            while subscope_slug in seen_slugs:
                subscope_slug = f"{original_slug}-alt{counter}"
                counter += 1
            seen_slugs.add(subscope_slug)

            sub_scope = {
                "slug": subscope_slug,
                "path": str(module_dir),
                "files": len(batch_files),
                # A split sub-scope shares its parent module's "path", so path-prefix
                # matching cannot tell the batches apart and would make every
                # sub-scope rebuild the entire module. Record the batch explicitly.
                "member_paths": sorted(str(_p) for _p in batch_files),
                "identity": f"module:{module_name}",
                "status": "pending",
                "strategy": "manifest",
                "parent_module": module_name,
                "subscope_index": batch_idx + 1,
            }

            if plugin:
                sub_scope["plugin"] = plugin
            if public_deps:
                sub_scope["public_deps"] = public_deps
            if private_deps:
                sub_scope["private_deps"] = private_deps

            sub_scopes.append(sub_scope)

    return sub_scopes


def _parse_module_dependencies(content: str, dep_type: str) -> list[str]:
    """Parse module dependencies from .Build.cs content.

    Args:
        content: The .Build.cs file content
        dep_type: Either "PublicDependencyModuleNames" or "PrivateDependencyModuleNames"

    Returns:
        List of module names declared as dependencies
    """
    # Look for the dependency array declaration
    # Pattern: PublicDependencyModuleNames.AddRange(new string[] { "Module1", "Module2" });
    # or: PublicDependencyModuleNames = new string[] { "Module1", "Module2" };
    # or multiline variants

    deps: list[str] = []

    # First try to find the array initialization
    # Match patterns like: DepType.AddRange(new string[] { ... })
    # or: DepType = new string[] { ... }
    pattern = rf'{dep_type}\s*(?:\.AddRange\s*\(\s*)?(?:=\s*)?new\s+string\[\]\s*\{{([^}}]+)\}}'

    matches = re.finditer(pattern, content, re.DOTALL)
    for match in matches:
        array_content = match.group(1)
        # Extract quoted strings
        string_pattern = r'"([^"]+)"'
        deps.extend(re.findall(string_pattern, array_content))

    return deps


# Unreal generated/vendored directories, mirroring detect._UNREAL_NOISE_DIRS.
# Kept local so scopes.py has no import dependency on the (heavier) detect module.
_UNREAL_PRUNE_DIRS = frozenset({
    "Intermediate", "Binaries", "Saved", "DerivedDataCache", "ThirdParty",
    ".git", ".svn", ".hg", "node_modules",
})


def _unreal_marker_on_disk(scan_root: Path) -> bool:
    """True if *scan_root* holds a .uproject/.uplugin marker on disk.

    ``plan_scopes`` is handed the *code* file list, and ``.uproject`` /
    ``.uplugin`` are not code extensions, so they are essentially never in it.
    Detecting Unreal from that list alone therefore never fires and every Unreal
    tree silently fell through to directory partitioning. This mirrors
    ``detect._is_unreal_project``: root glob plus one level down for plugins,
    which is cheap regardless of tree size.
    """
    try:
        if next(scan_root.glob("*.uproject"), None) is not None:
            return True
        if next(scan_root.glob("*.uplugin"), None) is not None:
            return True
        for child in scan_root.iterdir():
            if not child.is_dir() or child.name in _UNREAL_PRUNE_DIRS:
                continue
            try:
                if next(child.glob("*.uplugin"), None) is not None:
                    return True
            except OSError:
                continue
    except OSError:
        pass
    return False


def _find_build_cs_on_disk(scan_root: Path) -> list[Path]:
    """Locate .Build.cs manifests under *scan_root*, relative to it.

    Only used when the caller's file list carries no manifests of its own (the
    file list is authoritative when it has them, so a normal run never pays for
    this walk). Generated/vendored trees are pruned so the walk stays
    proportional to the source tree rather than the build output.
    """
    found: list[Path] = []
    try:
        for dirpath, dirnames, filenames in os.walk(scan_root):
            dirnames[:] = [
                d for d in dirnames
                if d not in _UNREAL_PRUNE_DIRS and not d.startswith(".")
            ]
            for name in filenames:
                if name.endswith(".Build.cs"):
                    found.append(
                        Path(dirpath).joinpath(name).relative_to(scan_root)
                    )
    except (OSError, ValueError):
        return []
    # Sorted so module discovery order does not depend on filesystem order.
    return sorted(found, key=str)


def _discover_unreal_modules(
    scan_root: Path,
    files: list[Path],
    target_files_per_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Discover Unreal Engine modules from .Build.cs files.

    Returns an empty list if no Unreal project is detected.
    Returns a list of scope entries if Unreal modules are found.

    Args:
        scan_root: Root directory for the scan
        files: List of files to partition
        target_files_per_scope: If provided, modules exceeding this size will be
                                split into sub-scopes
    """
    # Look for .uproject or .uplugin files to confirm this is an Unreal project.
    # The file list is checked first (free), then the filesystem, because the
    # caller passes only code files and .uproject is not a code extension.
    is_unreal = any(
        str(f).endswith((".uproject", ".uplugin")) for f in files
    ) or _unreal_marker_on_disk(scan_root)

    if not is_unreal:
        return []

    # Find all .Build.cs files
    build_cs_files: list[Path] = [
        f for f in files if str(f).endswith(".Build.cs")
    ]

    if not build_cs_files:
        # The file list carried no manifests (filtered out, or the caller passed
        # only the sources it wants partitioned). Fall back to the tree itself.
        build_cs_files = _find_build_cs_on_disk(scan_root)

    if not build_cs_files:
        return []

    # Build a mapping of module directories to their files
    module_map: dict[Path, dict[str, Any]] = {}
    seen_slugs: set[str] = set()

    for build_cs in build_cs_files:
        # Module directory is the parent of the .Build.cs file
        module_dir = build_cs.parent

        # Extract module name from the .Build.cs filename. Path.stem strips only
        # the final suffix, so "MyGame.Build.cs" leaves "MyGame.Build" -- drop the
        # trailing ".Build" too. Only reached when the file body cannot be parsed;
        # a readable one takes the name from "public class X : ModuleRules" below.
        module_name = build_cs.stem.removesuffix(".Build")

        # Try to parse the module name and dependencies from the file content
        public_deps: list[str] = []
        private_deps: list[str] = []
        try:
            build_cs_path = scan_root / build_cs
            if build_cs_path.exists():
                content = build_cs_path.read_text(encoding="utf-8", errors="ignore")
                # Look for "public class ModuleName : ModuleRules"
                match = re.search(r'public\s+class\s+(\w+)\s*:', content)
                if match:
                    module_name = match.group(1)

                # Extract PublicDependencyModuleNames
                public_deps = _parse_module_dependencies(content, "PublicDependencyModuleNames")
                # Extract PrivateDependencyModuleNames
                private_deps = _parse_module_dependencies(content, "PrivateDependencyModuleNames")
        except Exception:
            # If parsing fails, use the filename stem as module name
            pass

        # Determine if this module belongs to a plugin
        plugin_name = None
        parts = module_dir.parts
        if "Plugins" in parts:
            # Find the plugin name (directory after Plugins/)
            try:
                plugin_idx = parts.index("Plugins")
                if plugin_idx + 1 < len(parts):
                    plugin_name = parts[plugin_idx + 1]
            except ValueError:
                pass

        module_map[module_dir] = {
            "module_name": module_name,
            "plugin": plugin_name,
            "build_cs": build_cs,
            "files": [],
            "public_deps": public_deps,
            "private_deps": private_deps,
        }

    # Assign files to modules.
    #
    # Scanning every module per file is O(files x modules) and raises a
    # ValueError on each miss. A full Unreal engine tree is ~96,000 files and
    # ~2,260 modules, so that is on the order of 10^8 raised exceptions and it
    # dominates planning (measured: still running after 29 minutes, versus the
    # whole rest of the build). Walking each file's own parent chain instead is
    # O(files x path-depth) using plain dict lookups.
    #
    # Nearest parent first also means the most specific module wins when module
    # directories nest, which is what "which module owns this file" should mean.
    unassigned_files: list[Path] = []

    for file in files:
        module_info = None
        for parent in file.parents:
            module_info = module_map.get(parent)
            if module_info is not None:
                break

        if module_info is not None:
            module_info["files"].append(file)
        else:
            unassigned_files.append(file)

    # Build scope entries for each module
    scopes: list[dict[str, Any]] = []

    for module_dir, module_info in sorted(module_map.items()):
        if not module_info["files"]:
            # Skip empty modules
            continue

        module_files = module_info["files"]
        module_file_count = len(module_files)

        # Check if this module needs to be split
        if target_files_per_scope and module_file_count > target_files_per_scope:
            # Split this oversize module into sub-scopes
            sub_scopes = _split_oversize_module(
                scan_root=scan_root,
                module_dir=module_dir,
                module_info=module_info,
                target_size=target_files_per_scope,
                seen_slugs=seen_slugs,
            )
            scopes.extend(sub_scopes)
        else:
            # Module is within target size; create a single scope
            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=module_dir,
                files=module_files,
                seen_slugs=seen_slugs,
                module_name=module_info["module_name"],
                plugin=module_info["plugin"],
                strategy="manifest",
                public_deps=module_info["public_deps"],
                private_deps=module_info["private_deps"],
            )
            scopes.append(scope)

    # Handle unassigned files by creating a catch-all scope
    if unassigned_files:
        # Group unassigned files by their top-level directory
        by_dir: dict[str, list[Path]] = defaultdict(list)
        for f in unassigned_files:
            if len(f.parts) > 1:
                top_dir = f.parts[0]
                by_dir[top_dir].append(f)
            else:
                by_dir["."].append(f)

        # Create scopes for unassigned files
        for dir_name in sorted(by_dir.keys()):
            dir_files = by_dir[dir_name]
            dir_path = Path(dir_name) if dir_name != "." else Path(".")

            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=dir_path,
                files=dir_files,
                seen_slugs=seen_slugs,
                strategy="directory",
            )
            scopes.append(scope)

    return scopes


def _discover_cargo_workspaces(
    scan_root: Path,
    files: list[Path],
    target_files_per_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Discover Cargo workspace members from Cargo.toml.

    Returns an empty list if no Cargo workspace is detected.
    Returns a list of scope entries if workspace members are found.

    Args:
        scan_root: Root directory for the scan
        files: List of files to partition
        target_files_per_scope: If provided, large workspace members will be
                                split into sub-scopes (not implemented yet)
    """
    # Look for root Cargo.toml
    root_cargo_toml = None
    for f in files:
        if str(f) == "Cargo.toml" or f == Path("Cargo.toml"):
            root_cargo_toml = f
            break

    if not root_cargo_toml:
        return []

    # Try to read and parse Cargo.toml
    try:
        cargo_toml_path = scan_root / root_cargo_toml
        if not cargo_toml_path.exists():
            return []

        content = cargo_toml_path.read_text(encoding="utf-8", errors="ignore")

        # Parse TOML - use tomli for Python < 3.11, tomllib for >= 3.11
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib

        cargo_data = tomllib.loads(content)

        # Check for workspace declaration
        workspace = cargo_data.get("workspace")
        if not workspace:
            return []

        # Get members list
        members = workspace.get("members")
        if not members or not isinstance(members, list):
            return []

        if not members:
            return []

    except (Exception,):
        # Malformed Cargo.toml - fall back to directory cut without raising
        return []

    # Find all workspace member Cargo.toml files matching the member patterns
    # Members can contain globs like "crates/*" or specific paths like "foo"
    import glob as glob_module

    workspace_members: dict[Path, dict[str, Any]] = {}

    for member_pattern in members:
        # Expand the glob pattern relative to scan_root
        # Member patterns are paths, not package.json paths, so we need to append Cargo.toml
        glob_pattern = str(scan_root / member_pattern / "Cargo.toml")
        matched_paths = glob_module.glob(glob_pattern)

        for matched_path_str in matched_paths:
            matched_path = Path(matched_path_str)

            # Get path relative to scan_root
            try:
                rel_path = matched_path.relative_to(scan_root)
            except ValueError:
                continue

            # Skip the root Cargo.toml
            if rel_path == root_cargo_toml:
                continue

            # Parse the workspace member's Cargo.toml to get its package name
            try:
                member_content = matched_path.read_text(encoding="utf-8", errors="ignore")
                try:
                    import tomllib
                except ImportError:
                    import tomli as tomllib

                member_data = tomllib.loads(member_content)
                package_section = member_data.get("package", {})
                package_name = package_section.get("name", rel_path.parent.name)
            except (Exception,):
                # Use directory name if Cargo.toml is malformed
                package_name = rel_path.parent.name

            # Workspace member directory is the parent of Cargo.toml
            member_dir = rel_path.parent

            workspace_members[member_dir] = {
                "package_name": package_name,
                "cargo_toml": rel_path,
                "files": [],
            }

    if not workspace_members:
        return []

    # Assign files to workspace members
    unassigned_files: list[Path] = []
    seen_slugs: set[str] = set()

    for file in files:
        assigned = False

        # Check if this file belongs to any workspace member
        for member_dir, member_info in workspace_members.items():
            try:
                # Check if file is under this member directory
                file.relative_to(member_dir)
                member_info["files"].append(file)
                assigned = True
                break
            except ValueError:
                # File is not under this member
                continue

        if not assigned:
            unassigned_files.append(file)

    # Build scope entries for each workspace member
    scopes: list[dict[str, Any]] = []

    for member_dir, member_info in sorted(workspace_members.items()):
        if not member_info["files"]:
            # Skip empty members
            continue

        scope = _make_scope_entry(
            scan_root=scan_root,
            scope_path=member_dir,
            files=member_info["files"],
            seen_slugs=seen_slugs,
            module_name=member_info["package_name"],
            strategy="manifest",
        )
        scopes.append(scope)

    # Handle unassigned files by creating catch-all scopes
    if unassigned_files:
        # Group unassigned files by their top-level directory
        by_dir: dict[str, list[Path]] = defaultdict(list)
        for f in unassigned_files:
            if len(f.parts) > 1:
                top_dir = f.parts[0]
                by_dir[top_dir].append(f)
            else:
                by_dir["."].append(f)

        # Create scopes for unassigned files
        for dir_name in sorted(by_dir.keys()):
            dir_files = by_dir[dir_name]
            dir_path = Path(dir_name) if dir_name != "." else Path(".")

            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=dir_path,
                files=dir_files,
                seen_slugs=seen_slugs,
                strategy="directory",
            )
            scopes.append(scope)

    return scopes


def _discover_dotnet_solutions(
    scan_root: Path,
    files: list[Path],
    target_files_per_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Discover .NET solution projects from .sln files.

    Returns an empty list if no .NET solution is detected.
    Returns a list of scope entries if solution projects are found.

    Args:
        scan_root: Root directory for the scan
        files: List of files to partition
        target_files_per_scope: If provided, large projects will be
                                split into sub-scopes (not implemented yet)
    """
    # Look for .sln files (could be multiple solutions in one repo)
    solution_files: list[Path] = []
    for f in files:
        if f.suffix.lower() == ".sln":
            solution_files.append(f)

    if not solution_files:
        return []

    # Parse all solution files and collect projects
    all_projects: dict[Path, dict[str, Any]] = {}

    for sln_file in solution_files:
        try:
            sln_path = scan_root / sln_file
            if not sln_path.exists():
                continue

            content = sln_path.read_text(encoding="utf-8", errors="ignore")

            # Parse .sln file format - look for Project lines
            # Format: Project("{GUID}") = "ProjectName", "path\to\Project.csproj", "{GUID}"
            import re
            project_pattern = r'Project\("[^"]*"\)\s*=\s*"([^"]+)"\s*,\s*"([^"]+)"'

            for match in re.finditer(project_pattern, content):
                project_name = match.group(1)
                project_path_str = match.group(2)

                # Normalize path separators (solution files use backslashes)
                project_path_str = project_path_str.replace("\\", "/")
                project_path = Path(project_path_str)

                # Make path relative to scan_root (it's relative to .sln location)
                if sln_file.parent != Path("."):
                    project_path = sln_file.parent / project_path

                # Normalize to avoid duplicates
                try:
                    abs_project_path = (scan_root / project_path).resolve()
                    rel_project_path = abs_project_path.relative_to(scan_root.resolve())
                except (ValueError, OSError):
                    continue

                # Check if project file exists
                if not (scan_root / rel_project_path).exists():
                    # Project referenced but missing - skip with warning (requirement)
                    # In production, could log a warning here
                    continue

                # Get project directory
                project_dir = rel_project_path.parent

                if project_dir not in all_projects:
                    # Try to extract assembly name from project file
                    assembly_name = None
                    try:
                        proj_file_path = scan_root / rel_project_path
                        proj_content = proj_file_path.read_text(encoding="utf-8", errors="ignore")

                        # Look for <AssemblyName>...</AssemblyName>
                        assembly_match = re.search(r'<AssemblyName>([^<]+)</AssemblyName>', proj_content)
                        if assembly_match:
                            assembly_name = assembly_match.group(1)
                    except (Exception,):
                        pass

                    # Fall back to project filename (without extension) if no assembly name
                    if not assembly_name:
                        assembly_name = rel_project_path.stem

                    all_projects[project_dir] = {
                        "assembly_name": assembly_name,
                        "project_file": rel_project_path,
                        "files": [],
                    }

        except (Exception,):
            # Malformed .sln file - skip and continue
            continue

    if not all_projects:
        return []

    # Assign files to projects
    unassigned_files: list[Path] = []
    seen_slugs: set[str] = set()

    for file in files:
        assigned = False

        # Check if this file belongs to any project
        for project_dir, project_info in all_projects.items():
            try:
                # Check if file is under this project directory
                file.relative_to(project_dir)
                project_info["files"].append(file)
                assigned = True
                break
            except ValueError:
                # File is not under this project
                continue

        if not assigned:
            unassigned_files.append(file)

    # Build scope entries for each project
    scopes: list[dict[str, Any]] = []

    for project_dir, project_info in sorted(all_projects.items()):
        if not project_info["files"]:
            # Skip empty projects
            continue

        scope = _make_scope_entry(
            scan_root=scan_root,
            scope_path=project_dir,
            files=project_info["files"],
            seen_slugs=seen_slugs,
            module_name=project_info["assembly_name"],
            strategy="manifest",
        )
        scopes.append(scope)

    # Handle unassigned files by creating catch-all scopes
    if unassigned_files:
        # Group unassigned files by their top-level directory
        by_dir: dict[str, list[Path]] = defaultdict(list)
        for f in unassigned_files:
            if len(f.parts) > 1:
                top_dir = f.parts[0]
                by_dir[top_dir].append(f)
            else:
                by_dir["."].append(f)

        # Create scopes for unassigned files
        for dir_name in sorted(by_dir.keys()):
            dir_files = by_dir[dir_name]
            dir_path = Path(dir_name) if dir_name != "." else Path(".")

            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=dir_path,
                files=dir_files,
                seen_slugs=seen_slugs,
                strategy="directory",
            )
            scopes.append(scope)

    return scopes


def _discover_python_projects(
    scan_root: Path,
    files: list[Path],
    target_files_per_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Discover Python projects from pyproject.toml files.

    Returns an empty list if no Python projects are detected.
    Returns a list of scope entries if projects are found.

    Args:
        scan_root: Root directory for the scan
        files: List of files to partition
        target_files_per_scope: If provided, large projects will be
                                split into sub-scopes (not implemented yet)
    """
    # Look for pyproject.toml files (could be multiple projects in one repo)
    project_files: list[Path] = []
    for f in files:
        if f.name == "pyproject.toml":
            project_files.append(f)

    if not project_files:
        return []

    # Parse all pyproject.toml files and collect projects
    all_projects: dict[Path, dict[str, Any]] = {}

    for proj_file in project_files:
        try:
            proj_path = scan_root / proj_file
            if not proj_path.exists():
                continue

            content = proj_path.read_text(encoding="utf-8", errors="ignore")

            # Parse TOML - use tomllib for Python >= 3.11, tomli for < 3.11
            try:
                import tomllib
            except ImportError:
                import tomli as tomllib

            proj_data = tomllib.loads(content)

            # Try to extract project name from [project] or [tool.poetry] sections
            project_name = None

            # Standard PEP 621 format: [project] section
            if "project" in proj_data:
                project_name = proj_data["project"].get("name")

            # Poetry format: [tool.poetry] section
            if not project_name and "tool" in proj_data and "poetry" in proj_data["tool"]:
                project_name = proj_data["tool"]["poetry"].get("name")

            # Fall back to directory name if no name found
            if not project_name:
                project_name = proj_file.parent.name if proj_file.parent != Path(".") else "root"

            # Project directory is the parent of pyproject.toml
            project_dir = proj_file.parent if proj_file.parent != Path(".") else Path(".")

            all_projects[project_dir] = {
                "project_name": project_name,
                "pyproject_toml": proj_file,
                "files": [],
            }

        except (Exception,):
            # Malformed pyproject.toml - fall back without raising
            continue

    if not all_projects:
        return []

    # Assign files to projects
    unassigned_files: list[Path] = []
    seen_slugs: set[str] = set()

    for file in files:
        assigned = False

        # Check if this file belongs to any project
        for project_dir, project_info in all_projects.items():
            try:
                # Check if file is under this project directory
                if project_dir == Path("."):
                    # Root project - needs special handling
                    # Only assign if no other deeper project claims it
                    assigned_to_deeper = False
                    for other_dir in all_projects.keys():
                        if other_dir != Path("."):
                            try:
                                file.relative_to(other_dir)
                                assigned_to_deeper = True
                                break
                            except ValueError:
                                continue

                    if not assigned_to_deeper:
                        project_info["files"].append(file)
                        assigned = True
                        break
                else:
                    file.relative_to(project_dir)
                    project_info["files"].append(file)
                    assigned = True
                    break
            except ValueError:
                # File is not under this project
                continue

        if not assigned:
            unassigned_files.append(file)

    # Build scope entries for each project
    scopes: list[dict[str, Any]] = []

    for project_dir, project_info in sorted(all_projects.items()):
        if not project_info["files"]:
            # Skip empty projects
            continue

        scope = _make_scope_entry(
            scan_root=scan_root,
            scope_path=project_dir,
            files=project_info["files"],
            seen_slugs=seen_slugs,
            module_name=project_info["project_name"],
            strategy="manifest",
        )
        scopes.append(scope)

    # Handle unassigned files by creating catch-all scopes
    if unassigned_files:
        # Group unassigned files by their top-level directory
        by_dir: dict[str, list[Path]] = defaultdict(list)
        for f in unassigned_files:
            if len(f.parts) > 1:
                top_dir = f.parts[0]
                by_dir[top_dir].append(f)
            else:
                by_dir["."].append(f)

        # Create scopes for unassigned files
        for dir_name in sorted(by_dir.keys()):
            dir_files = by_dir[dir_name]
            dir_path = Path(dir_name) if dir_name != "." else Path(".")

            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=dir_path,
                files=dir_files,
                seen_slugs=seen_slugs,
                strategy="directory",
            )
            scopes.append(scope)

    return scopes


def _discover_go_modules(
    scan_root: Path,
    files: list[Path],
    target_files_per_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Discover Go modules from go.mod files.

    Returns an empty list if no Go modules are detected.
    Returns a list of scope entries if modules are found.

    Args:
        scan_root: Root directory for the scan
        files: List of files to partition
        target_files_per_scope: If provided, large modules will be
                                split into sub-scopes (not implemented yet)
    """
    # Look for go.mod files (could be multiple modules in one repo)
    module_files: list[Path] = []
    for f in files:
        if f.name == "go.mod":
            module_files.append(f)

    if not module_files:
        return []

    # Parse all go.mod files and collect modules
    all_modules: dict[Path, dict[str, Any]] = {}

    for mod_file in module_files:
        try:
            mod_path = scan_root / mod_file
            if not mod_path.exists():
                continue

            content = mod_path.read_text(encoding="utf-8", errors="ignore")

            # Parse go.mod - extract module name from first line
            # Format: module example.com/mymodule
            module_name = None
            for line in content.splitlines():
                line = line.strip()
                if line.startswith("module "):
                    module_name = line[7:].strip()  # Remove "module " prefix
                    break

            # Fall back to directory name if no module declaration found
            if not module_name:
                module_name = mod_file.parent.name if mod_file.parent != Path(".") else "root"

            # Module directory is the parent of go.mod
            module_dir = mod_file.parent if mod_file.parent != Path(".") else Path(".")

            all_modules[module_dir] = {
                "module_name": module_name,
                "go_mod": mod_file,
                "files": [],
            }

        except (Exception,):
            # Malformed go.mod - fall back without raising
            continue

    if not all_modules:
        return []

    # Assign files to modules
    unassigned_files: list[Path] = []
    seen_slugs: set[str] = set()

    for file in files:
        assigned = False

        # Check if this file belongs to any module
        for module_dir, module_info in all_modules.items():
            try:
                # Check if file is under this module directory
                if module_dir == Path("."):
                    # Root module - needs special handling
                    assigned_to_deeper = False
                    for other_dir in all_modules.keys():
                        if other_dir != Path("."):
                            try:
                                file.relative_to(other_dir)
                                assigned_to_deeper = True
                                break
                            except ValueError:
                                continue

                    if not assigned_to_deeper:
                        module_info["files"].append(file)
                        assigned = True
                        break
                else:
                    file.relative_to(module_dir)
                    module_info["files"].append(file)
                    assigned = True
                    break
            except ValueError:
                # File is not under this module
                continue

        if not assigned:
            unassigned_files.append(file)

    # Build scope entries for each module
    scopes: list[dict[str, Any]] = []

    for module_dir, module_info in sorted(all_modules.items()):
        if not module_info["files"]:
            # Skip empty modules
            continue

        scope = _make_scope_entry(
            scan_root=scan_root,
            scope_path=module_dir,
            files=module_info["files"],
            seen_slugs=seen_slugs,
            module_name=module_info["module_name"],
            strategy="manifest",
        )
        scopes.append(scope)

    # Handle unassigned files by creating catch-all scopes
    if unassigned_files:
        # Group unassigned files by their top-level directory
        by_dir: dict[str, list[Path]] = defaultdict(list)
        for f in unassigned_files:
            if len(f.parts) > 1:
                top_dir = f.parts[0]
                by_dir[top_dir].append(f)
            else:
                by_dir["."].append(f)

        # Create scopes for unassigned files
        for dir_name in sorted(by_dir.keys()):
            dir_files = by_dir[dir_name]
            dir_path = Path(dir_name) if dir_name != "." else Path(".")

            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=dir_path,
                files=dir_files,
                seen_slugs=seen_slugs,
                strategy="directory",
            )
            scopes.append(scope)

    return scopes


def _discover_cmake_targets(
    scan_root: Path,
    files: list[Path],
    target_files_per_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Discover CMake targets from CMakeLists.txt files.

    Returns an empty list if no CMake targets are detected.
    Returns a list of scope entries if targets are found.

    Args:
        scan_root: Root directory for the scan
        files: List of files to partition
        target_files_per_scope: If provided, large targets will be
                                split into sub-scopes (not implemented yet)
    """
    # Look for CMakeLists.txt files
    cmake_files: list[Path] = []
    for f in files:
        if f.name == "CMakeLists.txt":
            cmake_files.append(f)

    if not cmake_files:
        return []

    # Parse all CMakeLists.txt files and collect projects/targets
    all_targets: dict[Path, dict[str, Any]] = {}

    for cmake_file in cmake_files:
        try:
            cmake_path = scan_root / cmake_file
            if not cmake_path.exists():
                continue

            content = cmake_path.read_text(encoding="utf-8", errors="ignore")

            # Parse CMakeLists.txt - look for project() declarations
            # Format: project(MyProject) or project(MyProject VERSION 1.0)
            target_name = None
            for line in content.splitlines():
                line = line.strip()
                # Match project(...) declarations
                if line.startswith("project(") or " project(" in line:
                    # Extract project name from project(Name ...) or project("Name" ...)
                    match = re.search(r'project\s*\(\s*"?([A-Za-z0-9_-]+)"?', line, re.IGNORECASE)
                    if match:
                        target_name = match.group(1)
                        break

            # Fall back to directory name if no project declaration found
            if not target_name:
                target_name = cmake_file.parent.name if cmake_file.parent != Path(".") else "root"

            # Target directory is the parent of CMakeLists.txt
            target_dir = cmake_file.parent if cmake_file.parent != Path(".") else Path(".")

            all_targets[target_dir] = {
                "target_name": target_name,
                "cmake_file": cmake_file,
                "files": [],
            }

        except (Exception,):
            # Malformed CMakeLists.txt - fall back without raising
            continue

    if not all_targets:
        return []

    # Assign files to targets
    unassigned_files: list[Path] = []
    seen_slugs: set[str] = set()

    for file in files:
        assigned = False

        # Check if this file belongs to any target
        for target_dir, target_info in all_targets.items():
            try:
                # Check if file is under this target directory
                if target_dir == Path("."):
                    # Root target - needs special handling
                    assigned_to_deeper = False
                    for other_dir in all_targets.keys():
                        if other_dir != Path("."):
                            try:
                                file.relative_to(other_dir)
                                assigned_to_deeper = True
                                break
                            except ValueError:
                                continue

                    if not assigned_to_deeper:
                        target_info["files"].append(file)
                        assigned = True
                        break
                else:
                    file.relative_to(target_dir)
                    target_info["files"].append(file)
                    assigned = True
                    break
            except ValueError:
                # File is not under this target
                continue

        if not assigned:
            unassigned_files.append(file)

    # Build scope entries for each target
    scopes: list[dict[str, Any]] = []

    for target_dir, target_info in sorted(all_targets.items()):
        if not target_info["files"]:
            # Skip empty targets
            continue

        scope = _make_scope_entry(
            scan_root=scan_root,
            scope_path=target_dir,
            files=target_info["files"],
            seen_slugs=seen_slugs,
            module_name=target_info["target_name"],
            strategy="manifest",
        )
        scopes.append(scope)

    # Handle unassigned files by creating catch-all scopes
    if unassigned_files:
        # Group unassigned files by their top-level directory
        by_dir: dict[str, list[Path]] = defaultdict(list)
        for f in unassigned_files:
            if len(f.parts) > 1:
                top_dir = f.parts[0]
                by_dir[top_dir].append(f)
            else:
                by_dir["."].append(f)

        # Create scopes for unassigned files
        for dir_name in sorted(by_dir.keys()):
            dir_files = by_dir[dir_name]
            dir_path = Path(dir_name) if dir_name != "." else Path(".")

            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=dir_path,
                files=dir_files,
                seen_slugs=seen_slugs,
                strategy="directory",
            )
            scopes.append(scope)

    return scopes


def _discover_bazel_packages(
    scan_root: Path,
    files: list[Path],
    target_files_per_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Discover Bazel packages from BUILD files.

    Returns an empty list if no Bazel packages are detected.
    Returns a list of scope entries if packages are found.

    Args:
        scan_root: Root directory for the scan
        files: List of files to partition
        target_files_per_scope: If provided, large packages will be
                                split into sub-scopes (not implemented yet)
    """
    # Look for BUILD or BUILD.bazel files
    build_files: list[Path] = []
    for f in files:
        if f.name in ("BUILD", "BUILD.bazel"):
            build_files.append(f)

    if not build_files:
        return []

    # Each BUILD file defines a Bazel package
    # The package name is the directory path
    all_packages: dict[Path, dict[str, Any]] = {}

    for build_file in build_files:
        try:
            # Package directory is the parent of BUILD file
            package_dir = build_file.parent if build_file.parent != Path(".") else Path(".")

            # Package name is the directory path, or "root" for root package
            if package_dir == Path("."):
                package_name = "root"
            else:
                # Use the last component of the path as package name
                package_name = package_dir.name

            all_packages[package_dir] = {
                "package_name": package_name,
                "build_file": build_file,
                "files": [],
            }

        except (Exception,):
            # Any error - fall back without raising
            continue

    if not all_packages:
        return []

    # Assign files to packages
    unassigned_files: list[Path] = []
    seen_slugs: set[str] = set()

    for file in files:
        assigned = False

        # Check if this file belongs to any package
        for package_dir, package_info in all_packages.items():
            try:
                # Check if file is under this package directory
                if package_dir == Path("."):
                    # Root package - needs special handling
                    assigned_to_deeper = False
                    for other_dir in all_packages.keys():
                        if other_dir != Path("."):
                            try:
                                file.relative_to(other_dir)
                                assigned_to_deeper = True
                                break
                            except ValueError:
                                continue

                    if not assigned_to_deeper:
                        package_info["files"].append(file)
                        assigned = True
                        break
                else:
                    file.relative_to(package_dir)
                    package_info["files"].append(file)
                    assigned = True
                    break
            except ValueError:
                # File is not under this package
                continue

        if not assigned:
            unassigned_files.append(file)

    # Build scope entries for each package
    scopes: list[dict[str, Any]] = []

    for package_dir, package_info in sorted(all_packages.items()):
        if not package_info["files"]:
            # Skip empty packages
            continue

        scope = _make_scope_entry(
            scan_root=scan_root,
            scope_path=package_dir,
            files=package_info["files"],
            seen_slugs=seen_slugs,
            module_name=package_info["package_name"],
            strategy="manifest",
        )
        scopes.append(scope)

    # Handle unassigned files by creating catch-all scopes
    if unassigned_files:
        # Group unassigned files by their top-level directory
        by_dir: dict[str, list[Path]] = defaultdict(list)
        for f in unassigned_files:
            if len(f.parts) > 1:
                top_dir = f.parts[0]
                by_dir[top_dir].append(f)
            else:
                by_dir["."].append(f)

        # Create scopes for unassigned files
        for dir_name in sorted(by_dir.keys()):
            dir_files = by_dir[dir_name]
            dir_path = Path(dir_name) if dir_name != "." else Path(".")

            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=dir_path,
                files=dir_files,
                seen_slugs=seen_slugs,
                strategy="directory",
            )
            scopes.append(scope)

    return scopes


def _discover_npm_workspaces(
    scan_root: Path,
    files: list[Path],
    target_files_per_scope: int | None = None,
) -> list[dict[str, Any]]:
    """Discover npm workspace members from package.json.

    Returns an empty list if no npm workspace is detected.
    Returns a list of scope entries if workspace members are found.

    Args:
        scan_root: Root directory for the scan
        files: List of files to partition
        target_files_per_scope: If provided, large workspace members will be
                                split into sub-scopes (not implemented yet)
    """
    # Look for root package.json
    root_package_json = None
    for f in files:
        if str(f) == "package.json" or f == Path("package.json"):
            root_package_json = f
            break

    if not root_package_json:
        return []

    # Try to read and parse package.json
    try:
        package_json_path = scan_root / root_package_json
        if not package_json_path.exists():
            return []

        content = package_json_path.read_text(encoding="utf-8", errors="ignore")
        package_data = json.loads(content)

        # Check for workspaces declaration
        workspaces = package_data.get("workspaces")
        if not workspaces:
            return []

        # workspaces can be either an array of patterns or an object with "packages" key
        patterns: list[str] = []
        if isinstance(workspaces, list):
            patterns = workspaces
        elif isinstance(workspaces, dict) and "packages" in workspaces:
            patterns = workspaces["packages"]
        else:
            return []

        if not patterns:
            return []

    except (json.JSONDecodeError, OSError, Exception):
        # Malformed package.json - fall back to directory cut without raising
        return []

    # Find all workspace member package.json files matching the patterns
    # Patterns can contain globs like "packages/*" or specific paths
    import glob as glob_module

    workspace_members: dict[Path, dict[str, Any]] = {}

    for pattern in patterns:
        # Expand the glob pattern relative to scan_root
        glob_pattern = str(scan_root / pattern / "package.json")
        matched_paths = glob_module.glob(glob_pattern)

        for matched_path_str in matched_paths:
            matched_path = Path(matched_path_str)

            # Get path relative to scan_root
            try:
                rel_path = matched_path.relative_to(scan_root)
            except ValueError:
                continue

            # Skip the root package.json
            if rel_path == root_package_json:
                continue

            # Parse the workspace member's package.json to get its name
            try:
                member_content = matched_path.read_text(encoding="utf-8", errors="ignore")
                member_data = json.loads(member_content)
                package_name = member_data.get("name", rel_path.parent.name)
            except (json.JSONDecodeError, OSError, Exception):
                # Use directory name if package.json is malformed
                package_name = rel_path.parent.name

            # Workspace member directory is the parent of package.json
            member_dir = rel_path.parent

            workspace_members[member_dir] = {
                "package_name": package_name,
                "package_json": rel_path,
                "files": [],
            }

    if not workspace_members:
        return []

    # Assign files to workspace members
    unassigned_files: list[Path] = []
    seen_slugs: set[str] = set()

    for file in files:
        assigned = False

        # Check if this file belongs to any workspace member
        for member_dir, member_info in workspace_members.items():
            try:
                # Check if file is under this member directory
                file.relative_to(member_dir)
                member_info["files"].append(file)
                assigned = True
                break
            except ValueError:
                # File is not under this member
                continue

        if not assigned:
            unassigned_files.append(file)

    # Build scope entries for each workspace member
    scopes: list[dict[str, Any]] = []

    for member_dir, member_info in sorted(workspace_members.items()):
        if not member_info["files"]:
            # Skip empty members
            continue

        scope = _make_scope_entry(
            scan_root=scan_root,
            scope_path=member_dir,
            files=member_info["files"],
            seen_slugs=seen_slugs,
            module_name=member_info["package_name"],
            strategy="manifest",
        )
        scopes.append(scope)

    # Handle unassigned files by creating catch-all scopes
    if unassigned_files:
        # Group unassigned files by their top-level directory
        by_dir: dict[str, list[Path]] = defaultdict(list)
        for f in unassigned_files:
            if len(f.parts) > 1:
                top_dir = f.parts[0]
                by_dir[top_dir].append(f)
            else:
                by_dir["."].append(f)

        # Create scopes for unassigned files
        for dir_name in sorted(by_dir.keys()):
            dir_files = by_dir[dir_name]
            dir_path = Path(dir_name) if dir_name != "." else Path(".")

            scope = _make_scope_entry(
                scan_root=scan_root,
                scope_path=dir_path,
                files=dir_files,
                seen_slugs=seen_slugs,
                strategy="directory",
            )
            scopes.append(scope)

    return scopes


def _make_scope_entry(
    scan_root: Path,
    scope_path: Path,
    files: list[Path],
    seen_slugs: set[str],
    module_name: str | None = None,
    plugin: str | None = None,
    strategy: str = "directory",
    public_deps: list[str] | None = None,
    private_deps: list[str] | None = None,
) -> dict[str, Any]:
    """Create a scope entry with a unique slug.

    Slugs are case-insensitive to avoid collisions on case-insensitive filesystems.
    For manifest-based scopes, the module_name is used for identity.
    For directory-based scopes, the path is used for identity.
    """
    base_slug = _make_slug(str(scope_path))
    slug = base_slug

    # Ensure slug uniqueness within this plan (case-insensitive)
    # Since slugs are already lowercase, simple set membership works
    counter = 2
    while slug in seen_slugs:
        slug = f"{base_slug}-{counter}"
        counter += 1

    seen_slugs.add(slug)

    full_path = scan_root / scope_path
    identity = _make_identity(full_path, module_name)

    entry: dict[str, Any] = {
        "slug": slug,
        "path": str(scope_path),
        "files": len(files),
        "identity": identity,
        "status": "pending",
        "strategy": strategy,
    }

    # Store member paths for every scope. Directory scopes need them for
    # reconciliation (Slice 2.7: member-file overlap matching); manifest scopes
    # need them so build_scope can look membership up directly instead of
    # rescanning the whole corpus per scope. Rename detection still only
    # consults them for directory scopes, so recording them here is additive.
    entry["member_paths"] = sorted([str(f) for f in files])

    if plugin:
        entry["plugin"] = plugin

    if public_deps:
        entry["public_deps"] = public_deps

    if private_deps:
        entry["private_deps"] = private_deps

    return entry


def _make_slug(path_str: str) -> str:
    """Generate a filesystem-safe slug from a path string.

    Rules:
    - Lowercase alphanumeric and hyphens only
    - Must start with alphanumeric
    - Collapses multiple hyphens
    - Respects Windows path length limits
    """
    # Replace path separators and illegal chars with hyphens
    slug = re.sub(r'[\\/:*?"<>|]', "-", path_str)
    # Replace any other non-alphanumeric chars (except hyphens) with hyphens
    slug = re.sub(r'[^a-zA-Z0-9-]+', "-", slug)
    # Convert to lowercase
    slug = slug.lower()
    # Collapse multiple hyphens
    slug = re.sub(r'-+', "-", slug)
    # Strip leading/trailing hyphens
    slug = slug.strip("-")

    # Ensure it starts with alphanumeric
    if slug and not slug[0].isalnum():
        slug = "scope-" + slug.lstrip("-")

    # Fallback for empty slug
    if not slug:
        slug = "scope"

    # Apply filename budget (from graphify.paths.stem_filename_budget)
    # Windows has 255-char filename limit; leave room for extensions
    max_slug_len = 200
    if len(slug) > max_slug_len:
        # Truncate but keep a hash suffix for uniqueness
        hash_suffix = hashlib.sha256(slug.encode()).hexdigest()[:8]
        slug = slug[:max_slug_len - 9] + "-" + hash_suffix

    return slug


def _make_identity(path: Path, module_name: str | None) -> str:
    """Generate a stable identity for a scope.

    For directory-cut scopes (no manifest), identity is based on the path.
    For manifest-based scopes, it would be based on the declared module name.
    """
    if module_name:
        # Manifest-based identity (for future slices)
        return f"module:{module_name}"
    else:
        # Directory-based identity
        # Use the path as identity, but normalize it
        normalized = str(path).replace("\\", "/")
        return f"dir:{normalized}"


# Valid status values for a scope
_VALID_STATUSES = frozenset({"pending", "building", "built", "cached", "failed"})


def save_plan(
    plan: dict[str, Any],
    output_dir: Path,
) -> None:
    """Save the partition plan to scopes.json.

    Args:
        plan: Plan dictionary with keys:
            - version: str
            - generated_at: ISO 8601 timestamp
            - scan_root: str
            - strategy: str ("manifest" or "directory")
            - scopes: list of scope entries
        output_dir: Directory where scopes.json will be written
                   (typically graphify-out/)

    The write goes through graphify.paths.write_json_atomic for safe
    concurrent updates.
    """
    # Import here to avoid circular dependency
    from graphify.paths import write_json_atomic

    # Validate scope statuses
    for scope in plan.get("scopes", []):
        status = scope.get("status")
        if status and status not in _VALID_STATUSES:
            raise ValueError(
                f"Invalid status '{status}' for scope '{scope.get('slug')}'. "
                f"Allowed values: {sorted(_VALID_STATUSES)}"
            )

    output_path = output_dir / "scopes.json"
    write_json_atomic(output_path, plan, indent=2, ensure_ascii=False)


def load_plan(output_dir: Path) -> dict[str, Any] | None:
    """Load the partition plan from scopes.json.

    Args:
        output_dir: Directory where scopes.json lives
                   (typically graphify-out/)

    Returns:
        The plan dictionary, or None if scopes.json does not exist.
    """
    scopes_path = output_dir / "scopes.json"

    if not scopes_path.exists():
        return None

    with scopes_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def update_scope_status(
    plan: dict[str, Any],
    slug: str,
    new_status: str,
    content_hash: str | None = None,
    built_at: str | None = None,
) -> None:
    """Update a scope's status in the plan (in-place).

    Args:
        plan: The plan dictionary to modify
        slug: Slug of the scope to update
        new_status: New status value (must be one of the valid statuses)
        content_hash: Optional content hash to set when status is "built"
        built_at: Optional build timestamp (ISO 8601) to set when status is "built"

    Raises:
        ValueError: If new_status is not in the allowed set
        KeyError: If no scope with the given slug exists
    """
    if new_status not in _VALID_STATUSES:
        raise ValueError(
            f"Invalid status '{new_status}'. "
            f"Allowed values: {sorted(_VALID_STATUSES)}"
        )

    # Find the scope
    for scope in plan.get("scopes", []):
        if scope.get("slug") == slug:
            scope["status"] = new_status
            if content_hash is not None:
                scope["content_hash"] = content_hash
            if built_at is not None:
                scope["built_at"] = built_at
            return

    raise KeyError(f"No scope with slug '{slug}' found in plan")


def create_plan_document(
    scopes: list[dict[str, Any]],
    scan_root: Path,
    strategy: str,
) -> dict[str, Any]:
    """Create a plan document ready to save.

    Args:
        scopes: List of scope entries from plan_scopes()
        scan_root: The scan root directory
        strategy: The partitioning strategy ("manifest" or "directory")

    Returns:
        A plan dictionary with version, timestamp, and metadata.
    """
    return {
        "version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scan_root": str(scan_root),
        "strategy": strategy,
        "scopes": scopes,
    }


_FILE_INDEX_CACHE: dict[str, Any] = {}


def _relative_file_index(
    all_files: list[Path], scan_root: Path
) -> tuple[list[tuple[str, tuple[str, ...], Path]], dict[str, Path]]:
    """Index ``all_files`` by their path relative to ``scan_root``.

    ``select_scope_files`` runs once per scope, so recomputing the relative
    path of every file on every call is O(files x scopes) of string and
    ``Path.resolve`` work -- on the order of 2x10^8 operations for a full
    Unreal engine tree. This is computed once instead.

    The cache holds a reference to ``all_files`` itself, which pins its
    ``id()`` for as long as the entry lives, so identity-keyed lookup cannot
    collide with a later list that happens to reuse the address.
    """
    key = (id(all_files), len(all_files), str(scan_root))
    cached = _FILE_INDEX_CACHE.get("entry")
    if cached is not None and cached[0] == key and cached[1] is all_files:
        return cached[2], cached[3]

    resolved_root = scan_root.resolve()
    index: list[tuple[str, tuple[str, ...], Path]] = []
    by_rel: dict[str, Path] = {}
    for file in all_files:
        try:
            if file.is_absolute():
                file_rel = file.resolve().relative_to(resolved_root)
                original = file
            else:
                file_rel = file
                original = file
        except (ValueError, OSError):
            # File is outside scan_root or other path error; skip it
            continue
        rel_str = str(file_rel)
        index.append((rel_str, file_rel.parts, original))
        by_rel.setdefault(rel_str, original)

    _FILE_INDEX_CACHE["entry"] = (key, all_files, index, by_rel)
    return index, by_rel


def select_scope_files(
    scope_entry: dict[str, Any],
    all_files: list[Path],
    scan_root: Path,
) -> list[Path]:
    """Return the subset of ``all_files`` that belongs to ``scope_entry``.

    A directory-cut scope records the exact leftover files it claimed in
    ``member_paths`` at planning time. Those files are precisely the ones the
    manifest pass did NOT claim, so path-prefix matching is wrong for them: a
    directory cut at ``Plugins`` would otherwise swallow every file under the
    manifest module scopes beneath it, and a cut at ``.`` would swallow the
    whole corpus. That double-counts nodes and edges across scopes and can
    blow the per-scope graph size budget. When ``member_paths`` is present it
    is therefore authoritative; only manifest scopes (which have no leftover
    set and whose module directories do not nest) fall back to prefix matching.

    Paths are returned in the same absolute/relative form they arrived in, so
    callers keep whatever convention they already relied on.
    """
    index, by_rel = _relative_file_index(all_files, scan_root)
    member_paths = scope_entry.get("member_paths")

    if member_paths is not None:
        # Membership is known exactly, so walk the (much smaller) member list
        # rather than the whole corpus. member_paths is stored sorted, so the
        # result is deterministic. Normalise separators first so a plan written
        # on one platform still matches on another.
        scope_files: list[Path] = []
        for raw in member_paths:
            original = by_rel.get(str(Path(raw)))
            if original is not None:
                scope_files.append(original)
        return scope_files

    scope_path = Path(scope_entry["path"])
    if scope_path == Path("."):
        return [original for _, _, original in index]

    # Prefix match by path components. Comparing pre-split parts avoids the
    # ValueError that Path.relative_to raises on every miss, which at scope
    # count x file count is the dominant cost of the whole build.
    prefix = scope_path.parts
    depth = len(prefix)
    return [
        original for _, parts, original in index if parts[:depth] == prefix
    ]


# Edge relations whose target names a module/file the source depends on.
_IMPORT_RELATIONS = frozenset({"imports", "imports_from", "re_exports", "dynamic_import"})


def collect_external_imports(extraction: dict[str, Any]) -> list[str]:
    """Return import targets of a raw extraction that are not nodes in it.

    These are the scope's outgoing module dependencies: stdlib and third-party
    imports plus imports of modules that live in another scope. The linker
    tells them apart by joining against other scopes' ``export_modules``.
    """
    node_ids = {node.get("id") for node in extraction.get("nodes", [])}
    targets: set[str] = set()
    for edge in extraction.get("edges", []):
        if edge.get("relation") not in _IMPORT_RELATIONS:
            continue
        target = edge.get("target")
        if isinstance(target, str) and target and target not in node_ids:
            targets.add(target)
    return sorted(targets)


def build_scope(
    scope_entry: dict[str, Any],
    all_files: list[Path],
    scan_root: Path,
    output_dir: Path,
    *,
    backend: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    code_only: bool = False,
) -> dict[str, int]:
    """Extract and build a single scope, writing artifacts as it finishes.

    Partitioned runs use deterministic hub-based community labeling (no LLM calls),
    so labels are stable between runs and a rebuild of one scope does not affect
    labels in other scopes.

    Args:
        scope_entry: Scope entry dict with slug, path, files count, etc.
        all_files: Full list of files in the repository
        scan_root: Root directory for the scan
        output_dir: Base output directory (e.g., graphify-out/)
        backend: LLM backend for semantic extraction (optional, for code-only runs)
        api_key: API key for the backend (optional)
        model: Model name for the backend (optional)
        code_only: If True, skip semantic extraction (no LLM required)

    Returns:
        A dict with "input_tokens" and "output_tokens" counts from this scope's extraction

    Raises:
        Exception: If extraction or build fails

    Side effects:
        - Creates output_dir/scopes/<slug>/ directory
        - Writes output_dir/scopes/<slug>/graph.json
        - Writes output_dir/scopes/<slug>/.graphify_labels.json (deterministic hub-based labels)
        - Writes output_dir/scopes/<slug>/.graphify_labels.json.sig (community membership signatures)
        - Does NOT update the plan status - caller must do that
    """
    from graphify.extract import extract as ast_extract
    from graphify.build import build, qualify_graph_by_scope
    from graphify.paths import write_json_atomic

    slug = scope_entry["slug"]
    scope_path = Path(scope_entry["path"])

    # Filter files to only those belonging to this scope (member_paths wins
    # for directory cuts; prefix match for manifest modules)
    scope_files = select_scope_files(scope_entry, all_files, scan_root)

    # Track token usage from extraction
    input_tokens = 0
    output_tokens = 0

    external_imports: list[str] = []
    if not scope_files:
        # Empty scope - create an empty graph
        from graphify.build import build_from_json
        G = build_from_json({"nodes": [], "edges": []}, directed=False)
    else:
        # AST extraction on code files
        # ast_extract expects absolute paths
        abs_scope_files = [
            (scan_root / f).resolve() if not f.is_absolute() else f.resolve()
            for f in scope_files
        ]

        ast_result = ast_extract(
            abs_scope_files,
            root=scan_root,
            max_workers=None,  # Use default
        )

        # Track token counts from AST extraction
        input_tokens = ast_result.get("input_tokens", 0)
        output_tokens = ast_result.get("output_tokens", 0)

        # For now, skip semantic extraction in this slice
        # (Slice 1.7 focuses on AST-only scope building)
        # Semantic extraction will be added in future slices if needed

        # build() prunes edges whose target is not a node in this scope, which
        # erases every import of another scope's module. Capture them first so
        # the card can carry them to the cross-scope linker.
        external_imports = collect_external_imports(ast_result)

        # Build the graph from AST results
        G = build(
            [ast_result],
            directed=False,
            dedup=True,
            root=scan_root,
        )

    # Qualify all node IDs by scope to prevent cross-scope collisions
    G_qualified = qualify_graph_by_scope(G, slug)

    # Cluster communities within this scope (partitioned runs use deterministic labeling)
    from graphify.cluster import cluster, label_communities_by_hub

    communities = {}
    labels = {}
    if G_qualified.number_of_nodes() > 0:
        communities = cluster(G_qualified)
        # Partitioned runs always use deterministic hub-based labeling (no LLM)
        labels = label_communities_by_hub(G_qualified, communities)

    # Prepare output directory
    scope_dir = output_dir / "scopes" / slug
    scope_dir.mkdir(parents=True, exist_ok=True)

    # Write the graph
    graph_path = scope_dir / "graph.json"

    # Apply scope-level shrink guard before writing (#479 at scope granularity)
    from graphify.build import check_scope_shrink
    try:
        check_scope_shrink(
            new_graph=G_qualified,
            previous_graph_path=graph_path,
            current_scope_files=scope_files,
            previous_scope_files=None,  # Will be inferred from previous graph
        )
    except ValueError:
        # Shrink guard refused - re-raise to let caller handle it
        raise

    # Build the scope card first: the graph's persisted metadata carries the
    # card's unresolved_refs (below), so the card has to exist before the graph
    # is serialised. Writing the card itself still happens after the graph, so
    # a crash mid-write never leaves a card advertising a graph that is absent.
    from graphify.scope_card import build_card
    from graphify.analyze import god_nodes as compute_god_nodes
    from graphify.diagnostics import diagnose_extraction

    # Run diagnostics on the extraction
    extraction_dict = {"nodes": list(G_qualified.nodes(data=True)), "edges": list(G_qualified.edges())}
    health = diagnose_extraction(extraction_dict, expected_unresolved_refs=None)

    # Compute god nodes for the card
    hubs = compute_god_nodes(G_qualified, top_n=10)

    # Prepare analysis dict
    analysis = {
        "health": health,
        "god_nodes": hubs,
    }

    # Build the card, passing the scope files for unmapped file tracking
    card = build_card(
        G_qualified,
        scope_entry,
        analysis=analysis,
        all_scope_files=scope_files,
        external_imports=external_imports,
    )

    # Add metadata for scope-bounded traversal detection (#slice-2.14)
    # The unresolved_refs from the card tell affected_nodes() this is a scope graph
    # with known cross-scope boundaries, so it can report when traversal hits those edges
    G_qualified.graph["unresolved_refs_from_card"] = card.get("unresolved_refs", [])
    G_qualified.graph["scope"] = slug

    # Convert graph to node-link format
    from networkx.readwrite import node_link_data
    graph_data = node_link_data(G_qualified)

    # Write atomically
    write_json_atomic(graph_path, graph_data, indent=2, ensure_ascii=False)

    # Write communities and labels
    # Convert integer keys to strings for JSON serialization
    communities_json = {str(k): v for k, v in communities.items()}
    labels_json = {str(k): v for k, v in labels.items()}

    labels_path = scope_dir / ".graphify_labels.json"
    write_json_atomic(labels_path, labels_json, indent=2, ensure_ascii=False)

    # Also save community membership signatures for label stability checking
    from graphify.cluster import community_member_sigs

    sigs = community_member_sigs(communities)
    sig_path = scope_dir / ".graphify_labels.json.sig"
    write_json_atomic(sig_path, {str(k): v for k, v in sigs.items()}, indent=2, ensure_ascii=False)

    # Write the card (built above, before the graph was serialised)
    card_path = scope_dir / "card.json"
    write_json_atomic(card_path, card, indent=2, ensure_ascii=False)

    # Return token counts for cost accumulation (Slice 3.19)
    return {"input_tokens": input_tokens, "output_tokens": output_tokens}


def build_scope_with_fallback(
    scope_entry: dict[str, Any],
    all_files: list[Path],
    scan_root: Path,
    output_dir: Path,
    plan: dict[str, Any],
    *,
    backend: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    code_only: bool = False,
) -> dict[str, Any]:
    """Build a scope with error handling that preserves previous artifacts on failure.

    This wrapper around build_scope() implements the failure handling contract:
    - On success, returns {"success": True, "error": None}
    - On failure, preserves previous artifacts, marks scope as "failed", returns error info

    Args:
        scope_entry: Scope entry dict with slug, path, files count, status, built_at, etc.
        all_files: Full list of files in the repository
        scan_root: Root directory for the scan
        output_dir: Base output directory (e.g., graphify-out/)
        plan: Full partition plan (needed to save updated status)
        backend: LLM backend for semantic extraction (optional)
        api_key: API key for the backend (optional)
        model: Model name for the backend (optional)
        code_only: If True, skip semantic extraction

    Returns:
        A dict with:
        - "success": bool - True if build succeeded, False if failed
        - "error": str | None - Error message if failed, None if succeeded
        - "previous_artifacts_preserved": bool - True if failure preserved previous artifacts
        - "input_tokens": int - Token count from extraction (0 on failure)
        - "output_tokens": int - Token count from extraction (0 on failure)

    Side effects:
        - On success: writes new artifacts to scopes/<slug>/
        - On failure: keeps existing artifacts, updates scope entry status to "failed"
        - Updates the plan file with the new status
    """
    slug = scope_entry["slug"]
    scope_dir = output_dir / "scopes" / slug
    previous_graph_exists = (scope_dir / "graph.json").exists()
    previous_built_at = scope_entry.get("built_at")

    try:
        # Attempt to build the scope
        tokens = build_scope(
            scope_entry,
            all_files,
            scan_root,
            output_dir,
            backend=backend,
            api_key=api_key,
            model=model,
            code_only=code_only,
        )
        return {
            "success": True,
            "error": None,
            "previous_artifacts_preserved": False,
            "input_tokens": tokens["input_tokens"],
            "output_tokens": tokens["output_tokens"],
        }

    except Exception as e:
        # Build failed - preserve previous artifacts if they exist
        error_msg = f"{type(e).__name__}: {str(e)}"

        # Mark scope as failed in the plan
        scope_entry["status"] = "failed"

        # Preserve the previous built_at timestamp so readers know it's stale
        if previous_built_at:
            scope_entry["built_at"] = previous_built_at

        # Save the updated plan with the failed status
        save_plan(plan, output_dir)

        return {
            "success": False,
            "error": error_msg,
            "previous_artifacts_preserved": previous_graph_exists,
            "input_tokens": 0,
            "output_tokens": 0,
        }


def _jaccard_similarity(set1: set[str], set2: set[str]) -> float:
    """Compute Jaccard similarity between two sets.

    Args:
        set1: First set
        set2: Second set

    Returns:
        Jaccard similarity (intersection / union), in range [0.0, 1.0]
        Returns 0.0 if both sets are empty.
    """
    if not set1 and not set2:
        return 0.0

    intersection = set1 & set2
    union = set1 | set2

    if not union:
        return 0.0

    return len(intersection) / len(union)


def _scope_relative_members(scope: dict[str, Any]) -> set[str]:
    """Member paths of *scope*, made relative to the scope's own root.

    Member-file overlap exists to recognise a directory-cut scope that *moved*
    (Slice 2.7). A move rewrites every member path's leading directory, so
    comparing stored paths verbatim scores a genuine move at zero similarity and
    the match can never fire. Stripping the scope's own root first makes the
    comparison translation-invariant while keeping the structure below it, so
    ``src/utils/a/f.py`` and ``lib/utilities/a/f.py`` compare as ``a/f.py``.

    Falls back to the members' own longest common directory prefix when they are
    not stored under the declared ``path``.
    """
    members = scope.get("member_paths") or []
    normalized: list[str] = []
    for m in members:
        text = str(m).replace("\\", "/")
        while text.startswith("./"):
            text = text[2:]
        normalized.append(text.lstrip("/"))
    if not normalized:
        return set()

    scope_path = str(scope.get("path") or "").replace("\\", "/").strip("/")
    prefix = ""
    if scope_path and scope_path != ".":
        candidate = scope_path + "/"
        if all(m.startswith(candidate) for m in normalized):
            prefix = candidate

    if not prefix:
        # Longest common directory prefix of the members themselves.
        parts = [m.split("/")[:-1] for m in normalized]
        common = parts[0]
        for other in parts[1:]:
            limit = min(len(common), len(other))
            idx = 0
            while idx < limit and common[idx] == other[idx]:
                idx += 1
            common = common[:idx]
            if not common:
                break
        if common:
            prefix = "/".join(common) + "/"

    if not prefix:
        return set(normalized)
    return {m[len(prefix):] for m in normalized}


def reconcile_plans(
    new_plan: dict[str, Any],
    previous_plan: dict[str, Any],
    similarity_threshold: float = 0.7,
) -> dict[str, Any]:
    """Reconcile a new plan against a previous plan to detect renames, moves, and changes.

    Matches scopes between runs by their identity to distinguish:
    - Renames/moves (same identity, different path or slug)
    - Content edits (same identity, same path, different content_hash)
    - Additions (identity in new but not previous)
    - Deletions (identity in previous but not new)

    For manifest-based scopes (Unreal modules), identity is the declared module name,
    which survives both directory moves and content edits.

    For directory-based scopes, identity is first matched by path. If a new
    directory-based scope has no identity match, it is matched by member-file
    overlap using Jaccard similarity (Slice 2.7).

    Args:
        new_plan: The newly generated partition plan
        previous_plan: The previous run's partition plan
        similarity_threshold: Minimum Jaccard similarity (default 0.7) for
            member-file overlap matching of directory-based scopes

    Returns:
        A reconciled plan with:
        - Renamed scopes marked with their previous slugs in previous_slugs field
        - Status preserved from previous plan for unchanged scopes
        - New scopes with status "pending"
        - Metadata about what changed

    The returned plan has the same structure as new_plan, with added reconciliation
    metadata:
        - Each scope may have "previous_slugs" list if it was renamed
        - Each scope may have "reconciliation_action" indicating what happened:
          "unchanged", "renamed", "new", or "content_changed"
    """
    new_scopes = new_plan.get("scopes", [])
    prev_scopes = previous_plan.get("scopes", [])

    # Build identity index for previous scopes
    prev_by_identity: dict[str, dict[str, Any]] = {}
    for scope in prev_scopes:
        identity = scope.get("identity")
        if identity:
            prev_by_identity[identity] = scope

    # Build identity index for new scopes
    new_by_identity: dict[str, dict[str, Any]] = {}
    for scope in new_scopes:
        identity = scope.get("identity")
        if identity:
            new_by_identity[identity] = scope

    # Track which previous scopes have been matched (to prevent double-matching)
    matched_prev_scopes: set[str] = set()

    # Reconcile each new scope
    reconciled_scopes: list[dict[str, Any]] = []
    unmatched_new_scopes: list[dict[str, Any]] = []

    for new_scope in new_scopes:
        identity = new_scope.get("identity")
        new_slug = new_scope["slug"]
        new_path = new_scope["path"]

        if not identity or identity not in prev_by_identity:
            # No identity match - defer for member-file overlap matching
            unmatched_new_scopes.append(new_scope)
            continue

        # Found matching identity in previous plan
        prev_scope = prev_by_identity[identity]
        prev_slug = prev_scope["slug"]
        prev_path = prev_scope["path"]

        # Mark this previous scope as matched
        matched_prev_scopes.add(identity)

        # Check if this is a rename/move
        if new_slug != prev_slug or new_path != prev_path:
            # Scope moved or was renamed
            new_scope["reconciliation_action"] = "renamed"

            # Preserve slug history
            previous_slugs = list(prev_scope.get("previous_slugs", []))
            if prev_slug not in previous_slugs:
                previous_slugs.append(prev_slug)
            new_scope["previous_slugs"] = previous_slugs

            # Preserve previous status, content_hash, built_at if unchanged
            # (actual file content matching will be done by incremental build logic)
            new_scope["status"] = prev_scope.get("status", "pending")
            if "content_hash" in prev_scope:
                new_scope["content_hash"] = prev_scope["content_hash"]
            if "built_at" in prev_scope:
                new_scope["built_at"] = prev_scope["built_at"]

        else:
            # Same identity, same path - content may have changed
            # Preserve previous metadata
            new_scope["reconciliation_action"] = "unchanged"
            new_scope["status"] = prev_scope.get("status", "pending")

            if "previous_slugs" in prev_scope:
                new_scope["previous_slugs"] = prev_scope["previous_slugs"]

            if "content_hash" in prev_scope:
                new_scope["content_hash"] = prev_scope["content_hash"]
            if "built_at" in prev_scope:
                new_scope["built_at"] = prev_scope["built_at"]

        reconciled_scopes.append(new_scope)

    # Slice 2.7: Match unmatched directory-based scopes by member-file overlap
    # For each unmatched new scope, find the best previous scope match by Jaccard similarity
    for new_scope in unmatched_new_scopes:
        strategy = new_scope.get("strategy", "directory")
        new_member_paths = new_scope.get("member_paths", [])

        # Only apply member-file matching to directory-based scopes
        if strategy != "directory" or not new_member_paths:
            # Cannot match by member files - treat as new
            new_scope["reconciliation_action"] = "new"
            reconciled_scopes.append(new_scope)
            continue

        new_paths_set = _scope_relative_members(new_scope)
        best_match: dict[str, Any] | None = None
        best_similarity: float = 0.0

        # Find the best match among unmatched previous directory-based scopes
        for prev_scope in prev_scopes:
            prev_identity = prev_scope.get("identity")
            if prev_identity in matched_prev_scopes:
                # Already matched to another new scope
                continue

            prev_strategy = prev_scope.get("strategy", "directory")
            if prev_strategy != "directory":
                # Not a directory-based scope
                continue

            prev_member_paths = prev_scope.get("member_paths", [])
            if not prev_member_paths:
                # No member paths to compare
                continue

            prev_paths_set = _scope_relative_members(prev_scope)
            similarity = _jaccard_similarity(new_paths_set, prev_paths_set)

            if similarity > best_similarity:
                best_similarity = similarity
                best_match = prev_scope

        # If best match exceeds threshold, treat as renamed
        if best_match and best_similarity >= similarity_threshold:
            prev_scope = best_match
            prev_slug = prev_scope["slug"]
            prev_identity = prev_scope.get("identity")

            # Mark as matched
            if prev_identity:
                matched_prev_scopes.add(prev_identity)

            # Treat as renamed
            new_scope["reconciliation_action"] = "renamed"

            # Preserve slug history
            previous_slugs = list(prev_scope.get("previous_slugs", []))
            if prev_slug not in previous_slugs:
                previous_slugs.append(prev_slug)
            new_scope["previous_slugs"] = previous_slugs

            # Preserve previous status, content_hash, built_at
            new_scope["status"] = prev_scope.get("status", "pending")
            if "content_hash" in prev_scope:
                new_scope["content_hash"] = prev_scope["content_hash"]
            if "built_at" in prev_scope:
                new_scope["built_at"] = prev_scope["built_at"]
        else:
            # No match above threshold - treat as new
            new_scope["reconciliation_action"] = "new"

        reconciled_scopes.append(new_scope)

    # Identify deleted scopes (present in previous but not matched to any new scope)
    deleted_scopes: list[dict[str, Any]] = []
    for prev_scope in prev_scopes:
        identity = prev_scope.get("identity")
        if identity and identity not in matched_prev_scopes:
            deleted_scopes.append(prev_scope)

    # Build reconciled plan
    reconciled_plan = dict(new_plan)
    reconciled_plan["scopes"] = reconciled_scopes

    # Add reconciliation summary metadata
    num_renamed = sum(1 for s in reconciled_scopes if s.get("reconciliation_action") == "renamed")
    num_new = sum(1 for s in reconciled_scopes if s.get("reconciliation_action") == "new")
    num_deleted = len(deleted_scopes)

    reconciled_plan["reconciliation_summary"] = {
        "renamed": num_renamed,
        "new": num_new,
        "deleted": num_deleted,
        "unchanged": len(reconciled_scopes) - num_renamed - num_new,
        "deleted_scopes": deleted_scopes,  # Include full scope info for deletion
    }

    return reconciled_plan


def move_renamed_scope_artifacts(
    scope_entry: dict[str, Any],
    output_dir: Path,
) -> None:
    """Move artifacts for a renamed scope from old slug to new slug.

    When a scope is renamed (detected during reconciliation), this function
    moves its output directory from scopes/<old_slug>/ to scopes/<new_slug>/
    instead of rebuilding.

    Args:
        scope_entry: Reconciled scope entry with:
            - slug: new slug
            - previous_slugs: list of old slugs
            - reconciliation_action: should be "renamed"
        output_dir: Base output directory (e.g., graphify-out/)

    Side effects:
        - Renames scopes/<old_slug>/ to scopes/<new_slug>/
        - If the scope is already at the new location, does nothing
        - If the old location doesn't exist, does nothing (will rebuild)

    The most recent slug in previous_slugs is the one we're renaming from.
    """
    import shutil

    if scope_entry.get("reconciliation_action") != "renamed":
        # Not a rename, nothing to move
        return

    previous_slugs = scope_entry.get("previous_slugs", [])
    if not previous_slugs:
        # No previous slugs, nothing to move from
        return

    new_slug = scope_entry["slug"]
    old_slug = previous_slugs[-1]  # Most recent previous slug

    old_dir = output_dir / "scopes" / old_slug
    new_dir = output_dir / "scopes" / new_slug

    # If new directory already exists, assume artifacts are already in place
    if new_dir.exists():
        return

    # If old directory doesn't exist, nothing to move (will rebuild)
    if not old_dir.exists():
        return

    # Move the directory
    new_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(old_dir), str(new_dir))


def delete_scope_artifacts(
    scope_slug: str,
    output_dir: Path,
) -> None:
    """Delete all artifacts for a deleted scope.

    When a scope is removed from the partition plan (deleted from the project),
    this function removes its output directory and all artifacts.

    Args:
        scope_slug: Slug of the scope to delete
        output_dir: Base output directory (e.g., graphify-out/)

    Side effects:
        - Removes scopes/<slug>/ directory and all contents
        - If the directory doesn't exist, does nothing (idempotent)
    """
    import shutil

    scope_dir = output_dir / "scopes" / scope_slug

    if scope_dir.exists():
        shutil.rmtree(scope_dir)


def compute_scope_content_hash(
    scope_entry: dict[str, Any],
    all_files: list[Path],
    scan_root: Path,
) -> str:
    """Compute a content hash for a scope's member files.

    The hash is computed from the sorted list of (relative_path, file_mtime, file_size)
    tuples for all files belonging to this scope. This allows incremental rebuilds
    to detect which scopes have changed.

    Args:
        scope_entry: Scope entry dict with slug, path, files count, etc.
        all_files: Full list of files in the repository
        scan_root: Root directory for the scan

    Returns:
        SHA256 hash (hexdigest) of the scope's content fingerprint
    """
    scan_root = scan_root.resolve()

    # Filter files to only those belonging to this scope. The content hash has
    # to agree with build_scope() about membership, or an incremental rebuild
    # would fingerprint a different file set than it actually builds.
    scope_files = select_scope_files(scope_entry, all_files, scan_root)

    # Build fingerprint: list of (path, mtime, size) for each file
    fingerprints: list[tuple[str, float, int]] = []

    for file_rel in sorted(scope_files, key=str):
        abs_file = scan_root / file_rel if not file_rel.is_absolute() else file_rel
        try:
            stat = abs_file.stat()
            fingerprints.append((
                str(file_rel),
                stat.st_mtime,
                stat.st_size,
            ))
        except (OSError, FileNotFoundError):
            # File doesn't exist or can't be read; treat as missing
            fingerprints.append((str(file_rel), 0.0, 0))

    # Hash the fingerprint
    h = hashlib.sha256()
    for path, mtime, size in fingerprints:
        h.update(path.encode("utf-8"))
        h.update(str(mtime).encode("utf-8"))
        h.update(str(size).encode("utf-8"))

    return h.hexdigest()


def mark_scopes_for_rebuild(
    plan: dict[str, Any],
    all_files: list[Path],
    scan_root: Path,
) -> None:
    """Mark scopes as needing rebuild or cached based on content changes.

    Computes a content hash for each scope and compares it to the stored hash
    from the previous run. Scopes with changed content are marked for rebuild;
    scopes with unchanged content are marked "cached".

    Args:
        plan: Reconciled plan dict with scopes
        all_files: Full list of files in the repository
        scan_root: Root directory for the scan

    Side effects:
        Modifies plan in-place:
        - Scopes with changed content_hash get status "pending" (need rebuild)
        - Scopes with unchanged content_hash get status "cached" (skip rebuild)
        - New scopes (no previous content_hash) get status "pending"
        - Updates content_hash for all scopes to current value
    """
    scopes = plan.get("scopes", [])

    for scope in scopes:
        # Compute current content hash
        current_hash = compute_scope_content_hash(scope, all_files, scan_root)

        previous_hash = scope.get("content_hash")

        if previous_hash is None:
            # New scope or first build - needs to be built
            scope["status"] = "pending"
            scope["content_hash"] = current_hash
        elif current_hash == previous_hash:
            # Content unchanged - mark as cached
            scope["status"] = "cached"
            # Keep existing content_hash and built_at
        else:
            # Content changed - needs rebuild
            scope["status"] = "pending"
            scope["content_hash"] = current_hash
            # Clear built_at since we need to rebuild
            if "built_at" in scope:
                del scope["built_at"]


def build_root_index_graph(
    scopes: list[dict[str, Any]],
    cross_scope_edges: list[dict[str, Any]],
    all_files: list[Path],
    scan_root: Path,
) -> Any:
    """Build the root index graph containing scopes, files, and cross-scope edges.

    The root graph declares itself partitioned and serves as the entry point to
    the partitioned output. It contains:
    - One node per scope
    - One node per source file
    - Cross-scope edges (not mirrored into individual scope graphs)
    - Metadata declaring the partition structure

    Args:
        scopes: List of scope entries from the partition plan
        cross_scope_edges: List of cross-scope edges from link_scopes()
        all_files: Complete list of source files in the repository
        scan_root: Root directory for the scan

    Returns:
        NetworkX graph with partitioned metadata
    """
    import networkx as nx
    from graphify.ids import make_id

    # Create an undirected graph (matching existing convention)
    G = nx.Graph()

    # Add scope-level nodes
    for scope in scopes:
        scope_id = f"scope::{scope['slug']}"
        G.add_node(
            scope_id,
            id=scope_id,
            label=scope.get("label", scope["slug"]),
            kind="scope",
            slug=scope["slug"],
            path=str(scope["path"]),
            files=scope["files"],
            status=scope["status"],
        )

    # Add file-level nodes
    scan_root = Path(scan_root).resolve()
    for file_path in all_files:
        # Make file path relative to scan_root
        try:
            if file_path.is_absolute():
                rel_path = file_path.relative_to(scan_root)
            else:
                rel_path = file_path
        except (ValueError, OSError):
            # File outside scan_root; skip
            continue

        # Create file node ID
        file_id = make_id(str(rel_path))
        G.add_node(
            file_id,
            id=file_id,
            label=rel_path.name,
            kind="file",
            source_file=str(rel_path),
            path=str(rel_path),
        )

    # Add cross-scope edges
    # Edge format from link_scopes: {"from_scope": slug, "to_scope": slug, "symbols": [...], "ambiguous": bool}
    for edge in cross_scope_edges:
        from_scope_id = f"scope::{edge['from_scope']}"
        to_scope_id = f"scope::{edge['to_scope']}"

        # Only add edge if both scope nodes exist
        if from_scope_id in G.nodes and to_scope_id in G.nodes:
            G.add_edge(
                from_scope_id,
                to_scope_id,
                relation="depends_on",
                symbols=edge.get("symbols", []),
                ambiguous=edge.get("ambiguous", False),
                provenance=edge.get("provenance", ["symbol_join"]),
                # Store direction for later recovery
                _src=from_scope_id,
                _tgt=to_scope_id,
            )

    # Add partitioned metadata to the graph
    G.graph["partitioned"] = True
    G.graph["scope_index"] = "scopes.json"
    G.graph["levels"] = ["domain", "scope", "community"]

    return G


def save_cost_ledger(
    cost_data: dict[str, Any],
    output_dir: Path,
) -> None:
    """Save or update the cost ledger with accumulated token usage.

    The cost.json file contains:
    - total_input_tokens: int - Accumulated input tokens across all scopes
    - total_output_tokens: int - Accumulated output tokens across all scopes
    - per_scope: dict[slug, dict] - Per-scope breakdown with input/output tokens
    - backend: str | None - Backend used for cost estimation
    - updated_at: str - ISO timestamp of last update

    This function loads the existing cost.json if present and adds to it rather
    than replacing it, so a resumed run accumulates cost from previous runs.

    Args:
        cost_data: Dict with keys:
            - "scope_costs": list of dicts with "slug", "input_tokens", "output_tokens"
            - "backend": str | None - LLM backend used
        output_dir: Output directory containing scopes.json (e.g., graphify-out/)

    Side effects:
        - Writes or updates output_dir/cost.json atomically
    """
    from graphify.paths import write_json_atomic

    cost_path = output_dir / "cost.json"

    # Load existing cost data if present
    existing_total_input = 0
    existing_total_output = 0
    existing_per_scope: dict[str, dict] = {}

    if cost_path.exists():
        try:
            existing = json.loads(cost_path.read_text(encoding="utf-8"))
            existing_total_input = existing.get("total_input_tokens", 0)
            existing_total_output = existing.get("total_output_tokens", 0)
            existing_per_scope = existing.get("per_scope", {})
        except (json.JSONDecodeError, OSError):
            # Corrupted or unreadable cost file - start fresh
            pass

    # Accumulate new costs
    new_total_input = existing_total_input
    new_total_output = existing_total_output

    for scope_cost in cost_data.get("scope_costs", []):
        slug = scope_cost["slug"]
        input_tokens = scope_cost.get("input_tokens", 0)
        output_tokens = scope_cost.get("output_tokens", 0)

        new_total_input += input_tokens
        new_total_output += output_tokens

        # Update or create per-scope entry
        if slug in existing_per_scope:
            existing_per_scope[slug]["input_tokens"] += input_tokens
            existing_per_scope[slug]["output_tokens"] += output_tokens
        else:
            existing_per_scope[slug] = {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            }

    # Build the final cost ledger
    ledger = {
        "total_input_tokens": new_total_input,
        "total_output_tokens": new_total_output,
        "per_scope": existing_per_scope,
        "backend": cost_data.get("backend"),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    # Write atomically
    write_json_atomic(cost_path, ledger, indent=2, ensure_ascii=False)


def load_cost_ledger(output_dir: Path) -> dict[str, Any] | None:
    """Load the cost ledger from cost.json.

    Args:
        output_dir: Output directory containing cost.json

    Returns:
        Cost ledger dict, or None if the file doesn't exist or is unreadable
    """
    cost_path = output_dir / "cost.json"

    if not cost_path.exists():
        return None

    try:
        return json.loads(cost_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
