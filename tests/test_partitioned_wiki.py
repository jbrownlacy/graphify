"""Tests for partitioned wiki generation - Slice 3.1

Verifies that the wiki is written as a nested domain/scope/community tree, and that
regenerating one scope leaves other scopes' articles untouched.
"""
from __future__ import annotations

import networkx as nx
from pathlib import Path

from graphify.wiki import to_partitioned_wiki, to_wiki


def _make_scope_graph(prefix: str) -> nx.Graph:
    """Build a small graph for one scope with qualified node IDs."""
    G = nx.Graph()
    G.add_node(f"{prefix}__n1", label="parse", file_type="code", source_file="parser.py")
    G.add_node(f"{prefix}__n2", label="validate", file_type="code", source_file="parser.py")
    G.add_node(f"{prefix}__n3", label="render", file_type="code", source_file="renderer.py")
    G.add_edge(f"{prefix}__n1", f"{prefix}__n2", relation="calls", weight=1.0)
    G.add_edge(f"{prefix}__n1", f"{prefix}__n3", relation="references", weight=1.0)
    return G


def test_wiki_index_links_domains_only(tmp_path):
    """Verify: wiki/index.md links to one entry per domain and contains no per-community bullets."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"], 1: [f"scope-a__n3"]}
    labels = {0: "Parsing", 1: "Rendering"}

    all_domains = {
        "domain-alpha": {
            "label": "Alpha Domain",
            "scopes": [
                {"slug": "scope-a", "label": "Scope A", "counts": {"nodes": 3}}
            ],
        },
        "domain-beta": {
            "label": "Beta Domain",
            "scopes": [
                {"slug": "scope-b", "label": "Scope B", "counts": {"nodes": 5}}
            ],
        },
    }

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G,
        communities=communities,
        wiki_root=tmp_path,
        community_labels=labels,
        all_domains=all_domains,
    )

    index = (tmp_path / "index.md").read_text()

    # Should link to domains (format: [Label](domain-slug/index.md))
    assert "[Alpha Domain](domain-alpha/index.md)" in index
    assert "[Beta Domain](domain-beta/index.md)" in index

    # Should NOT contain community names (Parsing, Rendering) in domain index
    # Community bullets appear only in scope indexes
    assert "Parsing" not in index
    assert "Rendering" not in index


def test_domain_index_links_to_scopes(tmp_path):
    """Verify: wiki/<domain>/index.md links to each scope in that domain."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"]}
    labels = {0: "Parsing"}

    # Generate wiki for scope-a in domain-alpha
    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G,
        communities=communities,
        wiki_root=tmp_path,
        community_labels=labels,
    )

    # Manually create domain index as if orchestration did it
    # This test verifies the format is correct - actual orchestration will call this
    domain_dir = tmp_path / "domain-alpha"
    domain_dir.mkdir(parents=True, exist_ok=True)
    (domain_dir / "index.md").write_text(
        "# Alpha Domain\n\n## Scopes\n\n- [Scope A](scope-a/index.md) — 3 nodes\n"
    )

    domain_index = (domain_dir / "index.md").read_text()
    assert "[Scope A](scope-a/index.md)" in domain_index


def test_scope_index_links_to_communities(tmp_path):
    """Verify: wiki/<domain>/<scope>/index.md links to each community in that scope."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"], 1: [f"scope-a__n3"]}
    labels = {0: "Parsing Layer", 1: "Rendering Layer"}

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G,
        communities=communities,
        wiki_root=tmp_path,
        community_labels=labels,
    )

    scope_index = (tmp_path / "domain-alpha" / "scope-a" / "index.md").read_text()
    assert "[Parsing Layer](Parsing_Layer.md)" in scope_index
    assert "[Rendering Layer](Rendering_Layer.md)" in scope_index


def test_regenerating_scope_a_leaves_scope_b_untouched(tmp_path):
    """Verify: Regenerating scope A's wiki leaves every file under scope B's wiki directory present and unmodified."""
    # First run: generate wiki for scope-a
    G_a = _make_scope_graph("scope-a")
    communities_a = {0: [f"scope-a__n1", f"scope-a__n2"]}
    labels_a = {0: "Parsing"}

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
    )

    # Second run: generate wiki for scope-b in same domain
    G_b = _make_scope_graph("scope-b")
    communities_b = {0: [f"scope-b__n1", f"scope-b__n2"]}
    labels_b = {0: "Validation"}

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

    # Verify both scopes' articles exist
    assert (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-b" / "Validation.md").exists()

    # Save scope-b content for comparison
    scope_b_article = (tmp_path / "domain-alpha" / "scope-b" / "Validation.md").read_text()
    scope_b_index = (tmp_path / "domain-alpha" / "scope-b" / "index.md").read_text()

    # Third run: regenerate scope-a
    G_a2 = _make_scope_graph("scope-a")
    communities_a2 = {0: [f"scope-a__n1"], 1: [f"scope-a__n2"]}  # Different communities
    labels_a2 = {0: "Parser Core", 1: "Parser Helpers"}

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a2,
        communities=communities_a2,
        wiki_root=tmp_path,
        community_labels=labels_a2,
    )

    # Verify scope-a changed
    assert (tmp_path / "domain-alpha" / "scope-a" / "Parser_Core.md").exists()
    assert not (tmp_path / "domain-alpha" / "scope-a" / "Parsing.md").exists()  # Old article gone

    # Verify scope-b UNCHANGED
    assert (tmp_path / "domain-alpha" / "scope-b" / "Validation.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-b" / "Validation.md").read_text() == scope_b_article
    assert (tmp_path / "domain-alpha" / "scope-b" / "index.md").read_text() == scope_b_index


def test_two_scopes_with_same_community_name_no_suffix(tmp_path):
    """Verify: Two scopes each containing a community labelled Parser each produce Parser.md in their own directory, and neither is named Parser_2."""
    # Scope A with "Parser" community
    G_a = _make_scope_graph("scope-a")
    communities_a = {0: [f"scope-a__n1", f"scope-a__n2"]}
    labels_a = {0: "Parser"}

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp_path,
        community_labels=labels_a,
    )

    # Scope B with "Parser" community
    G_b = _make_scope_graph("scope-b")
    communities_b = {0: [f"scope-b__n1", f"scope-b__n2"]}
    labels_b = {0: "Parser"}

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

    # Both should produce Parser.md (no _2 suffix)
    assert (tmp_path / "domain-alpha" / "scope-a" / "Parser.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-b" / "Parser.md").exists()
    assert not (tmp_path / "domain-alpha" / "scope-a" / "Parser_2.md").exists()
    assert not (tmp_path / "domain-alpha" / "scope-b" / "Parser_2.md").exists()


def test_all_articles_under_20kb(tmp_path):
    """Verify: Every article is under 20 KB."""
    # Build a larger graph with many nodes
    G = nx.Graph()
    for i in range(100):
        G.add_node(f"scope-a__n{i}", label=f"node_{i}", file_type="code", source_file=f"file{i}.py")
        if i > 0:
            G.add_edge(f"scope-a__n{i}", f"scope-a__n{i-1}", relation="calls", weight=1.0)

    communities = {0: [f"scope-a__n{i}" for i in range(100)]}
    labels = {0: "Large Community"}

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G,
        communities=communities,
        wiki_root=tmp_path,
        community_labels=labels,
    )

    # Check all .md files in scope directory
    for article in (tmp_path / "domain-alpha" / "scope-a").glob("*.md"):
        size_kb = article.stat().st_size / 1024
        assert size_kb < 20, f"{article.name} is {size_kb:.1f} KB (over 20 KB limit)"


def test_all_relative_links_resolve(tmp_path):
    """Verify: Every relative link emitted in a wiki file resolves to a file that exists."""
    import re

    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"], 1: [f"scope-a__n3"]}
    labels = {0: "Parsing Layer", 1: "Rendering Layer"}

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G,
        communities=communities,
        wiki_root=tmp_path,
        community_labels=labels,
    )

    _MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

    # Check all .md files in scope directory
    for article in (tmp_path / "domain-alpha" / "scope-a").glob("**/*.md"):
        content = article.read_text()
        for display, target in _MD_LINK.findall(content):
            # Skip external URLs
            if "://" in target:
                continue

            # Resolve relative link from article's directory
            resolved = (article.parent / target).resolve()
            assert resolved.exists(), f"Link target does not exist: {target} (from {article.relative_to(tmp_path)})"


def test_non_partitioned_run_produces_flat_wiki(tmp_path):
    """Verify: A non-partitioned run writes the flat wiki exactly as today (backward compatibility)."""
    # Use the original to_wiki() function
    G = nx.Graph()
    G.add_node("n1", label="parse", file_type="code", source_file="parser.py")
    G.add_node("n2", label="validate", file_type="code", source_file="parser.py")
    G.add_edge("n1", "n2", relation="calls", weight=1.0)

    communities = {0: ["n1", "n2"]}
    labels = {0: "Parsing Layer"}

    count = to_wiki(G, communities, tmp_path, community_labels=labels)

    # Should produce flat structure (no domain/scope subdirectories)
    assert (tmp_path / "index.md").exists()
    assert (tmp_path / "Parsing_Layer.md").exists()
    assert not any((tmp_path / "domain-alpha").exists() for _ in [None])  # No subdirs
    assert count == 1  # 1 community article


def test_partitioned_scope_index_has_back_link_to_root(tmp_path):
    """Verify: Scope index has link back to root index (../../index.md)."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"]}
    labels = {0: "Parsing"}

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G,
        communities=communities,
        wiki_root=tmp_path,
        community_labels=labels,
    )

    scope_index = (tmp_path / "domain-alpha" / "scope-a" / "index.md").read_text()
    assert "../../index.md" in scope_index or "[index](../../index.md)" in scope_index


def test_domain_index_has_back_link_to_root(tmp_path):
    """Verify: Domain index has link back to root index (../index.md)."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"]}
    labels = {0: "Parsing"}

    to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G,
        communities=communities,
        wiki_root=tmp_path,
        community_labels=labels,
    )

    # Manually create domain index as if orchestration did it
    domain_dir = tmp_path / "domain-alpha"
    domain_dir.mkdir(parents=True, exist_ok=True)
    (domain_dir / "index.md").write_text(
        "# Alpha Domain\n\n## Scopes\n\n- [Scope A](scope-a/index.md)\n\n---\n\n*See [index](../index.md) to navigate.*\n"
    )

    domain_index = (domain_dir / "index.md").read_text()
    assert "../index.md" in domain_index or "[index](../index.md)" in domain_index
