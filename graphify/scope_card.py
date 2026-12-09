"""Scope card generation - derive a scope's public interface from its built graph.

A scope card is the scope's public contract: counts, health, god nodes, exported
symbols, unresolved references, and coupling to other scopes. The linker reads
only cards (never full graphs) to join cross-scope references.
"""

from __future__ import annotations

import re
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
    external_imports: list[str] | None = None,
) -> dict[str, Any]:
    """Derive a scope's public interface from its built graph and analysis.

    Args:
        G: The scope's built graph (with scope-qualified node IDs)
        scope_entry: The scope entry from the plan (slug, path, identity, etc.)
        analysis: Optional analysis dict with health metrics, god nodes, etc.
                  If None, a minimal card is generated with counts only.
        all_scope_files: Optional list of all files in this scope (for unmapped file tracking).
                         If None, unmapped file counts will be empty.
        external_imports: Optional list of unqualified import-target node IDs
                          that the raw extraction pointed at but that are not
                          defined in this scope (build() prunes those edges as
                          dangling, so the caller must collect them first).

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
            - unreal_exports: Unreal object paths this scope defines
              (``/Script/<Module>.<Type>[:<Method>]``, ``/Game/...``)
            - unresolved_refs: list of symbols called but not defined
            - export_modules: unqualified IDs of the file/module nodes defined here
            - unresolved_imports: import targets outside this scope
            - cross_scope: dict mapping peer scope slugs to coupling counts (empty for now)

    The card explicitly excludes the full node list to keep it small (<100 KB even
    for 5,000-node graphs).
    """
    slug = scope_entry["slug"]
    path = scope_entry.get("path", ".")

    # Compute counts
    node_count = G.number_of_nodes()
    edge_count = G.number_of_edges()

    # Determine exports: symbols defined in Public/ directories for Unreal-style
    # modules, every defined symbol otherwise
    exports = _extract_exports(G, path, scope_entry.get("identity", ""))
    # Unreal object-path join keys (/Script/M.Type, /Game/...BP_C), kept apart
    # from `exports` so the label contract is unchanged; the linker reads both.
    unreal_exports = _extract_unreal_exports(G, path, scope_entry.get("identity", ""))

    # Determine unresolved references: symbols called but not defined
    unresolved_refs = _extract_unresolved_refs(G)

    # Module-level linking: the file/module node IDs this scope defines, and
    # the import targets it reaches that live outside the scope. Calls to an
    # imported function are dropped by the extractor when the callee is not in
    # the extracted file set, so for a directory scope the import edge is the
    # only surviving evidence of a dependency on another scope.
    export_modules = _extract_module_ids(G)
    unresolved_imports = sorted(set(external_imports or []) - set(export_modules))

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
        "unreal_exports": unreal_exports,
        "unresolved_refs": unresolved_refs,
        "export_modules": export_modules,
        "unresolved_imports": unresolved_imports,
        "cross_scope": {},  # Populated by linker after all cards are built
    }


def _slug_to_label(slug: str) -> str:
    """Convert a filesystem-safe slug to a human-readable label.

    Example: "engine-source-runtime-renderer" -> "Engine Source Runtime Renderer"
    """
    return " ".join(part.capitalize() for part in slug.split("-"))


def _extract_exports(G: nx.Graph, scope_path: str, identity: str = "") -> list[str]:
    """Extract exported symbols from a scope graph.

    For Unreal modules, exports are symbols defined in Public/ directories.
    For directory-based scopes, all symbols are considered exports.

    A scope is treated as an Unreal-style module when its plan identity is
    ``module:<Name>`` or when it lays files out under Public/ or Private/.
    Keying on the layout as well as the identity keeps hand-built entries
    (which carry no identity) on the visibility rules their layout implies.

    Args:
        G: The scope's graph
        scope_path: Relative path to the scope directory
        identity: The scope's plan identity (e.g. "module:Renderer")

    Returns:
        Sorted list of unique exported symbol names (labels, not IDs)
    """
    defined = [
        (attrs, _normalize_path(attrs.get("source_file", "")))
        for _, attrs in G.nodes(data=True)
        if attrs.get("source_file")
    ]

    visibility_filtered = scope_path != "." and (
        identity.startswith("module:")
        or any(_has_visibility_dir(src) for _, src in defined)
    )

    exports = set()
    for attrs, source_file in defined:
        if visibility_filtered and not _in_dir(source_file, "Public"):
            continue
        label = attrs.get("label", "")
        if label and not _is_synthetic_node(attrs, label):
            exports.add(label)

    return sorted(exports)


def _extract_unreal_exports(G: nx.Graph, scope_path: str, identity: str = "") -> list[str]:
    """Unreal object paths a scope defines, the join keys for asset placeholders.

    * Asset nodes (Blueprint classes/functions) export their ``ue_path``.
    * An Unreal module (identity ``module:<Name>``) exports
      ``/Script/<Name>.<Type>[:<Method>]`` aliases for its C++ types, under the
      same Public/ visibility rule as label exports.
    """
    exports = {attrs["ue_path"] for _, attrs in G.nodes(data=True)
               if attrs.get("ue_path") and attrs.get("source_file")}
    if identity.startswith("module:"):
        # Same rule _extract_exports applies to a module identity.
        visibility_filtered = scope_path != "."
        exports.update(_unreal_script_aliases(G, identity.split(":", 1)[1], visibility_filtered))
    return sorted(exports)


# UHT strips the A/U (class) and F (struct) prefixes from reflected names and
# keeps enums' E. `AMyCharacter` is `/Script/MyGame.MyCharacter` to an asset.
_UE_STRIPPED_PREFIX = re.compile(r"^[AUF][A-Z]\w*$")
_UE_ENUM_NAME = re.compile(r"^E[A-Z]\w*$")
_MEMBER_RELATIONS = frozenset({"defines", "method"})
_CPP_SOURCE_SUFFIXES = (".h", ".hpp", ".hh", ".hxx", ".cpp", ".cc", ".cxx", ".inl")


def _reflected_name(label: str) -> str | None:
    if _UE_STRIPPED_PREFIX.match(label):
        return label[1:]
    if _UE_ENUM_NAME.match(label):
        return label
    return None


def _unreal_script_aliases(G: nx.Graph, module: str, visibility_filtered: bool) -> set[str]:
    """``/Script/<Module>.<Type>[:<Method>]`` names for an Unreal module's C++
    types, so asset placeholders (``ue_ref``) in other scopes link to it.

    Gated like label exports (Public/ only when visibility applies). Names that
    do not follow the UE prefix convention get no alias rather than a guess.
    """
    module = module.split("/", 1)[0]
    aliases: set[str] = set()
    type_alias: dict[Any, str] = {}
    member_ids: set[Any] = set()
    for _u, v, data in G.edges(data=True):
        if data.get("relation") in _MEMBER_RELATIONS:
            member_ids.add(v)
    for node_id, attrs in G.nodes(data=True):
        source_file = _normalize_path(attrs.get("source_file", "") or "")
        if not source_file.lower().endswith(_CPP_SOURCE_SUFFIXES) or node_id in member_ids:
            continue
        if visibility_filtered and not _in_dir(source_file, "Public"):
            continue
        reflected = _reflected_name(str(attrs.get("label", "")))
        if reflected:
            alias = f"/Script/{module}.{reflected}"
            type_alias[node_id] = alias
            aliases.add(alias)
    for u, v, data in G.edges(data=True):
        if data.get("relation") not in _MEMBER_RELATIONS:
            continue
        # Edge direction may be lost on an undirected graph: try both ends.
        for owner, member in ((u, v), (v, u)):
            if owner in type_alias:
                label = str(G.nodes[member].get("label", "")).strip("()").lstrip(".")
                if label:
                    aliases.add(f"{type_alias[owner]}:{label}")
    return aliases


def _normalize_path(path: str) -> str:
    return path.replace("\\", "/")


def _in_dir(path: str, dirname: str) -> bool:
    return path.startswith(f"{dirname}/") or f"/{dirname}/" in path


def _has_visibility_dir(path: str) -> bool:
    return _in_dir(path, "Public") or _in_dir(path, "Private")


def _extract_module_ids(G: nx.Graph) -> list[str]:
    """Return the unqualified IDs of the file/module nodes defined in a scope.

    A file node is the one whose label is its source file's basename. Its
    unqualified ID is what another file's import edge targets (for example
    ``graphify/scope_card.py`` -> ``graphify_scope_card``), so these IDs are
    the join keys for import-based cross-scope linking.

    A package initialiser (``pkg/__init__.py`` -> ``pkg_init``) is also
    registered under the package ID (``pkg``), since ``from pkg import x``
    targets the package rather than the initialiser file.
    """
    modules: set[str] = set()
    for node_id, attrs in G.nodes(data=True):
        source_file = attrs.get("source_file", "")
        if not source_file:
            continue
        if attrs.get("label", "") != Path(_normalize_path(source_file)).name:
            continue
        local_id = attrs.get("local_id") or str(node_id).split("::", 1)[-1]
        modules.add(local_id)
        if Path(source_file).name == "__init__.py" and local_id.endswith("_init"):
            package_id = local_id[: -len("_init")]
            if package_id:
                modules.add(package_id)
    return sorted(modules)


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
            # Unreal asset placeholders join on the engine object path
            # (/Script/MyGame.MyCharacter), never on the bare display label.
            unresolved.add(attrs.get("ue_ref") or label)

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
    - Binary files no extractor reads (e.g. World Partition external-actor
      .uasset packages, which detect deliberately skips)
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
