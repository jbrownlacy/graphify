"""Tests for partitioned Obsidian vault generation - Slice 3.3

Verifies that the Obsidian vault's folder structure mirrors the wiki tree, and that
wikilinks resolve correctly with the hierarchical structure.
"""
from __future__ import annotations

import networkx as nx
from pathlib import Path

from graphify.export import to_partitioned_obsidian, to_obsidian


def _make_scope_graph(prefix: str) -> nx.Graph:
    """Build a small graph for one scope with qualified node IDs."""
    G = nx.Graph()
    G.add_node(f"{prefix}__n1", label="parse", file_type="code", source_file="parser.py")
    G.add_node(f"{prefix}__n2", label="validate", file_type="code", source_file="parser.py")
    G.add_node(f"{prefix}__n3", label="render", file_type="code", source_file="renderer.py")
    G.add_edge(f"{prefix}__n1", f"{prefix}__n2", relation="calls", weight=1.0)
    G.add_edge(f"{prefix}__n1", f"{prefix}__n3", relation="references", weight=1.0)
    return G


def test_every_wiki_article_has_corresponding_vault_note(tmp_path):
    """Verify: Every wiki article has a corresponding vault note at the mirrored path."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"], 1: [f"scope-a__n3"]}
    labels = {0: "Parsing", 1: "Rendering"}

    # Export to vault with hierarchical structure
    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G,
        communities=communities,
        vault_root=tmp_path,
        community_labels=labels,
    )

    # Verify vault mirrors the wiki hierarchy
    # Wiki structure: wiki/domain-alpha/scope-a/Parsing.md
    # Vault structure: vault/domain-alpha/scope-a/Parsing.md (should match)

    # Community notes should exist
    assert (tmp_path / "domain-alpha" / "scope-a" / "_COMMUNITY_Parsing.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-a" / "_COMMUNITY_Rendering.md").exists()

    # Node notes should exist
    assert (tmp_path / "domain-alpha" / "scope-a" / "parse.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-a" / "validate.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-a" / "render.md").exists()


def test_wikilinks_resolve_inside_vault(tmp_path):
    """Verify: Wiki links resolve inside the vault — the existing dangling-member and filename-cap guarantees still hold."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"], 1: [f"scope-a__n3"]}
    labels = {0: "Parsing", 1: "Rendering"}

    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G,
        communities=communities,
        vault_root=tmp_path,
        community_labels=labels,
    )

    # Read parse note and verify wikilinks point to existing files
    parse_note = (tmp_path / "domain-alpha" / "scope-a" / "parse.md").read_text()

    # parse -> validate link
    assert "[[validate]]" in parse_note
    assert (tmp_path / "domain-alpha" / "scope-a" / "validate.md").exists()

    # parse -> render link
    assert "[[render]]" in parse_note
    assert (tmp_path / "domain-alpha" / "scope-a" / "render.md").exists()

    # Community note should link to node notes
    parsing_community = (tmp_path / "domain-alpha" / "scope-a" / "_COMMUNITY_Parsing.md").read_text()
    assert "[[parse]]" in parsing_community
    assert "[[validate]]" in parsing_community


def test_vault_note_filenames_within_cap(tmp_path):
    """Verify: Vault note filenames stay within the existing filename cap on Windows."""
    # Create a node with a very long label
    G = nx.Graph()
    long_label = "a" * 300  # Exceeds typical 255 byte limit
    G.add_node("scope-a__long", label=long_label, file_type="code", source_file="long.py")
    communities = {0: ["scope-a__long"]}

    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G,
        communities=communities,
        vault_root=tmp_path,
    )

    # Find the note file (should be capped and hashed)
    scope_dir = tmp_path / "domain-alpha" / "scope-a"
    note_files = list(scope_dir.glob("*.md"))
    # Filter out community notes
    node_notes = [f for f in note_files if not f.name.startswith("_COMMUNITY_")]

    assert len(node_notes) == 1
    note_file = node_notes[0]

    # Filename (without .md) should be within budget
    # stem_filename_budget typically returns ~200 chars on Windows
    assert len(note_file.stem.encode("utf-8")) <= 205  # 200 + 5 byte reserve


def test_non_partitioned_run_produces_flat_vault(tmp_path):
    """Verify: A non-partitioned run produces the flat vault exactly as today."""
    G = nx.Graph()
    G.add_node("n1", label="parse", file_type="code", source_file="parser.py")
    G.add_node("n2", label="validate", file_type="code", source_file="parser.py")
    G.add_edge("n1", "n2", relation="calls", weight=1.0)
    communities = {0: ["n1", "n2"]}
    labels = {0: "Parsing"}

    # Call the non-partitioned function
    to_obsidian(
        G=G,
        communities=communities,
        output_dir=str(tmp_path),
        community_labels=labels,
    )

    # Verify flat structure (no domain/scope subdirectories)
    assert (tmp_path / "parse.md").exists()
    assert (tmp_path / "validate.md").exists()
    assert (tmp_path / "_COMMUNITY_Parsing.md").exists()

    # Verify NO subdirectories created
    subdirs = [d for d in tmp_path.iterdir() if d.is_dir() and not d.name.startswith(".")]
    assert len(subdirs) == 1  # Only .obsidian dir
    assert subdirs[0].name == ".obsidian"


def test_partitioned_vault_has_scope_and_domain_tags(tmp_path):
    """Verify: Partitioned vault notes include scope and domain tags."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"]}

    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G,
        communities=communities,
        vault_root=tmp_path,
    )

    parse_note = (tmp_path / "domain-alpha" / "scope-a" / "parse.md").read_text()

    # Verify scope and domain appear in frontmatter
    assert 'scope: "scope-a"' in parse_note
    assert 'domain: "domain-alpha"' in parse_note

    # Verify scope and domain tags in body
    assert "#scope/scope-a" in parse_note
    assert "#domain/domain-alpha" in parse_note


def test_partitioned_vault_manifest_per_scope(tmp_path):
    """Verify: Each scope maintains its own manifest file."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1"]}

    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G,
        communities=communities,
        vault_root=tmp_path,
    )

    # Verify scope-level manifest exists
    manifest_path = tmp_path / "domain-alpha" / "scope-a" / ".graphify_obsidian_manifest.json"
    assert manifest_path.exists()

    # Verify manifest contains the files for this scope
    import json
    manifest = json.loads(manifest_path.read_text())
    assert "files" in manifest
    files = manifest["files"]
    assert "parse.md" in files
    assert any("_COMMUNITY_" in f for f in files)


def test_regenerating_scope_a_leaves_scope_b_vault_untouched(tmp_path):
    """Verify: Regenerating scope A's vault leaves every file under scope B's vault directory present and unmodified."""
    # First run: generate vault for scope-a
    G_a = _make_scope_graph("scope-a")
    communities_a = {0: [f"scope-a__n1", f"scope-a__n2"]}
    labels_a = {0: "Parsing"}

    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G_a,
        communities=communities_a,
        vault_root=tmp_path,
        community_labels=labels_a,
    )

    # Second run: generate vault for scope-b in same domain
    G_b = _make_scope_graph("scope-b")
    communities_b = {0: [f"scope-b__n1", f"scope-b__n2"]}
    labels_b = {0: "Validation"}

    to_partitioned_obsidian(
        scope_slug="scope-b",
        domain_slug="domain-alpha",
        G=G_b,
        communities=communities_b,
        vault_root=tmp_path,
        community_labels=labels_b,
    )

    # Verify both scopes' notes exist
    assert (tmp_path / "domain-alpha" / "scope-a" / "parse.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-b" / "parse.md").exists()

    # Save scope-b content for comparison
    scope_b_parse = (tmp_path / "domain-alpha" / "scope-b" / "parse.md").read_text()
    scope_b_community = (tmp_path / "domain-alpha" / "scope-b" / "_COMMUNITY_Validation.md").read_text()

    # Third run: regenerate scope-a with different communities
    G_a2 = _make_scope_graph("scope-a")
    communities_a2 = {0: [f"scope-a__n1"], 1: [f"scope-a__n2"]}  # Different communities
    labels_a2 = {0: "Parser Core", 1: "Parser Helpers"}

    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G_a2,
        communities=communities_a2,
        vault_root=tmp_path,
        community_labels=labels_a2,
    )

    # Verify scope-a changed
    assert (tmp_path / "domain-alpha" / "scope-a" / "_COMMUNITY_Parser_Core.md").exists()
    assert not (tmp_path / "domain-alpha" / "scope-a" / "_COMMUNITY_Parsing.md").exists()  # Old note gone

    # Verify scope-b UNCHANGED
    assert (tmp_path / "domain-alpha" / "scope-b" / "parse.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-b" / "parse.md").read_text() == scope_b_parse
    assert (tmp_path / "domain-alpha" / "scope-b" / "_COMMUNITY_Validation.md").read_text() == scope_b_community


def test_community_links_within_scope_resolve(tmp_path):
    """Verify: Community notes link to member nodes correctly within the scope directory."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"], 1: [f"scope-a__n3"]}
    labels = {0: "Parsing", 1: "Rendering"}

    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G,
        communities=communities,
        vault_root=tmp_path,
        community_labels=labels,
    )

    parsing_community = (tmp_path / "domain-alpha" / "scope-a" / "_COMMUNITY_Parsing.md").read_text()

    # Verify community note links to its members
    assert "[[parse]]" in parsing_community
    assert "[[validate]]" in parsing_community

    # Verify linked files exist in same directory
    assert (tmp_path / "domain-alpha" / "scope-a" / "parse.md").exists()
    assert (tmp_path / "domain-alpha" / "scope-a" / "validate.md").exists()


def test_cross_community_links_within_scope(tmp_path):
    """Verify: Cross-community links work within the same scope."""
    G = _make_scope_graph("scope-a")
    communities = {0: [f"scope-a__n1", f"scope-a__n2"], 1: [f"scope-a__n3"]}
    labels = {0: "Parsing", 1: "Rendering"}

    # Add cross-community edge
    G.add_edge("scope-a__n2", "scope-a__n3", relation="uses", weight=1.0)

    to_partitioned_obsidian(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        G=G,
        communities=communities,
        vault_root=tmp_path,
        community_labels=labels,
    )

    # Parsing community note should link to Rendering community
    parsing_community = (tmp_path / "domain-alpha" / "scope-a" / "_COMMUNITY_Parsing.md").read_text()
    assert "[[_COMMUNITY_Rendering]]" in parsing_community

    # Verify the target exists
    assert (tmp_path / "domain-alpha" / "scope-a" / "_COMMUNITY_Rendering.md").exists()
