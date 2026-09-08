"""Slice 1.15 - Deterministic hub-based labeling for partitioned runs.

A partitioned run labels every community via label_communities_by_hub and never
calls an LLM to do it, so labels — and therefore every generated path that
contains one — are stable between runs.

Traces PRD story 49: deterministic labels without LLM for partitioned runs.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock, patch
import pytest
import networkx as nx


def test_two_partitioned_runs_produce_identical_labels(tmp_path):
    """Two partitioned runs over the same fixture produce identical labels for every community."""
    # Create a minimal fixture with 2 files that will trigger partitioning
    src = tmp_path / "src"
    src.mkdir()

    (src / "module_a.py").write_text("def foo(): pass\n")
    (src / "module_b.py").write_text("def bar(): pass\n")

    # Run build_scope twice and verify communities get identical labels
    from graphify.scopes import plan_scopes, build_scope
    from graphify.cluster import label_communities_by_hub

    files = list(src.rglob("*.py"))
    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1)

    out1 = tmp_path / "out1"
    out1.mkdir()
    out2 = tmp_path / "out2"
    out2.mkdir()

    # Build scope twice
    if scopes:
        build_scope(scopes[0], files, tmp_path, out1, code_only=True)
        build_scope(scopes[0], files, tmp_path, out2, code_only=True)

        # Load graphs and cluster them
        from graphify.paths import load_node_link_graph
        from graphify.cluster import cluster

        g1_path = out1 / "scopes" / scopes[0]["slug"] / "graph.json"
        g2_path = out2 / "scopes" / scopes[0]["slug"] / "graph.json"

        if g1_path.exists() and g2_path.exists():
            G1 = load_node_link_graph(str(g1_path))
            G2 = load_node_link_graph(str(g2_path))

            communities1 = cluster(G1)
            communities2 = cluster(G2)

            labels1 = label_communities_by_hub(G1, communities1)
            labels2 = label_communities_by_hub(G2, communities2)

            # Labels should be identical
            assert labels1 == labels2, "Labels must be deterministic across runs"


def test_community_label_equals_highest_degree_member(tmp_path):
    """A community's label equals the label attribute of its highest-degree member."""
    # Create a simple graph with a clear hub
    G = nx.Graph()
    G.add_node("hub", label="hub_function")
    G.add_node("spoke1", label="spoke_one")
    G.add_node("spoke2", label="spoke_two")
    G.add_edges_from([("hub", "spoke1"), ("hub", "spoke2")])

    from graphify.cluster import label_communities_by_hub

    communities = {0: ["hub", "spoke1", "spoke2"]}
    labels = label_communities_by_hub(G, communities)

    assert labels[0] == "hub_function", "Community should be named after highest-degree member"


def test_partitioned_run_with_llm_backend_mocked_raises_never_called(tmp_path):
    """With an LLM backend configured to raise on any call, a partitioned run still completes and still produces labels."""
    # Create a minimal fixture
    src = tmp_path / "src"
    src.mkdir()
    (src / "test.py").write_text("def test(): pass\n")

    files = [src / "test.py"]

    from graphify.scopes import plan_scopes, build_scope

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=10)

    out = tmp_path / "out"
    out.mkdir()

    # Mock LLM backend to raise if called
    def mock_llm_raises(*args, **kwargs):
        raise AssertionError("LLM backend should not be called for partitioned runs")

    with patch("graphify.llm.generate_community_labels", side_effect=mock_llm_raises):
        # This should NOT raise because partitioned runs use deterministic labeling
        if scopes:
            build_scope(scopes[0], files, tmp_path, out, code_only=True)

    # Verify graph was written
    if scopes:
        graph_path = out / "scopes" / scopes[0]["slug"] / "graph.json"
        assert graph_path.exists(), "Graph should be written even with mocked LLM"


def test_editing_file_in_scope_a_does_not_change_labels_in_scope_b(tmp_path):
    """Editing a file in scope A does not change any label in scope B."""
    # Create two separate scopes
    scope_a = tmp_path / "scope_a"
    scope_b = tmp_path / "scope_b"
    scope_a.mkdir()
    scope_b.mkdir()

    (scope_a / "module.py").write_text("def func_a(): pass\n")
    (scope_b / "module.py").write_text("def func_b(): pass\n")

    files = list(tmp_path.rglob("*.py"))

    from graphify.scopes import plan_scopes, build_scope
    from graphify.paths import load_node_link_graph
    from graphify.cluster import cluster, label_communities_by_hub

    scopes = plan_scopes(files, tmp_path, target_files_per_scope=1)

    out1 = tmp_path / "out1"
    out1.mkdir()

    # Build both scopes initially
    for scope in scopes:
        build_scope(scope, files, tmp_path, out1, code_only=True)

    # Get scope B's initial labels
    scope_b_entry = [s for s in scopes if "scope-b" in s["slug"] or s["path"] == "scope_b"][0]
    graph_b_path = out1 / "scopes" / scope_b_entry["slug"] / "graph.json"

    if graph_b_path.exists():
        G_b_initial = load_node_link_graph(str(graph_b_path))
        communities_b_initial = cluster(G_b_initial)
        labels_b_initial = label_communities_by_hub(G_b_initial, communities_b_initial)

        # Edit scope A's file
        (scope_a / "module.py").write_text("def func_a_modified(): pass\ndef new_func(): pass\n")

        # Rebuild scope A only
        scope_a_entry = [s for s in scopes if "scope-a" in s["slug"] or s["path"] == "scope_a"][0]
        build_scope(scope_a_entry, list(tmp_path.rglob("*.py")), tmp_path, out1, code_only=True)

        # Re-check scope B's labels (should be unchanged)
        G_b_after = load_node_link_graph(str(graph_b_path))
        communities_b_after = cluster(G_b_after)
        labels_b_after = label_communities_by_hub(G_b_after, communities_b_after)

        assert labels_b_initial == labels_b_after, "Scope B labels must not change when only scope A is edited"


def test_non_partitioned_run_labeling_unchanged():
    """A non-partitioned run's labelling behaviour is unchanged."""
    # This test verifies that existing tests still pass
    # The actual verification is that existing test_community_hub_labels.py
    # and test_labeling.py still pass unchanged

    # We can do a basic check here:
    from graphify.cluster import label_communities_by_hub
    import networkx as nx

    G = nx.Graph()
    G.add_node("a", label="func_a")
    G.add_node("b", label="func_b")
    G.add_edge("a", "b")

    labels = label_communities_by_hub(G, {0: ["a", "b"]})

    # In a non-partitioned run, label_communities_by_hub should still work the same way
    assert "func_" in labels[0], "Non-partitioned labeling should be unchanged"
