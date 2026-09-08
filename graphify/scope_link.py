"""Cross-scope linker - join unresolved references against exports across scopes.

The linker is a pure function that reads only cards (never full graphs) and produces
three outputs:
1. Cross-scope edges: references from scope A resolved to exports in scope B
2. Per-peer coupling counts: directional counts of references between scopes
3. Globally-unresolved references: symbols that resolve nowhere in the whole repo
"""

from __future__ import annotations

from typing import Any


def link_scopes(
    cards: list[dict[str, Any]],
    scope_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Join unresolved references against exports across all scopes.

    Pure function. Takes a list of scope cards, joins each scope's unresolved_refs
    against all other scopes' exports, and returns cross-scope edges, per-peer
    coupling counts, and globally-unresolved references.

    Also processes declared module dependencies from .Build.cs files (Unreal modules).

    Args:
        cards: List of scope cards from build_card(), each with:
            - slug: scope identifier
            - exports: list of symbol names exported by this scope
            - unresolved_refs: list of symbols called but not defined
            - cross_scope: dict (will be populated by this function)
            - god_nodes: list of god nodes (will be updated with global degree)
        scope_entries: Optional list of scope entries from plan_scopes(), each with:
            - slug: scope identifier
            - identity: e.g., "module:ModuleName"
            - public_deps: list of public dependency module names (optional)
            - private_deps: list of private dependency module names (optional)

    Returns:
        Dictionary with:
            - cross_scope_edges: list of {from_scope, to_scope, symbols: [names], provenance: [...]}
            - globally_unresolved: list of {symbol, scopes_needing: [slugs]}
            - ambiguous_symbols: list of {symbol, exported_by: [slugs]}
            - updated_cards: list of cards with cross_scope populated

    The function mutates the cross_scope field of each card in-place but also
    returns the updated cards for clarity.
    """
    if not cards:
        return {
            "cross_scope_edges": [],
            "globally_unresolved": [],
            "ambiguous_symbols": [],
            "updated_cards": cards,
        }

    # Build export index: symbol -> list of scopes that export it
    export_index: dict[str, list[str]] = {}
    for card in cards:
        slug = card["slug"]
        for symbol in card.get("exports", []):
            if symbol not in export_index:
                export_index[symbol] = []
            export_index[symbol].append(slug)

    # Join unresolved refs against exports
    cross_scope_edges: list[dict[str, Any]] = []
    # (from_scope, to_scope) -> edge. Without this, finding the edge for a
    # symbol is a linear scan of every edge found so far.
    edge_index: dict[tuple[str, str], dict[str, Any]] = {}
    globally_unresolved: dict[str, list[str]] = {}
    ambiguous_symbols: dict[str, list[str]] = {}

    for card in cards:
        from_slug = card["slug"]
        unresolved = card.get("unresolved_refs", [])

        for symbol in unresolved:
            exporters = export_index.get(symbol, [])

            if len(exporters) == 0:
                # Symbol resolves nowhere - globally unresolved
                if symbol not in globally_unresolved:
                    globally_unresolved[symbol] = []
                globally_unresolved[symbol].append(from_slug)

            elif len(exporters) == 1:
                # Unambiguous resolution - create edge
                to_slug = exporters[0]
                # Find existing edge or create new one
                edge = _find_or_create_edge(
                    cross_scope_edges, from_slug, to_slug, edge_index
                )
                edge["symbols"].append(symbol)

            else:
                # Ambiguous: multiple scopes export the same symbol
                if symbol not in ambiguous_symbols:
                    ambiguous_symbols[symbol] = exporters[:]
                # Create edges to all exporters (with ambiguous marker)
                for to_slug in exporters:
                    edge = _find_or_create_edge(
                        cross_scope_edges, from_slug, to_slug, edge_index
                    )
                    edge["symbols"].append(symbol)
                    edge["ambiguous"] = True

    # Process declared module dependencies (Unreal .Build.cs)
    if scope_entries:
        _add_declared_dependencies(
            cross_scope_edges,
            scope_entries,
            cards,
            globally_unresolved,
            edge_index,
        )

    # Update cross_scope coupling counts in each card.
    #
    # Accumulate per-scope in one pass over the edges rather than rescanning
    # every edge once per card, which is O(cards x edges) and is the linker's
    # second quadratic term at engine scale.
    coupling_by_slug: dict[str, dict[str, dict[str, int]]] = {}
    for edge in cross_scope_edges:
        weight = len(edge["symbols"])
        from_scope = edge["from_scope"]
        to_scope = edge["to_scope"]
        out_side = coupling_by_slug.setdefault(from_scope, {}).setdefault(
            to_scope, {"out": 0, "in": 0}
        )
        out_side["out"] += weight
        in_side = coupling_by_slug.setdefault(to_scope, {}).setdefault(
            from_scope, {"out": 0, "in": 0}
        )
        in_side["in"] += weight

    for card in cards:
        card["cross_scope"] = coupling_by_slug.get(card["slug"], {})

    # Mark per-scope god nodes as local and compute global god nodes
    global_god_nodes = _compute_global_god_nodes(cards, cross_scope_edges)

    # Mark per-scope god nodes with scope-local indicator
    for card in cards:
        for god_node in card.get("god_nodes", []):
            god_node["scope"] = "local"

    # Format output
    result = {
        "cross_scope_edges": cross_scope_edges,
        "globally_unresolved": [
            {"symbol": symbol, "scopes_needing": scopes}
            for symbol, scopes in sorted(globally_unresolved.items())
        ],
        "ambiguous_symbols": [
            {"symbol": symbol, "exported_by": exporters}
            for symbol, exporters in sorted(ambiguous_symbols.items())
        ],
        "global_god_nodes": global_god_nodes,
        "updated_cards": cards,
    }

    return result


def _add_declared_dependencies(
    edges: list[dict[str, Any]],
    scope_entries: list[dict[str, Any]],
    cards: list[dict[str, Any]],
    globally_unresolved: dict[str, list[str]],
    edge_index: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> None:
    """Add cross-scope edges from declared module dependencies.

    Args:
        edges: List of cross-scope edges (will be mutated)
        scope_entries: List of scope entries with dependency info
        cards: List of scope cards (for checking if target module exists)
        globally_unresolved: Dict of globally unresolved symbols (will be mutated)

    Mutates edges in-place to add declared dependency edges.
    """
    # Build module name -> slug mapping
    module_to_slug: dict[str, str] = {}
    for entry in scope_entries:
        identity = entry.get("identity", "")
        if identity.startswith("module:"):
            module_name = identity.split(":", 1)[1]
            module_to_slug[module_name] = entry["slug"]

    # Process each scope's declared dependencies
    for entry in scope_entries:
        from_slug = entry["slug"]

        # Process public dependencies
        for dep_module in entry.get("public_deps", []):
            _add_declared_edge(
                edges,
                from_slug,
                dep_module,
                module_to_slug,
                globally_unresolved,
                dep_type="public",
                edge_index=edge_index,
            )

        # Process private dependencies
        for dep_module in entry.get("private_deps", []):
            _add_declared_edge(
                edges,
                from_slug,
                dep_module,
                module_to_slug,
                globally_unresolved,
                dep_type="private",
                edge_index=edge_index,
            )


def _add_declared_edge(
    edges: list[dict[str, Any]],
    from_slug: str,
    dep_module: str,
    module_to_slug: dict[str, str],
    globally_unresolved: dict[str, list[str]],
    dep_type: str,
    edge_index: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> None:
    """Add a single declared dependency edge.

    Args:
        edges: List of cross-scope edges (will be mutated)
        from_slug: Source scope slug
        dep_module: Target module name
        module_to_slug: Mapping from module name to slug
        globally_unresolved: Dict of globally unresolved (will be mutated if dep not found)
        dep_type: "public" or "private"
    """
    to_slug = module_to_slug.get(dep_module)

    if to_slug is None:
        # Dependency module not found in the scan - record as unresolved
        unresolved_key = f"@module:{dep_module}"
        if unresolved_key not in globally_unresolved:
            globally_unresolved[unresolved_key] = []
        if from_slug not in globally_unresolved[unresolved_key]:
            globally_unresolved[unresolved_key].append(from_slug)
        return

    # Find or create edge
    edge = _find_or_create_edge(edges, from_slug, to_slug, edge_index)

    # Add provenance marker
    if "provenance" not in edge:
        edge["provenance"] = []

    provenance_marker = f"declared_{dep_type}"
    if provenance_marker not in edge["provenance"]:
        edge["provenance"].append(provenance_marker)

    # If this edge also has symbols (from symbol-join), add provenance for that too
    if edge.get("symbols") and "symbol_join" not in edge["provenance"]:
        edge["provenance"].insert(0, "symbol_join")


def _find_or_create_edge(
    edges: list[dict[str, Any]],
    from_slug: str,
    to_slug: str,
    index: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Find an existing edge between two scopes or create a new one.

    Args:
        edges: List of edge dicts
        from_slug: Source scope slug
        to_slug: Target scope slug
        index: Optional (from_scope, to_scope) -> edge lookup. This is called
            once per resolved cross-scope symbol, so the linear scan below is
            O(symbol resolutions x edges); on a full Unreal engine tree that is
            millions of resolutions against tens of thousands of edges and the
            linker does not finish in any practical time. Callers that link a
            large corpus should pass an index. When one is given it is kept in
            sync with ``edges``.

    Returns:
        The edge dict (either existing or newly created)
    """
    if index is not None:
        existing = index.get((from_slug, to_slug))
        if existing is not None:
            return existing
    else:
        for edge in edges:
            if edge["from_scope"] == from_slug and edge["to_scope"] == to_slug:
                return edge

    # Create new edge
    new_edge = {
        "from_scope": from_slug,
        "to_scope": to_slug,
        "symbols": [],
    }
    edges.append(new_edge)
    if index is not None:
        index[(from_slug, to_slug)] = new_edge
    return new_edge


def _compute_global_god_nodes(
    cards: list[dict[str, Any]], edges: list[dict[str, Any]], top_n: int = 20
) -> list[dict[str, Any]]:
    """Compute global god node ranking across all scopes.

    Global degree = in-scope degree + cross-scope degree summed from edges.

    Args:
        cards: List of scope cards with god_nodes
        edges: List of cross-scope edges
        top_n: Number of top nodes to return

    Returns:
        List of god nodes ranked by global degree (in-scope + cross-scope),
        each with: id, label, scope_slug, in_scope_degree, cross_scope_degree,
        global_degree, and scope="global" marker.
    """
    # Build cross-scope degree index: node_id -> cross_scope_degree
    # We approximate cross-scope degree by distributing edge counts across
    # all god nodes in a scope proportionally
    cross_scope_degree_by_scope: dict[str, int] = {}
    for edge in edges:
        from_scope = edge["from_scope"]
        to_scope = edge["to_scope"]
        edge_count = len(edge["symbols"])

        cross_scope_degree_by_scope[from_scope] = (
            cross_scope_degree_by_scope.get(from_scope, 0) + edge_count
        )
        cross_scope_degree_by_scope[to_scope] = (
            cross_scope_degree_by_scope.get(to_scope, 0) + edge_count
        )

    # Collect all god nodes from all scopes with their global degree
    all_god_nodes: list[dict[str, Any]] = []

    for card in cards:
        slug = card["slug"]
        scope_cross_degree = cross_scope_degree_by_scope.get(slug, 0)
        god_node_list = card.get("god_nodes", [])

        # Distribute cross-scope degree across god nodes in this scope
        # For simplicity: add the full cross-scope degree to each god node's in-scope degree
        # (In reality, we'd need to examine which specific symbols are referenced
        # cross-scope, but that requires loading the full graph)
        for god_node in god_node_list:
            in_scope_deg = god_node.get("degree", 0)
            global_deg = in_scope_deg + scope_cross_degree

            all_god_nodes.append({
                "id": god_node.get("id", ""),
                "label": god_node.get("label", ""),
                "scope_slug": slug,
                "in_scope_degree": in_scope_deg,
                "cross_scope_degree": scope_cross_degree,
                "global_degree": global_deg,
                "scope": "global",
            })

    # Sort by global_degree descending, then by label for stability
    all_god_nodes.sort(key=lambda x: (-x["global_degree"], x["label"]))

    return all_god_nodes[:top_n]
