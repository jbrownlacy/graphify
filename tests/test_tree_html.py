"""Tests for graphify tree / tree_html.build_tree.

#2534 case 3: `tree --root <path>` that matches NO source_file used to silently
flatten the whole hierarchy (every file attached flat to the root) while the CLI
still printed "wrote ..." and exited 0 — source_file paths are stored
repo-relative, so an absolute --root never matched. A zero-match explicit root
now raises/exits 1; the default computed root and partial matches stay exit 0.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from graphify.tree_html import build_tree

PYTHON = sys.executable


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PYTHON, "-m", "graphify"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def _graph(files: dict[str, str]) -> dict:
    """Minimal node-link graph: one symbol node per {source_file: label}."""
    return {
        "directed": False,
        "nodes": [
            {"id": f"n{i}", "label": label, "source_file": src}
            for i, (src, label) in enumerate(sorted(files.items()))
        ],
        "links": [],
    }


def _write_graph(tmp_path: Path, graph: dict) -> Path:
    out = tmp_path / "graphify-out"
    out.mkdir()
    (out / "graph.json").write_text(json.dumps(graph), encoding="utf-8")
    return out


# ── build_tree unit tests ─────────────────────────────────────────────────────


def test_build_tree_explicit_root_matching_nothing_raises():
    graph = _graph({"pkg/a.py": "func_a", "pkg/sub/b.py": "func_b"})
    with pytest.raises(ValueError, match=r"matched 0 of 2 source files"):
        build_tree(graph, root="/abs/checkout/elsewhere")


def test_build_tree_error_names_a_repo_relative_sample():
    graph = _graph({"pkg/a.py": "func_a"})
    with pytest.raises(ValueError, match=r"repo-relative.*'pkg/a\.py'"):
        build_tree(graph, root="/abs/nonmatch")


def test_build_tree_partial_match_does_not_raise():
    """Files outside an explicit root legitimately attach flat — only a
    ZERO-match explicit root is an error."""
    graph = _graph({"pkg/a.py": "func_a", "other/c.py": "func_c"})
    tree = build_tree(graph, root="pkg")
    assert tree["name"] == "pkg"
    assert tree["total_count"] > 0


def test_build_tree_default_root_keeps_hierarchy():
    graph = _graph({"pkg/a.py": "func_a", "pkg/sub/b.py": "func_b"})
    tree = build_tree(graph)  # computed common root — always matches
    assert tree["name"] == "pkg"
    names = {c["name"] for c in tree["children"]}
    assert "a.py" in names and "sub" in names


# ── CLI integration ───────────────────────────────────────────────────────────


def test_tree_cli_absolute_root_mismatch_exits_1(tmp_path):
    _write_graph(tmp_path, _graph({"pkg/a.py": "func_a", "pkg/sub/b.py": "func_b"}))
    r = _run(["tree", "--root", "/abs/nonmatch"], tmp_path)
    assert r.returncode == 1, r.stdout
    assert "matched 0 of" in r.stderr, r.stderr
    # the handler's error pattern, not an unhandled traceback
    assert "error:" in r.stderr, r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert "wrote" not in r.stdout, r.stdout
    assert not (tmp_path / "graphify-out" / "GRAPH_TREE.html").exists()


def test_tree_cli_default_root_succeeds(tmp_path):
    _write_graph(tmp_path, _graph({"pkg/a.py": "func_a", "pkg/sub/b.py": "func_b"}))
    r = _run(["tree"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert "wrote" in r.stdout, r.stdout
    html = (tmp_path / "graphify-out" / "GRAPH_TREE.html").read_text(encoding="utf-8")
    # the hierarchy survives: pkg is the root, sub is an interior node
    assert '"name":"pkg"' in html
    assert '"name":"sub"' in html


def test_tree_cli_partial_match_root_succeeds(tmp_path):
    _write_graph(tmp_path, _graph({"pkg/a.py": "func_a", "other/c.py": "func_c"}))
    r = _run(["tree", "--root", "pkg"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "graphify-out" / "GRAPH_TREE.html").exists()


# ── Domain-based coloring tests (Slice 3.6) ──────────────────────────────────


def test_files_in_different_domains_have_different_colors():
    """Files in two different domains render with domain attributes in tree data."""
    graph = {
        "nodes": [
            {"id": "domain-a__file1", "label": "File1", "source_file": "src/a/file1.py"},
            {"id": "domain-a__func1", "label": "func1", "source_file": "src/a/file1.py"},
            {"id": "domain-b__file2", "label": "File2", "source_file": "src/b/file2.py"},
            {"id": "domain-b__func2", "label": "func2", "source_file": "src/b/file2.py"},
        ],
        "links": [],
    }

    domain_map = {
        "src/a/file1.py": "Domain Alpha",
        "src/b/file2.py": "Domain Beta",
    }

    tree = build_tree(graph, domain_map=domain_map)

    # Traverse tree to find file nodes and check they have domain attributes
    def find_files_with_domains(node, acc=None):
        if acc is None:
            acc = []
        if "domain" in node:
            acc.append((node["name"], node["domain"]))
        for child in node.get("children", []):
            find_files_with_domains(child, acc)
        return acc

    files_with_domains = find_files_with_domains(tree)

    # Should have entries for both files (or their children)
    assert len(files_with_domains) >= 2

    # Extract domains
    domains_found = set(d for _, d in files_with_domains)
    assert "Domain Alpha" in domains_found
    assert "Domain Beta" in domains_found


def test_every_domain_appears_in_legend():
    """Every domain in scopes.json appears in the generated HTML legend."""
    from graphify.tree_html import emit_html

    graph = {
        "nodes": [
            {"id": "d1__f1", "label": "File1", "source_file": "pkg1/file1.py"},
            {"id": "d2__f2", "label": "File2", "source_file": "pkg2/file2.py"},
            {"id": "d3__f3", "label": "File3", "source_file": "pkg3/file3.py"},
        ],
        "links": [],
    }

    domain_map = {
        "pkg1/file1.py": "Domain One",
        "pkg2/file2.py": "Domain Two",
        "pkg3/file3.py": "Domain Three",
    }

    tree = build_tree(graph, domain_map=domain_map)
    html = emit_html(tree, title="Test", header="Test Tree")

    # Check that all three domains appear in the HTML
    assert "Domain One" in html
    assert "Domain Two" in html
    assert "Domain Three" in html

    # Check that legend container and items exist
    assert 'id="legend-container"' in html
    assert 'id="legend-items"' in html

    # Check that the JavaScript will show the legend
    assert "domainList" in html
    assert "legendContainer.style.display = 'block'" in html


def test_file_with_no_scope_renders_with_neutral_color():
    """A file not in domain_map still renders (neutral fallback), not omitted."""
    graph = {
        "nodes": [
            {"id": "d1__f1", "label": "File1", "source_file": "mapped/file1.py"},
            {"id": "unmapped__f2", "label": "File2", "source_file": "unmapped/file2.py"},
        ],
        "links": [],
    }

    domain_map = {
        "mapped/file1.py": "Domain Alpha",
        # unmapped/file2.py intentionally not in map
    }

    tree = build_tree(graph, domain_map=domain_map)

    # Should not crash, tree should contain both files
    def count_file_nodes(node):
        count = 1 if "File1" in node.get("name", "") or "File2" in node.get("name", "") else 0
        for child in node.get("children", []):
            count += count_file_nodes(child)
        return count

    file_count = count_file_nodes(tree)
    assert file_count >= 2, f"Expected at least 2 file nodes, got {file_count}"

    # Generate HTML to ensure rendering doesn't crash
    from graphify.tree_html import emit_html
    html = emit_html(tree, title="Test", header="Test")
    assert html  # Should produce non-empty HTML

    # File without domain should not have domain attribute
    def find_node_by_name(node, name):
        if name in node.get("name", ""):
            return node
        for child in node.get("children", []):
            result = find_node_by_name(child, name)
            if result:
                return result
        return None

    unmapped_node = find_node_by_name(tree, "File2")
    if unmapped_node:
        # Should either have no domain key or domain is None
        assert unmapped_node.get("domain") is None


def test_non_partitioned_run_renders_tree_unchanged():
    """A non-partitioned run (domain_map=None) renders with depth-based colors unchanged."""
    graph = {
        "nodes": [
            {"id": "f1", "label": "File1", "source_file": "src/file1.py"},
            {"id": "func1", "label": "func1", "source_file": "src/file1.py"},
        ],
        "links": [],
    }

    # No domain_map provided (backward compatibility case)
    tree = build_tree(graph, domain_map=None)

    from graphify.tree_html import emit_html
    html = emit_html(tree, title="Test", header="Test Tree")

    # Should render without domains
    assert html  # Non-empty output

    # Check that the fallback (depth/phase-based) coloring code is still present
    assert "levelSpecificPalettes" in html
    assert "phaseColors" in html

    # Nodes should not have domain attributes
    def has_domain_in_tree(node):
        if "domain" in node:
            return True
        for child in node.get("children", []):
            if has_domain_in_tree(child):
                return True
        return False

    assert not has_domain_in_tree(tree), "Non-partitioned tree should not have domain attributes"


# ── Truncation marker link tests (Slice 3.7) ─────────────────────────────────


def test_directory_with_250_children_renders_truncation_marker_with_link():
    """A directory with 250 children renders a truncation marker with a link to the owning scope."""
    from graphify.tree_html import DEFAULT_MAX_CHILDREN

    # Build a synthetic graph with one file containing 250 symbols
    nodes = [{"id": f"sym_{i}", "label": f"Symbol{i}", "source_file": "src/module.py"}
             for i in range(250)]
    graph = {"nodes": nodes, "links": []}

    scope_map = {"src/module.py": "my-scope"}

    tree = build_tree(graph, scope_map=scope_map, max_children=DEFAULT_MAX_CHILDREN)

    # Navigate: root -> src -> module.py
    assert "children" in tree
    src_dir = next(c for c in tree["children"] if c["name"] == "src")
    module_file = next(c for c in src_dir["children"] if c["name"] == "module.py")

    # The file should have exactly 200 symbols + 1 truncation marker
    assert len(module_file["children"]) == DEFAULT_MAX_CHILDREN + 1

    # The last child should be the truncation marker
    truncation_marker = module_file["children"][-1]
    assert truncation_marker["name"] == "(+50 more)"
    assert truncation_marker["total_count"] == 50

    # The marker should include a link to the scope's page
    assert "link" in truncation_marker
    assert truncation_marker["link"] == "scopes/my-scope/graph.html"


def test_truncation_marker_link_target_exists_on_disk(tmp_path):
    """That link target exists on disk (integration test)."""
    from graphify.tree_html import DEFAULT_MAX_CHILDREN

    nodes = [{"id": f"sym_{i}", "label": f"Symbol{i}", "source_file": "engine/renderer.cpp"}
             for i in range(220)]
    graph = {"nodes": nodes, "links": []}

    scope_map = {"engine/renderer.cpp": "renderer-module"}

    tree = build_tree(graph, scope_map=scope_map, max_children=200)

    # Create the expected target file
    scope_dir = tmp_path / "scopes" / "renderer-module"
    scope_dir.mkdir(parents=True)
    (scope_dir / "graph.html").write_text("<html>test</html>", encoding="utf-8")

    # Navigate to the file node
    engine_dir = next(c for c in tree["children"] if c["name"] == "engine")
    renderer_file = next(c for c in engine_dir["children"] if c["name"] == "renderer.cpp")

    # Find the truncation marker
    truncation_marker = renderer_file["children"][-1]
    assert "(+20 more)" in truncation_marker["name"]
    link_path = truncation_marker["link"]

    # Verify the link target exists
    target_file = tmp_path / link_path
    assert target_file.exists(), f"Link target {target_file} should exist"


def test_directory_with_5_children_renders_no_truncation_marker():
    """A directory with 5 children (well under 200) renders no marker."""
    from graphify.tree_html import DEFAULT_MAX_CHILDREN

    nodes = [{"id": f"sym_{i}", "label": f"Symbol{i}", "source_file": "src/utils.py"}
             for i in range(5)]
    graph = {"nodes": nodes, "links": []}

    scope_map = {"src/utils.py": "utils-scope"}

    tree = build_tree(graph, scope_map=scope_map, max_children=DEFAULT_MAX_CHILDREN)

    # Navigate to the file
    src_dir = next(c for c in tree["children"] if c["name"] == "src")
    utils_file = next(c for c in src_dir["children"] if c["name"] == "utils.py")

    # All 5 symbols should be present, no truncation marker
    assert len(utils_file["children"]) == 5
    assert all("(+" not in c["name"] for c in utils_file["children"])


def test_truncation_marker_states_omitted_count():
    """The marker still states how many children were omitted."""
    # Create exactly 300 symbols to verify the count calculation
    nodes = [{"id": f"sym_{i}", "label": f"Symbol{i}", "source_file": "lib/core.js"}
             for i in range(300)]
    graph = {"nodes": nodes, "links": []}

    scope_map = {"lib/core.js": "core-lib"}

    tree = build_tree(graph, scope_map=scope_map, max_children=200)

    # Navigate to the file
    lib_dir = next(c for c in tree["children"] if c["name"] == "lib")
    core_file = next(c for c in lib_dir["children"] if c["name"] == "core.js")

    # Should have 200 symbols + 1 marker for the remaining 100
    assert len(core_file["children"]) == 201
    truncation_marker = core_file["children"][-1]
    assert truncation_marker["name"] == "(+100 more)"
    assert truncation_marker["total_count"] == 100


def test_directory_level_truncation_with_250_subdirectories():
    """A directory with 250 subdirectories renders a truncation marker with link."""
    # Create 250 files in different subdirectories under src/
    nodes = []
    for i in range(250):
        nodes.append({
            "id": f"file_{i}",
            "label": f"File{i}",
            "source_file": f"src/dir_{i:03d}/file.py"
        })
    graph = {"nodes": nodes, "links": []}

    # All files belong to the same scope
    scope_map = {f"src/dir_{i:03d}/file.py": "main-scope" for i in range(250)}

    tree = build_tree(graph, scope_map=scope_map, max_children=200)

    # Navigate to src directory
    src_dir = next(c for c in tree["children"] if c["name"] == "src")

    # src should have exactly 200 children + 1 truncation marker
    assert len(src_dir["children"]) == 201

    # The last child should be the truncation marker
    truncation_marker = src_dir["children"][-1]
    assert truncation_marker["name"] == "(+50 more)"

    # The marker should have a link to the owning scope
    assert "link" in truncation_marker
    assert truncation_marker["link"] == "scopes/main-scope/graph.html"


def test_no_scope_map_produces_marker_without_link():
    """When scope_map is None, truncation markers appear without links."""
    nodes = [{"id": f"sym_{i}", "label": f"Symbol{i}", "source_file": "src/big.py"}
             for i in range(250)]
    graph = {"nodes": nodes, "links": []}

    # No scope_map provided
    tree = build_tree(graph, max_children=200)

    src_dir = next(c for c in tree["children"] if c["name"] == "src")
    big_file = next(c for c in src_dir["children"] if c["name"] == "big.py")

    # Truncation marker should exist but without a link
    truncation_marker = big_file["children"][-1]
    assert truncation_marker["name"] == "(+50 more)"
    assert "link" not in truncation_marker


def test_normalized_path_matching_for_scope_lookup():
    """Scope lookup handles Windows-style backslashes vs forward slashes."""
    nodes = [{"id": f"sym_{i}", "label": f"Symbol{i}", "source_file": "engine\\core.cpp"}
             for i in range(210)]
    graph = {"nodes": nodes, "links": []}

    # scope_map uses forward slashes, but source_file has backslashes
    scope_map = {"engine/core.cpp": "engine-core"}

    tree = build_tree(graph, scope_map=scope_map, max_children=200)

    # Navigate to the file
    engine_dir = next(c for c in tree["children"] if c["name"] == "engine")
    core_file = next(c for c in engine_dir["children"] if c["name"] == "core.cpp")

    # Truncation marker should still have the link despite path mismatch
    truncation_marker = core_file["children"][-1]
    assert truncation_marker["link"] == "scopes/engine-core/graph.html"


def test_injectable_max_children_threshold():
    """Verify max_children parameter is respected for testing with smaller fixtures."""
    nodes = [{"id": f"sym_{i}", "label": f"Symbol{i}", "source_file": "small.py"}
             for i in range(15)]
    graph = {"nodes": nodes, "links": []}

    scope_map = {"small.py": "test-scope"}

    # Set a low threshold for testing
    tree = build_tree(graph, scope_map=scope_map, max_children=10)

    # Navigate to the file
    small_file = next(c for c in tree["children"] if c["name"] == "small.py")

    # Should have 10 symbols + 1 marker for the remaining 5
    assert len(small_file["children"]) == 11
    truncation_marker = small_file["children"][-1]
    assert truncation_marker["name"] == "(+5 more)"
    assert truncation_marker["link"] == "scopes/test-scope/graph.html"
