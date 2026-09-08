"""Scope card generation - derive a scope's public interface from its built graph.

A scope card is the scope's public contract: counts, health, god nodes, exported
symbols, unresolved references, and coupling to other scopes. The linker reads
only cards (never full graphs) to join cross-scope references.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import networkx as nx

from graphify.analyze import god_nodes
from graphify.detect import classify_file


def build_card(
    G: nx.Graph,
    scope_entry: dict[str, Any],
    analysis: dict[str, Any] | None = None,
    all_scope_files: list[Path] | None = None,
) -> dict[str, Any]:
    """Derive a scope's public interface from its built graph and analysis.

    Args:
        G: The scope's built graph (with scope-qualified node IDs)
        scope_entry: The scope entry from the plan (slug, path, identity, etc.)
        analysis: Optional analysis dict with health metrics, god nodes, etc.
                  If None, a minimal card is generated with counts only.
        all_scope_files: Optional list of all files in this scope (for unmapped file tracking).
                         If None, unmapped file counts will be empty.

    Returns:
        Card dictionary with:
            - slug: scope identifier
            - label: human-readable scope name (from slug)
            - domain: domain assignment (empty string for MVP)
            - path: relative path from scan root
            - wiki_path: wiki location (empty string for MVP)
            - counts: {nodes, edges, unmapped_files, unmapped_by_ext}
            - health: {dangling_edges, orphan_nodes, ...} (empty dict if no analysis)
            - god_nodes: list of top hubs [{id, label, degree}] (empty list if no analysis)
            - exports: list of symbol names exported by this scope
            - unresolved_refs: list of symbols called but not defined
            - cross_scope: dict mapping peer scope slugs to coupling counts (empty for now)

    The card explicitly excludes the full node list to keep it small (<100 KB even
    for 5,000-node graphs).
    """
    slug = scope_entry["slug"]
    path = scope_entry.get("path", ".")

    # Compute counts
    node_count = G.number_of_nodes()
    edge_count = G.number_of_edges()

    # Determine exports: symbols defined in Public/ directories
    exports = _extract_exports(G, path)

    # Determine unresolved references: symbols called but not defined
    unresolved_refs = _extract_unresolved_refs(G)

    # Track unmapped files (files that cannot be extracted)
    unmapped_count, unmapped_by_ext = _count_unmapped_files(
        all_scope_files if all_scope_files else []
    )

    # Extract health and god nodes from analysis if provided
    health: dict[str, Any] = {}
    hubs: list[dict[str, Any]] = []

    if analysis:
        health = analysis.get("health", {})
        # Use the god_nodes from analysis if present, otherwise compute from graph
        if "god_nodes" in analysis:
            hubs = analysis["god_nodes"]
        else:
            hubs = god_nodes(G, top_n=10)

    return {
        "slug": slug,
        "label": _slug_to_label(slug),
        "domain": "",  # Populated by domain clustering (Milestone 1 deferred)
        "path": path,
        "wiki_path": "",  # Populated by wiki generation (Milestone 3)
        "counts": {
            "nodes": node_count,
            "edges": edge_count,
            "unmapped_files": unmapped_count,
            "unmapped_by_ext": unmapped_by_ext,
        },
        "health": health,
        "god_nodes": hubs,
        "exports": exports,
        "unresolved_refs": unresolved_refs,
        "cross_scope": {},  # Populated by linker after all cards are built
    }


def _slug_to_label(slug: str) -> str:
    """Convert a filesystem-safe slug to a human-readable label.

    Example: "engine-source-runtime-renderer" -> "Engine Source Runtime Renderer"
    """
    return " ".join(part.capitalize() for part in slug.split("-"))


def _extract_exports(G: nx.Graph, scope_path: str) -> list[str]:
    """Extract exported symbols from a scope graph.

    For Unreal modules, exports are symbols defined in Public/ directories.
    For directory-based scopes, all symbols are considered exports.

    Args:
        G: The scope's graph
        scope_path: Relative path to the scope directory

    Returns:
        Sorted list of unique exported symbol names (labels, not IDs)
    """
    exports = set()

    for node_id, attrs in G.nodes(data=True):
        source_file = attrs.get("source_file", "")
        if not source_file:
            continue

        # For Unreal modules, only Public/ files export symbols
        # For directory scopes or when path is ".", all files export
        if scope_path == "." or "Public/" in source_file or "/Public/" in source_file:
            label = attrs.get("label", "")
            if label and not _is_synthetic_node(attrs, label):
                exports.add(label)

    return sorted(exports)


def _extract_unresolved_refs(G: nx.Graph) -> list[str]:
    """Extract unresolved references - symbols called but not defined in scope.

    Looks for nodes with empty source_file (placeholders created during extraction
    for symbols that are called but not defined in this scope).

    Args:
        G: The scope's graph

    Returns:
        Sorted list of unique unresolved symbol names
    """
    unresolved = set()

    for node_id, attrs in G.nodes(data=True):
        source_file = attrs.get("source_file", "")
        label = attrs.get("label", "")

        # A node with no source_file is a placeholder for an unresolved reference
        # (it was called/imported but not defined in this scope)
        if not source_file and label and not _is_synthetic_node(attrs, label):
            unresolved.add(label)

    return sorted(unresolved)


def _is_synthetic_node(attrs: dict[str, Any], label: str) -> bool:
    """Check if a node is synthetic (file-level hub, method stub, etc.).

    Synthetic nodes are excluded from exports and unresolved refs because they
    are structural rather than semantic symbols.

    Args:
        attrs: Node attributes dict
        label: Node label

    Returns:
        True if the node is synthetic and should be excluded
    """
    # File-level hub: label matches the source filename
    source_file = attrs.get("source_file", "")
    if source_file:
        # Simple heuristic: if label is just the filename stem, it's a file hub
        file_stem = Path(source_file).stem.lower()
        if label.lower() == file_stem:
            return True

    # Method stub: AST extractor labels methods as '.method_name()'
    if label.startswith(".") and label.endswith("()"):
        return True

    # Module-level function stub: labeled 'function_name()' with low degree
    # (These are real functions but structurally isolated)
    if label.endswith("()") and not source_file:
        return True

    return False


def _count_unmapped_files(scope_files: list[Path]) -> tuple[int, dict[str, int]]:
    """Count files in the scope that cannot be extracted.

    Files that cannot be extracted include:
    - Binary files like .uasset (Unreal Blueprints)
    - Files with extensions not in any extractable set
    - Files that classify_file returns None for

    Args:
        scope_files: List of all files in the scope

    Returns:
        Tuple of (total_unmapped_count, extension_breakdown_dict)
        where extension_breakdown_dict maps extensions to counts
    """
    unmapped: Counter[str] = Counter()

    for file_path in scope_files:
        # Check if this file can be extracted
        file_type = classify_file(file_path)

        # If classify_file returns None, the file cannot be extracted
        if file_type is None:
            ext = file_path.suffix.lower() if file_path.suffix else "(no extension)"
            unmapped[ext] += 1

    total_unmapped = sum(unmapped.values())
    # Convert Counter to regular dict sorted by count (descending)
    unmapped_by_ext = dict(sorted(unmapped.items(), key=lambda x: (-x[1], x[0])))

    return total_unmapped, unmapped_by_ext


def load_card(output_dir: Path, slug: str) -> dict[str, Any] | None:
    """Load a scope card from disk.

    Args:
        output_dir: Base output directory (e.g., graphify-out/)
        slug: Scope slug

    Returns:
        The card dictionary, or None if the card does not exist.
    """
    import json

    card_path = output_dir / "scopes" / slug / "card.json"
    if not card_path.exists():
        return None

    with card_path.open("r", encoding="utf-8") as f:
        return json.load(f)
