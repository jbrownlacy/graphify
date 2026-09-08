"""Test static search index generation - Slice 3.4.

Prevents the search index from missing records, producing duplicate entries for
the same symbol in one scope, exceeding the 8 MB budget, or being non-deterministic.
"""

from __future__ import annotations

import json

from graphify.search_index import build_search_index


def test_symbol_in_scope_a_has_correct_target_page():
    """A symbol exported by scope A has a record whose target page is scope A's page."""
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            "domain": "domain-alpha",
            "exports": ["FSceneView", "FRenderTarget"],
            "god_nodes": [],
        }
    ]

    index = build_search_index(cards, scope_communities=None)

    # Find the FSceneView record
    fsceneview_records = [r for r in index["records"] if r["name"] == "FSceneView"]
    assert len(fsceneview_records) == 1, "Symbol should appear exactly once"

    record = fsceneview_records[0]
    assert record["target_page"] == "scopes/scope-a/index.html"
    assert record["kind"] == "symbol"
    assert record["scope_slug"] == "scope-a"
    assert record["domain"] == "domain-alpha"


def test_community_and_scope_produce_correct_kinds():
    """A community label and a scope label each produce a record with the correct kind."""
    cards = [
        {
            "slug": "scope-b",
            "label": "Scope B",
            "domain": "domain-beta",
            "exports": [],
            "god_nodes": [],
        }
    ]

    scope_communities = {
        "scope-b": [
            {"cid": 0, "label": "Rendering Pipeline", "node_count": 42},
            {"cid": 1, "label": "Input Handling", "node_count": 18},
        ]
    }

    index = build_search_index(cards, scope_communities=scope_communities)

    # Find scope record
    scope_records = [r for r in index["records"] if r["name"] == "Scope B"]
    assert len(scope_records) == 1
    assert scope_records[0]["kind"] == "scope"
    assert scope_records[0]["target_page"] == "scopes/scope-b/index.html"

    # Find community records
    rendering_records = [r for r in index["records"] if r["name"] == "Rendering Pipeline"]
    assert len(rendering_records) == 1
    assert rendering_records[0]["kind"] == "community"
    assert rendering_records[0]["scope_slug"] == "scope-b"
    assert rendering_records[0]["target_page"] == "scopes/scope-b/index.html"

    input_records = [r for r in index["records"] if r["name"] == "Input Handling"]
    assert len(input_records) == 1
    assert input_records[0]["kind"] == "community"


def test_same_name_in_two_scopes_produces_two_records():
    """The same name in two scopes produces two records, not one."""
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            "domain": "domain-alpha",
            "exports": ["Logger"],
            "god_nodes": [],
        },
        {
            "slug": "scope-b",
            "label": "Scope B",
            "domain": "domain-beta",
            "exports": ["Logger"],
            "god_nodes": [],
        },
    ]

    index = build_search_index(cards, scope_communities=None)

    logger_records = [r for r in index["records"] if r["name"] == "Logger"]
    assert len(logger_records) == 2, "Logger should appear twice (once per scope)"

    # Verify both scopes are represented
    scope_slugs = {r["scope_slug"] for r in logger_records}
    assert scope_slugs == {"scope-a", "scope-b"}

    # Verify target pages are different
    target_pages = {r["target_page"] for r in logger_records}
    assert target_pages == {
        "scopes/scope-a/index.html",
        "scopes/scope-b/index.html",
    }


def test_index_under_8mb_for_50k_records():
    """The index is under 8 MB for a 50,000-record input."""
    # Simulate a large partition: 1,000 scopes with 50 symbols each
    cards = []
    for i in range(1000):
        exports = [f"Symbol_{i}_{j}" for j in range(50)]
        cards.append({
            "slug": f"scope-{i:04d}",
            "label": f"Scope {i}",
            "domain": f"domain-{i % 10}",  # 10 domains
            "exports": exports,
            "god_nodes": [],
        })

    index = build_search_index(cards, scope_communities=None)

    # Serialize to JSON to measure size
    index_json = json.dumps(index, separators=(",", ":"), ensure_ascii=False)
    size_bytes = len(index_json.encode("utf-8"))

    assert index["record_count"] >= 50000, f"Expected >=50k records, got {index['record_count']}"

    # 8 MB budget
    max_size = 8 * 1024 * 1024
    assert size_bytes < max_size, (
        f"Index size {size_bytes / (1024*1024):.2f} MB exceeds budget of {max_size / (1024*1024):.0f} MB. "
        "Consider implementing domain-based sharding when this threshold is exceeded."
    )


def test_deterministic_index_from_same_input():
    """Two builds over the same input produce identical index documents."""
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            "domain": "domain-alpha",
            "exports": ["FSceneView", "FRenderTarget", "FCamera"],
            "god_nodes": [
                {"id": "scope-a::utils", "label": "Utils", "degree": 50},
                {"id": "scope-a::core", "label": "Core", "degree": 30},
            ],
        },
        {
            "slug": "scope-b",
            "label": "Scope B",
            "domain": "domain-beta",
            "exports": ["Logger", "Config"],
            "god_nodes": [],
        },
    ]

    scope_communities = {
        "scope-a": [
            {"cid": 0, "label": "Rendering Pipeline", "node_count": 42},
        ],
        "scope-b": [
            {"cid": 0, "label": "Configuration", "node_count": 12},
            {"cid": 1, "label": "Logging", "node_count": 8},
        ],
    }

    # Build twice
    index1 = build_search_index(cards, scope_communities=scope_communities)
    index2 = build_search_index(cards, scope_communities=scope_communities)

    # Serialize both to JSON and compare
    json1 = json.dumps(index1, sort_keys=True, indent=2)
    json2 = json.dumps(index2, sort_keys=True, indent=2)

    assert json1 == json2, "Index should be deterministic"
    assert index1["record_count"] == index2["record_count"]
    assert len(index1["records"]) == len(index2["records"])


def test_empty_input_produces_empty_index():
    """Empty cards list produces an empty but valid index."""
    index = build_search_index([], scope_communities=None)

    assert index["version"] == 1
    assert index["record_count"] == 0
    assert index["records"] == []


def test_god_nodes_added_to_index():
    """God nodes (hubs) are added as searchable symbols."""
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            "domain": "domain-alpha",
            "exports": ["FSceneView"],
            "god_nodes": [
                {"id": "scope-a::utils", "label": "Utils", "degree": 50},
                {"id": "scope-a::core", "label": "Core", "degree": 30},
            ],
        }
    ]

    index = build_search_index(cards, scope_communities=None)

    # Find god node records
    utils_records = [r for r in index["records"] if r["name"] == "Utils"]
    core_records = [r for r in index["records"] if r["name"] == "Core"]

    assert len(utils_records) == 1, "Utils hub should appear in index"
    assert utils_records[0]["kind"] == "symbol"
    assert utils_records[0]["scope_slug"] == "scope-a"

    assert len(core_records) == 1, "Core hub should appear in index"
    assert core_records[0]["kind"] == "symbol"


def test_god_node_not_duplicated_when_also_exported():
    """God node that is also in exports appears only once."""
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            "domain": "domain-alpha",
            "exports": ["Utils", "FSceneView"],
            "god_nodes": [
                {"id": "scope-a::utils", "label": "Utils", "degree": 50},
            ],
        }
    ]

    index = build_search_index(cards, scope_communities=None)

    # Utils should appear only once (from exports, not duplicated from god_nodes)
    utils_records = [r for r in index["records"] if r["name"] == "Utils"]
    assert len(utils_records) == 1, "Utils should not be duplicated"


def test_records_sorted_for_stability():
    """Records are sorted by (kind, scope_slug, name) for determinism."""
    cards = [
        {
            "slug": "scope-z",
            "label": "Scope Z",
            "domain": "domain-zeta",
            "exports": ["Zebra", "Aardvark"],
            "god_nodes": [],
        },
        {
            "slug": "scope-a",
            "label": "Scope A",
            "domain": "domain-alpha",
            "exports": ["Apple", "Banana"],
            "god_nodes": [],
        },
    ]

    index = build_search_index(cards, scope_communities=None)

    # Extract (kind, scope_slug, name) tuples
    sort_keys = [(r["kind"], r["scope_slug"], r["name"]) for r in index["records"]]

    # Verify sorted
    assert sort_keys == sorted(sort_keys), "Records should be sorted by (kind, scope_slug, name)"


def test_community_without_label_uses_fallback():
    """Community without explicit label uses 'Community N' fallback."""
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            "domain": "domain-alpha",
            "exports": [],
            "god_nodes": [],
        }
    ]

    scope_communities = {
        "scope-a": [
            {"cid": 5, "node_count": 10},  # No label provided
        ]
    }

    index = build_search_index(cards, scope_communities=scope_communities)

    # Find the community record
    comm_records = [r for r in index["records"] if r["kind"] == "community"]
    assert len(comm_records) == 1
    assert comm_records[0]["name"] == "Community 5"


def test_scope_without_domain_field():
    """Scope card without domain field defaults to empty string."""
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            # No domain field
            "exports": ["FSceneView"],
            "god_nodes": [],
        }
    ]

    index = build_search_index(cards, scope_communities=None)

    # All records should have empty domain
    for record in index["records"]:
        assert record["domain"] == ""


def test_required_fields_present_in_all_records():
    """Every record has name, kind, scope_slug, target_page, and domain fields."""
    cards = [
        {
            "slug": "scope-a",
            "label": "Scope A",
            "domain": "domain-alpha",
            "exports": ["FSceneView"],
            "god_nodes": [{"id": "scope-a::utils", "label": "Utils", "degree": 50}],
        }
    ]

    scope_communities = {
        "scope-a": [
            {"cid": 0, "label": "Rendering", "node_count": 42},
        ]
    }

    index = build_search_index(cards, scope_communities=scope_communities)

    required_fields = {"name", "kind", "scope_slug", "target_page", "domain"}
    for record in index["records"]:
        assert required_fields.issubset(record.keys()), (
            f"Record missing required fields: {record}"
        )
