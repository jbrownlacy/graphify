"""Global god node ranking (Slice 2.3).

Ensures that global god nodes are computed from summed cross-scope degree during
linking, and that per-scope lists remain unchanged and are marked as local.

Traces PRD story 45: distinguish project-wide hubs from scope-local hubs.
"""

from __future__ import annotations

from graphify.scope_link import link_scopes


def test_cross_scope_degree_outranks_high_in_scope_degree():
    """A node with degree 5 in-scope + 40 cross-scope edges should outrank
    a node with degree 30 entirely inside one scope, in the global list."""
    # Scope A: god node with degree 5 in-scope
    card_a = {
        "slug": "scope-a",
        "exports": ["FSceneView"],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-a__node1", "label": "NodeA1", "degree": 5},
        ],
        "cross_scope": {},
    }

    # Scope B: god node with degree 30 entirely in-scope
    card_b = {
        "slug": "scope-b",
        "exports": [],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-b__node1", "label": "NodeB1", "degree": 30},
        ],
        "cross_scope": {},
    }

    # Scope C, D, E, F: each references FSceneView 10 times
    # This creates 40 cross-scope edges to scope-a
    cards_referencing = []
    for i, slug in enumerate(["scope-c", "scope-d", "scope-e", "scope-f"]):
        cards_referencing.append({
            "slug": slug,
            "exports": [],
            # Each scope references FSceneView 10 times
            "unresolved_refs": ["FSceneView"] * 10,
            "god_nodes": [],
            "cross_scope": {},
        })

    cards = [card_a, card_b] + cards_referencing

    result = link_scopes(cards)
    global_god_nodes = result["global_god_nodes"]

    # NodeA1 should be ranked first (degree 5 + 40 cross-scope = 45)
    # NodeB1 should be ranked second (degree 30 + 0 cross-scope = 30)
    assert len(global_god_nodes) >= 2
    assert global_god_nodes[0]["label"] == "NodeA1"
    assert global_god_nodes[0]["in_scope_degree"] == 5
    assert global_god_nodes[0]["cross_scope_degree"] == 40
    assert global_god_nodes[0]["global_degree"] == 45

    assert global_god_nodes[1]["label"] == "NodeB1"
    assert global_god_nodes[1]["in_scope_degree"] == 30
    assert global_god_nodes[1]["cross_scope_degree"] == 0
    assert global_god_nodes[1]["global_degree"] == 30


def test_per_scope_god_nodes_unchanged_by_cross_scope_degree():
    """Per-scope god node list should remain unchanged - still ranks by
    in-scope degree only."""
    card_a = {
        "slug": "scope-a",
        "exports": ["SymbolA"],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-a__node1", "label": "NodeA1", "degree": 10},
            {"id": "scope-a__node2", "label": "NodeA2", "degree": 5},
        ],
        "cross_scope": {},
    }

    card_b = {
        "slug": "scope-b",
        "exports": [],
        # Reference SymbolA many times to create cross-scope edges
        "unresolved_refs": ["SymbolA"] * 50,
        "god_nodes": [],
        "cross_scope": {},
    }

    cards = [card_a, card_b]
    result = link_scopes(cards)
    updated_cards = result["updated_cards"]

    # Find updated card_a
    card_a_updated = next(c for c in updated_cards if c["slug"] == "scope-a")

    # Per-scope god nodes should still be ordered by in-scope degree
    assert card_a_updated["god_nodes"][0]["label"] == "NodeA1"
    assert card_a_updated["god_nodes"][0]["degree"] == 10  # Unchanged

    assert card_a_updated["god_nodes"][1]["label"] == "NodeA2"
    assert card_a_updated["god_nodes"][1]["degree"] == 5  # Unchanged


def test_global_and_local_markers_present():
    """Each list should be emitted with a marker distinguishing global from scope-local."""
    card_a = {
        "slug": "scope-a",
        "exports": ["SymbolA"],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-a__node1", "label": "NodeA1", "degree": 10},
        ],
        "cross_scope": {},
    }

    card_b = {
        "slug": "scope-b",
        "exports": [],
        "unresolved_refs": ["SymbolA"],
        "god_nodes": [
            {"id": "scope-b__node1", "label": "NodeB1", "degree": 5},
        ],
        "cross_scope": {},
    }

    cards = [card_a, card_b]
    result = link_scopes(cards)

    # Global god nodes should have scope="global" marker
    global_god_nodes = result["global_god_nodes"]
    for god_node in global_god_nodes:
        assert god_node["scope"] == "global"
        # Global god nodes should also have scope_slug to identify which scope they're from
        assert "scope_slug" in god_node

    # Per-scope god nodes should have scope="local" marker
    updated_cards = result["updated_cards"]
    for card in updated_cards:
        for god_node in card.get("god_nodes", []):
            assert god_node["scope"] == "local"


def test_zero_cross_scope_edges_global_equals_union_of_per_scope():
    """With zero cross-scope edges, the global list should equal the union of
    per-scope rankings by degree."""
    card_a = {
        "slug": "scope-a",
        "exports": [],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-a__node1", "label": "NodeA1", "degree": 20},
            {"id": "scope-a__node2", "label": "NodeA2", "degree": 10},
        ],
        "cross_scope": {},
    }

    card_b = {
        "slug": "scope-b",
        "exports": [],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-b__node1", "label": "NodeB1", "degree": 15},
            {"id": "scope-b__node2", "label": "NodeB2", "degree": 5},
        ],
        "cross_scope": {},
    }

    cards = [card_a, card_b]
    result = link_scopes(cards)

    global_god_nodes = result["global_god_nodes"]

    # With no cross-scope edges, global ranking should match per-scope degrees
    # Expected order: NodeA1 (20), NodeB1 (15), NodeA2 (10), NodeB2 (5)
    assert len(global_god_nodes) == 4

    assert global_god_nodes[0]["label"] == "NodeA1"
    assert global_god_nodes[0]["global_degree"] == 20

    assert global_god_nodes[1]["label"] == "NodeB1"
    assert global_god_nodes[1]["global_degree"] == 15

    assert global_god_nodes[2]["label"] == "NodeA2"
    assert global_god_nodes[2]["global_degree"] == 10

    assert global_god_nodes[3]["label"] == "NodeB2"
    assert global_god_nodes[3]["global_degree"] == 5


def test_global_god_nodes_include_all_required_fields():
    """Global god nodes should include all required fields for display."""
    card_a = {
        "slug": "scope-a",
        "exports": ["SymbolA"],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-a__node1", "label": "NodeA1", "degree": 10},
        ],
        "cross_scope": {},
    }

    card_b = {
        "slug": "scope-b",
        "exports": [],
        "unresolved_refs": ["SymbolA"],
        "god_nodes": [],
        "cross_scope": {},
    }

    cards = [card_a, card_b]
    result = link_scopes(cards)

    global_god_nodes = result["global_god_nodes"]
    assert len(global_god_nodes) >= 1

    god_node = global_god_nodes[0]
    # Required fields
    assert "id" in god_node
    assert "label" in god_node
    assert "scope_slug" in god_node
    assert "in_scope_degree" in god_node
    assert "cross_scope_degree" in god_node
    assert "global_degree" in god_node
    assert "scope" in god_node
    assert god_node["scope"] == "global"


def test_empty_cards_produces_empty_global_god_nodes():
    """Empty cards list should produce empty global god nodes list."""
    result = link_scopes([])
    assert result["global_god_nodes"] == []


def test_cards_with_no_god_nodes_produces_empty_global_list():
    """Cards with no god nodes should produce empty global god nodes list."""
    card_a = {
        "slug": "scope-a",
        "exports": [],
        "unresolved_refs": [],
        "god_nodes": [],
        "cross_scope": {},
    }

    result = link_scopes([card_a])
    assert result["global_god_nodes"] == []


def test_global_ranking_stable_with_same_degree():
    """Global ranking should be stable when nodes have the same global degree."""
    card_a = {
        "slug": "scope-a",
        "exports": [],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-a__alpha", "label": "Alpha", "degree": 10},
            {"id": "scope-a__beta", "label": "Beta", "degree": 10},
        ],
        "cross_scope": {},
    }

    # Run twice to verify stability
    result1 = link_scopes([card_a])
    result2 = link_scopes([card_a])

    global1 = [n["label"] for n in result1["global_god_nodes"]]
    global2 = [n["label"] for n in result2["global_god_nodes"]]

    # Should be sorted by label when degrees are equal
    assert global1 == global2
    assert global1 == ["Alpha", "Beta"]


def test_cross_scope_degree_distributed_to_all_god_nodes():
    """Cross-scope degree should be distributed to all god nodes in a scope."""
    card_a = {
        "slug": "scope-a",
        "exports": ["SymbolA"],
        "unresolved_refs": [],
        "god_nodes": [
            {"id": "scope-a__node1", "label": "NodeA1", "degree": 10},
            {"id": "scope-a__node2", "label": "NodeA2", "degree": 5},
        ],
        "cross_scope": {},
    }

    card_b = {
        "slug": "scope-b",
        "exports": [],
        "unresolved_refs": ["SymbolA"] * 20,  # 20 cross-scope edges
        "god_nodes": [],
        "cross_scope": {},
    }

    cards = [card_a, card_b]
    result = link_scopes(cards)

    global_god_nodes = result["global_god_nodes"]

    # Both god nodes in scope-a should get the same cross_scope_degree
    node_a1 = next(n for n in global_god_nodes if n["label"] == "NodeA1")
    node_a2 = next(n for n in global_god_nodes if n["label"] == "NodeA2")

    assert node_a1["cross_scope_degree"] == 20
    assert node_a2["cross_scope_degree"] == 20

    # Global degree should be in_scope + cross_scope
    assert node_a1["global_degree"] == 10 + 20
    assert node_a2["global_degree"] == 5 + 20
