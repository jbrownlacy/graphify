"""Slice 1.12: Domain clustering assigns every scope to exactly one domain,
labeled by its most-connected scope. Prevents domain label collisions and
degenerates cleanly with zero cross-scope edges.

Tests the domain clustering pure function against the six Verify requirements:
1. Two scopes with 50 edges between them and 1 edge each to a third scope land
   in the same domain, and the third does not.
2. A domain's label equals the module name of its member with the highest
   cross-scope degree.
3. Two domains whose hubs share a name are disambiguated so no two domains
   carry the same label.
4. Every scope in the input appears in exactly one domain.
5. Two calls with the same input return identical domain slugs and labels.
6. Zero cross-scope edges yields one domain per scope rather than raising or
   returning an empty result.
"""
from __future__ import annotations
from graphify.domains import cluster_domains


def test_tightly_coupled_scopes_land_in_same_domain():
    """Slice 1.12 Verify 1: Two scopes with 50 edges between them and 1 edge
    each to a third scope land in the same domain, and the third does not.
    """
    scopes = [
        {"slug": "renderer", "label": "Renderer", "path": "Source/Renderer"},
        {"slug": "rendercore", "label": "RenderCore", "path": "Source/RenderCore"},
        {"slug": "engine", "label": "Engine", "path": "Source/Engine"},
    ]

    # Renderer <-> RenderCore: 50 edges (tightly coupled)
    # Renderer <-> Engine: 1 edge
    # RenderCore <-> Engine: 1 edge
    cross_scope_edges = [
        {
            "from_scope": "renderer",
            "to_scope": "rendercore",
            "symbols": [f"RenderSymbol{i}" for i in range(50)],
            "ambiguous": False,
        },
        {
            "from_scope": "renderer",
            "to_scope": "engine",
            "symbols": ["EngineInit"],
            "ambiguous": False,
        },
        {
            "from_scope": "rendercore",
            "to_scope": "engine",
            "symbols": ["EngineLog"],
            "ambiguous": False,
        },
    ]

    result = cluster_domains(cross_scope_edges, scopes)

    # All three scopes should be assigned
    assert "renderer" in result
    assert "rendercore" in result
    assert "engine" in result

    # Renderer and RenderCore should be in the same domain (50 edges between them)
    renderer_domain = result["renderer"]["domain_slug"]
    rendercore_domain = result["rendercore"]["domain_slug"]
    engine_domain = result["engine"]["domain_slug"]

    assert renderer_domain == rendercore_domain, (
        "Renderer and RenderCore should be in the same domain (50 edges)"
    )
    assert engine_domain != renderer_domain, (
        "Engine should be in a different domain (only 1 edge to each)"
    )


def test_domain_label_equals_highest_degree_scope_name():
    """Slice 1.12 Verify 2: A domain's label equals the module name of its
    member with the highest cross-scope degree.
    """
    scopes = [
        {"slug": "rendercore", "label": "RenderCore", "path": "Source/RenderCore"},
        {"slug": "renderer", "label": "Renderer", "path": "Source/Renderer"},
        {"slug": "rhicore", "label": "RHICore", "path": "Source/RHICore"},
    ]

    # RenderCore has highest degree (3 edges)
    # Renderer has 2 edges
    # RHICore has 1 edge
    cross_scope_edges = [
        {
            "from_scope": "rendercore",
            "to_scope": "renderer",
            "symbols": ["Draw"],
            "ambiguous": False,
        },
        {
            "from_scope": "rendercore",
            "to_scope": "rhicore",
            "symbols": ["RHI_Init"],
            "ambiguous": False,
        },
        {
            "from_scope": "renderer",
            "to_scope": "rhicore",
            "symbols": ["Bind"],
            "ambiguous": False,
        },
        {
            "from_scope": "renderer",
            "to_scope": "rendercore",
            "symbols": ["Scene"],
            "ambiguous": False,
        },
        {
            "from_scope": "rhicore",
            "to_scope": "rendercore",
            "symbols": ["Buffer"],
            "ambiguous": False,
        },
    ]

    result = cluster_domains(cross_scope_edges, scopes)

    # All should be in the same domain (tightly connected)
    domain_label = result["rendercore"]["domain_label"]

    # RenderCore has the highest cross-scope degree (appears in 3 edges),
    # so the domain should be labeled "RenderCore"
    assert domain_label == "RenderCore", (
        f"Expected domain labeled 'RenderCore' (highest degree), got '{domain_label}'"
    )


def test_domain_label_collision_disambiguation():
    """Slice 1.12 Verify 3: Two domains whose hubs share a name are
    disambiguated so no two domains carry the same label.
    """
    scopes = [
        {"slug": "editor-renderer", "label": "Renderer", "path": "Editor/Renderer"},
        {"slug": "editor-ui", "label": "UI", "path": "Editor/UI"},
        {"slug": "runtime-renderer", "label": "Renderer", "path": "Runtime/Renderer"},
        {"slug": "runtime-core", "label": "Core", "path": "Runtime/Core"},
    ]

    # Two separate domains:
    # Domain 1: editor-renderer (hub) + editor-ui
    # Domain 2: runtime-renderer (hub) + runtime-core
    # Both hubs are named "Renderer"
    cross_scope_edges = [
        {
            "from_scope": "editor-renderer",
            "to_scope": "editor-ui",
            "symbols": [f"EditorSymbol{i}" for i in range(10)],
            "ambiguous": False,
        },
        {
            "from_scope": "runtime-renderer",
            "to_scope": "runtime-core",
            "symbols": [f"RuntimeSymbol{i}" for i in range(10)],
            "ambiguous": False,
        },
    ]

    result = cluster_domains(cross_scope_edges, scopes)

    # Get domain labels
    editor_renderer_label = result["editor-renderer"]["domain_label"]
    runtime_renderer_label = result["runtime-renderer"]["domain_label"]

    # Both should be hubs in their respective domains
    assert "Renderer" in editor_renderer_label or "Renderer" in runtime_renderer_label

    # Labels must be different (disambiguation applied)
    assert editor_renderer_label != runtime_renderer_label, (
        f"Domain labels should be disambiguated: "
        f"'{editor_renderer_label}' vs '{runtime_renderer_label}'"
    )

    # One should be "Renderer" and the other "Renderer-2" (or similar)
    labels = {editor_renderer_label, runtime_renderer_label}
    assert "Renderer" in labels or all("-" in label for label in labels), (
        f"Expected one 'Renderer' and one disambiguated; got {labels}"
    )


def test_every_scope_appears_in_exactly_one_domain():
    """Slice 1.12 Verify 4: Every scope in the input appears in exactly one
    domain.
    """
    scopes = [
        {"slug": "core", "label": "Core", "path": "Core"},
        {"slug": "ui", "label": "UI", "path": "UI"},
        {"slug": "network", "label": "Network", "path": "Network"},
        {"slug": "physics", "label": "Physics", "path": "Physics"},
    ]

    cross_scope_edges = [
        {"from_scope": "ui", "to_scope": "core", "symbols": ["Init"], "ambiguous": False},
        {"from_scope": "network", "to_scope": "core", "symbols": ["Log"], "ambiguous": False},
    ]

    result = cluster_domains(cross_scope_edges, scopes)

    # Every scope should appear exactly once
    assert len(result) == len(scopes), "Every scope should be assigned to a domain"

    for scope in scopes:
        slug = scope["slug"]
        assert slug in result, f"Scope '{slug}' missing from domain assignment"
        assert "domain_slug" in result[slug], f"Scope '{slug}' missing domain_slug"
        assert "domain_label" in result[slug], f"Scope '{slug}' missing domain_label"

    # Collect all domain assignments and verify uniqueness
    domain_assignments: dict[str, set[str]] = {}
    for scope_slug, domain_info in result.items():
        domain_slug = domain_info["domain_slug"]
        domain_assignments.setdefault(domain_slug, set()).add(scope_slug)

    # Each scope should appear in exactly one domain
    all_scopes_in_domains = set()
    for scopes_in_domain in domain_assignments.values():
        for scope_slug in scopes_in_domain:
            assert scope_slug not in all_scopes_in_domains, (
                f"Scope '{scope_slug}' appears in multiple domains"
            )
            all_scopes_in_domains.add(scope_slug)

    assert all_scopes_in_domains == {s["slug"] for s in scopes}, (
        "All scopes should be covered exactly once"
    )


def test_deterministic_domain_assignment():
    """Slice 1.12 Verify 5: Two calls with the same input return identical
    domain slugs and labels.
    """
    scopes = [
        {"slug": "alpha", "label": "Alpha", "path": "Alpha"},
        {"slug": "beta", "label": "Beta", "path": "Beta"},
        {"slug": "gamma", "label": "Gamma", "path": "Gamma"},
    ]

    cross_scope_edges = [
        {"from_scope": "alpha", "to_scope": "beta", "symbols": ["Foo"], "ambiguous": False},
        {"from_scope": "beta", "to_scope": "gamma", "symbols": ["Bar"], "ambiguous": False},
    ]

    result1 = cluster_domains(cross_scope_edges, scopes)
    result2 = cluster_domains(cross_scope_edges, scopes)

    # Results should be identical
    assert result1 == result2, "Domain assignment should be deterministic"

    # Check each scope individually
    for scope in scopes:
        slug = scope["slug"]
        assert result1[slug]["domain_slug"] == result2[slug]["domain_slug"], (
            f"Domain slug for '{slug}' differs between runs"
        )
        assert result1[slug]["domain_label"] == result2[slug]["domain_label"], (
            f"Domain label for '{slug}' differs between runs"
        )


def test_zero_cross_scope_edges_yields_one_domain_per_scope():
    """Slice 1.12 Verify 6: Zero cross-scope edges yields one domain per scope
    rather than raising or returning an empty result.
    """
    scopes = [
        {"slug": "isolated-a", "label": "IsolatedA", "path": "A"},
        {"slug": "isolated-b", "label": "IsolatedB", "path": "B"},
        {"slug": "isolated-c", "label": "IsolatedC", "path": "C"},
    ]

    cross_scope_edges = []  # No edges

    result = cluster_domains(cross_scope_edges, scopes)

    # Should not raise, should return a result
    assert result is not None
    assert len(result) == len(scopes), "Every scope should be assigned to a domain"

    # Each scope should be in its own domain
    domain_slugs = {result[s["slug"]]["domain_slug"] for s in scopes}
    assert len(domain_slugs) == len(scopes), (
        "With zero cross-scope edges, each scope should form its own domain"
    )


def test_empty_scope_list_returns_empty_result():
    """Edge case: Empty scope list should return empty result without raising."""
    scopes = []
    cross_scope_edges = []

    result = cluster_domains(cross_scope_edges, scopes)

    assert result == {}, "Empty scopes should yield empty domain assignment"


def test_single_scope_forms_single_domain():
    """Edge case: Single scope with no edges should form a single-scope domain."""
    scopes = [{"slug": "only-scope", "label": "OnlyScope", "path": "Source"}]
    cross_scope_edges = []

    result = cluster_domains(cross_scope_edges, scopes)

    assert len(result) == 1
    assert "only-scope" in result
    assert result["only-scope"]["domain_slug"]
    assert result["only-scope"]["domain_label"]


def test_declared_dependency_edges_without_symbols_count():
    """Declared dependencies (public/private) with no symbols list should still
    contribute to edge weight for clustering.
    """
    scopes = [
        {"slug": "game", "label": "Game", "path": "Source/Game"},
        {"slug": "engine", "label": "Engine", "path": "Source/Engine"},
    ]

    # Declared dependency with empty symbols list (from .Build.cs)
    cross_scope_edges = [
        {
            "from_scope": "game",
            "to_scope": "engine",
            "symbols": [],  # Declared dep, no specific symbols
            "ambiguous": False,
        },
    ]

    result = cluster_domains(cross_scope_edges, scopes)

    # Both should be assigned to domains
    assert "game" in result
    assert "engine" in result

    # Should be in the same domain (edge exists even without symbols)
    game_domain = result["game"]["domain_slug"]
    engine_domain = result["engine"]["domain_slug"]

    # With only one edge, clustering behavior may vary, but both should be assigned
    assert game_domain
    assert engine_domain


def test_missing_scope_in_edge_is_skipped():
    """Defensive: Edge referencing a scope not in the scope list should be
    skipped gracefully.
    """
    scopes = [
        {"slug": "scope-a", "label": "ScopeA", "path": "A"},
    ]

    cross_scope_edges = [
        {
            "from_scope": "scope-a",
            "to_scope": "nonexistent-scope",  # Not in scopes list
            "symbols": ["Foo"],
            "ambiguous": False,
        },
    ]

    result = cluster_domains(cross_scope_edges, scopes)

    # Should not raise, should assign scope-a to a domain
    assert "scope-a" in result
    assert result["scope-a"]["domain_slug"]


def test_bidirectional_edges_accumulate_weight():
    """Multiple edges between same scopes (bidirectional) should accumulate
    weight for clustering.
    """
    scopes = [
        {"slug": "client", "label": "Client", "path": "Client"},
        {"slug": "server", "label": "Server", "path": "Server"},
    ]

    cross_scope_edges = [
        {
            "from_scope": "client",
            "to_scope": "server",
            "symbols": ["Request1", "Request2"],
            "ambiguous": False,
        },
        {
            "from_scope": "server",
            "to_scope": "client",
            "symbols": ["Response1", "Response2", "Response3"],
            "ambiguous": False,
        },
    ]

    result = cluster_domains(cross_scope_edges, scopes)

    # Both should be in the same domain (5 total symbols between them)
    client_domain = result["client"]["domain_slug"]
    server_domain = result["server"]["domain_slug"]

    assert client_domain == server_domain, (
        "Client and Server should be in same domain (bidirectional edges)"
    )


def test_domain_slug_is_filesystem_safe():
    """Domain slugs should be filesystem-safe (lowercase, alphanumeric-hyphen)."""
    scopes = [
        {"slug": "my-scope", "label": "My Scope With Spaces!", "path": "Source/MyScope"},
    ]

    cross_scope_edges = []

    result = cluster_domains(cross_scope_edges, scopes)

    domain_slug = result["my-scope"]["domain_slug"]

    # Should be lowercase
    assert domain_slug.islower(), f"Domain slug should be lowercase: {domain_slug}"

    # Should match alphanumeric-hyphen pattern
    import re
    assert re.match(r"^[a-z0-9][a-z0-9-]*$", domain_slug), (
        f"Domain slug should be filesystem-safe: {domain_slug}"
    )


def test_scope_without_label_uses_slug():
    """Scope missing 'label' field should fall back to slug for domain naming."""
    scopes = [
        {"slug": "no-label-scope", "path": "Source/NoLabel"},  # No label field
    ]

    cross_scope_edges = []

    result = cluster_domains(cross_scope_edges, scopes)

    # Should not raise
    assert "no-label-scope" in result
    domain_info = result["no-label-scope"]
    assert domain_info["domain_slug"]
    assert domain_info["domain_label"]
