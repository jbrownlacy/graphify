"""Build static search index for HTML pages.

Maps every symbol, community, and scope name to its owning scope and target page.
The index enables client-side search without requiring a server or external service.
"""

from __future__ import annotations

from typing import Any


def build_search_index(
    cards: list[dict[str, Any]],
    scope_communities: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Build a static search index from scope cards and community summaries.

    Args:
        cards: List of scope cards (from build_card), each with:
            - slug: scope identifier
            - label: human-readable scope name
            - domain: domain assignment (may be empty string)
            - exports: list of symbol names exported by this scope
            - god_nodes: list of hub nodes [{id, label, degree}]
        scope_communities: Optional dict mapping scope slug to list of community dicts.
            Each community dict should have:
            - cid: community ID within the scope
            - label: community label (human-readable name)
            - node_count: number of nodes in the community

    Returns:
        Search index dictionary with:
        - version: schema version (1)
        - record_count: total number of searchable entries
        - records: list of search records, each with:
            - name: searchable name (symbol, community, or scope name)
            - kind: one of "symbol", "community", "scope"
            - scope_slug: owning scope identifier
            - target_page: relative path to the page (e.g., "scopes/mygame/index.html")
            - domain: domain slug (for sharding, may be empty)

    The index is deterministic: identical input produces identical output.
    Records are sorted by (kind, scope_slug, name) for stability.

    Size budget: Under 8 MB for 50,000 records, or shard by domain when larger.
    Sharding is not implemented in this slice but the domain field enables it.
    """
    records: list[dict[str, Any]] = []

    # Add scope entries
    for card in cards:
        slug = card["slug"]
        label = card.get("label", slug)
        domain = card.get("domain", "")

        records.append({
            "name": label,
            "kind": "scope",
            "scope_slug": slug,
            "target_page": f"scopes/{slug}/index.html",
            "domain": domain,
        })

        # Add exported symbols
        for symbol_name in card.get("exports", []):
            records.append({
                "name": symbol_name,
                "kind": "symbol",
                "scope_slug": slug,
                "target_page": f"scopes/{slug}/index.html",
                "domain": domain,
            })

        # Add god nodes (hubs) as searchable symbols
        for hub in card.get("god_nodes", []):
            hub_label = hub.get("label", "")
            if hub_label and hub_label not in card.get("exports", []):
                # Only add if not already in exports (avoid duplicates)
                records.append({
                    "name": hub_label,
                    "kind": "symbol",
                    "scope_slug": slug,
                    "target_page": f"scopes/{slug}/index.html",
                    "domain": domain,
                })

    # Add community entries
    if scope_communities:
        for scope_slug, communities in scope_communities.items():
            # Find the domain for this scope
            domain = ""
            for card in cards:
                if card["slug"] == scope_slug:
                    domain = card.get("domain", "")
                    break

            for community in communities:
                comm_label = community.get("label", f"Community {community.get('cid', 0)}")
                records.append({
                    "name": comm_label,
                    "kind": "community",
                    "scope_slug": scope_slug,
                    "target_page": f"scopes/{scope_slug}/index.html",
                    "domain": domain,
                })

    # Sort for determinism: by kind, then scope_slug, then name
    records.sort(key=lambda r: (r["kind"], r["scope_slug"], r["name"]))

    return {
        "version": 1,
        "record_count": len(records),
        "records": records,
    }
