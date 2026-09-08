"""Test search integration in HTML pages (Slice 3.5).

Verifies that:
1. index.html, domain pages, and scope pages all reference the search index
2. Every target page named in the index exists on disk
3. Pages reference no external resources (offline-capable)
4. Pages with empty index still render
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import shutil
import networkx as nx

from graphify.exporters.html import (
    render_domain_map_entry,
    render_domain_page,
    render_scope_page,
)
from graphify.search_index import build_search_index


def test_index_html_references_search_index(tmp_path: Path) -> None:
    """Verify index.html references search-index.json."""
    # Create a simple domain map entry page
    domains = [
        {"slug": "core", "label": "Core", "scope_count": 2},
        {"slug": "ui", "label": "UI", "scope_count": 1},
    ]

    output_path = tmp_path / "index.html"
    render_domain_map_entry(domains, str(output_path))

    # Read the generated HTML
    content = output_path.read_text(encoding="utf-8")

    # Verify search-index.json is referenced
    assert "search-index.json" in content, "index.html must reference search-index.json"

    # Verify search box HTML is present
    assert "search-box" in content or "search-container" in content, (
        "index.html must contain search control"
    )


def test_domain_page_references_search_index(tmp_path: Path) -> None:
    """Verify domain pages reference search-index.json."""
    scopes = [
        {"slug": "game", "label": "Game", "path": "Source/Game", "files": 120},
        {"slug": "editor", "label": "Editor", "path": "Source/Editor", "files": 85},
    ]

    output_path = tmp_path / "core.html"
    render_domain_page("core", "Core Domain", scopes, str(output_path))

    # Read the generated HTML
    content = output_path.read_text(encoding="utf-8")

    # Verify search-index.json is referenced (with relative path from domains/)
    assert "../search-index.json" in content, (
        "domain page must reference ../search-index.json"
    )

    # Verify search box HTML is present
    assert "search-box" in content or "search-container" in content, (
        "domain page must contain search control"
    )


def test_scope_page_references_search_index(tmp_path: Path) -> None:
    """Verify scope pages reference search-index.json."""
    # Build a minimal scope graph
    G = nx.Graph()
    G.add_node("game__Player", label="Player", source_file="Source/Game/Player.cpp")
    G.add_node("game__World", label="World", source_file="Source/Game/World.cpp")
    G.add_edge("game__Player", "game__World", relation="calls")

    communities = {1: ["game__Player", "game__World"]}
    community_labels = {1: "Game Core"}

    scope_card = {
        "slug": "game",
        "label": "Game",
        "domain": "core",
        "path": "Source/Game",
        "counts": {"nodes": 2, "edges": 1},
        "cross_scope": {},
    }

    output_path = tmp_path / "graph.html"
    render_scope_page(
        "game",
        G,
        scope_card,
        communities,
        str(output_path),
        community_labels=community_labels,
    )

    # Read the generated HTML
    content = output_path.read_text(encoding="utf-8")

    # Verify search-index.json is referenced (with relative path from scopes/slug/)
    assert "../../search-index.json" in content, (
        "scope page must reference ../../search-index.json"
    )

    # Scope page already has a search box in the sidebar, verify it's still present
    assert "search" in content.lower(), "scope page must contain search functionality"


def test_all_target_pages_exist(tmp_path: Path) -> None:
    """Verify every target page named in the search index exists on disk."""
    # Create a realistic directory structure
    graphify_out = tmp_path / "graphify-out"
    graphify_out.mkdir()

    scopes_dir = graphify_out / "scopes"
    scopes_dir.mkdir()

    # Create scope directories
    game_scope = scopes_dir / "game"
    game_scope.mkdir()
    editor_scope = scopes_dir / "editor"
    editor_scope.mkdir()

    # Create index pages for each scope
    (game_scope / "index.html").write_text("<html>Game Scope</html>")
    (editor_scope / "index.html").write_text("<html>Editor Scope</html>")

    # Build search index
    cards = [
        {
            "slug": "game",
            "label": "Game",
            "domain": "core",
            "exports": ["Player", "World"],
            "god_nodes": [{"id": "game__GameMode", "label": "GameMode", "degree": 10}],
        },
        {
            "slug": "editor",
            "label": "Editor",
            "domain": "tools",
            "exports": ["EditorEngine"],
            "god_nodes": [],
        },
    ]

    communities = {
        "game": [{"cid": 1, "label": "Game Core", "node_count": 50}],
        "editor": [{"cid": 1, "label": "Editor Core", "node_count": 30}],
    }

    index = build_search_index(cards, scope_communities=communities)

    # Write search index
    search_index_path = graphify_out / "search-index.json"
    search_index_path.write_text(json.dumps(index), encoding="utf-8")

    # Verify every target page exists
    for record in index["records"]:
        target_page = record["target_page"]
        full_path = graphify_out / target_page

        assert full_path.exists(), (
            f"Target page {target_page} does not exist on disk"
        )


def test_pages_offline_capable(tmp_path: Path) -> None:
    """Verify pages reference no external resources (http:// or https://)."""
    # Generate all three page types
    domains = [{"slug": "core", "label": "Core", "scope_count": 1}]
    index_path = tmp_path / "index.html"
    render_domain_map_entry(domains, str(index_path))

    scopes = [{"slug": "game", "label": "Game", "path": "Source/Game", "files": 100}]
    domain_path = tmp_path / "core.html"
    render_domain_page("core", "Core Domain", scopes, str(domain_path))

    G = nx.Graph()
    G.add_node("game__Player", label="Player", source_file="Source/Game/Player.cpp")
    communities = {1: ["game__Player"]}
    scope_card = {
        "slug": "game",
        "label": "Game",
        "domain": "core",
        "path": "Source/Game",
        "counts": {"nodes": 1, "edges": 0},
        "cross_scope": {},
    }
    scope_path = tmp_path / "graph.html"
    render_scope_page("game", G, scope_card, communities, str(scope_path), {1: "Core"})

    # Check all three pages for external resource references
    for page_path in [index_path, domain_path, scope_path]:
        content = page_path.read_text(encoding="utf-8")

        # Check for http:// or https:// (except in comments or data attributes)
        # Allow http in comments but not in src=, href=, or script fetches
        lines_with_http = []
        for line in content.split("\n"):
            # Skip comment lines
            if "<!--" in line or "-->" in line:
                continue
            # Check for external resource references
            if 'src="http' in line or "src='http" in line:
                lines_with_http.append(line)
            if 'href="http' in line or "href='http" in line:
                lines_with_http.append(line)
            if "fetch('http" in line or 'fetch("http' in line:
                lines_with_http.append(line)

        assert not lines_with_http, (
            f"Page {page_path.name} contains external resource references: "
            f"{lines_with_http[:3]}"
        )


def test_empty_index_renders_pages(tmp_path: Path) -> None:
    """Verify pages render correctly when search index is empty or missing."""
    # Generate pages without creating search-index.json
    domains = [{"slug": "empty", "label": "Empty Domain", "scope_count": 0}]
    index_path = tmp_path / "index.html"
    render_domain_map_entry(domains, str(index_path))

    # Verify the page was generated successfully
    assert index_path.exists(), "index.html should be generated"
    content = index_path.read_text(encoding="utf-8")

    # Verify basic structure is present
    assert "<html" in content, "Generated HTML should have html tag"
    assert "</html>" in content, "Generated HTML should be complete"
    assert "search" in content.lower(), "Search control should be present"

    # Verify it references search-index.json even if it doesn't exist yet
    assert "search-index.json" in content, (
        "Page should reference search-index.json even if empty"
    )


def test_search_functionality_gracefully_handles_missing_index(tmp_path: Path) -> None:
    """Verify search JavaScript handles missing index gracefully."""
    domains = [{"slug": "test", "label": "Test", "scope_count": 1}]
    output_path = tmp_path / "index.html"
    render_domain_map_entry(domains, str(output_path))

    content = output_path.read_text(encoding="utf-8")

    # Verify the JavaScript handles fetch errors gracefully
    # Should have error handling in the fetch chain
    assert ".catch" in content or "catch(" in content, (
        "Search JavaScript should handle missing index gracefully with .catch()"
    )


def test_search_results_link_to_correct_pages(tmp_path: Path) -> None:
    """Verify search result click handlers navigate to correct target pages."""
    domains = [{"slug": "core", "label": "Core", "scope_count": 2}]
    output_path = tmp_path / "index.html"
    render_domain_map_entry(domains, str(output_path))

    content = output_path.read_text(encoding="utf-8")

    # Verify search results use target_page from records
    assert "target_page" in content or "r.target_page" in content, (
        "Search JavaScript should use record.target_page for navigation"
    )

    # Verify navigation is handled (window.location.href)
    assert "window.location" in content or "location.href" in content, (
        "Search results should navigate using window.location"
    )


def test_domain_page_search_has_correct_relative_path(tmp_path: Path) -> None:
    """Verify domain page search references ../search-index.json."""
    scopes = [{"slug": "game", "label": "Game", "path": "Source/Game", "files": 50}]
    output_path = tmp_path / "domains" / "core.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    render_domain_page("core", "Core", scopes, str(output_path))

    content = output_path.read_text(encoding="utf-8")

    # Verify correct relative path from domains/ to root
    assert "../search-index.json" in content, (
        "Domain page should reference ../search-index.json"
    )


def test_scope_page_search_has_correct_relative_path(tmp_path: Path) -> None:
    """Verify scope page search references ../../search-index.json."""
    G = nx.Graph()
    G.add_node("test__node", label="Node", source_file="test.cpp")
    communities = {1: ["test__node"]}
    scope_card = {
        "slug": "test",
        "label": "Test",
        "domain": "core",
        "path": "test",
        "counts": {"nodes": 1, "edges": 0},
        "cross_scope": {},
    }

    output_path = tmp_path / "scopes" / "test" / "graph.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    render_scope_page("test", G, scope_card, communities, str(output_path))

    content = output_path.read_text(encoding="utf-8")

    # Verify correct relative path from scopes/slug/ to root
    assert "../../search-index.json" in content, (
        "Scope page should reference ../../search-index.json"
    )


def test_search_box_styling_present(tmp_path: Path) -> None:
    """Verify search control includes proper styling."""
    domains = [{"slug": "test", "label": "Test", "scope_count": 1}]
    output_path = tmp_path / "index.html"
    render_domain_map_entry(domains, str(output_path))

    content = output_path.read_text(encoding="utf-8")

    # Verify CSS styles are present
    assert "<style>" in content, "Page should include styles"
    assert "#search-box" in content or "#search" in content, (
        "Search box should have CSS styling"
    )
    assert "#search-results" in content, "Search results should have CSS styling"
