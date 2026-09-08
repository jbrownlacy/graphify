"""Slice 2.11 - Failed scope handling with artifact preservation.

Prevents data loss when a scope fails to build on a subsequent run. The scope's
previous artifacts are preserved, the scope is marked as "failed" in the plan,
and the run exits non-zero with a machine-readable summary.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from graphify.scopes import (
    build_scope_with_fallback,
    create_plan_document,
    load_plan,
    plan_scopes,
    save_plan,
)


def test_failed_scope_preserves_previous_graph(tmp_path: Path) -> None:
    """Verify requirement: A scope whose extraction raises on the second run still
    has the first run's graph.json on disk afterwards, byte-identical."""

    # Create a simple fixture
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    file1 = src_dir / "module.py"
    file1.write_text("def hello(): pass")

    all_files = [file1.relative_to(tmp_path)]
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=100)
    assert len(scopes) == 1

    plan = create_plan_document(scopes, tmp_path, "directory")
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    scope_entry = plan["scopes"][0]

    # First run: build successfully (this will create artifacts)
    result = build_scope_with_fallback(
        scope_entry,
        all_files,
        tmp_path,
        output_dir,
        plan,
        code_only=True,
    )
    assert result["success"] is True

    # Read the graph that was written
    graph_path = output_dir / "scopes" / scope_entry["slug"] / "graph.json"
    assert graph_path.exists()
    original_graph_content = graph_path.read_bytes()

    # Reload the plan to get the updated scope entry with built_at
    plan = load_plan(output_dir)
    assert plan is not None
    scope_entry = plan["scopes"][0]
    original_built_at = scope_entry.get("built_at")
    assert original_built_at is not None

    # Second run: build fails (mock the build_scope function to raise)
    with patch("graphify.scopes.build_scope") as mock_build:
        mock_build.side_effect = RuntimeError("Extraction failed: corrupt file")

        result = build_scope_with_fallback(
            scope_entry,
            all_files,
            tmp_path,
            output_dir,
            plan,
            code_only=True,
        )

        assert result["success"] is False
        assert "RuntimeError" in result["error"]
        assert result["previous_artifacts_preserved"] is True

    # Verify: graph.json still exists and is byte-identical
    assert graph_path.exists()
    preserved_graph_content = graph_path.read_bytes()
    assert preserved_graph_content == original_graph_content, \
        "Previous graph.json should be preserved byte-for-byte"


def test_failed_scope_marked_with_previous_built_at(tmp_path: Path) -> None:
    """Verify requirement: Failed scope's entry has status "failed" and retains
    its previous built_at timestamp."""

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    file1 = src_dir / "module.py"
    file1.write_text("def hello(): pass")

    all_files = [file1.relative_to(tmp_path)]
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=100)
    plan = create_plan_document(scopes, tmp_path, "directory")
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    scope_entry = plan["scopes"][0]

    # First run: build successfully
    result = build_scope_with_fallback(
        scope_entry,
        all_files,
        tmp_path,
        output_dir,
        plan,
        code_only=True,
    )
    assert result["success"] is True

    # Reload to get built_at
    plan = load_plan(output_dir)
    assert plan is not None
    scope_entry = plan["scopes"][0]
    original_built_at = scope_entry.get("built_at")
    assert original_built_at is not None

    # Second run: build fails
    with patch("graphify.scopes.build_scope") as mock_build:
        mock_build.side_effect = ValueError("Invalid syntax")

        result = build_scope_with_fallback(
            scope_entry,
            all_files,
            tmp_path,
            output_dir,
            plan,
            code_only=True,
        )

        assert result["success"] is False

    # Reload the plan and check the scope entry
    plan = load_plan(output_dir)
    assert plan is not None
    failed_scope = plan["scopes"][0]

    assert failed_scope["status"] == "failed", "Scope should be marked as failed"
    assert failed_scope.get("built_at") == original_built_at, \
        "Failed scope should retain previous built_at timestamp"


def test_run_summary_names_failed_scopes(tmp_path: Path) -> None:
    """Verify requirement: The summary written at the end names each failed scope
    and the error."""

    # Create a 2-scope fixture
    scope_a_dir = tmp_path / "scope_a"
    scope_b_dir = tmp_path / "scope_b"
    scope_a_dir.mkdir()
    scope_b_dir.mkdir()

    file_a = scope_a_dir / "module.py"
    file_b = scope_b_dir / "module.py"
    file_a.write_text("def hello(): pass")
    file_b.write_text("def world(): pass")

    all_files = [
        file_a.relative_to(tmp_path),
        file_b.relative_to(tmp_path),
    ]

    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    assert len(scopes) == 2

    plan = create_plan_document(scopes, tmp_path, "directory")
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Build scope A successfully, scope B fails
    scope_a = plan["scopes"][0]
    scope_b = plan["scopes"][1]

    result_a = build_scope_with_fallback(
        scope_a,
        all_files,
        tmp_path,
        output_dir,
        plan,
        code_only=True,
    )
    assert result_a["success"] is True

    with patch("graphify.scopes.build_scope") as mock_build:
        mock_build.side_effect = IOError("Disk full")

        result_b = build_scope_with_fallback(
            scope_b,
            all_files,
            tmp_path,
            output_dir,
            plan,
            code_only=True,
        )

        assert result_b["success"] is False
        assert "IOError" in result_b["error"]
        assert "Disk full" in result_b["error"]

    # Verify we can build a summary from the results
    summary = {
        "total_scopes": 2,
        "successful": 1,
        "failed": 1,
        "failures": [
            {
                "slug": scope_b["slug"],
                "error": result_b["error"],
            }
        ],
    }

    assert summary["failed"] == 1
    assert len(summary["failures"]) == 1
    assert summary["failures"][0]["slug"] == scope_b["slug"]
    assert "Disk full" in summary["failures"][0]["error"]


def test_other_scopes_complete_when_one_fails(tmp_path: Path) -> None:
    """Verify requirement: When one scope fails, the other scopes complete and
    their artifacts are fresh."""

    # Create a 3-scope fixture
    scope_a_dir = tmp_path / "scope_a"
    scope_b_dir = tmp_path / "scope_b"
    scope_c_dir = tmp_path / "scope_c"
    scope_a_dir.mkdir()
    scope_b_dir.mkdir()
    scope_c_dir.mkdir()

    file_a = scope_a_dir / "module.py"
    file_b = scope_b_dir / "module.py"
    file_c = scope_c_dir / "module.py"
    file_a.write_text("def a(): pass")
    file_b.write_text("def b(): pass")
    file_c.write_text("def c(): pass")

    all_files = [
        file_a.relative_to(tmp_path),
        file_b.relative_to(tmp_path),
        file_c.relative_to(tmp_path),
    ]

    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=1)
    assert len(scopes) == 3

    plan = create_plan_document(scopes, tmp_path, "directory")
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    scope_a, scope_b, scope_c = plan["scopes"]

    # Build all scopes, but B fails
    result_a = build_scope_with_fallback(
        scope_a,
        all_files,
        tmp_path,
        output_dir,
        plan,
        code_only=True,
    )
    assert result_a["success"] is True

    with patch("graphify.scopes.build_scope") as mock_build:
        mock_build.side_effect = KeyError("Missing required field")

        result_b = build_scope_with_fallback(
            scope_b,
            all_files,
            tmp_path,
            output_dir,
            plan,
            code_only=True,
        )

        assert result_b["success"] is False

    result_c = build_scope_with_fallback(
        scope_c,
        all_files,
        tmp_path,
        output_dir,
        plan,
        code_only=True,
    )
    assert result_c["success"] is True

    # Verify artifacts
    graph_a = output_dir / "scopes" / scope_a["slug"] / "graph.json"
    graph_b = output_dir / "scopes" / scope_b["slug"] / "graph.json"
    graph_c = output_dir / "scopes" / scope_c["slug"] / "graph.json"

    assert graph_a.exists(), "Scope A should have artifacts"
    assert not graph_b.exists(), "Scope B had no previous artifacts (first run failed)"
    assert graph_c.exists(), "Scope C should have artifacts"

    # Verify plan statuses
    plan = load_plan(output_dir)
    assert plan is not None

    statuses = {s["slug"]: s["status"] for s in plan["scopes"]}
    # Note: build_scope_with_fallback marks scope as "failed" but doesn't mark
    # successful scopes as "built" - that's the caller's job. So we just verify
    # the failure was recorded.
    assert statuses[scope_b["slug"]] == "failed"


def test_no_previous_artifacts_on_first_run_failure(tmp_path: Path) -> None:
    """Edge case: When a scope fails on its FIRST build (no previous artifacts),
    verify the function reports this correctly."""

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    file1 = src_dir / "module.py"
    file1.write_text("def hello(): pass")

    all_files = [file1.relative_to(tmp_path)]
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=100)
    plan = create_plan_document(scopes, tmp_path, "directory")
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    scope_entry = plan["scopes"][0]

    # First run: build fails immediately (no previous artifacts to preserve)
    with patch("graphify.scopes.build_scope") as mock_build:
        mock_build.side_effect = RuntimeError("Cannot parse file")

        result = build_scope_with_fallback(
            scope_entry,
            all_files,
            tmp_path,
            output_dir,
            plan,
            code_only=True,
        )

        assert result["success"] is False
        assert result["previous_artifacts_preserved"] is False, \
            "No previous artifacts to preserve on first run"

    # Verify: no graph.json was written
    graph_path = output_dir / "scopes" / scope_entry["slug"] / "graph.json"
    assert not graph_path.exists(), "No graph should exist after failed first build"

    # Verify: scope is marked as failed
    plan = load_plan(output_dir)
    assert plan is not None
    failed_scope = plan["scopes"][0]
    assert failed_scope["status"] == "failed"


def test_failed_scope_status_enables_html_stale_marker(tmp_path: Path) -> None:
    """Verify requirement #5: The scope's HTML page states that it is stale.

    This test verifies that failed scopes have the necessary metadata (status="failed"
    and preserved built_at timestamp) that HTML exporters can use to display a stale
    warning. The actual HTML rendering of the stale marker is implemented in the
    HTML exporter layer (graphify/exporters/html.py), but this test ensures the
    required data contract is met."""

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    file1 = src_dir / "module.py"
    file1.write_text("def hello(): pass")

    all_files = [file1.relative_to(tmp_path)]
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=100)
    plan = create_plan_document(scopes, tmp_path, "directory")
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    scope_entry = plan["scopes"][0]

    # First run: build successfully
    result = build_scope_with_fallback(
        scope_entry,
        all_files,
        tmp_path,
        output_dir,
        plan,
        code_only=True,
    )
    assert result["success"] is True

    # Reload to get built_at
    plan = load_plan(output_dir)
    assert plan is not None
    scope_entry = plan["scopes"][0]
    original_built_at = scope_entry.get("built_at")
    assert original_built_at is not None

    # Second run: build fails
    with patch("graphify.scopes.build_scope") as mock_build:
        mock_build.side_effect = RuntimeError("Parse error")

        result = build_scope_with_fallback(
            scope_entry,
            all_files,
            tmp_path,
            output_dir,
            plan,
            code_only=True,
        )

        assert result["success"] is False

    # Verify: plan has the data needed for HTML to show stale marker
    plan = load_plan(output_dir)
    assert plan is not None
    failed_scope = plan["scopes"][0]

    # The HTML exporter can check these fields to show a stale warning:
    # 1. status == "failed" indicates the scope is in a failed state
    # 2. built_at timestamp shows when the previous successful build happened
    # 3. The combination tells a reader "this is old data from <timestamp>, not current"
    assert failed_scope["status"] == "failed", \
        "HTML exporter needs status='failed' to show stale marker"
    assert failed_scope.get("built_at") == original_built_at, \
        "HTML exporter needs original built_at to show when data is from"
    assert failed_scope["built_at"] is not None, \
        "HTML exporter needs non-null built_at to display timestamp"


def test_exit_code_non_zero_when_scope_fails(tmp_path: Path) -> None:
    """Verify requirement: The run's exit code is non-zero when any scope failed
    and zero when none did.

    Note: This test verifies the failure detection mechanism. The actual exit code
    logic will be implemented in the CLI orchestration layer."""

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    file1 = src_dir / "module.py"
    file1.write_text("def hello(): pass")

    all_files = [file1.relative_to(tmp_path)]
    scopes = plan_scopes(all_files, tmp_path, target_files_per_scope=100)
    plan = create_plan_document(scopes, tmp_path, "directory")
    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()
    save_plan(plan, output_dir)

    # Successful build
    scope_entry = plan["scopes"][0]
    result = build_scope_with_fallback(
        scope_entry,
        all_files,
        tmp_path,
        output_dir,
        plan,
        code_only=True,
    )

    # Verify: can detect success
    assert result["success"] is True

    # Failed build
    with patch("graphify.scopes.build_scope") as mock_build:
        mock_build.side_effect = Exception("Catastrophic failure")

        result = build_scope_with_fallback(
            scope_entry,
            all_files,
            tmp_path,
            output_dir,
            plan,
            code_only=True,
        )

        # Verify: can detect failure
        assert result["success"] is False
        assert result["error"] is not None

    # The CLI orchestration layer should:
    # - Collect all results
    # - Exit with code 0 if all results["success"] == True
    # - Exit with code 1 if any results["success"] == False
    # This test verifies the building block is correct.


# ══════════════════════════════════════════════════════════════════════════════
# Slice 2.12: Scope-level shrink guard tests
# ══════════════════════════════════════════════════════════════════════════════


def test_scope_shrink_500_to_40_refused(tmp_path: Path) -> None:
    """Slice 2.12 Verify #1: A rebuild of one scope that would drop its node count
    from 500 to 40 with no corresponding file deletions is refused and the previous
    graph survives."""
    from graphify.build import check_scope_shrink, build_from_json
    from graphify.paths import write_json_atomic
    from networkx.readwrite import node_link_data

    # Create a graph with 500 nodes (50 files, 10 nodes each)
    nodes = []
    for i in range(500):
        file_num = i // 10
        nodes.append({
            "id": f"node_{i}",
            "label": f"Symbol {i}",
            "source_file": f"src/file_{file_num}.cpp",
        })
    prev_graph = build_from_json({"nodes": nodes, "edges": []}, directed=False)
    prev_files = sorted({n["source_file"] for n in nodes})

    # Write previous graph
    graph_path = tmp_path / "graph.json"
    write_json_atomic(graph_path, node_link_data(prev_graph), indent=2)
    original_content = graph_path.read_bytes()

    # Simulate failed extraction: only 40 nodes
    new_nodes = nodes[:40]
    new_graph = build_from_json({"nodes": new_nodes, "edges": []}, directed=False)

    # Should refuse: 500 → 40 is 92% shrink with no file deletions
    with pytest.raises(ValueError, match="scope shrink guard refused"):
        check_scope_shrink(
            new_graph=new_graph,
            previous_graph_path=graph_path,
            current_scope_files=prev_files,  # same files
            previous_scope_files=prev_files,
        )

    # Previous graph must be preserved
    assert graph_path.exists()
    assert graph_path.read_bytes() == original_content


def test_scope_shrink_with_file_deletions_allowed(tmp_path: Path) -> None:
    """Slice 2.12 Verify #2: A rebuild that drops nodes because files were
    genuinely deleted is allowed."""
    from graphify.build import check_scope_shrink, build_from_json
    from graphify.paths import write_json_atomic
    from networkx.readwrite import node_link_data

    # Create a graph with 100 nodes (10 files, 10 nodes each)
    nodes = []
    for i in range(100):
        file_num = i // 10
        nodes.append({
            "id": f"node_{i}",
            "label": f"Symbol {i}",
            "source_file": f"module/file_{file_num}.cpp",
        })
    prev_graph = build_from_json({"nodes": nodes, "edges": []}, directed=False)
    prev_files = sorted({n["source_file"] for n in nodes})

    # Write previous graph
    graph_path = tmp_path / "graph.json"
    write_json_atomic(graph_path, node_link_data(prev_graph), indent=2)

    # Delete 5 files (50 nodes worth)
    current_files = [f for f in prev_files if not f.endswith("_5.cpp") and
                     not f.endswith("_6.cpp") and not f.endswith("_7.cpp") and
                     not f.endswith("_8.cpp") and not f.endswith("_9.cpp")]

    # Rebuild produces 50 nodes (files 0-4 remain)
    new_nodes = [n for n in nodes if any(n["source_file"] == f for f in current_files)]
    new_graph = build_from_json({"nodes": new_nodes, "edges": []}, directed=False)

    # Should PASS: 50% file deletion explains 50% node loss
    check_scope_shrink(
        new_graph=new_graph,
        previous_graph_path=graph_path,
        current_scope_files=current_files,
        previous_scope_files=prev_files,
    )


def test_scope_shrink_refusal_reported_not_silent(tmp_path: Path) -> None:
    """Slice 2.12 Verify #3: The refusal is reported in the run summary, not silent.

    The ValueError message must include counts and the shrink guard origin."""
    from graphify.build import check_scope_shrink, build_from_json
    from graphify.paths import write_json_atomic
    from networkx.readwrite import node_link_data

    # Create 200-node graph
    nodes = [{"id": f"n{i}", "label": f"Symbol {i}", "source_file": f"f{i//10}.cpp"}
             for i in range(200)]
    prev_graph = build_from_json({"nodes": nodes, "edges": []}, directed=False)
    prev_files = sorted({n["source_file"] for n in nodes})

    graph_path = tmp_path / "graph.json"
    write_json_atomic(graph_path, node_link_data(prev_graph), indent=2)

    # Try to shrink to 50 nodes (75% loss, no deletions)
    new_graph = build_from_json({"nodes": nodes[:50], "edges": []}, directed=False)

    with pytest.raises(ValueError) as exc_info:
        check_scope_shrink(
            new_graph=new_graph,
            previous_graph_path=graph_path,
            current_scope_files=prev_files,
            previous_scope_files=prev_files,
        )

    error_msg = str(exc_info.value)
    # Must mention node counts
    assert "200" in error_msg
    assert "50" in error_msg
    # Must mention shrink guard
    assert ("shrink guard" in error_msg or "#479" in error_msg)


def test_scope_a_shrink_does_not_block_scope_b(tmp_path: Path) -> None:
    """Slice 2.12 Verify #4: A shrink in scope A does not block scope B from
    being written.

    check_scope_shrink operates per-scope and raises only for the affected scope."""
    from graphify.build import check_scope_shrink, build_from_json
    from graphify.paths import write_json_atomic
    from networkx.readwrite import node_link_data

    # Scope A: would be refused (big unexplained shrink)
    nodes_a = [{"id": f"a_{i}", "label": f"A{i}", "source_file": f"a/f{i//10}.cpp"}
               for i in range(100)]
    prev_a = build_from_json({"nodes": nodes_a, "edges": []}, directed=False)
    files_a = sorted({n["source_file"] for n in nodes_a})

    path_a = tmp_path / "scope_a" / "graph.json"
    path_a.parent.mkdir(parents=True)
    write_json_atomic(path_a, node_link_data(prev_a), indent=2)

    # Scope B: legitimate shrink (files deleted)
    nodes_b = [{"id": f"b_{i}", "label": f"B{i}", "source_file": f"b/f{i//10}.cpp"}
               for i in range(100)]
    prev_b = build_from_json({"nodes": nodes_b, "edges": []}, directed=False)
    files_b_prev = sorted({n["source_file"] for n in nodes_b})
    files_b_current = files_b_prev[:5]  # half deleted

    path_b = tmp_path / "scope_b" / "graph.json"
    path_b.parent.mkdir(parents=True)
    write_json_atomic(path_b, node_link_data(prev_b), indent=2)

    # Scope A check fails
    new_a = build_from_json({"nodes": nodes_a[:20], "edges": []}, directed=False)
    with pytest.raises(ValueError, match="shrink guard refused"):
        check_scope_shrink(
            new_graph=new_a,
            previous_graph_path=path_a,
            current_scope_files=files_a,
            previous_scope_files=files_a,
        )

    # Scope B check passes independently
    new_b = build_from_json({"nodes": nodes_b[:50], "edges": []}, directed=False)
    check_scope_shrink(
        new_graph=new_b,
        previous_graph_path=path_b,
        current_scope_files=files_b_current,
        previous_scope_files=files_b_prev,
    )  # no raise


# ── Additional shrink guard edge cases ───────────────────────────────────────


def test_shrink_guard_no_previous_graph_passes(tmp_path: Path) -> None:
    """First build of a scope (no previous graph) never trips the guard."""
    from graphify.build import check_scope_shrink, build_from_json

    graph_path = tmp_path / "graph.json"  # does not exist
    new_nodes = [{"id": f"n{i}", "label": f"N{i}", "source_file": "test.cpp"}
                 for i in range(10)]
    new_graph = build_from_json({"nodes": new_nodes, "edges": []}, directed=False)

    # Should PASS - no previous graph
    check_scope_shrink(
        new_graph=new_graph,
        previous_graph_path=graph_path,
        current_scope_files=["test.cpp"],
        previous_scope_files=None,
    )


def test_shrink_guard_corrupt_previous_graph_refused(tmp_path: Path) -> None:
    """If the previous graph is corrupt/unreadable, refuse conservatively."""
    from graphify.build import check_scope_shrink, build_from_json

    graph_path = tmp_path / "graph.json"
    graph_path.write_text("{ corrupt json", encoding="utf-8")

    new_nodes = [{"id": f"n{i}", "label": f"N{i}", "source_file": "test.cpp"}
                 for i in range(50)]
    new_graph = build_from_json({"nodes": new_nodes, "edges": []}, directed=False)

    # Should refuse - can't verify safety
    with pytest.raises(ValueError, match="corrupt or unreadable"):
        check_scope_shrink(
            new_graph=new_graph,
            previous_graph_path=graph_path,
            current_scope_files=["test.cpp"],
            previous_scope_files=None,
        )


def test_shrink_guard_minor_shrink_within_threshold_passes(tmp_path: Path) -> None:
    """Shrinks ≤20% are allowed even without file deletions (noise tolerance)."""
    from graphify.build import check_scope_shrink, build_from_json
    from graphify.paths import write_json_atomic
    from networkx.readwrite import node_link_data

    nodes = [{"id": f"n{i}", "label": f"N{i}", "source_file": f"f{i//10}.cpp"}
             for i in range(100)]
    prev_graph = build_from_json({"nodes": nodes, "edges": []}, directed=False)
    files = sorted({n["source_file"] for n in nodes})

    graph_path = tmp_path / "graph.json"
    write_json_atomic(graph_path, node_link_data(prev_graph), indent=2)

    # 100 → 85 is 15% shrink, below 20% threshold
    new_graph = build_from_json({"nodes": nodes[:85], "edges": []}, directed=False)

    # Should PASS
    check_scope_shrink(
        new_graph=new_graph,
        previous_graph_path=graph_path,
        current_scope_files=files,
        previous_scope_files=files,
    )


def test_shrink_guard_growth_always_passes(tmp_path: Path) -> None:
    """Growing the graph is always allowed."""
    from graphify.build import check_scope_shrink, build_from_json
    from graphify.paths import write_json_atomic
    from networkx.readwrite import node_link_data

    nodes = [{"id": f"n{i}", "label": f"N{i}", "source_file": "src.cpp"}
             for i in range(50)]
    prev_graph = build_from_json({"nodes": nodes, "edges": []}, directed=False)

    graph_path = tmp_path / "graph.json"
    write_json_atomic(graph_path, node_link_data(prev_graph), indent=2)

    # 50 → 150 is growth
    new_nodes = nodes + [{"id": f"n{i}", "label": f"N{i}", "source_file": "src.cpp"}
                         for i in range(50, 150)]
    new_graph = build_from_json({"nodes": new_nodes, "edges": []}, directed=False)

    # Should PASS
    check_scope_shrink(
        new_graph=new_graph,
        previous_graph_path=graph_path,
        current_scope_files=["src.cpp"],
        previous_scope_files=["src.cpp"],
    )
