"""Test redirect pages for renamed scopes.

Slice 3.11: Serve stale links from a scope's previous slugs

Ensures that links to renamed scopes continue to work by creating
redirect HTML files at old slug locations.
"""
from __future__ import annotations
from pathlib import Path
import pytest


def test_renamed_scope_creates_redirect_at_old_path(tmp_path: Path) -> None:
    """After a rename, a file at the old scope path exists and points at the new one."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "new-scope-name",
        "label": "New Scope Name",
        "previous_slugs": ["old-scope-name"],
    }

    write_redirect_pages(scope_entry, tmp_path)

    # Redirect file should exist at old location
    old_redirect = tmp_path / "scopes" / "old-scope-name" / "graph.html"
    assert old_redirect.exists(), "Redirect file should exist at old slug path"

    # Read and verify content
    content = old_redirect.read_text(encoding="utf-8")

    # Should contain meta refresh tag pointing to new location
    assert 'meta http-equiv="refresh"' in content
    assert '../../scopes/new-scope-name/graph.html' in content

    # Should contain JavaScript redirect as backup
    assert 'window.location.href' in content


def test_redirect_content_names_both_slugs(tmp_path: Path) -> None:
    """Its content names both the old and the new slug so a reader understands what happened."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "renderer-v2",
        "label": "Renderer",
        "previous_slugs": ["renderer"],
    }

    write_redirect_pages(scope_entry, tmp_path)

    old_redirect = tmp_path / "scopes" / "renderer" / "graph.html"
    content = old_redirect.read_text(encoding="utf-8")

    # Should mention both old and new slugs
    assert "renderer" in content.lower()  # old slug
    assert "renderer-v2" in content.lower()  # new slug

    # Should have explanatory text
    assert "renamed" in content.lower() or "moved" in content.lower()


def test_no_rename_produces_no_redirect_file(tmp_path: Path) -> None:
    """A scope that was never renamed produces no such file."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "my-scope",
        "label": "My Scope",
        # No previous_slugs field at all
    }

    write_redirect_pages(scope_entry, tmp_path)

    # No redirect files should be created
    scopes_dir = tmp_path / "scopes"
    if scopes_dir.exists():
        # If scopes dir exists, it should be empty or not contain my-scope
        my_scope_dir = scopes_dir / "my-scope"
        assert not my_scope_dir.exists(), "Should not create redirect for scope that was never renamed"


def test_scope_renamed_twice_resolves_from_both_previous_slugs(tmp_path: Path) -> None:
    """A scope renamed twice resolves from both previous slugs."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "final-name",
        "label": "Final Name",
        "previous_slugs": ["first-name", "second-name"],
    }

    write_redirect_pages(scope_entry, tmp_path)

    # Both old slugs should have redirect files
    first_redirect = tmp_path / "scopes" / "first-name" / "graph.html"
    second_redirect = tmp_path / "scopes" / "second-name" / "graph.html"

    assert first_redirect.exists(), "Should create redirect from first slug"
    assert second_redirect.exists(), "Should create redirect from second slug"

    # Both should point to the current slug
    first_content = first_redirect.read_text(encoding="utf-8")
    second_content = second_redirect.read_text(encoding="utf-8")

    assert "../../scopes/final-name/graph.html" in first_content
    assert "../../scopes/final-name/graph.html" in second_content

    # Each should mention its own old slug
    assert "first-name" in first_content
    assert "second-name" in second_content


def test_redirect_url_is_relative_and_correct(tmp_path: Path) -> None:
    """Redirect uses relative path that works when files are opened locally."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "new-location",
        "label": "Test Scope",
        "previous_slugs": ["old-location"],
    }

    write_redirect_pages(scope_entry, tmp_path)

    old_redirect = tmp_path / "scopes" / "old-location" / "graph.html"
    content = old_redirect.read_text(encoding="utf-8")

    # Should use relative path ../../scopes/<new>/graph.html
    # From scopes/old-location/graph.html to scopes/new-location/graph.html
    assert '../../scopes/new-location/graph.html' in content

    # Should NOT use absolute paths or http:// URLs
    assert 'http://' not in content
    assert 'https://' not in content
    assert not content.count('/scopes/new-location/graph.html') > content.count('../../scopes/new-location/graph.html')


def test_redirect_is_valid_html(tmp_path: Path) -> None:
    """Redirect file is valid standalone HTML that can be opened directly."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "current",
        "label": "Current Scope",
        "previous_slugs": ["previous"],
    }

    write_redirect_pages(scope_entry, tmp_path)

    redirect_file = tmp_path / "scopes" / "previous" / "graph.html"
    content = redirect_file.read_text(encoding="utf-8")

    # Should be valid HTML5
    assert '<!DOCTYPE html>' in content
    assert '<html' in content
    assert '<head>' in content
    assert '<body>' in content
    assert '</html>' in content

    # Should have proper charset
    assert 'charset="utf-8"' in content or "charset='utf-8'" in content


def test_empty_previous_slugs_list_produces_no_files(tmp_path: Path) -> None:
    """A scope with an empty previous_slugs list produces no redirect files."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "my-scope",
        "label": "My Scope",
        "previous_slugs": [],  # Explicitly empty
    }

    write_redirect_pages(scope_entry, tmp_path)

    # No redirect files should be created
    scopes_dir = tmp_path / "scopes"
    if scopes_dir.exists():
        assert len(list(scopes_dir.iterdir())) == 0, "Should not create any directories for empty previous_slugs"


def test_redirect_escapes_html_in_labels(tmp_path: Path) -> None:
    """Labels with special characters are properly escaped in HTML."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "my-scope",
        "label": "Scope <with> & \"special\" chars",
        "previous_slugs": ["old-scope"],
    }

    write_redirect_pages(scope_entry, tmp_path)

    redirect_file = tmp_path / "scopes" / "old-scope" / "graph.html"
    content = redirect_file.read_text(encoding="utf-8")

    # Should not contain unescaped special chars that could break HTML
    # < should become &lt;, > should become &gt;, & should become &amp;, etc.
    assert "Scope <with>" not in content  # Raw < and > should be escaped
    assert "&lt;" in content or "&#" in content  # Should have some form of escaping


def test_redirect_creates_parent_directories(tmp_path: Path) -> None:
    """Redirect creation works even when parent directories don't exist."""
    from graphify.exporters.html import write_redirect_pages

    scope_entry = {
        "slug": "new-scope",
        "label": "New Scope",
        "previous_slugs": ["old-scope"],
    }

    # Don't create scopes/ directory in advance
    assert not (tmp_path / "scopes").exists()

    write_redirect_pages(scope_entry, tmp_path)

    # Should create all necessary parent directories
    redirect_file = tmp_path / "scopes" / "old-scope" / "graph.html"
    assert redirect_file.exists(), "Should create all parent directories as needed"
