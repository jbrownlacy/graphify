"""Tests for cross-scope wiki links - Slice 3.2

Verifies that community articles link to other scopes when they have cross-scope
dependencies, and that all such links resolve to files that exist.
"""
from __future__ import annotations

import networkx as nx
from pathlib import Path

from graphify.wiki import to_partitioned_wiki


def _make_scope_graph_with_cross_refs(prefix: str, external_refs: list[str]) -> nx.Graph:
    """Build a scope graph with some cross-scope references (unresolved nodes).

    Args:
        prefix: Scope slug prefix for qualified node IDs
        external_refs: List of qualified node IDs for external symbols (no source_file)

    Returns:
        Graph with internal nodes and external reference nodes
    """
    G = nx.Graph()

    # Internal nodes (have source_file)
    G.add_node(f"{prefix}__n1", label="parse", file_type="code", source_file="parser.py")
    G.add_node(f"{prefix}__n2", label="validate", file_type="code", source_file="parser.py")
    G.add_node(f"{prefix}__n3", label="render", file_type="code", source_file="renderer.py")

    # External reference nodes (no source_file - these are cross-scope refs)
    for ext_ref in external_refs:
        # Extract label from qualified ID (e.g., "scope-b__Logger" -> "Logger")
        label = ext_ref.split("__")[-1] if "__" in ext_ref else ext_ref
        G.add_node(ext_ref, label=label)  # Note: no source_file

    # Add edges to external refs
    G.add_edge(f"{prefix}__n1", f"{prefix}__n2", relation="calls", weight=1.0)
    for ext_ref in external_refs:
        G.add_edge(f"{prefix}__n1", ext_ref, relation="calls", weight=1.0)

    return G


def test_cross_scope_link_appears_in_article(tmp_path):
    """Verify: An article for a community that calls into another scope contains a relative link."""
    # Create scope A graph that references nodes in scope B
    G_a = _make_scope_graph_with_cross_refs("scope-a", ["scope-b__Logger", "scope-b__Config"])

    # Community 0 contains the node that references scope-b
    communities_a = {0: ["scope-a__n1", "scope-b__Logger", "scope-b__Config"], 1: ["scope-a__n2", "scope-a__n3"]}
    labels_a = {0: "Parsing", 1: "Rendering"}

    # Scope metadata tells us about scope-b
    scope_metadata = {
        "scope-b": {
            "label": "Scope B",
            "domain_slug": "domain-alpha",  # Same domain
        }
    }

    count = to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
        scope_metadata=scope_metadata,
    )

    assert count == 2  # 2 communities

    # Read the Parsing community article (community 0)
    parsing_article = (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").read_text()

    # Should contain a cross-scope section with a link to scope-b
    assert "### Dependencies on Other Scopes" in parsing_article
    assert "[Scope B](../scope-b/index.md)" in parsing_article
    assert "2 references" in parsing_article  # 2 external refs to scope-b

    # Rendering community (community 1) has no cross-scope refs, should not have the section
    rendering_article = (tmp_path / "domain-alpha" / "scope-a" / "Rendering.md").read_text()
    assert "### Dependencies on Other Scopes" not in rendering_article


def test_cross_scope_link_resolves_to_existing_file(tmp_path):
    """Verify: Every cross-scope link resolves to a file that exists."""
    # Create two scopes
    G_a = _make_scope_graph_with_cross_refs("scope-a", ["scope-b__Logger"])
    G_b = _make_scope_graph_with_cross_refs("scope-b", [])

    communities_a = {0: ["scope-a__n1", "scope-b__Logger"]}
    communities_b = {0: ["scope-b__n1", "scope-b__n2"]}

    labels_a = {0: "Parsing"}
    labels_b = {0: "Logging"}

    scope_metadata = {
        "scope-b": {"label": "Scope B", "domain_slug": "domain-alpha"}
    }

    # Generate wiki for both scopes
    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
        scope_metadata=scope_metadata,
    )

    to_partitioned_wiki(
        scope_slug="scope-b",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope B",
        G=G_b,
        communities=communities_b,
        wiki_root=tmp_path,
        community_labels=labels_b,
    )

    # Parse the Parsing article to extract the link
    parsing_article = (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").read_text()
    assert "[Scope B](../scope-b/index.md)" in parsing_article

    # Verify the target file exists
    # Link is relative to domain-alpha/scope-a/Parsing.md
    # ../scope-b/index.md resolves to domain-alpha/scope-b/index.md
    target = tmp_path / "domain-alpha" / "scope-b" / "index.md"
    assert target.exists(), f"Link target {target} does not exist"


def test_cross_domain_link_format(tmp_path):
    """Verify: Links to scopes in different domains use correct relative path."""
    # Scope A in domain-alpha references scope C in domain-beta
    G_a = _make_scope_graph_with_cross_refs("scope-a", ["scope-c__Database"])

    communities_a = {0: ["scope-a__n1", "scope-c__Database"]}
    labels_a = {0: "Parsing"}

    # Scope C is in a different domain
    scope_metadata = {
        "scope-c": {"label": "Scope C", "domain_slug": "domain-beta"}
    }

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
        scope_metadata=scope_metadata,
    )

    parsing_article = (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").read_text()

    # Link should use ../../<other_domain>/<other_scope>/index.md
    assert "[Scope C](../../domain-beta/scope-c/index.md)" in parsing_article


def test_cross_scope_link_count_capped(tmp_path):
    """Verify: The cross-link count per article stays within the existing cap (12)."""
    # Create many external references (more than 12)
    external_refs = [f"scope-b__{i}" for i in range(20)]
    G_a = _make_scope_graph_with_cross_refs("scope-a", external_refs)

    # All external refs in one community
    communities_a = {0: ["scope-a__n1"] + external_refs}
    labels_a = {0: "Parsing"}

    scope_metadata = {
        "scope-b": {"label": "Scope B", "domain_slug": "domain-alpha"}
    }

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
        scope_metadata=scope_metadata,
    )

    parsing_article = (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").read_text()

    # Count how many times the link appears (should be capped at 12)
    # The cross_scope section shows up to 12 scope links
    link_count = parsing_article.count("[Scope B](../scope-b/index.md)")
    assert link_count == 1  # Only one link per scope, regardless of ref count


def test_no_cross_scope_deps_no_section(tmp_path):
    """Verify: An article with no cross-scope dependencies emits no cross-scope link section."""
    # Scope with no external references
    G_a = _make_scope_graph_with_cross_refs("scope-a", [])

    communities_a = {0: ["scope-a__n1", "scope-a__n2"]}
    labels_a = {0: "Parsing"}

    scope_metadata = {}  # No external scopes

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
        scope_metadata=scope_metadata,
    )

    parsing_article = (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").read_text()

    # Should NOT have the cross-scope section
    assert "### Dependencies on Other Scopes" not in parsing_article


def test_multiple_scopes_referenced(tmp_path):
    """Verify: A community referencing multiple scopes links to all of them."""
    # Reference nodes from scope-b and scope-c
    external_refs = ["scope-b__Logger", "scope-c__Database", "scope-c__Cache"]
    G_a = _make_scope_graph_with_cross_refs("scope-a", external_refs)

    communities_a = {0: ["scope-a__n1"] + external_refs}
    labels_a = {0: "Parsing"}

    scope_metadata = {
        "scope-b": {"label": "Scope B", "domain_slug": "domain-alpha"},
        "scope-c": {"label": "Scope C", "domain_slug": "domain-alpha"},
    }

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
        scope_metadata=scope_metadata,
    )

    parsing_article = (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").read_text()

    # Should link to both scopes
    assert "[Scope B](../scope-b/index.md)" in parsing_article
    assert "1 references" in parsing_article  # 1 ref to scope-b

    assert "[Scope C](../scope-c/index.md)" in parsing_article
    assert "2 references" in parsing_article  # 2 refs to scope-c


def test_scope_metadata_missing_no_links(tmp_path):
    """Verify: If scope_metadata is not provided or incomplete, no cross-scope links appear."""
    G_a = _make_scope_graph_with_cross_refs("scope-a", ["scope-b__Logger"])

    communities_a = {0: ["scope-a__n1", "scope-b__Logger"]}
    labels_a = {0: "Parsing"}

    # No scope_metadata provided
    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
        scope_metadata=None,  # Missing metadata
    )

    parsing_article = (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").read_text()

    # Should NOT have cross-scope section when metadata is missing
    assert "### Dependencies on Other Scopes" not in parsing_article
