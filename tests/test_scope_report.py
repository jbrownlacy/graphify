"""Slice 3.10: Per-scope reports contain the same sections as flat reports.

Each scope in a partitioned repo gets a GRAPH_REPORT.md with the familiar
structure: Corpus Check, Summary, God Nodes (marked scope-local), Surprising
Connections, Import Cycles, Communities, Ambiguous Edges, and Knowledge Gaps.
The report is scoped to that scope's graph only, not the whole repo.
"""
from __future__ import annotations
from pathlib import Path
import networkx as nx
from graphify.report import generate_scope_report


def test_scope_report_contains_same_section_headings():
    """Each scopes/<slug>/GRAPH_REPORT.md contains the same section headings the current flat report contains."""
    # Build a small scope graph with 2 communities
    G = nx.Graph()
    G.add_node("scope-a__file1", label="File1", kind="file", file_type="code")
    G.add_node("scope-a__func1", label="Func1", kind="function")
    G.add_node("scope-a__func2", label="Func2", kind="function")
    G.add_node("scope-a__file2", label="File2", kind="file", file_type="code")
    G.add_node("scope-a__class1", label="Class1", kind="class")

    G.add_edge("scope-a__file1", "scope-a__func1", relation="contains")
    G.add_edge("scope-a__file1", "scope-a__func2", relation="contains")
    G.add_edge("scope-a__file2", "scope-a__class1", relation="contains")
    G.add_edge("scope-a__func1", "scope-a__class1", relation="calls", confidence="EXTRACTED")

    communities = {
        0: ["scope-a__file1", "scope-a__func1", "scope-a__func2"],
        1: ["scope-a__file2", "scope-a__class1"],
    }
    cohesion_scores = {0: 0.8, 1: 0.7}
    community_labels = {0: "Core Functions", 1: "Class System"}
    god_node_list = [
        {"label": "Class1", "degree": 2, "id": "scope-a__class1"}
    ]

    detection_result = {"total_files": 2, "total_words": 500}
    token_cost = {"input": 100, "output": 50}

    report = generate_scope_report(
        G=G,
        communities=communities,
        cohesion_scores=cohesion_scores,
        community_labels=community_labels,
        god_node_list=god_node_list,
        scope_label="Scope A",
        scope_slug="scope-a",
        detection_result=detection_result,
        token_cost=token_cost,
    )

    # Verify all expected section headings are present
    assert "# Graph Report - Scope A" in report
    assert "**Scope:** `scope-a`" in report
    assert "## Corpus Check" in report
    assert "## Summary" in report
    assert "## Community Hubs (Navigation)" in report
    assert "## God Nodes (most connected - scope-local hubs)" in report
    assert "## Surprising Connections (you probably didn't know these)" in report
    assert "## Communities (2 total, 0 thin omitted)" in report

    # Verify community details sections
    assert "### Community 0 - \"Core Functions\"" in report
    assert "### Community 1 - \"Class System\"" in report


def test_scope_report_community_list_contains_only_that_scopes_communities():
    """Its community list contains only that scope's communities."""
    # Build scope A with 2 communities
    G_a = nx.Graph()
    G_a.add_node("scope-a__file1", label="File1", kind="file")
    G_a.add_node("scope-a__func1", label="Func1", kind="function")
    G_a.add_node("scope-a__func2", label="Func2", kind="function")

    G_a.add_edge("scope-a__file1", "scope-a__func1", relation="contains")
    G_a.add_edge("scope-a__file1", "scope-a__func2", relation="contains")

    communities_a = {
        0: ["scope-a__file1", "scope-a__func1", "scope-a__func2"],
    }
    labels_a = {0: "Alpha Community"}
    cohesion_a = {0: 0.8}

    report_a = generate_scope_report(
        G=G_a,
        communities=communities_a,
        cohesion_scores=cohesion_a,
        community_labels=labels_a,
        god_node_list=[],
        scope_label="Scope A",
        scope_slug="scope-a",
        detection_result={"total_files": 1, "total_words": 200},
        token_cost={"input": 50, "output": 25},
    )

    # Verify scope A's report contains only Alpha Community
    assert "Alpha Community" in report_a
    assert "Beta Community" not in report_a
    assert "Community 0" in report_a  # The ID should appear

    # Build scope B with different community
    G_b = nx.Graph()
    G_b.add_node("scope-b__file1", label="FileB", kind="file")
    G_b.add_node("scope-b__func1", label="FuncB", kind="function")

    G_b.add_edge("scope-b__file1", "scope-b__func1", relation="contains")

    communities_b = {
        0: ["scope-b__file1", "scope-b__func1"],
    }
    labels_b = {0: "Beta Community"}
    cohesion_b = {0: 0.7}

    report_b = generate_scope_report(
        G=G_b,
        communities=communities_b,
        cohesion_scores=cohesion_b,
        community_labels=labels_b,
        god_node_list=[],
        scope_label="Scope B",
        scope_slug="scope-b",
        detection_result={"total_files": 1, "total_words": 200},
        token_cost={"input": 50, "output": 25},
    )

    # Verify scope B's report contains only Beta Community
    assert "Beta Community" in report_b
    assert "Alpha Community" not in report_b


def test_scope_report_god_node_list_marked_scope_local():
    """Its god node list is marked scope-local."""
    G = nx.Graph()
    G.add_node("scope-a__hub", label="Hub", kind="class")
    G.add_node("scope-a__node1", label="Node1", kind="function")
    G.add_node("scope-a__node2", label="Node2", kind="function")

    G.add_edge("scope-a__hub", "scope-a__node1", relation="calls")
    G.add_edge("scope-a__hub", "scope-a__node2", relation="calls")

    god_node_list = [
        {"label": "Hub", "degree": 2, "id": "scope-a__hub"}
    ]

    report = generate_scope_report(
        G=G,
        communities={0: ["scope-a__hub", "scope-a__node1", "scope-a__node2"]},
        cohesion_scores={0: 0.9},
        community_labels={0: "Hub Community"},
        god_node_list=god_node_list,
        scope_label="Scope A",
        scope_slug="scope-a",
        detection_result={"total_files": 1, "total_words": 100},
        token_cost={"input": 20, "output": 10},
    )

    # Verify god nodes section has scope-local marker
    assert "## God Nodes (most connected - scope-local hubs)" in report
    assert "1. `Hub` - 2 edges (scope-local)" in report

    # Should NOT say "global" anywhere in god nodes section
    god_section = report.split("## God Nodes")[1].split("##")[0]
    assert "global" not in god_section.lower()


def test_scope_report_under_100kb():
    """Each is under 100 KB."""
    # Build a large scope graph with many communities
    G = nx.Graph()

    # Add 100 nodes and communities
    for i in range(100):
        file_id = f"scope-a__file{i}"
        func_id = f"scope-a__func{i}"
        G.add_node(file_id, label=f"File{i}", kind="file", file_type="code")
        G.add_node(func_id, label=f"Func{i}", kind="function")
        G.add_edge(file_id, func_id, relation="contains")

    # Create 20 communities
    communities = {}
    cohesion_scores = {}
    community_labels = {}
    for cid in range(20):
        start = cid * 5
        end = start + 5
        communities[cid] = [f"scope-a__file{i}" for i in range(start, min(end, 100))]
        communities[cid] += [f"scope-a__func{i}" for i in range(start, min(end, 100))]
        cohesion_scores[cid] = 0.8
        community_labels[cid] = f"Community {cid}"

    god_node_list = [
        {"label": f"Func{i}", "degree": 10 - i, "id": f"scope-a__func{i}"}
        for i in range(10)
    ]

    report = generate_scope_report(
        G=G,
        communities=communities,
        cohesion_scores=cohesion_scores,
        community_labels=community_labels,
        god_node_list=god_node_list,
        scope_label="Large Scope",
        scope_slug="large-scope",
        detection_result={"total_files": 100, "total_words": 50000},
        token_cost={"input": 10000, "output": 5000},
    )

    # Verify report is under 100 KB
    report_size_bytes = len(report.encode('utf-8'))
    assert report_size_bytes < 100 * 1024, f"Report is {report_size_bytes} bytes (>100KB)"


def test_scope_report_includes_corpus_check_and_summary():
    """Report includes Corpus Check and Summary sections with correct stats."""
    G = nx.Graph()
    G.add_node("scope-a__file1", label="File1", kind="file")
    G.add_node("scope-a__func1", label="Func1", kind="function")
    G.add_edge("scope-a__file1", "scope-a__func1", relation="contains")

    report = generate_scope_report(
        G=G,
        communities={0: ["scope-a__file1", "scope-a__func1"]},
        cohesion_scores={0: 0.8},
        community_labels={0: "Test Community"},
        god_node_list=[],
        scope_label="Test Scope",
        scope_slug="test-scope",
        detection_result={"total_files": 5, "total_words": 1000},
        token_cost={"input": 200, "output": 100},
    )

    # Verify Corpus Check section
    assert "## Corpus Check" in report
    assert "5 files" in report
    assert "~1,000 words" in report

    # Verify Summary section
    assert "## Summary" in report
    assert "2 nodes · 1 edges · 1 communities" in report
    assert "Token cost: 200 input · 100 output" in report


def test_scope_report_handles_empty_communities():
    """Report handles empty or thin communities gracefully."""
    G = nx.Graph()
    G.add_node("scope-a__file1", label="File1", kind="file", file_type="code")
    G.add_node("scope-a__func1", label="Func1", kind="function")
    G.add_edge("scope-a__file1", "scope-a__func1", relation="contains")

    # Single node community (thin)
    communities = {
        0: ["scope-a__func1"],  # Only 1 real node (file is filtered)
    }

    report = generate_scope_report(
        G=G,
        communities=communities,
        cohesion_scores={0: 0.5},
        community_labels={0: "Thin Community"},
        god_node_list=[],
        scope_label="Test Scope",
        scope_slug="test-scope",
        detection_result={"total_files": 1, "total_words": 100},
        token_cost={"input": 50, "output": 25},
        min_community_size=3,
    )

    # Thin community should be omitted from detailed listing
    assert "## Communities (1 total, 1 thin omitted)" in report
    # Should not have a Community 0 detail section
    assert "### Community 0" not in report


def test_scope_report_includes_import_cycles_for_code():
    """Report includes Import Cycles section when graph contains code."""
    G = nx.Graph()
    G.add_node("scope-a__file1.py", label="file1.py", kind="file", file_type="code")
    G.add_node("scope-a__file2.py", label="file2.py", kind="file", file_type="code")

    # Create import cycle
    G.add_edge("scope-a__file1.py", "scope-a__file2.py", relation="imports", confidence="EXTRACTED")
    G.add_edge("scope-a__file2.py", "scope-a__file1.py", relation="imports", confidence="EXTRACTED")

    report = generate_scope_report(
        G=G,
        communities={0: ["scope-a__file1.py", "scope-a__file2.py"]},
        cohesion_scores={0: 0.9},
        community_labels={0: "Code Files"},
        god_node_list=[],
        scope_label="Code Scope",
        scope_slug="code-scope",
        detection_result={"total_files": 2, "total_words": 200},
        token_cost={"input": 100, "output": 50},
    )

    # Should have Import Cycles section since graph has code
    assert "## Import Cycles" in report


def test_scope_report_extraction_confidence_breakdown():
    """Report shows extraction confidence breakdown (EXTRACTED/INFERRED/AMBIGUOUS)."""
    G = nx.Graph()
    G.add_node("scope-a__node1", label="Node1", kind="function")
    G.add_node("scope-a__node2", label="Node2", kind="function")
    G.add_node("scope-a__node3", label="Node3", kind="function")

    G.add_edge("scope-a__node1", "scope-a__node2", relation="calls", confidence="EXTRACTED")
    G.add_edge("scope-a__node2", "scope-a__node3", relation="calls", confidence="INFERRED", confidence_score=0.75)

    report = generate_scope_report(
        G=G,
        communities={0: ["scope-a__node1", "scope-a__node2", "scope-a__node3"]},
        cohesion_scores={0: 0.8},
        community_labels={0: "Functions"},
        god_node_list=[],
        scope_label="Test Scope",
        scope_slug="test-scope",
        detection_result={"total_files": 1, "total_words": 100},
        token_cost={"input": 50, "output": 25},
    )

    # Should show confidence breakdown
    assert "Extraction:" in report
    assert "EXTRACTED" in report
    assert "INFERRED" in report


def test_scope_report_knowledge_gaps_section():
    """Report includes Knowledge Gaps section when there are isolated nodes or thin communities."""
    G = nx.Graph()
    # Add isolated node (degree <= 1)
    G.add_node("scope-a__isolated", label="IsolatedFunc", kind="function")

    # Add connected nodes
    G.add_node("scope-a__node1", label="Node1", kind="function")
    G.add_node("scope-a__node2", label="Node2", kind="function")
    G.add_edge("scope-a__node1", "scope-a__node2", relation="calls")

    communities = {
        0: ["scope-a__isolated"],
        1: ["scope-a__node1", "scope-a__node2"],
    }

    report = generate_scope_report(
        G=G,
        communities=communities,
        cohesion_scores={0: 0.1, 1: 0.8},
        community_labels={0: "Isolated", 1: "Connected"},
        god_node_list=[],
        scope_label="Test Scope",
        scope_slug="test-scope",
        detection_result={"total_files": 1, "total_words": 100},
        token_cost={"input": 50, "output": 25},
    )

    # Should have Knowledge Gaps section
    assert "## Knowledge Gaps" in report
    assert "Isolated nodes" in report or "Thin communities" in report
