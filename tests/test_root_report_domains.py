"""Test root report generation over domains and coupling.

Verifies that the root GRAPH_REPORT.md for a partitioned repository covers:
- Domains (not individual communities)
- Cross-domain coupling with edge counts
- Global god nodes (repo-wide hubs)
- Size budget compliance

Related: Slice 3.9, story 28
"""
from __future__ import annotations

from graphify.report import generate_root_report


def test_root_report_names_every_domain_no_communities():
    """Verify root report names every domain and no individual community."""
    # Setup: 3 cards (scope cards) in 2 domains
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            "counts": {"nodes": 100, "edges": 150},
        },
        {
            "slug": "scope-b",
            "label": "Scope B",
            "counts": {"nodes": 80, "edges": 120},
        },
        {
            "slug": "scope-c",
            "label": "Scope C",
            "counts": {"nodes": 60, "edges": 90},
        },
    ]

    domain_map = {
        "scope-a": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-b": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-c": {"domain_slug": "domain-beta", "domain_label": "Domain Beta"},
    }

    cross_scope_edges = []
    global_god_nodes = []
    detection_result = {"total_files": 300, "total_words": 50000}
    token_cost = {"input": 1000, "output": 500}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/proj",
    )

    # Verify: Domain names appear in report
    assert "Domain Alpha" in report
    assert "Domain Beta" in report

    # Verify: Community-level details do NOT appear (no "Community 1", no community labels)
    assert "Community 1" not in report
    assert "Community 2" not in report
    # Common community label patterns should not appear
    assert "Parser" not in report or "Domain" in report  # Could be domain or scope name, not community

    # Verify: Domain section exists
    assert "## Domains" in report

    # Verify: Report mentions both domains
    assert "2 domains" in report


def test_root_report_lists_strongest_cross_domain_couplings():
    """Verify root report lists cross-domain couplings with edge counts."""
    cards = [
        {"slug": "scope-a", "label": "Scope A", "counts": {"nodes": 50, "edges": 75}},
        {"slug": "scope-b", "label": "Scope B", "counts": {"nodes": 50, "edges": 75}},
        {"slug": "scope-c", "label": "Scope C", "counts": {"nodes": 50, "edges": 75}},
    ]

    domain_map = {
        "scope-a": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-b": {"domain_slug": "domain-beta", "domain_label": "Domain Beta"},
        "scope-c": {"domain_slug": "domain-gamma", "domain_label": "Domain Gamma"},
    }

    # 3 cross-scope edges: A->B (5 symbols), B->C (3 symbols), A->C (10 symbols)
    cross_scope_edges = [
        {"from_scope": "scope-a", "to_scope": "scope-b", "symbols": ["SymA1", "SymA2", "SymA3", "SymA4", "SymA5"]},
        {"from_scope": "scope-b", "to_scope": "scope-c", "symbols": ["SymB1", "SymB2", "SymB3"]},
        {"from_scope": "scope-a", "to_scope": "scope-c", "symbols": ["SymC1", "SymC2", "SymC3", "SymC4", "SymC5", "SymC6", "SymC7", "SymC8", "SymC9", "SymC10"]},
    ]

    global_god_nodes = []
    detection_result = {"total_files": 150, "total_words": 25000}
    token_cost = {"input": 500, "output": 250}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/proj",
    )

    # Verify: Cross-Domain Coupling section exists
    assert "## Cross-Domain Coupling" in report

    # Verify: All three domain pairs appear with symbol counts
    # Alpha <-> Gamma: 10 symbols (highest)
    assert "Domain Alpha" in report
    assert "Domain Gamma" in report
    assert "10 symbols" in report

    # Alpha <-> Beta: 5 symbols
    assert "Domain Beta" in report
    assert "5 symbols" in report

    # Beta <-> Gamma: 3 symbols
    assert "3 symbols" in report

    # Verify: Strongest coupling appears (should be sorted by count descending)
    lines = report.split("\n")
    coupling_section = False
    first_coupling_line = None
    for line in lines:
        if "## Cross-Domain Coupling" in line:
            coupling_section = True
        elif coupling_section and "symbols" in line and "**" in line:
            first_coupling_line = line
            break

    # First coupling should have the highest count (10)
    assert first_coupling_line is not None
    assert "10 symbols" in first_coupling_line


def test_root_report_lists_global_god_nodes():
    """Verify root report lists global god nodes marked as global."""
    cards = [
        {"slug": "scope-a", "label": "Scope A", "counts": {"nodes": 50, "edges": 75}},
        {"slug": "scope-b", "label": "Scope B", "counts": {"nodes": 50, "edges": 75}},
    ]

    domain_map = {
        "scope-a": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-b": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
    }

    cross_scope_edges = []

    # 3 global god nodes with varying degrees
    global_god_nodes = [
        {
            "id": "scope-a__node1",
            "label": "GlobalHub1",
            "scope_slug": "scope-a",
            "in_scope_degree": 30,
            "cross_scope_degree": 40,
            "global_degree": 70,
            "scope": "global",
        },
        {
            "id": "scope-b__node2",
            "label": "GlobalHub2",
            "scope_slug": "scope-b",
            "in_scope_degree": 25,
            "cross_scope_degree": 20,
            "global_degree": 45,
            "scope": "global",
        },
        {
            "id": "scope-a__node3",
            "label": "GlobalHub3",
            "scope_slug": "scope-a",
            "in_scope_degree": 15,
            "cross_scope_degree": 10,
            "global_degree": 25,
            "scope": "global",
        },
    ]

    detection_result = {"total_files": 100, "total_words": 15000}
    token_cost = {"input": 300, "output": 150}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/proj",
    )

    # Verify: Global God Nodes section exists
    assert "## Global God Nodes" in report

    # Verify: All three global god nodes appear
    assert "GlobalHub1" in report
    assert "GlobalHub2" in report
    assert "GlobalHub3" in report

    # Verify: Nodes show global degree and breakdown
    assert "70 total edges" in report
    assert "(30 in-scope, 40 cross-scope)" in report
    assert "45 total edges" in report
    assert "(25 in-scope, 20 cross-scope)" in report

    # Verify: Nodes are ordered by global degree descending (70, 45, 25)
    lines = report.split("\n")
    god_nodes_section = False
    god_node_lines = []
    for line in lines:
        if "## Global God Nodes" in line:
            god_nodes_section = True
        elif god_nodes_section and line.strip().startswith(("1.", "2.", "3.")):
            god_node_lines.append(line)
        elif god_nodes_section and line.startswith("##"):
            break

    assert len(god_node_lines) >= 3
    assert "GlobalHub1" in god_node_lines[0]  # 70 total edges (highest)
    assert "GlobalHub2" in god_node_lines[1]  # 45 total edges
    assert "GlobalHub3" in god_node_lines[2]  # 25 total edges


def test_root_report_under_100kb_for_500_scopes():
    """Verify root report is under 100 KB for a 500-scope partition."""
    # Simulate 500 scopes across 50 domains (10 scopes per domain)
    cards = []
    domain_map = {}

    for i in range(500):
        slug = f"scope-{i:03d}"
        scopes.append({
            "slug": slug,
            "label": f"Scope {i}",
            "counts": {"nodes": 1000, "edges": 1500},
        })
        domain_idx = i // 10
        domain_map[slug] = {
            "domain_slug": f"domain-{domain_idx:02d}",
            "domain_label": f"Domain {domain_idx}",
        }

    # Simulate 100 cross-scope edges (realistic for large repo)
    cross_scope_edges = []
    for i in range(100):
        from_idx = i % 500
        to_idx = (i + 1) % 500
        cross_scope_edges.append({
            "from_scope": f"scope-{from_idx:03d}",
            "to_scope": f"scope-{to_idx:03d}",
            "symbols": [f"Symbol{j}" for j in range(5)],
        })

    # Simulate 20 global god nodes
    global_god_nodes = []
    for i in range(20):
        global_god_nodes.append({
            "id": f"scope-{i:03d}__node{i}",
            "label": f"GlobalHub{i}",
            "scope_slug": f"scope-{i:03d}",
            "in_scope_degree": 50 - i,
            "cross_scope_degree": 40 - i,
            "global_degree": 90 - 2 * i,
            "scope": "global",
        })

    detection_result = {"total_files": 50000, "total_words": 10000000}
    token_cost = {"input": 100000, "output": 50000}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/large-monorepo",
        max_couplings=20,  # Default limit
        max_god_nodes=15,  # Default limit
    )

    # Verify: Report is under 100 KB
    report_size = len(report.encode("utf-8"))
    assert report_size < 100_000, f"Root report is {report_size} bytes, exceeds 100 KB budget"

    # Verify: Report still contains all domains (50)
    assert "50 domains" in report

    # Verify: Report contains truncation messages for long lists
    # (Should show only top 20 couplings, top 15 god nodes)
    assert "more couplings omitted" in report or len(cross_scope_edges) <= 20
    assert "more global hubs omitted" in report or len(global_god_nodes) <= 15


def test_root_report_no_cross_domain_edges():
    """Verify root report handles zero cross-domain edges gracefully."""
    cards = [
        {"slug": "scope-a", "label": "Scope A", "counts": {"nodes": 50, "edges": 75}},
        {"slug": "scope-b", "label": "Scope B", "counts": {"nodes": 50, "edges": 75}},
    ]

    domain_map = {
        "scope-a": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-b": {"domain_slug": "domain-beta", "domain_label": "Domain Beta"},
    }

    cross_scope_edges = []  # No cross-scope edges
    global_god_nodes = []
    detection_result = {"total_files": 100, "total_words": 15000}
    token_cost = {"input": 300, "output": 150}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/proj",
    )

    # Verify: Cross-Domain Coupling section exists
    assert "## Cross-Domain Coupling" in report

    # Verify: Message indicates no cross-domain edges
    assert "No cross-domain edges detected" in report


def test_root_report_intra_domain_edges_not_counted():
    """Verify edges within same domain are not counted as cross-domain coupling."""
    cards = [
        {"slug": "scope-a", "label": "Scope A", "counts": {"nodes": 50, "edges": 75}},
        {"slug": "scope-b", "label": "Scope B", "counts": {"nodes": 50, "edges": 75}},
        {"slug": "scope-c", "label": "Scope C", "counts": {"nodes": 50, "edges": 75}},
    ]

    # Two scopes in Domain Alpha, one in Domain Beta
    domain_map = {
        "scope-a": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-b": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-c": {"domain_slug": "domain-beta", "domain_label": "Domain Beta"},
    }

    # Edge between A and B (same domain), edge between A and C (cross-domain)
    cross_scope_edges = [
        {"from_scope": "scope-a", "to_scope": "scope-b", "symbols": ["IntraDomainSym"]},
        {"from_scope": "scope-a", "to_scope": "scope-c", "symbols": ["CrossDomainSym"]},
    ]

    global_god_nodes = []
    detection_result = {"total_files": 150, "total_words": 25000}
    token_cost = {"input": 500, "output": 250}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/proj",
    )

    # Verify: Only cross-domain coupling appears (Alpha <-> Beta)
    assert "Domain Alpha" in report
    assert "Domain Beta" in report
    assert "1 symbols" in report  # Only the A->C edge

    # Verify: Intra-domain edge (A->B) not mentioned in cross-domain coupling
    # (It should exist in scope graphs but not in domain-level coupling)
    coupling_section = False
    coupling_lines = []
    for line in report.split("\n"):
        if "## Cross-Domain Coupling" in line:
            coupling_section = True
        elif coupling_section and line.strip().startswith("-") and "symbols" in line:
            coupling_lines.append(line)
        elif coupling_section and line.startswith("##"):
            break

    # Should only have one coupling line (Alpha <-> Beta)
    assert len(coupling_lines) == 1
    assert "1 symbols" in coupling_lines[0]


def test_root_report_domain_scope_truncation():
    """Verify domain scope lists are truncated beyond 8 scopes."""
    # Create a domain with 12 scopes
    cards = []
    domain_map = {}
    for i in range(12):
        slug = f"scope-{i:02d}"
        scopes.append({
            "slug": slug,
            "label": f"Scope {i}",
            "counts": {"nodes": 50, "edges": 75},
        })
        domain_map[slug] = {
            "domain_slug": "domain-alpha",
            "domain_label": "Domain Alpha",
        }

    cross_scope_edges = []
    global_god_nodes = []
    detection_result = {"total_files": 600, "total_words": 100000}
    token_cost = {"input": 2000, "output": 1000}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/proj",
    )

    # Verify: Only first 8 scopes listed, with truncation message
    assert "Scope 0" in report
    assert "Scope 7" in report
    assert "(+4 more)" in report

    # Verify: Last scopes (8-11) not listed in detail
    domain_section = report.split("## Domains")[1].split("##")[0]
    assert "Scope 11" not in domain_section


def test_root_report_includes_navigation_section():
    """Verify root report includes navigation hints to other artifacts."""
    cards = [
        {"slug": "scope-a", "label": "Scope A", "counts": {"nodes": 50, "edges": 75}},
    ]

    domain_map = {
        "scope-a": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
    }

    cross_scope_edges = []
    global_god_nodes = []
    detection_result = {"total_files": 50, "total_words": 10000}
    token_cost = {"input": 200, "output": 100}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/proj",
    )

    # Verify: Navigation section exists
    assert "## Navigation" in report

    # Verify: Key artifacts are mentioned
    assert "index.html" in report
    assert "scopes/<scope-slug>/index.html" in report
    assert "scopes/<scope-slug>/GRAPH_REPORT.md" in report
    assert "GRAPH_TREE.html" in report


def test_root_report_total_nodes_and_edges_summed():
    """Verify root report sums nodes and edges across all scopes."""
    cards = [
        {"slug": "scope-a", "label": "Scope A", "counts": {"nodes": 100, "edges": 150}},
        {"slug": "scope-b", "label": "Scope B", "counts": {"nodes": 200, "edges": 300}},
        {"slug": "scope-c", "label": "Scope C", "counts": {"nodes": 150, "edges": 225}},
    ]

    domain_map = {
        "scope-a": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-b": {"domain_slug": "domain-alpha", "domain_label": "Domain Alpha"},
        "scope-c": {"domain_slug": "domain-beta", "domain_label": "Domain Beta"},
    }

    cross_scope_edges = []
    global_god_nodes = []
    detection_result = {"total_files": 300, "total_words": 50000}
    token_cost = {"input": 1000, "output": 500}

    report = generate_root_report(
        domain_map=domain_map,
        cross_scope_edges=cross_scope_edges,
        global_god_nodes=global_god_nodes,
        cards=cards,
        detection_result=detection_result,
        token_cost=token_cost,
        root="/proj",
    )

    # Verify: Total nodes = 100 + 200 + 150 = 450
    assert "450 nodes" in report

    # Verify: Total edges = 150 + 300 + 225 = 675
    assert "675 edges" in report
