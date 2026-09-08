"""Test scope card generation - Slice 1.8.

Prevents cards from missing required fields, including the full node list (which
must be excluded), or producing exports/unresolved_refs that don't match the
graph's actual cross-scope contract.
"""

from __future__ import annotations

import json
from pathlib import Path

import networkx as nx

from graphify.scope_card import build_card


def test_card_has_required_fields():
    """The card has all required fields for the linker and renderers."""
    G = nx.Graph()
    G.add_node("mygame::utils_py", label="Utils", source_file="Source/MyGame/Private/Utils.py")

    scope_entry = {
        "slug": "mygame",
        "path": "Source/MyGame",
        "identity": "module:MyGame",
        "status": "built",
    }

    card = build_card(G, scope_entry, analysis=None)

    # Required top-level fields
    assert "slug" in card
    assert "label" in card
    assert "domain" in card
    assert "path" in card
    assert "wiki_path" in card
    assert "counts" in card
    assert "health" in card
    assert "god_nodes" in card
    assert "exports" in card
    assert "unresolved_refs" in card
    assert "cross_scope" in card

    assert card["slug"] == "mygame"
    assert card["path"] == "Source/MyGame"


def test_counts_match_graph_size():
    """counts.nodes equals G.number_of_nodes() and counts.edges equals G.number_of_edges()."""
    G = nx.Graph()
    G.add_node("scope::node_a", label="NodeA", source_file="a.py")
    G.add_node("scope::node_b", label="NodeB", source_file="b.py")
    G.add_node("scope::node_c", label="NodeC", source_file="c.py")
    G.add_edge("scope::node_a", "scope::node_b")
    G.add_edge("scope::node_b", "scope::node_c")

    scope_entry = {"slug": "test-scope", "path": "."}
    card = build_card(G, scope_entry)

    assert card["counts"]["nodes"] == 3
    assert card["counts"]["edges"] == 2
    assert G.number_of_nodes() == 3
    assert G.number_of_edges() == 2


def test_card_size_under_100kb_for_large_graph():
    """Serialising a 5,000-node graph produces a card under 100 KB."""
    G = nx.Graph()

    # Create a 5,000-node graph
    for i in range(5000):
        G.add_node(
            f"scope::node_{i}",
            label=f"Symbol_{i}",
            source_file=f"src/file_{i % 100}.py",
        )
        # Add some edges to make it realistic
        if i > 0:
            G.add_edge(f"scope::node_{i}", f"scope::node_{i - 1}")

    scope_entry = {"slug": "large-scope", "path": "."}
    card = build_card(G, scope_entry)

    # Serialize to JSON and check size
    card_json = json.dumps(card, indent=2)
    card_size_bytes = len(card_json.encode("utf-8"))

    # Card should be under 100 KB
    assert card_size_bytes < 100_000, f"Card is {card_size_bytes} bytes, exceeds 100 KB budget"

    # Verify the card does NOT contain a full node list
    assert "nodes" not in card or card.get("nodes") is None


def test_public_symbol_in_exports():
    """A symbol declared in the module's Public/ tree appears in exports."""
    G = nx.Graph()
    G.add_node(
        "renderer::fsceneview",
        label="FSceneView",
        source_file="Source/Renderer/Public/SceneView.h",
    )
    G.add_node(
        "renderer::internal_helper",
        label="InternalHelper",
        source_file="Source/Renderer/Private/Helper.cpp",
    )

    scope_entry = {"slug": "renderer", "path": "Source/Renderer"}
    card = build_card(G, scope_entry)

    # FSceneView is in Public/ so it should be exported
    assert "FSceneView" in card["exports"]
    # InternalHelper is in Private/ so it should NOT be exported
    assert "InternalHelper" not in card["exports"]


def test_private_symbol_not_in_exports():
    """A symbol declared only in Private/ does not appear in exports."""
    G = nx.Graph()
    G.add_node(
        "mygame::private_util",
        label="PrivateUtil",
        source_file="Source/MyGame/Private/Utils.cpp",
    )

    scope_entry = {"slug": "mygame", "path": "Source/MyGame"}
    card = build_card(G, scope_entry)

    assert "PrivateUtil" not in card["exports"]


def test_unresolved_ref_appears_in_list():
    """unresolved_refs contains a name called but not defined in the scope."""
    G = nx.Graph()
    # Define a symbol that calls an unresolved reference
    G.add_node("mygame::caller", label="Caller", source_file="Source/MyGame/Caller.cpp")
    # Add a target node that represents the unresolved reference
    # (In reality, this would be detected during extraction/build)
    G.add_node("mygame::fsceneview", label="FSceneView", source_file="")  # Empty source = unresolved
    G.add_edge("mygame::caller", "mygame::fsceneview")

    scope_entry = {"slug": "mygame", "path": "Source/MyGame"}
    card = build_card(G, scope_entry)

    # FSceneView is called but not defined (empty source_file)
    assert "FSceneView" in card["unresolved_refs"]
    # FSceneView should NOT be in exports (it's not defined here)
    assert "FSceneView" not in card["exports"]


def test_empty_graph_produces_valid_card():
    """A graph with zero nodes produces a valid card with zero counts rather than raising."""
    G = nx.Graph()

    scope_entry = {"slug": "empty-scope", "path": "."}
    card = build_card(G, scope_entry)

    assert card["counts"]["nodes"] == 0
    assert card["counts"]["edges"] == 0
    assert card["exports"] == []
    assert card["unresolved_refs"] == []
    assert card["god_nodes"] == []


def test_card_label_from_slug():
    """The label is derived from the slug in a human-readable form."""
    scope_entry = {"slug": "engine-source-runtime-renderer", "path": "Engine/Source/Runtime/Renderer"}
    G = nx.Graph()

    card = build_card(G, scope_entry)

    assert card["label"] == "Engine Source Runtime Renderer"


def test_directory_scope_all_symbols_exported():
    """For directory-based scopes (path='.'), all symbols are considered exports."""
    G = nx.Graph()
    G.add_node("root::utils", label="Utils", source_file="utils.py")
    G.add_node("root::helpers", label="Helpers", source_file="helpers.py")

    scope_entry = {"slug": "root", "path": "."}
    card = build_card(G, scope_entry)

    # All symbols should be exported for root scope
    assert "Utils" in card["exports"]
    assert "Helpers" in card["exports"]


def test_god_nodes_from_analysis():
    """god_nodes field is populated from analysis dict if provided."""
    G = nx.Graph()
    G.add_node("scope::node_a", label="NodeA", source_file="a.py")
    G.add_node("scope::node_b", label="NodeB", source_file="b.py")

    scope_entry = {"slug": "test", "path": "."}

    analysis = {
        "god_nodes": [
            {"id": "scope::node_a", "label": "NodeA", "degree": 10},
            {"id": "scope::node_b", "label": "NodeB", "degree": 5},
        ]
    }

    card = build_card(G, scope_entry, analysis=analysis)

    assert len(card["god_nodes"]) == 2
    assert card["god_nodes"][0]["label"] == "NodeA"
    assert card["god_nodes"][0]["degree"] == 10


def test_health_from_analysis():
    """health field is populated from analysis dict if provided."""
    G = nx.Graph()
    scope_entry = {"slug": "test", "path": "."}

    analysis = {
        "health": {
            "dangling_edges": 5,
            "orphan_nodes": 2,
        }
    }

    card = build_card(G, scope_entry, analysis=analysis)

    assert card["health"]["dangling_edges"] == 5
    assert card["health"]["orphan_nodes"] == 2


def test_synthetic_nodes_excluded_from_exports():
    """File-level hub nodes and method stubs are excluded from exports."""
    G = nx.Graph()
    # File hub: label matches filename stem
    G.add_node("scope::utils_py", label="utils", source_file="utils.py")
    # Method stub: starts with . and ends with ()
    G.add_node("scope::method", label=".method()", source_file="class.py")
    # Real symbol
    G.add_node("scope::realclass", label="RealClass", source_file="Public/RealClass.cpp")

    scope_entry = {"slug": "scope", "path": "."}
    card = build_card(G, scope_entry)

    # Only RealClass should be exported
    assert "RealClass" in card["exports"]
    assert "utils" not in card["exports"]
    assert ".method()" not in card["exports"]


def test_cross_scope_field_initially_empty():
    """cross_scope field exists but is empty (populated by linker later)."""
    G = nx.Graph()
    scope_entry = {"slug": "test", "path": "."}

    card = build_card(G, scope_entry)

    assert "cross_scope" in card
    assert card["cross_scope"] == {}


def test_wiki_path_initially_empty():
    """wiki_path field exists but is empty (populated in Milestone 3)."""
    G = nx.Graph()
    scope_entry = {"slug": "test", "path": "."}

    card = build_card(G, scope_entry)

    assert "wiki_path" in card
    assert card["wiki_path"] == ""


def test_domain_initially_empty():
    """domain field exists but is empty (populated by domain clustering)."""
    G = nx.Graph()
    scope_entry = {"slug": "test", "path": "."}

    card = build_card(G, scope_entry)

    assert "domain" in card
    assert card["domain"] == ""


def test_exports_are_sorted_and_unique():
    """Exports list is sorted and contains no duplicates."""
    G = nx.Graph()
    G.add_node("scope::z", label="Zebra", source_file="Public/z.cpp")
    G.add_node("scope::a", label="Apple", source_file="Public/a.cpp")
    G.add_node("scope::m", label="Mango", source_file="Public/m.cpp")
    # Duplicate label
    G.add_node("scope::a2", label="Apple", source_file="Public/a2.cpp")

    scope_entry = {"slug": "scope", "path": "."}
    card = build_card(G, scope_entry)

    # Should be sorted and deduplicated
    assert card["exports"] == ["Apple", "Mango", "Zebra"]


def test_unresolved_refs_are_sorted_and_unique():
    """Unresolved refs list is sorted and contains no duplicates."""
    G = nx.Graph()
    G.add_node("scope::caller1", label="Caller1", source_file="caller1.cpp")
    G.add_node("scope::caller2", label="Caller2", source_file="caller2.cpp")
    G.add_node("scope::unresolved_z", label="ZRef", source_file="")
    G.add_node("scope::unresolved_a", label="ARef", source_file="")
    G.add_edge("scope::caller1", "scope::unresolved_z")
    G.add_edge("scope::caller2", "scope::unresolved_a")
    G.add_edge("scope::caller2", "scope::unresolved_z")  # Duplicate reference

    scope_entry = {"slug": "scope", "path": "."}
    card = build_card(G, scope_entry)

    # Should be sorted and deduplicated
    assert card["unresolved_refs"] == ["ARef", "ZRef"]
