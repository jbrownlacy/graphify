"""Scope-qualified node identifiers prevent collisions across modules.

Slice 1.6: Unreal and other monorepos contain dozens of modules shipping
identically-named files (Private/Module.cpp, Public/Types.h). Without
scope qualification, two modules' "Private/Module.cpp" files merge into one node
and edges cross module boundaries that should never touch. Scope qualification
prefixes node IDs with their owning scope slug using the same :: separator the
multi-repo global graph uses for cross-repo isolation, so identically-named files
in different scopes remain distinct throughout.
"""
from __future__ import annotations

import networkx as nx
import pytest

from graphify.build import build_from_json, qualify_graph_by_scope
from graphify.ids import make_id, normalize_id, qualify_id, unqualify_id


# ── qualify_id and unqualify_id contract ──────────────────────────────────────


def test_qualify_id_prefixes_with_double_colon():
    """Qualified IDs use :: separator matching multi-repo global graph convention."""
    assert qualify_id("module_cpp", "renderer") == "renderer::module_cpp"
    assert qualify_id("auth_session_validatetoken", "backend-api") == \
        "backend-api::auth_session_validatetoken"


def test_qualify_id_is_idempotent():
    """Qualifying an already-qualified ID with the same slug returns it unchanged."""
    once = qualify_id("module_cpp", "renderer")
    assert qualify_id(once, "renderer") == once
    assert once == "renderer::module_cpp"


def test_qualify_id_with_empty_slug_returns_unchanged():
    """Empty or None scope slug returns the input node ID unchanged."""
    assert qualify_id("module_cpp", "") == "module_cpp"
    assert qualify_id("module_cpp", None) == "module_cpp"


def test_unqualify_id_extracts_local_portion():
    """unqualify_id splits on first :: and returns everything after."""
    assert unqualify_id("renderer::module_cpp") == "module_cpp"
    assert unqualify_id("backend-api::auth_session_validatetoken") == \
        "auth_session_validatetoken"


def test_unqualify_id_returns_unchanged_when_not_qualified():
    """Input without :: separator returns unchanged (was never qualified)."""
    assert unqualify_id("module_cpp") == "module_cpp"
    assert unqualify_id("auth_session_validatetoken") == "auth_session_validatetoken"


def test_qualified_id_still_satisfies_normalization_contract():
    """A qualified ID can be passed through normalize_id and remains valid.

    This is Verify requirement 2: "A qualified id contains its scope slug and
    still satisfies the existing normalize_id contract asserted in
    tests/test_id_normalization_contract.py".
    """
    nid = make_id("Private", "Module.cpp")
    qualified = qualify_id(nid, "renderer")
    assert qualified == "renderer::private_module_cpp"

    # Must be idempotent when passed through normalize_id
    assert normalize_id(qualified) == qualified

    # Must contain only \w characters and _ (the :: separator is structural)
    import re
    no_separator = qualified.replace("::", "")
    assert not re.search(r"[^\w]", no_separator.replace("_", "")), \
        f"qualified ID {qualified!r} contains non-word characters outside :: and _"


# ── qualify_graph_by_scope ────────────────────────────────────────────────────


def test_two_scopes_with_identical_filename_produce_distinct_ids():
    """Two scopes each containing Private/Module.cpp produce two distinct node ids.

    This is Verify requirement 1: the core collision-avoidance guarantee.
    """
    extraction_a = {
        "nodes": [
            {"id": "private_module_cpp", "label": "Module.cpp", "file_type": "code",
             "source_file": "Private/Module.cpp"}
        ],
        "edges": []
    }
    extraction_b = {
        "nodes": [
            {"id": "private_module_cpp", "label": "Module.cpp", "file_type": "code",
             "source_file": "Private/Module.cpp"}
        ],
        "edges": []
    }

    G_a = build_from_json(extraction_a)
    G_b = build_from_json(extraction_b)

    # Before qualification, both graphs have the same node ID
    assert set(G_a.nodes) == {"private_module_cpp"}
    assert set(G_b.nodes) == {"private_module_cpp"}

    # After qualification with different scope slugs, IDs are distinct
    H_a = qualify_graph_by_scope(G_a, "renderer")
    H_b = qualify_graph_by_scope(G_b, "engine")

    assert set(H_a.nodes) == {"renderer::private_module_cpp"}
    assert set(H_b.nodes) == {"engine::private_module_cpp"}

    # Merge produces two separate nodes, not one collision
    combined = nx.compose(H_a, H_b)
    assert combined.number_of_nodes() == 2
    assert "renderer::private_module_cpp" in combined.nodes
    assert "engine::private_module_cpp" in combined.nodes


def test_edges_inside_scope_have_both_endpoints_present():
    """Every edge inside a scope still has both endpoints after qualification.

    This is Verify requirement 3: "Every edge inside a scope still has both
    endpoints present after qualification — zero dangling endpoints introduced."
    """
    extraction = {
        "nodes": [
            {"id": "module_cpp", "label": "Module.cpp", "file_type": "code"},
            {"id": "module_cpp_init", "label": "Init", "file_type": "code"},
        ],
        "edges": [
            {"source": "module_cpp", "target": "module_cpp_init", "relation": "defines"}
        ]
    }

    G = build_from_json(extraction)
    assert G.number_of_nodes() == 2
    assert G.number_of_edges() == 1

    H = qualify_graph_by_scope(G, "renderer")

    # Both nodes are present
    assert H.number_of_nodes() == 2
    assert "renderer::module_cpp" in H.nodes
    assert "renderer::module_cpp_init" in H.nodes

    # Edge still exists and both endpoints are real nodes
    assert H.number_of_edges() == 1
    edges = list(H.edges(data=True))
    u, v, data = edges[0]
    assert u in H.nodes, f"edge source {u} is not a node in the qualified graph"
    assert v in H.nodes, f"edge target {v} is not a node in the qualified graph"

    # Edge endpoints are qualified
    assert u == "renderer::module_cpp"
    assert v == "renderer::module_cpp_init"


def test_building_without_scope_produces_byte_identical_ids():
    """Building without a scope produces IDs byte-identical to current behaviour.

    This is Verify requirement 4: "Building without a scope produces ids
    byte-identical to the current behaviour, so tests/test_node_id_canonical.py
    still passes unchanged."

    When qualify_graph_by_scope is NOT called (scope_slug is None or empty),
    node IDs must remain exactly as they are today.
    """
    extraction = {
        "nodes": [
            {"id": "auth_session_validatetoken", "label": "ValidateToken",
             "file_type": "code"}
        ],
        "edges": []
    }

    G = build_from_json(extraction)
    original_ids = set(G.nodes)

    # Qualifying with empty string returns unchanged graph
    H = qualify_graph_by_scope(G, "")
    assert set(H.nodes) == original_ids

    # Qualifying with None returns unchanged graph
    H2 = qualify_graph_by_scope(G, None)
    assert set(H2.nodes) == original_ids


def test_qualifying_twice_is_idempotent():
    """Qualifying the same scope twice with the same slug is idempotent.

    This is Verify requirement 5: "Qualifying the same scope twice is idempotent
    — a second pass does not double the prefix."
    """
    extraction = {
        "nodes": [
            {"id": "module_cpp", "label": "Module.cpp", "file_type": "code"}
        ],
        "edges": []
    }

    G = build_from_json(extraction)
    H = qualify_graph_by_scope(G, "renderer")
    once_ids = set(H.nodes)
    assert once_ids == {"renderer::module_cpp"}

    # Qualifying again with the same slug does not double-prefix
    H2 = qualify_graph_by_scope(H, "renderer")
    twice_ids = set(H2.nodes)
    assert twice_ids == once_ids
    assert twice_ids == {"renderer::module_cpp"}
    # NOT "renderer::renderer::module_cpp"


def test_qualified_graph_preserves_local_id_attribute():
    """Qualified nodes carry a local_id attribute with the unqualified ID."""
    extraction = {
        "nodes": [
            {"id": "module_cpp", "label": "Module.cpp", "file_type": "code"}
        ],
        "edges": []
    }

    G = build_from_json(extraction)
    H = qualify_graph_by_scope(G, "renderer")

    node_data = H.nodes["renderer::module_cpp"]
    assert node_data["local_id"] == "module_cpp"
    assert node_data["scope"] == "renderer"


def test_qualified_graph_preserves_labels():
    """Labels (for display) are preserved unchanged after qualification."""
    extraction = {
        "nodes": [
            {"id": "module_cpp", "label": "Module.cpp", "file_type": "code"}
        ],
        "edges": []
    }

    G = build_from_json(extraction)
    original_label = G.nodes["module_cpp"]["label"]

    H = qualify_graph_by_scope(G, "renderer")
    qualified_label = H.nodes["renderer::module_cpp"]["label"]

    assert qualified_label == original_label == "Module.cpp"


def test_directional_edge_markers_are_rewritten():
    """Edge _src/_tgt markers are rewritten to match qualified endpoints."""
    extraction = {
        "nodes": [
            {"id": "a", "label": "A", "file_type": "code"},
            {"id": "b", "label": "B", "file_type": "code"},
        ],
        "edges": [
            {"source": "a", "target": "b", "relation": "calls",
             "_src": "a", "_tgt": "b"}
        ]
    }

    G = build_from_json(extraction, directed=True)
    H = qualify_graph_by_scope(G, "scope-a")

    edges = list(H.edges(data=True))
    assert len(edges) == 1
    u, v, data = edges[0]

    assert data.get("_src") == "scope-a::a"
    assert data.get("_tgt") == "scope-a::b"


def test_hyperedge_members_are_qualified():
    """Hyperedge member node IDs are qualified along with regular nodes."""
    extraction = {
        "nodes": [
            {"id": "a", "label": "A", "file_type": "code"},
            {"id": "b", "label": "B", "file_type": "code"},
            {"id": "c", "label": "C", "file_type": "code"},
        ],
        "edges": [],
        "hyperedges": [
            {"id": "transaction", "nodes": ["a", "b", "c"], "relation": "participates_in"}
        ]
    }

    G = build_from_json(extraction)
    H = qualify_graph_by_scope(G, "database")

    hyperedges = H.graph.get("hyperedges")
    assert hyperedges is not None
    assert len(hyperedges) == 1

    he = hyperedges[0]
    assert he["id"] == "database::transaction"
    assert he["nodes"] == ["database::a", "database::b", "database::c"]


def test_graph_with_multiple_edges_qualifies_all_endpoints():
    """A graph with multiple edges qualifies all sources and targets."""
    extraction = {
        "nodes": [
            {"id": "module_cpp", "label": "Module.cpp", "file_type": "code"},
            {"id": "types_h", "label": "Types.h", "file_type": "code"},
            {"id": "utils_cpp", "label": "Utils.cpp", "file_type": "code"},
        ],
        "edges": [
            {"source": "module_cpp", "target": "types_h", "relation": "imports_from"},
            {"source": "module_cpp", "target": "utils_cpp", "relation": "calls"},
        ]
    }

    G = build_from_json(extraction)
    H = qualify_graph_by_scope(G, "renderer")

    assert H.number_of_edges() == 2
    for u, v in H.edges():
        assert u.startswith("renderer::")
        assert v.startswith("renderer::")
        assert u in H.nodes
        assert v in H.nodes


def test_empty_graph_qualifies_without_error():
    """An empty graph (zero nodes, zero edges) qualifies cleanly."""
    extraction = {"nodes": [], "edges": []}
    G = build_from_json(extraction)
    H = qualify_graph_by_scope(G, "empty-scope")

    assert H.number_of_nodes() == 0
    assert H.number_of_edges() == 0


def test_scope_attribute_set_on_all_nodes():
    """Every node in a qualified graph has a 'scope' attribute."""
    extraction = {
        "nodes": [
            {"id": "a", "label": "A", "file_type": "code"},
            {"id": "b", "label": "B", "file_type": "code"},
        ],
        "edges": []
    }

    G = build_from_json(extraction)
    H = qualify_graph_by_scope(G, "my-scope")

    for node, data in H.nodes(data=True):
        assert data.get("scope") == "my-scope"


# ── Integration: multiple scopes with cross-scope references ──────────────────


def test_two_scopes_merged_preserve_intra_scope_edges():
    """After qualifying and merging two scopes, intra-scope edges are intact."""
    # Scope A: module_a -> utils_a
    extraction_a = {
        "nodes": [
            {"id": "module_a", "label": "Module", "file_type": "code"},
            {"id": "utils_a", "label": "Utils", "file_type": "code"},
        ],
        "edges": [
            {"source": "module_a", "target": "utils_a", "relation": "calls"}
        ]
    }

    # Scope B: module_b -> utils_b
    extraction_b = {
        "nodes": [
            {"id": "module_b", "label": "Module", "file_type": "code"},
            {"id": "utils_b", "label": "Utils", "file_type": "code"},
        ],
        "edges": [
            {"source": "module_b", "target": "utils_b", "relation": "calls"}
        ]
    }

    G_a = build_from_json(extraction_a)
    G_b = build_from_json(extraction_b)

    H_a = qualify_graph_by_scope(G_a, "scope-a")
    H_b = qualify_graph_by_scope(G_b, "scope-b")

    combined = nx.compose(H_a, H_b)

    # Four nodes: two per scope
    assert combined.number_of_nodes() == 4

    # Two edges: one per scope
    assert combined.number_of_edges() == 2

    # Check scope A's edge
    assert combined.has_edge("scope-a::module_a", "scope-a::utils_a")

    # Check scope B's edge
    assert combined.has_edge("scope-b::module_b", "scope-b::utils_b")


def test_qualification_does_not_modify_original_graph():
    """qualify_graph_by_scope returns a NEW graph; original is unchanged."""
    extraction = {
        "nodes": [
            {"id": "module_cpp", "label": "Module.cpp", "file_type": "code"}
        ],
        "edges": []
    }

    G = build_from_json(extraction)
    original_ids = set(G.nodes)
    original_node_count = G.number_of_nodes()

    H = qualify_graph_by_scope(G, "renderer")

    # Original graph is unchanged
    assert set(G.nodes) == original_ids
    assert G.number_of_nodes() == original_node_count
    assert "module_cpp" in G.nodes
    assert "renderer::module_cpp" not in G.nodes

    # New graph is qualified
    assert "renderer::module_cpp" in H.nodes
    assert "module_cpp" not in H.nodes
