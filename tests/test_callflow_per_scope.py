"""
test_callflow_per_scope.py — Slice 3.8: Write one call-flow diagram per scope

Covers:
1. A 3-scope partition produces 3 call-flow files, one under each scopes/<slug>/
2. Each file's sections are drawn only from that scope's communities
3. A scope with fewer communities than max_sections produces no overflow bucket
4. A non-partitioned run writes the single call-flow file exactly as today
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from graphify.callflow_html import write_callflow_html
from graphify.paths import write_json_atomic


def test_3_scope_partition_produces_3_callflow_files(tmp_path: Path):
    """A 3-scope partition produces 3 call-flow files, one under each scopes/<slug>/."""
    graphify_out = tmp_path / "graphify-out"
    graphify_out.mkdir()

    # Create root index graph with partitioned metadata
    root_graph = {
        "graph": {
            "partitioned": True,
            "scope_index": "scopes.json"
        },
        "nodes": [],
        "links": []
    }
    write_json_atomic(graphify_out / "graph.json", root_graph)

    # Create scopes.json with 3 scopes
    scopes_data = {
        "version": 1,
        "scopes": [
            {"slug": "scope-a", "label": "Scope A"},
            {"slug": "scope-b", "label": "Scope B"},
            {"slug": "scope-c", "label": "Scope C"},
        ]
    }
    write_json_atomic(graphify_out / "scopes.json", scopes_data)

    # Create scope graphs with enough nodes/communities to generate callflows
    for slug in ["scope-a", "scope-b", "scope-c"]:
        scope_dir = graphify_out / "scopes" / slug
        scope_dir.mkdir(parents=True)

        # Create a scope graph with multiple communities
        scope_graph = {
            "graph": {"project_name": slug},
            "nodes": [
                {"id": f"{slug}__file1", "label": "file1", "kind": "file", "community": 0},
                {"id": f"{slug}__file2", "label": "file2", "kind": "file", "community": 1},
                {"id": f"{slug}__func1", "label": "func1", "kind": "function", "community": 0},
                {"id": f"{slug}__func2", "label": "func2", "kind": "function", "community": 1},
            ],
            "links": [
                {"source": f"{slug}__func1", "target": f"{slug}__func2", "relation": "calls"}
            ]
        }
        write_json_atomic(scope_dir / "graph.json", scope_graph)

        # Create labels file
        labels = {
            "0": {"id": 0, "label": "Core"},
            "1": {"id": 1, "label": "Utils"},
        }
        write_json_atomic(scope_dir / ".graphify_labels.json", labels)

    # Generate callflows
    result = write_callflow_html(graphify_out=graphify_out, verbose=False)

    # Verify: 3 callflow files exist, one per scope
    assert (graphify_out / "scopes" / "scope-a" / "callflow.html").exists()
    assert (graphify_out / "scopes" / "scope-b" / "callflow.html").exists()
    assert (graphify_out / "scopes" / "scope-c" / "callflow.html").exists()

    # Verify return value is the graphify-out directory
    assert result == graphify_out


def test_each_callflow_sections_drawn_from_own_scope(tmp_path: Path):
    """Each file's sections are drawn only from that scope's communities."""
    graphify_out = tmp_path / "graphify-out"
    graphify_out.mkdir()

    # Create root index graph with partitioned metadata
    root_graph = {
        "graph": {"partitioned": True},
        "nodes": [],
        "links": []
    }
    write_json_atomic(graphify_out / "graph.json", root_graph)

    # Create scopes.json
    scopes_data = {
        "version": 1,
        "scopes": [
            {"slug": "scope-alpha", "label": "Alpha"},
            {"slug": "scope-beta", "label": "Beta"},
        ]
    }
    write_json_atomic(graphify_out / "scopes.json", scopes_data)

    # Create scope-alpha with "AlphaCommunity"
    scope_alpha_dir = graphify_out / "scopes" / "scope-alpha"
    scope_alpha_dir.mkdir(parents=True)
    scope_alpha_graph = {
        "graph": {"project_name": "Alpha"},
        "nodes": [
            {"id": "alpha__file1", "label": "alpha_file", "kind": "file", "community": 0},
            {"id": "alpha__func1", "label": "alpha_func", "kind": "function", "community": 0},
        ],
        "links": []
    }
    write_json_atomic(scope_alpha_dir / "graph.json", scope_alpha_graph)
    write_json_atomic(scope_alpha_dir / ".graphify_labels.json", {
        "0": {"id": 0, "label": "AlphaCommunity"}
    })

    # Create scope-beta with "BetaCommunity"
    scope_beta_dir = graphify_out / "scopes" / "scope-beta"
    scope_beta_dir.mkdir(parents=True)
    scope_beta_graph = {
        "graph": {"project_name": "Beta"},
        "nodes": [
            {"id": "beta__file1", "label": "beta_file", "kind": "file", "community": 0},
            {"id": "beta__func1", "label": "beta_func", "kind": "function", "community": 0},
        ],
        "links": []
    }
    write_json_atomic(scope_beta_dir / "graph.json", scope_beta_graph)
    write_json_atomic(scope_beta_dir / ".graphify_labels.json", {
        "0": {"id": 0, "label": "BetaCommunity"}
    })

    # Generate callflows
    write_callflow_html(graphify_out=graphify_out, verbose=False)

    # Read generated HTML files
    alpha_html = (scope_alpha_dir / "callflow.html").read_text(encoding="utf-8")
    beta_html = (scope_beta_dir / "callflow.html").read_text(encoding="utf-8")

    # Verify scope-alpha's callflow contains "AlphaCommunity" but not "BetaCommunity"
    assert "AlphaCommunity" in alpha_html
    assert "BetaCommunity" not in alpha_html

    # Verify scope-beta's callflow contains "BetaCommunity" but not "AlphaCommunity"
    assert "BetaCommunity" in beta_html
    assert "AlphaCommunity" not in beta_html


def test_scope_with_few_communities_no_overflow(tmp_path: Path):
    """A scope with fewer communities than max_sections produces no overflow bucket."""
    graphify_out = tmp_path / "graphify-out"
    graphify_out.mkdir()

    # Create root index graph
    root_graph = {
        "graph": {"partitioned": True},
        "nodes": [],
        "links": []
    }
    write_json_atomic(graphify_out / "graph.json", root_graph)

    # Create scopes.json
    scopes_data = {
        "version": 1,
        "scopes": [{"slug": "small-scope", "label": "Small"}]
    }
    write_json_atomic(graphify_out / "scopes.json", scopes_data)

    # Create scope with only 2 communities (< max_sections default of 15)
    scope_dir = graphify_out / "scopes" / "small-scope"
    scope_dir.mkdir(parents=True)
    scope_graph = {
        "graph": {"project_name": "Small"},
        "nodes": [
            {"id": "s__file1", "label": "file1", "kind": "file", "community": 0},
            {"id": "s__file2", "label": "file2", "kind": "file", "community": 1},
        ],
        "links": []
    }
    write_json_atomic(scope_dir / "graph.json", scope_graph)
    write_json_atomic(scope_dir / ".graphify_labels.json", {
        "0": {"id": 0, "label": "Community1"},
        "1": {"id": 1, "label": "Community2"},
    })

    # Generate callflow
    write_callflow_html(graphify_out=graphify_out, max_sections=15, verbose=False)

    # Read generated HTML
    html = (scope_dir / "callflow.html").read_text(encoding="utf-8")

    # Verify no overflow bucket mentioned (typically contains "overflow" or "remaining")
    assert "overflow" not in html.lower()
    assert "remaining" not in html.lower()


def test_non_partitioned_run_writes_single_callflow(tmp_path: Path):
    """A non-partitioned run writes the single call-flow file exactly as today."""
    graphify_out = tmp_path / "graphify-out"
    graphify_out.mkdir()

    # Create non-partitioned graph (no partitioned metadata)
    graph = {
        "graph": {"project_name": "MyProject"},
        "nodes": [
            {"id": "file1", "label": "file1", "kind": "file", "community": 0},
            {"id": "file2", "label": "file2", "kind": "file", "community": 1},
            {"id": "func1", "label": "func1", "kind": "function", "community": 0},
            {"id": "func2", "label": "func2", "kind": "function", "community": 1},
        ],
        "links": [
            {"source": "func1", "target": "func2", "relation": "calls"}
        ]
    }
    write_json_atomic(graphify_out / "graph.json", graph)

    # Create labels
    write_json_atomic(graphify_out / ".graphify_labels.json", {
        "0": {"id": 0, "label": "Core"},
        "1": {"id": 1, "label": "Utils"},
    })

    # Generate callflow
    result = write_callflow_html(graphify_out=graphify_out, verbose=False)

    # Verify: single callflow file at root level
    assert result.name.endswith("-callflow.html")
    assert result.exists()
    assert result.parent == graphify_out

    # Verify: no scopes/ directory created
    assert not (graphify_out / "scopes").exists()

    # Verify HTML contains both communities
    html = result.read_text(encoding="utf-8")
    assert "Core" in html
    assert "Utils" in html
