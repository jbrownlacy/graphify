"""Domain clustering from cross-scope edges. Builds a meta-graph whose nodes are scopes and clusters it to discover logical domains."""
from __future__ import annotations
import networkx as nx
from graphify import cluster


def cluster_domains(
    cross_scope_edges: list[dict], scopes: list[dict]
) -> dict[str, dict]:
    """Assign every scope to exactly one domain by clustering the scope meta-graph.

    Builds a NetworkX graph where:
    - Nodes are scopes (one node per scope)
    - Edges are weighted by the number of symbols referenced between scopes
    - Community detection (Leiden/Louvain) groups tightly-coupled scopes into domains

    Each domain is labeled with the scope name (slug) of its most-connected member
    (highest cross-scope degree), following the same hub-based labeling pattern
    used for communities within scopes.

    Args:
        cross_scope_edges: List of edge dicts from link_scopes(), each with:
            - from_scope: slug of source scope
            - to_scope: slug of target scope
            - symbols: list of symbol names referenced
            - ambiguous: bool, whether multiple scopes export these symbols
        scopes: List of scope entry dicts, each with at least:
            - slug: unique identifier for the scope
            - label: human-readable name (derived from slug or module name)
            - path: relative path from scan root

    Returns:
        Dictionary mapping scope slug to domain assignment dict:
        {
            "scope-slug": {
                "domain_slug": "domain-identifier",
                "domain_label": "Human Readable Domain Name"
            },
            ...
        }

    When zero cross-scope edges exist, each scope becomes its own domain.
    When only one scope exists, it forms a single-scope domain.

    Domain slugs and labels are deterministic across runs with identical input.
    """
    if not scopes:
        return {}

    # Build scope meta-graph: nodes are scopes, edges are weighted by symbol count
    G = nx.Graph()

    # Add one node per scope
    for scope in scopes:
        slug = scope["slug"]
        label = scope.get("label", slug)
        G.add_node(slug, label=label, kind="scope")

    # Add weighted edges from cross-scope edge list
    for edge in cross_scope_edges:
        from_scope = edge["from_scope"]
        to_scope = edge["to_scope"]
        symbols = edge.get("symbols", [])
        weight = len(symbols) if symbols else 1  # Declared deps with no symbols still count

        # Only add edge if both endpoints exist (defensive check)
        if from_scope in G and to_scope in G:
            if G.has_edge(from_scope, to_scope):
                # Accumulate weight if edge already exists
                G[from_scope][to_scope]["weight"] += weight
            else:
                G.add_edge(from_scope, to_scope, weight=weight)

    # Run community detection on the scope meta-graph
    # cluster() returns {community_id: [node_ids]}
    communities = cluster.cluster(G, resolution=1.0)

    # Label each domain by its most-connected scope (hub-based labeling)
    domain_labels = _label_domains_by_hub(G, communities)

    # Build the output mapping: scope -> {domain_slug, domain_label}
    result: dict[str, dict] = {}
    for cid, scope_slugs in communities.items():
        domain_label = domain_labels[cid]
        # Domain slug is lowercase-hyphenated version of the label
        domain_slug = _make_domain_slug(domain_label, cid)

        for scope_slug in scope_slugs:
            result[scope_slug] = {
                "domain_slug": domain_slug,
                "domain_label": domain_label,
            }

    return result


def _label_domains_by_hub(
    G: nx.Graph, communities: dict[int, list[str]]
) -> dict[int, str]:
    """Label each domain with the scope name of its most-connected member.

    Follows the same hub-based labeling pattern as label_communities_by_hub:
    - Highest cross-scope degree wins
    - Ties broken by scope slug (ascending) for determinism
    - Uses the scope's label attribute if present, otherwise falls back to slug
    """
    labels: dict[int, str] = {}
    for cid, members in communities.items():
        present = [n for n in members if n in G]
        if not present:
            labels[cid] = f"Domain {cid}"
            continue

        # Highest degree wins; ties broken by node id (ascending) for determinism
        hub = min(present, key=lambda n: (-G.degree(n), str(n)))
        name = str(G.nodes[hub].get("label") or hub).strip()
        labels[cid] = name or f"Domain {cid}"

    # Handle label collisions by appending numeric suffix
    labels = _disambiguate_labels(labels)
    return labels


def _disambiguate_labels(labels: dict[int, str]) -> dict[int, str]:
    """Ensure no two domains have the same label by appending numeric suffixes.

    When multiple domains would have the same label (e.g., two domains both
    named "Renderer"), append "-2", "-3", etc. to later occurrences in
    deterministic (ascending cid) order.
    """
    seen_labels: dict[str, int] = {}  # label -> count
    result: dict[int, str] = {}

    for cid in sorted(labels.keys()):
        label = labels[cid]
        if label in seen_labels:
            # Collision - append suffix
            seen_labels[label] += 1
            result[cid] = f"{label}-{seen_labels[label]}"
        else:
            seen_labels[label] = 1
            result[cid] = label

    return result


def _make_domain_slug(label: str, cid: int) -> str:
    """Convert a domain label to a filesystem-safe slug.

    Similar to scope slug generation but simpler since domain names are
    already short and don't have path components.

    - Lowercase
    - Replace spaces and underscores with hyphens
    - Remove non-alphanumeric-hyphen characters
    - Ensure starts with alphanumeric
    """
    import re

    # Lowercase and replace spaces/underscores with hyphens
    slug = label.lower().replace(" ", "-").replace("_", "-")

    # Remove non-alphanumeric-hyphen characters
    slug = re.sub(r"[^a-z0-9-]", "", slug)

    # Remove leading/trailing hyphens
    slug = slug.strip("-")

    # Ensure starts with alphanumeric
    if slug and not slug[0].isalnum():
        slug = f"domain-{slug}"

    # Fallback to cid-based slug if nothing remains
    if not slug:
        slug = f"domain-{cid}"

    return slug
