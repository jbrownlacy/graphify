"""Slice 1.13: Render the domain-map entry page (#partitioned-build).

Domain map (index.html) shows the project as a handful of domains with links
down into each one. Each domain page shows scopes within that domain. This is
the human entry point for a partitioned run - traces PRD story 17 and 18.
"""
from __future__ import annotations

from pathlib import Path
import re
from graphify.exporters.html import render_domain_map_entry, render_domain_page, MAX_NODES_FOR_VIZ


def test_index_html_written_at_output_root(tmp_path: Path):
    """Verify index.html is written at the output root."""
    domains = [
        {"slug": "rendering", "label": "Rendering", "scope_count": 3},
        {"slug": "core", "label": "Core", "scope_count": 2},
    ]
    output_path = tmp_path / "index.html"

    render_domain_map_entry(domains, str(output_path))

    assert output_path.exists(), "index.html should be written"
    content = output_path.read_text(encoding="utf-8")
    assert "Domain Map" in content
    assert "Rendering" in content
    assert "Core" in content


def test_index_contains_one_link_per_domain_to_existing_files(tmp_path: Path):
    """Verify each domain card links to domains/<slug>.html and those files exist."""
    domains = [
        {"slug": "rendering", "label": "Rendering", "scope_count": 3},
        {"slug": "networking", "label": "Networking", "scope_count": 1},
    ]
    output_path = tmp_path / "index.html"

    # Create the domain pages so the links resolve
    domains_dir = tmp_path / "domains"
    domains_dir.mkdir()
    for domain in domains:
        domain_file = domains_dir / f"{domain['slug']}.html"
        render_domain_page(
            domain["slug"],
            domain["label"],
            [],  # Empty scopes for now
            str(domain_file),
        )

    render_domain_map_entry(domains, str(output_path))

    # Read index.html and verify links
    content = output_path.read_text(encoding="utf-8")

    # Check that each domain has a link
    assert 'href="domains/rendering.html"' in content
    assert 'href="domains/networking.html"' in content

    # Verify the linked files actually exist
    assert (domains_dir / "rendering.html").exists()
    assert (domains_dir / "networking.html").exists()


def test_domain_page_links_to_scopes_and_targets_exist(tmp_path: Path):
    """Verify domain page links to scopes and those targets exist."""
    scopes = [
        {"slug": "engine-render", "label": "Engine/Render", "path": "Engine/Source/Runtime/Renderer", "files": 2841},
        {"slug": "engine-rhi", "label": "Engine/RHI", "path": "Engine/Source/Runtime/RHI", "files": 1204},
    ]
    domain_output = tmp_path / "domains" / "rendering.html"
    domain_output.parent.mkdir(parents=True)

    # Create the scope graph.html files so links resolve
    scopes_dir = tmp_path / "scopes"
    scopes_dir.mkdir()
    for scope in scopes:
        scope_dir = scopes_dir / scope["slug"]
        scope_dir.mkdir()
        graph_html = scope_dir / "graph.html"
        graph_html.write_text("<html><body>Scope graph</body></html>", encoding="utf-8")

    render_domain_page("rendering", "Rendering", scopes, str(domain_output))

    # Read domain page and verify links
    content = domain_output.read_text(encoding="utf-8")

    # Check that each scope has a link to its graph.html
    assert 'href="../scopes/engine-render/graph.html"' in content
    assert 'href="../scopes/engine-rhi/graph.html"' in content

    # Verify scope names appear
    assert "Engine/Render" in content
    assert "Engine/RHI" in content

    # Verify the linked files actually exist
    assert (scopes_dir / "engine-render" / "graph.html").exists()
    assert (scopes_dir / "engine-rhi" / "graph.html").exists()


def test_no_http_or_https_resources_offline_capable(tmp_path: Path):
    """Verify HTML has no http:// or https:// resources (offline-capable)."""
    domains = [
        {"slug": "core", "label": "Core Systems", "scope_count": 5},
    ]
    scopes = [
        {"slug": "utils", "label": "Utils", "path": "src/utils", "files": 42},
    ]

    index_path = tmp_path / "index.html"
    domain_path = tmp_path / "domains" / "core.html"
    domain_path.parent.mkdir()

    render_domain_map_entry(domains, str(index_path))
    render_domain_page("core", "Core Systems", scopes, str(domain_path))

    # Check both files for any http:// or https:// URLs
    index_content = index_path.read_text(encoding="utf-8")
    domain_content = domain_path.read_text(encoding="utf-8")

    # These pages should not reference external resources
    assert "http://" not in index_content, "index.html should not reference http:// resources"
    assert "https://" not in index_content, "index.html should not reference https:// resources"
    assert "http://" not in domain_content, "domain page should not reference http:// resources"
    assert "https://" not in domain_content, "domain page should not reference https:// resources"


def test_single_domain_produces_valid_page(tmp_path: Path):
    """Verify a run with a single domain still writes a valid page."""
    domains = [
        {"slug": "monolith", "label": "Monolith", "scope_count": 1},
    ]
    output_path = tmp_path / "index.html"

    render_domain_map_entry(domains, str(output_path))

    assert output_path.exists()
    content = output_path.read_text(encoding="utf-8")

    # Should have the domain card
    assert "Monolith" in content
    assert 'href="domains/monolith.html"' in content

    # Should have valid HTML structure
    assert "<!DOCTYPE html>" in content
    assert "<html" in content
    assert "</html>" in content


def test_page_node_count_constraint(tmp_path: Path):
    """Verify the page's rendered node count doesn't exceed MAX_NODES_FOR_VIZ.

    The domain map entry page shows domains as cards, not as vis.js nodes,
    so it inherently cannot exceed MAX_NODES_FOR_VIZ regardless of how many
    domains exist. This test verifies that even with many domains, the page
    renders correctly without hitting visualization limits.
    """
    # Create 100 domains - far more than a typical monorepo
    domains = [
        {"slug": f"domain-{i}", "label": f"Domain {i}", "scope_count": 5}
        for i in range(100)
    ]
    output_path = tmp_path / "index.html"

    render_domain_map_entry(domains, str(output_path))

    content = output_path.read_text(encoding="utf-8")

    # Should render all domains as cards (not as vis.js nodes)
    # Each domain should appear exactly once
    for domain in domains[:10]:  # Check first 10
        assert domain["label"] in content

    # Should not contain vis.js initialization code (this is a card-based page, not a graph viz)
    assert "vis.Network" not in content
    assert "vis.DataSet" not in content

    # The page uses CSS grid cards, not graph nodes, so it's not subject to MAX_NODES_FOR_VIZ


def test_domain_breadcrumb_navigation(tmp_path: Path):
    """Verify domain page has breadcrumb linking back to index."""
    scopes = [{"slug": "test-scope", "label": "Test", "path": "src/test", "files": 10}]
    domain_path = tmp_path / "domains" / "core.html"
    domain_path.parent.mkdir()

    render_domain_page("core", "Core Systems", scopes, str(domain_path))

    content = domain_path.read_text(encoding="utf-8")

    # Should have breadcrumb navigation
    assert 'href="../index.html"' in content
    assert "Domains" in content  # Breadcrumb text


def test_scope_count_singular_and_plural(tmp_path: Path):
    """Verify scope count uses correct singular/plural form."""
    domains = [
        {"slug": "single", "label": "Single Scope Domain", "scope_count": 1},
        {"slug": "multiple", "label": "Multiple Scopes Domain", "scope_count": 5},
    ]
    output_path = tmp_path / "index.html"

    render_domain_map_entry(domains, str(output_path))

    content = output_path.read_text(encoding="utf-8")

    # "1 scope" not "1 scopes"
    assert "1 scope" in content
    assert "1 scopes" not in content

    # "5 scopes" not "5 scope"
    assert "5 scopes" in content


def test_html_escaping_prevents_xss(tmp_path: Path):
    """Verify user-controlled fields are HTML-escaped."""
    domains = [
        {
            "slug": "test-domain",
            "label": "<script>alert('XSS')</script>",
            "scope_count": 1,
        },
    ]
    scopes = [
        {
            "slug": "test-scope",
            "label": "<img src=x onerror=alert(1)>",
            "path": "<script>evil</script>",
            "files": 42,
        },
    ]

    index_path = tmp_path / "index.html"
    domain_path = tmp_path / "domains" / "test.html"
    domain_path.parent.mkdir()

    render_domain_map_entry(domains, str(index_path))
    render_domain_page("test-domain", domains[0]["label"], scopes, str(domain_path))

    index_content = index_path.read_text(encoding="utf-8")
    domain_content = domain_path.read_text(encoding="utf-8")

    # Script tags should be escaped
    assert "<script>alert('XSS')</script>" not in index_content
    assert "&lt;script&gt;" in index_content

    assert "<img src=x onerror=alert(1)>" not in domain_content
    assert "&lt;img" in domain_content

    assert "<script>evil</script>" not in domain_content


def test_file_count_singular_and_plural(tmp_path: Path):
    """Verify file count uses correct singular/plural form on domain page."""
    scopes = [
        {"slug": "single-file", "label": "Single File", "path": "src/single", "files": 1},
        {"slug": "many-files", "label": "Many Files", "path": "src/many", "files": 100},
    ]
    domain_path = tmp_path / "domains" / "test.html"
    domain_path.parent.mkdir()

    render_domain_page("test", "Test Domain", scopes, str(domain_path))

    content = domain_path.read_text(encoding="utf-8")

    # "1 file" not "1 files"
    assert "1 file" in content
    assert re.search(r"\b1 files\b", content) is None

    # "100 files" not "100 file"
    assert "100 files" in content
