"""Test cross-scope linker - Slice 1.9.

Prevents the linker from:
- Silently dropping unresolved references that don't match any export
- Creating edges where none should exist (ambiguous exports)
- Miscounting per-peer coupling (directional in/out)
- Failing to update global degree for god nodes
- Breaking on empty or single-scope input
"""

from __future__ import annotations

from graphify.scope_link import link_scopes


def test_unresolved_ref_joins_to_export():
    """Card A with unresolved_refs: ["FSceneView"] and card B with exports: ["FSceneView"]
    produce exactly one edge from A to B."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["FSceneView"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["FSceneView"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])

    edges = result["cross_scope_edges"]
    assert len(edges) == 1
    assert edges[0]["from_scope"] == "renderer"
    assert edges[0]["to_scope"] == "engine-core"
    assert "FSceneView" in edges[0]["symbols"]


def test_unresolved_with_no_exporter_is_globally_unresolved():
    """An unresolved name exported by no card produces zero edges and one entry
    in the globally-unresolved list."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["MissingSymbol"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["OtherSymbol"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])

    # No edges created for unresolved symbol
    edges = result["cross_scope_edges"]
    assert len(edges) == 0

    # Symbol appears in globally unresolved list
    globally_unresolved = result["globally_unresolved"]
    assert len(globally_unresolved) == 1
    assert globally_unresolved[0]["symbol"] == "MissingSymbol"
    assert "renderer" in globally_unresolved[0]["scopes_needing"]


def test_ambiguous_export_is_recorded():
    """A name exported by both B and C is recorded as ambiguous and is not silently
    bound to whichever card was seen first."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["Logger"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["Logger"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_c = {
        "slug": "utils",
        "exports": ["Logger"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b, card_c])

    # Ambiguous symbol is recorded
    ambiguous = result["ambiguous_symbols"]
    assert len(ambiguous) == 1
    assert ambiguous[0]["symbol"] == "Logger"
    assert set(ambiguous[0]["exported_by"]) == {"engine-core", "utils"}

    # Edges created to BOTH exporters
    edges = result["cross_scope_edges"]
    assert len(edges) == 2
    edge_targets = {edge["to_scope"] for edge in edges if edge["from_scope"] == "renderer"}
    assert edge_targets == {"engine-core", "utils"}

    # Edges marked as ambiguous
    for edge in edges:
        if "Logger" in edge["symbols"]:
            assert edge.get("ambiguous") is True


def test_coupling_counts_are_directional():
    """After linking, A's cross_scope entry for B has out == 1 and B's entry for A
    has in == 1."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["FSceneView"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["FSceneView"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])
    updated_cards = result["updated_cards"]

    # Find the updated cards
    card_a_updated = next(c for c in updated_cards if c["slug"] == "renderer")
    card_b_updated = next(c for c in updated_cards if c["slug"] == "engine-core")

    # A has 1 outbound edge to B
    assert "engine-core" in card_a_updated["cross_scope"]
    assert card_a_updated["cross_scope"]["engine-core"]["out"] == 1
    assert card_a_updated["cross_scope"]["engine-core"]["in"] == 0

    # B has 1 inbound edge from A
    assert "renderer" in card_b_updated["cross_scope"]
    assert card_b_updated["cross_scope"]["renderer"]["in"] == 1
    assert card_b_updated["cross_scope"]["renderer"]["out"] == 0


def test_global_degree_includes_cross_scope_edges():
    """A node with 3 in-scope edges and 4 cross-scope edges reports a global degree
    of 7, which differs from its in-scope degree."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["SymbolB", "SymbolC", "SymbolD", "SymbolE"],
        "cross_scope": {},
        "god_nodes": [
            {"id": "renderer::main_hub", "label": "MainHub", "degree": 3}
        ],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["SymbolB", "SymbolC"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_c = {
        "slug": "utils",
        "exports": ["SymbolD", "SymbolE"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b, card_c])
    updated_cards = result["updated_cards"]

    card_a_updated = next(c for c in updated_cards if c["slug"] == "renderer")

    # God node should have global_degree = in-scope (3) + cross-scope (4) = 7
    god_node = card_a_updated["god_nodes"][0]
    assert god_node["degree"] == 3  # Original in-scope degree unchanged
    assert god_node["global_degree"] == 7  # 3 + 4 cross-scope symbols


def test_single_card_input_degenerates_cleanly():
    """A single-card input returns zero edges, zero unresolved, and does not raise."""
    card_a = {
        "slug": "standalone",
        "exports": ["Symbol1"],
        "unresolved_refs": ["Symbol2"],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a])

    # No cross-scope edges (only one scope)
    assert len(result["cross_scope_edges"]) == 0

    # Symbol2 is globally unresolved (no other scope exports it)
    assert len(result["globally_unresolved"]) == 1
    assert result["globally_unresolved"][0]["symbol"] == "Symbol2"

    # No ambiguous symbols
    assert len(result["ambiguous_symbols"]) == 0

    # cross_scope should be empty (no peers)
    card_a_updated = result["updated_cards"][0]
    assert card_a_updated["cross_scope"] == {}


def test_empty_card_list_returns_empty_result():
    """An empty card list returns zero edges, zero unresolved, and does not raise."""
    result = link_scopes([])

    assert result["cross_scope_edges"] == []
    assert result["globally_unresolved"] == []
    assert result["ambiguous_symbols"] == []
    assert result["updated_cards"] == []


def test_multiple_unresolved_from_same_scope():
    """Multiple unresolved refs from the same scope to the same target are counted correctly."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["SymbolA", "SymbolB", "SymbolC"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["SymbolA", "SymbolB", "SymbolC"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])

    # Should create one edge with 3 symbols
    edges = result["cross_scope_edges"]
    assert len(edges) == 1
    assert len(edges[0]["symbols"]) == 3
    assert set(edges[0]["symbols"]) == {"SymbolA", "SymbolB", "SymbolC"}

    # Coupling count should be 3 (3 symbols)
    card_a_updated = next(c for c in result["updated_cards"] if c["slug"] == "renderer")
    assert card_a_updated["cross_scope"]["engine-core"]["out"] == 3


def test_bidirectional_coupling():
    """Two scopes that reference each other both get in and out counts."""
    card_a = {
        "slug": "renderer",
        "exports": ["RenderSymbol"],
        "unresolved_refs": ["EngineSymbol"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["EngineSymbol"],
        "unresolved_refs": ["RenderSymbol"],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])

    # Two edges: A->B and B->A
    edges = result["cross_scope_edges"]
    assert len(edges) == 2

    card_a_updated = next(c for c in result["updated_cards"] if c["slug"] == "renderer")
    card_b_updated = next(c for c in result["updated_cards"] if c["slug"] == "engine-core")

    # A has 1 out to B and 1 in from B
    assert card_a_updated["cross_scope"]["engine-core"]["out"] == 1
    assert card_a_updated["cross_scope"]["engine-core"]["in"] == 1

    # B has 1 out to A and 1 in from A
    assert card_b_updated["cross_scope"]["renderer"]["out"] == 1
    assert card_b_updated["cross_scope"]["renderer"]["in"] == 1


def test_scope_with_no_unresolved_refs():
    """A scope with no unresolved_refs creates no outbound edges."""
    card_a = {
        "slug": "self-contained",
        "exports": ["Symbol1"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["Symbol2"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])

    # No edges created
    assert len(result["cross_scope_edges"]) == 0

    # Both cards have empty cross_scope
    for card in result["updated_cards"]:
        assert card["cross_scope"] == {}


def test_scope_with_no_exports():
    """A scope with no exports can never be a target of cross-scope edges."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["MissingSymbol"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "empty-exports",
        "exports": [],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])

    # No edges created (no one exports MissingSymbol)
    assert len(result["cross_scope_edges"]) == 0

    # MissingSymbol is globally unresolved
    assert len(result["globally_unresolved"]) == 1
    assert result["globally_unresolved"][0]["symbol"] == "MissingSymbol"


def test_god_nodes_list_can_be_empty():
    """A card with an empty god_nodes list does not crash during global degree update."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["SymbolB"],
        "cross_scope": {},
        "god_nodes": [],  # Empty list
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["SymbolB"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])

    # Should complete without error
    assert len(result["cross_scope_edges"]) == 1

    # god_nodes remain empty
    card_a_updated = next(c for c in result["updated_cards"] if c["slug"] == "renderer")
    assert card_a_updated["god_nodes"] == []


def test_globally_unresolved_list_is_sorted():
    """The globally_unresolved list is sorted alphabetically by symbol name."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["Zebra", "Alpha", "Middle"],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a])

    unresolved = result["globally_unresolved"]
    symbols = [item["symbol"] for item in unresolved]
    assert symbols == ["Alpha", "Middle", "Zebra"]


def test_ambiguous_symbols_list_is_sorted():
    """The ambiguous_symbols list is sorted alphabetically by symbol name."""
    card_a = {
        "slug": "scope-a",
        "exports": ["Zebra", "Alpha", "Middle"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "scope-b",
        "exports": ["Zebra", "Alpha", "Middle"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_c = {
        "slug": "scope-c",
        "exports": [],
        "unresolved_refs": ["Zebra", "Alpha", "Middle"],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b, card_c])

    ambiguous = result["ambiguous_symbols"]
    symbols = [item["symbol"] for item in ambiguous]
    assert symbols == ["Alpha", "Middle", "Zebra"]
