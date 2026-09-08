"""Tests for Slice 2.1: Stop reporting cross-scope references as dangling edges.

Per-scope health checks should treat the scope's unresolved_refs as expected,
so a healthy partitioned project emits no health warning. Cross-scope calls
that resolve in another scope should not be reported as dangling edges.

Related: SPEC stories 40, 41
"""

from __future__ import annotations

import json
from pathlib import Path

from graphify.diagnostics import diagnose_extraction, diagnose_file


def test_cross_scope_refs_not_counted_as_dangling_with_allowlist() -> None:
    """A 3-scope fixture where every cross-scope call resolves in another scope
    produces zero dangling edges when unresolved_refs are provided as allowlist."""
    # Scope A calls FSceneView (defined in scope B) and FRenderer (defined in scope C)
    extraction_a = {
        "nodes": [
            {"id": "scope_a__module_a", "label": "ModuleA", "source_file": "a/module.cpp"},
            {"id": "scope_a__FSceneView", "label": "FSceneView", "source_file": ""},  # placeholder
            {"id": "scope_a__FRenderer", "label": "FRenderer", "source_file": ""},  # placeholder
        ],
        "edges": [
            {"source": "scope_a__module_a", "target": "scope_a__FSceneView", "relation": "calls"},
            {"source": "scope_a__module_a", "target": "scope_a__FRenderer", "relation": "calls"},
        ],
    }

    # Without allowlist, both cross-scope references count as dangling
    summary_no_allowlist = diagnose_extraction(extraction_a, directed=True)
    assert summary_no_allowlist["dangling_endpoint_edges"] == 2

    # With allowlist containing FSceneView and FRenderer, zero dangling edges
    summary_with_allowlist = diagnose_extraction(
        extraction_a,
        directed=True,
        expected_unresolved_refs=["FSceneView", "FRenderer"],
    )
    assert summary_with_allowlist["dangling_endpoint_edges"] == 0


def test_truly_unresolved_ref_still_produces_warning() -> None:
    """A scope containing a reference that is in neither its own graph nor any
    unresolved_refs allowlist still produces a dangling edge warning."""
    extraction = {
        "nodes": [
            {"id": "module", "label": "Module", "source_file": "module.cpp"},
            {"id": "expected_cross_scope", "label": "ExpectedCrossScope", "source_file": ""},
            {"id": "truly_missing", "label": "TrulyMissing", "source_file": ""},
        ],
        "edges": [
            {"source": "module", "target": "expected_cross_scope", "relation": "calls"},
            {"source": "module", "target": "truly_missing", "relation": "calls"},
        ],
    }

    # Only ExpectedCrossScope is in the allowlist
    summary = diagnose_extraction(
        extraction,
        directed=True,
        expected_unresolved_refs=["ExpectedCrossScope"],
    )

    # TrulyMissing is not in the allowlist, so it counts as dangling
    assert summary["dangling_endpoint_edges"] == 1


def test_allowlist_applies_only_to_its_scope() -> None:
    """The allowlist applies only to the scope it came from — scope A's unresolved
    names do not suppress a warning in scope B."""
    extraction_a = {
        "nodes": [
            {"id": "scope_a__module", "label": "Module", "source_file": "a/module.cpp"},
            {"id": "scope_a__shared_symbol", "label": "SharedSymbol", "source_file": ""},
        ],
        "edges": [
            {"source": "scope_a__module", "target": "scope_a__shared_symbol", "relation": "calls"},
        ],
    }

    extraction_b = {
        "nodes": [
            {"id": "scope_b__module", "label": "Module", "source_file": "b/module.cpp"},
            {"id": "scope_b__shared_symbol", "label": "SharedSymbol", "source_file": ""},
        ],
        "edges": [
            {"source": "scope_b__module", "target": "scope_b__shared_symbol", "relation": "calls"},
        ],
    }

    # Scope A's allowlist should only apply to scope A
    summary_a = diagnose_extraction(
        extraction_a,
        directed=True,
        expected_unresolved_refs=["SharedSymbol"],
    )
    assert summary_a["dangling_endpoint_edges"] == 0

    # Scope B without allowlist should still report dangling edge
    summary_b = diagnose_extraction(
        extraction_b,
        directed=True,
        expected_unresolved_refs=[],  # Empty allowlist for scope B
    )
    assert summary_b["dangling_endpoint_edges"] == 1


def test_non_partitioned_diagnostics_unchanged() -> None:
    """Non-partitioned diagnostics behaviour is unchanged when no allowlist provided."""
    extraction = {
        "nodes": [
            {"id": "a", "label": "A", "source_file": "a.py"},
            {"id": "b", "label": "B", "source_file": "b.py"},
        ],
        "edges": [
            {"source": "a", "target": "b", "relation": "calls"},
            {"source": "a", "target": "missing", "relation": "calls"},
        ],
    }

    # Without expected_unresolved_refs parameter, behavior is unchanged
    summary = diagnose_extraction(extraction, directed=True)
    assert summary["dangling_endpoint_edges"] == 1
    assert summary["valid_candidate_edges"] == 1


def test_empty_allowlist_no_suppression() -> None:
    """Empty allowlist provides no suppression - same as None."""
    extraction = {
        "nodes": [
            {"id": "module", "label": "Module", "source_file": "module.cpp"},
            {"id": "unresolved", "label": "Unresolved", "source_file": ""},
        ],
        "edges": [
            {"source": "module", "target": "unresolved", "relation": "calls"},
        ],
    }

    summary_none = diagnose_extraction(extraction, directed=True, expected_unresolved_refs=None)
    summary_empty = diagnose_extraction(extraction, directed=True, expected_unresolved_refs=[])

    assert summary_none["dangling_endpoint_edges"] == 1
    assert summary_empty["dangling_endpoint_edges"] == 1


def test_diagnose_file_passes_through_allowlist(tmp_path: Path) -> None:
    """diagnose_file passes expected_unresolved_refs through to diagnose_extraction."""
    extraction = {
        "nodes": [
            {"id": "module", "label": "Module", "source_file": "module.cpp"},
            {"id": "cross_scope", "label": "CrossScope", "source_file": ""},
        ],
        "edges": [
            {"source": "module", "target": "cross_scope", "relation": "calls"},
        ],
    }

    graph_path = tmp_path / "graph.json"
    graph_path.write_text(json.dumps(extraction), encoding="utf-8")

    # Without allowlist
    summary_no_allowlist = diagnose_file(graph_path, directed=True)
    assert summary_no_allowlist["dangling_endpoint_edges"] == 1

    # With allowlist
    summary_with_allowlist = diagnose_file(
        graph_path,
        directed=True,
        expected_unresolved_refs=["CrossScope"],
    )
    assert summary_with_allowlist["dangling_endpoint_edges"] == 0


def test_allowlist_matches_by_label_not_id() -> None:
    """Allowlist matches node labels, not qualified IDs."""
    extraction = {
        "nodes": [
            {"id": "scope__module", "label": "Module", "source_file": "module.cpp"},
            {"id": "scope__unresolved", "label": "FSceneView", "source_file": ""},
        ],
        "edges": [
            {"source": "scope__module", "target": "scope__unresolved", "relation": "calls"},
        ],
    }

    # Allowlist uses label "FSceneView", not the qualified ID "scope__unresolved"
    summary = diagnose_extraction(
        extraction,
        directed=True,
        expected_unresolved_refs=["FSceneView"],
    )
    assert summary["dangling_endpoint_edges"] == 0


def test_multiple_scopes_healthy_partition() -> None:
    """Integration test: 3-scope fixture where every cross-scope call resolves
    produces zero health warnings across all scopes."""
    # Scope A: calls FSceneView and FRenderer (both external)
    extraction_a = {
        "nodes": [
            {"id": "a__module", "label": "ModuleA", "source_file": "a/module.cpp"},
            {"id": "a__FSceneView", "label": "FSceneView", "source_file": ""},
            {"id": "a__FRenderer", "label": "FRenderer", "source_file": ""},
        ],
        "edges": [
            {"source": "a__module", "target": "a__FSceneView", "relation": "calls"},
            {"source": "a__module", "target": "a__FRenderer", "relation": "calls"},
        ],
    }

    # Scope B: defines FSceneView, calls FRenderer
    extraction_b = {
        "nodes": [
            {"id": "b__FSceneView", "label": "FSceneView", "source_file": "b/SceneView.cpp"},
            {"id": "b__FRenderer", "label": "FRenderer", "source_file": ""},
        ],
        "edges": [
            {"source": "b__FSceneView", "target": "b__FRenderer", "relation": "calls"},
        ],
    }

    # Scope C: defines FRenderer
    extraction_c = {
        "nodes": [
            {"id": "c__FRenderer", "label": "FRenderer", "source_file": "c/Renderer.cpp"},
        ],
        "edges": [],
    }

    # Each scope's allowlist contains its own unresolved refs
    summary_a = diagnose_extraction(
        extraction_a,
        directed=True,
        expected_unresolved_refs=["FSceneView", "FRenderer"],  # A's card.unresolved_refs
    )
    summary_b = diagnose_extraction(
        extraction_b,
        directed=True,
        expected_unresolved_refs=["FRenderer"],  # B's card.unresolved_refs
    )
    summary_c = diagnose_extraction(
        extraction_c,
        directed=True,
        expected_unresolved_refs=[],  # C has no unresolved refs
    )

    # All scopes should have zero dangling edges
    assert summary_a["dangling_endpoint_edges"] == 0
    assert summary_b["dangling_endpoint_edges"] == 0
    assert summary_c["dangling_endpoint_edges"] == 0


def test_source_endpoint_dangling_not_suppressed() -> None:
    """Only target endpoints are checked against allowlist - source endpoints
    that are missing still count as dangling."""
    extraction = {
        "nodes": [
            {"id": "real_module", "label": "RealModule", "source_file": "module.cpp"},
            {"id": "cross_scope_target", "label": "CrossScope", "source_file": ""},
        ],
        "edges": [
            # Valid edge
            {"source": "real_module", "target": "cross_scope_target", "relation": "calls"},
            # Edge with missing source (should still be dangling)
            {"source": "missing_source", "target": "real_module", "relation": "calls"},
        ],
    }

    summary = diagnose_extraction(
        extraction,
        directed=True,
        expected_unresolved_refs=["CrossScope"],
    )

    # cross_scope_target is suppressed, but missing_source is not
    assert summary["dangling_endpoint_edges"] == 1
