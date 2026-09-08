# Wiki export - Wikipedia-style markdown articles from the knowledge graph
# Generates an agent-crawlable wiki: index.md + one article per community + god node articles
from __future__ import annotations
from collections import Counter
from pathlib import Path
import re
import networkx as nx

from graphify.build import edge_data
from graphify.paths import stem_filename_budget

# Room _unique_slug needs for the collision suffix ("_2" … "_9999") it appends
# after _safe_filename has already capped the slug. The suffix is technically
# unbounded, but 5 chars ("_" + 4 digits) covers ~10k identical stems, far past
# anything real; sizing it to 3 digits let a 1000th collision overrun MAX_PATH.
_SLUG_SUFFIX_RESERVE = 5

# Characters a slug may not contain, because the article's LINK and its ON-DISK
# NAME have to be the same string (#2597). Anything left here must be legal,
# unescaped, in a CommonMark link destination:
#   < > : " / \ | ? *   Windows-reserved in filenames (pre-existing set)
#   ( )                 parentheses delimit/nest a link destination
#   #                   starts a fragment, so `a#b.md` resolves to the file `a`
#   %                   reads as the start of a percent-escape
#   control chars       forbidden in a link destination, hostile in a filename
#
# Non-ASCII is deliberately NOT stripped. It is legal raw in a link destination
# and resolves fine on every filesystem graphify targets; stripping it would
# reduce a CJK, Cyrillic or accented wiki to a wall of underscores.
_UNSAFE_SLUG_CHARS = re.compile(r'[<>:"/\\|?*#%\x00-\x1f\x7f]')


def _safe_filename(name: str, limit: int = 200) -> str:
    """Make a label safe for use as a filename across platforms AND as a
    markdown link destination.

    Substitutes characters that Windows reserves in filenames
    (< > : " / \\ | ? *) plus the ones that would make the emitted link stop
    matching the file on disk, and strips trailing dots/spaces, also reserved.
    Falls back to 'unnamed' for empty results and caps length at ``limit``
    chars (default 200) to stay well under common filesystem limits; ``to_wiki``
    lowers ``limit`` when the wiki directory leaves less than that inside
    Windows' MAX_PATH window (#2655).

    Parentheses are DROPPED rather than substituted: every callable node is
    labelled ``foo()``, and substituting would leave a trailing ``foo__`` on
    each of them — and would mangle Python dunders (``__init__()`` ->
    ``_init_``) if the resulting runs were then collapsed. Dropping keeps
    ``__init__`` intact. Two labels that collapse to one slug are still
    separated by ``_unique_slug``.
    """
    s = name.replace("/", "-").replace(" ", "_").replace(":", "-")
    s = s.replace("(", "").replace(")", "")
    s = _UNSAFE_SLUG_CHARS.sub('_', s)
    s = s.strip('. ')
    return s[:limit] if s else 'unnamed'


def _md_link(label: str, resolver: dict[str, str]) -> str:
    """Render a link to another wiki article as a portable relative markdown link.

    ``resolver`` maps an article's display label to the slug (filename stem) it
    was written under. When the label has an article, emit a standard
    ``[label](slug.md)`` link whose target is the on-disk name VERBATIM.

    The target is deliberately not percent-encoded (#2597). ``quote()`` turned
    ``_make_id().md`` into ``_make_id%28%29.md`` while the file stayed raw, so
    the link pointed at a path that does not exist. Renderers hid it by
    decoding before resolving, but the wiki's whole purpose is to be
    agent-crawlable, and an agent that reads the target off disk verbatim got a
    FileNotFoundError. ``_safe_filename`` now keeps the slug free of everything
    that would need encoding, so raw emission and the filename are the same
    string by construction — one source of truth instead of two spellings that
    happened to agree only for URL-safe labels.

    The old ``[[label]]`` form only resolved inside Obsidian, because the
    on-disk filename differs from the label — _safe_filename turns spaces into
    underscores and substitutes reserved characters — so e.g.
    ``[[Domain Data Models]]`` pointed at a non-existent
    ``Domain Data Models.md`` everywhere else.

    Labels with no article — most node-level links, since only communities and
    god nodes get article files — render as plain text instead of a dead link
    that points nowhere even inside Obsidian.
    """
    text = label.replace("[", r"\[").replace("]", r"\]")
    slug = resolver.get(label)
    if slug is None:
        return text
    return f"[{text}]({slug}.md)"


def _cross_community_links(G: nx.Graph, nodes: list[str], own_cid: int, labels: dict[int, str], node_community: dict[str, int]) -> list[tuple[str, int]]:
    """Return (community_label, edge_count) pairs for cross-community connections, sorted descending."""
    counts: dict[str, int] = Counter()
    for nid in nodes:
        for neighbor in G.neighbors(nid):
            ncid = node_community.get(neighbor)
            if ncid is not None and ncid != own_cid:
                counts[labels.get(ncid, f"Community {ncid}")] += 1
    return sorted(counts.items(), key=lambda x: -x[1])


def _cross_scope_links(G: nx.Graph, nodes: list[str], scope_metadata: dict[str, dict] | None = None) -> list[tuple[str, str, int]]:
    """Return (scope_slug, scope_label, ref_count) for cross-scope dependencies from this community.

    Identifies unresolved references (nodes with no source_file) in the community's nodes
    and counts how many such references point to each external scope.

    Args:
        G: The scope's graph
        nodes: List of node IDs in this community
        scope_metadata: Optional dict mapping scope slugs to metadata dicts with:
                       - label: human-readable scope name
                       - domain_slug: domain the scope belongs to
                       - wiki_path: relative path to scope's wiki index

    Returns:
        List of (scope_slug, scope_label, count) tuples sorted by count descending.
        If scope_metadata not provided, returns empty list.
    """
    if not scope_metadata:
        return []

    # Count references to each external scope
    # Key insight: unresolved nodes (no source_file) ARE part of the graph, and edges
    # from community nodes to those unresolved nodes represent cross-scope dependencies
    unresolved_counts: dict[str, int] = Counter()

    for nid in nodes:
        if nid not in G:
            continue

        for neighbor in G.neighbors(nid):
            neighbor_attrs = G.nodes.get(neighbor, {})
            # An unresolved node has no source_file - it's a reference to another scope
            if not neighbor_attrs.get("source_file"):
                # Extract scope slug from the qualified node ID
                # Format is typically: scope-slug__node_id
                if "__" in neighbor:
                    scope_slug = neighbor.split("__")[0]
                    if scope_slug in scope_metadata:
                        unresolved_counts[scope_slug] += 1

    # Convert to list of tuples with scope labels
    result: list[tuple[str, str, int]] = []
    for slug, count in unresolved_counts.items():
        metadata = scope_metadata.get(slug, {})
        label = metadata.get("label", slug)
        result.append((slug, label, count))

    return sorted(result, key=lambda x: -x[2])


def _community_article(
    G: nx.Graph,
    cid: int,
    nodes: list[str],
    label: str,
    labels: dict[int, str],
    cohesion: float | None,
    node_community: dict[str, int] | None = None,
    resolver: dict[str, str] | None = None,
    scope_metadata: dict[str, dict] | None = None,
    current_domain_slug: str = "",
) -> str:
    resolver = resolver or {}
    top_nodes = sorted(nodes, key=lambda n: G.degree(n), reverse=True)[:25]
    cross = _cross_community_links(G, nodes, cid, labels, node_community or {})
    cross_scope = _cross_scope_links(G, nodes, scope_metadata)

    # Edge confidence breakdown, over every edge INCIDENT to the community (the
    # cross-community ones included — those are disproportionately the uncertain
    # edges, and AMBIGUOUS is what ARCHITECTURE.md flags for human review).
    #
    # ``G.edges(nbunch)`` reports each incident edge exactly once. Walking
    # ``nodes x G.neighbors`` instead visited an edge once per endpoint inside
    # the community, so an intra-community edge was counted TWICE while a
    # crossing one was counted once. Intra-community edges are overwhelmingly
    # the high-confidence EXTRACTED ones — that is what makes a community — so
    # the split was biased towards confidence and understated the review
    # burden. On a MultiGraph this also counts parallel edges individually
    # rather than collapsing them to the first (``edge_data``), which is the
    # same understatement: an AMBIGUOUS edge parallel to an EXTRACTED one used
    # to be invisible here.
    conf_counts: Counter = Counter(
        d.get("confidence", "EXTRACTED") for *_, d in G.edges(nodes, data=True)
    )
    total_edges = sum(conf_counts.values()) or 1

    sources = sorted({G.nodes[n].get("source_file") or "" for n in nodes} - {""})

    lines: list[str] = []
    lines += [f"# {label}", ""]

    meta_parts = [f"{len(nodes)} nodes"]
    if cohesion is not None:
        meta_parts.append(f"cohesion {cohesion:.2f}")
    lines += [f"> {' · '.join(meta_parts)}", ""]

    lines += ["## Key Concepts", ""]
    for nid in top_nodes:
        d = G.nodes[nid]
        node_label = d.get("label", nid)
        src = d.get("source_file", "")
        degree = G.degree(nid)
        src_str = f" — `{src}`" if src else ""
        lines.append(f"- **{node_label}** ({degree} connections){src_str}")
    remaining = len(nodes) - len(top_nodes)
    if remaining > 0:
        lines.append(f"- *... and {remaining} more nodes in this community*")
    lines.append("")

    lines += ["## Relationships", ""]

    # Within-scope community connections
    if cross:
        for other_label, count in cross[:12]:
            lines.append(f"- {_md_link(other_label, resolver)} ({count} shared connections)")
    else:
        lines.append("- No strong cross-community connections detected")
    lines.append("")

    # Cross-scope dependencies (if any)
    if cross_scope:
        lines += ["### Dependencies on Other Scopes", ""]
        for scope_slug, scope_label, count in cross_scope[:12]:
            # Construct relative path to other scope's wiki index
            # Current location: wiki/<domain>/<scope>/<community>.md
            # Target location: wiki/<other_domain>/<other_scope>/index.md
            scope_meta = (scope_metadata or {}).get(scope_slug, {})
            other_domain = scope_meta.get("domain_slug", "")

            if other_domain and other_domain == current_domain_slug:
                # Same domain: ../scope-b/index.md (up from scope-a/ to domain/, then into scope-b/)
                rel_path = f"../{scope_slug}/index"
            elif other_domain:
                # Different domain: ../../domain-beta/scope-c/index.md (up from scope-a/ to domain-alpha/, then to wiki/, then into domain-beta/scope-c/)
                rel_path = f"../../{other_domain}/{scope_slug}/index"
            else:
                # No domain info - skip this link
                continue

            lines.append(f"- [{scope_label}]({rel_path}.md) ({count} references)")
        lines.append("")

    if sources:
        lines += ["## Source Files", ""]
        for src in sources[:20]:
            lines.append(f"- `{src}`")
        lines.append("")

    lines += ["## Audit Trail", ""]
    for conf in ("EXTRACTED", "INFERRED", "AMBIGUOUS"):
        n = conf_counts.get(conf, 0)
        pct = round(n / total_edges * 100)
        lines.append(f"- {conf}: {n} ({pct}%)")
    lines.append("")

    lines += ["---", "", f"*Part of the graphify knowledge wiki. See {_md_link('index', resolver)} to navigate.*"]
    return "\n".join(lines)


def _god_node_article(G: nx.Graph, nid: str, labels: dict[int, str], node_community: dict[str, int] | None = None, resolver: dict[str, str] | None = None) -> str:
    resolver = resolver or {}
    d = G.nodes[nid]
    node_label = d.get("label", nid)
    src = d.get("source_file", "")
    cid = (node_community or {}).get(nid)
    community_name = labels.get(cid, f"Community {cid}") if cid is not None else None

    lines: list[str] = []
    lines += [f"# {node_label}", ""]
    lines += [f"> God node · {G.degree(nid)} connections · `{src}`", ""]

    if community_name:
        lines += [f"**Community:** {_md_link(community_name, resolver)}", ""]

    # Group neighbors by relation type
    by_relation: dict[str, list[str]] = {}
    for neighbor in sorted(G.neighbors(nid), key=lambda n: G.degree(n), reverse=True):
        nd = G.nodes[neighbor]
        ed = edge_data(G, nid, neighbor)
        rel = ed.get("relation", "related")
        neighbor_label = nd.get("label", neighbor)
        conf = ed.get("confidence", "")
        conf_str = f" `{conf}`" if conf else ""
        by_relation.setdefault(rel, []).append(f"{_md_link(neighbor_label, resolver)}{conf_str}")

    lines += ["## Connections by Relation", ""]
    for rel, targets in sorted(by_relation.items()):
        lines.append(f"### {rel}")
        for t in targets[:20]:
            lines.append(f"- {t}")
        lines.append("")

    lines += ["---", "", f"*Part of the graphify knowledge wiki. See {_md_link('index', resolver)} to navigate.*"]
    return "\n".join(lines)


def _index_md(
    communities: dict[int, list[str]],
    labels: dict[int, str],
    god_nodes_data: list[dict],
    total_nodes: int,
    total_edges: int,
    resolver: dict[str, str] | None = None,
) -> str:
    resolver = resolver or {}
    lines: list[str] = [
        "# Knowledge Graph Index",
        "",
        "> Auto-generated by graphify. Start here — read community articles for context, then drill into god nodes for detail.",
        "",
        f"**{total_nodes} nodes · {total_edges} edges · {len(communities)} communities**",
        "",
        "---",
        "",
        "## Communities",
        "(sorted by size, largest first)",
        "",
    ]

    for cid, nodes in sorted(communities.items(), key=lambda x: -len(x[1])):
        label = labels.get(cid, f"Community {cid}")
        lines.append(f"- {_md_link(label, resolver)} — {len(nodes)} nodes")
    lines.append("")

    if god_nodes_data:
        lines += ["## God Nodes", "(most connected concepts — the load-bearing abstractions)", ""]
        for node in god_nodes_data:
            lines.append(f"- {_md_link(node['label'], resolver)} — {node['degree']} connections")
        lines.append("")

    lines += [
        "---",
        "",
        "*Generated by [graphify](https://github.com/safishamsi/graphify)*",
    ]
    return "\n".join(lines)


def _domain_index_md(domains: dict[str, dict], resolver: dict[str, str] | None = None) -> str:
    """Generate the root wiki index for partitioned output.

    Args:
        domains: Dict mapping domain_slug -> {label, scopes: [{slug, label, counts}]}
        resolver: Optional mapping from label to slug for cross-linking

    Returns:
        Markdown content for wiki/index.md
    """
    resolver = resolver or {}
    lines: list[str] = [
        "# Knowledge Graph Index",
        "",
        "> Auto-generated by graphify. Partitioned whole-repo map. Start with a domain, drill down to scopes, then communities.",
        "",
        f"**{len(domains)} domains**",
        "",
        "---",
        "",
        "## Domains",
        "(logical groupings of tightly-coupled scopes)",
        "",
    ]

    for domain_slug in sorted(domains.keys()):
        domain = domains[domain_slug]
        label = domain.get("label", domain_slug)
        scope_count = len(domain.get("scopes", []))
        lines.append(f"- {_md_link(label, resolver)} — {scope_count} scopes")
    lines.append("")

    lines += [
        "---",
        "",
        "*Generated by [graphify](https://github.com/safishamsi/graphify)*",
    ]
    return "\n".join(lines)


def _scope_index_md(
    domain_label: str,
    scopes: list[dict],
    resolver: dict[str, str] | None = None,
) -> str:
    """Generate a domain's scope index.

    Args:
        domain_label: Human-readable domain name
        scopes: List of scope dicts [{slug, label, counts}]
        resolver: Optional mapping from label to slug for cross-linking
                  Format: label -> "{scope_slug}/index" to produce "{scope_slug}/index.md" links

    Returns:
        Markdown content for wiki/<domain>/index.md
    """
    resolver = resolver or {}
    lines: list[str] = [
        f"# {domain_label}",
        "",
        "> Domain index. Each scope is a build unit (module, package, or directory partition).",
        "",
        f"**{len(scopes)} scopes**",
        "",
        "---",
        "",
        "## Scopes",
        "",
    ]

    for scope in sorted(scopes, key=lambda s: s.get("label", s.get("slug", ""))):
        label = scope.get("label", scope.get("slug", "unknown"))
        counts = scope.get("counts", {})
        node_count = counts.get("nodes", 0)
        lines.append(f"- {_md_link(label, resolver)} — {node_count} nodes")
    lines.append("")

    lines += [
        "---",
        "",
        f"*Part of the graphify knowledge wiki. See [index](../index.md) to navigate.*",
    ]
    return "\n".join(lines)


def _community_index_md(
    scope_label: str,
    communities: dict[int, list[str]],
    labels: dict[int, str],
    resolver: dict[str, str] | None = None,
) -> str:
    """Generate a scope's community index.

    Args:
        scope_label: Human-readable scope name
        communities: Dict mapping community_id -> [node_ids]
        labels: Dict mapping community_id -> label
        resolver: Optional mapping from label to slug for cross-linking

    Returns:
        Markdown content for wiki/<domain>/<scope>/index.md
    """
    resolver = resolver or {}
    total_nodes = sum(len(nodes) for nodes in communities.values())
    lines: list[str] = [
        f"# {scope_label}",
        "",
        "> Scope index. Communities within this build unit.",
        "",
        f"**{total_nodes} nodes · {len(communities)} communities**",
        "",
        "---",
        "",
        "## Communities",
        "(sorted by size, largest first)",
        "",
    ]

    for cid, nodes in sorted(communities.items(), key=lambda x: -len(x[1])):
        label = labels.get(cid, f"Community {cid}")
        lines.append(f"- {_md_link(label, resolver)} — {len(nodes)} nodes")
    lines.append("")

    lines += [
        "---",
        "",
        f"*Part of the graphify knowledge wiki. See [index](../../index.md) to navigate.*",
    ]
    return "\n".join(lines)


# `**123 nodes · 4 communities**` / `**7 domains**` — the summary line every
# generated index carries. Re-read to rebuild a catalog entry for a scope this
# run did not itself render (see _discover_domains).
_INDEX_NODE_COUNT = re.compile(r"\*\*(\d+) nodes")


def _index_title(index_path: Path, fallback: str) -> str:
    """The H1 of an already-written index, i.e. the label it was rendered with."""
    try:
        text = index_path.read_text(encoding="utf-8")
    except OSError:
        return fallback
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            if title:
                return title
    return fallback


def _index_node_count(index_path: Path) -> int:
    try:
        text = index_path.read_text(encoding="utf-8")
    except OSError:
        return 0
    match = _INDEX_NODE_COUNT.search(text)
    return int(match.group(1)) if match else 0


def _discover_scopes(domain_dir: Path) -> list[dict]:
    """Catalog entries for every scope already written under one domain.

    A partitioned run renders one scope at a time, so the only complete picture
    of a domain is what is on disk. Reading the sibling scopes' own indexes back
    means regenerating scope A's wiki rebuilds the domain index WITHOUT dropping
    scope B from it — the alternative (listing only the scope in hand) would
    make every rebuild silently orphan its siblings.
    """
    scopes: list[dict] = []
    if not domain_dir.is_dir():
        return scopes
    for scope_dir in sorted(p for p in domain_dir.iterdir() if p.is_dir()):
        scope_index = scope_dir / "index.md"
        if not scope_index.is_file():
            continue
        scopes.append({
            "slug": scope_dir.name,
            "label": _index_title(scope_index, scope_dir.name),
            "counts": {"nodes": _index_node_count(scope_index)},
        })
    return scopes


def _discover_domains(wiki_root: Path) -> dict[str, dict]:
    """Catalog entries for every domain already written under the wiki root."""
    domains: dict[str, dict] = {}
    if not wiki_root.is_dir():
        return domains
    for domain_dir in sorted(p for p in wiki_root.iterdir() if p.is_dir()):
        scopes = _discover_scopes(domain_dir)
        if not scopes:
            continue
        domain_index = domain_dir / "index.md"
        domains[domain_dir.name] = {
            "label": _index_title(domain_index, domain_dir.name),
            "scopes": scopes,
        }
    return domains


def to_partitioned_wiki(
    scope_slug: str,
    domain_slug: str,
    domain_label: str,
    scope_label: str,
    G: nx.Graph,
    communities: dict[int, list[str]],
    wiki_root: str | Path,
    community_labels: dict[int, str] | None = None,
    cohesion: dict[int, float] | None = None,
    god_nodes_data: list[dict] | None = None,
    all_domains: dict[str, dict] | None = None,
    scope_metadata: dict[str, dict] | None = None,
) -> int:
    """Generate wiki for one scope in a partitioned run.

    Writes articles for this scope only under wiki/<domain>/<scope>/, preserving
    other scopes' articles. Regenerating scope A leaves wiki/<domain>/B/ untouched.

    Args:
        scope_slug: Filesystem-safe scope identifier
        domain_slug: Filesystem-safe domain identifier
        domain_label: Human-readable domain name
        scope_label: Human-readable scope name
        G: This scope's graph
        communities: Community assignments for this scope {cid: [node_ids]}
        wiki_root: Root wiki directory (e.g., graphify-out/wiki/)
        community_labels: Optional labels for communities
        cohesion: Optional cohesion scores per community
        god_nodes_data: Optional god node data for this scope
        all_domains: Optional domain summary for regenerating wiki/index.md
                     Format: {domain_slug: {label, scopes: [{slug, label, counts}]}}
        scope_metadata: Optional dict mapping scope slugs to metadata for cross-scope linking
                       Format: {slug: {label, domain_slug}}

    Returns:
        Number of articles written for this scope (excluding index files)

    Directory structure created:
        wiki/index.md                        — domain catalog (if all_domains provided)
        wiki/<domain>/index.md               — scope catalog for this domain
        wiki/<domain>/<scope>/index.md       — community catalog
        wiki/<domain>/<scope>/<community>.md — one per community
        wiki/<domain>/<scope>/<god_node>.md  — one per god node
    """
    wiki_root = Path(wiki_root)
    scope_dir = wiki_root / domain_slug / scope_slug
    scope_dir.mkdir(parents=True, exist_ok=True)

    if not communities:
        raise ValueError(
            f"communities dict is empty for scope '{scope_slug}' — refusing to clear {scope_dir}/. "
            "Run `graphify extract .` first."
        )

    # Filter stale node IDs (same logic as to_wiki)
    import sys as _sys
    _g_nodes = set(G.nodes)
    _orig_total = sum(len(ns) for ns in communities.values())
    communities = {cid: [n for n in nodes if n in _g_nodes] for cid, nodes in communities.items()}
    communities = {cid: nodes for cid, nodes in communities.items() if nodes}
    _kept_total = sum(len(ns) for ns in communities.values())
    if _kept_total < _orig_total:
        print(
            f"wiki: dropped {_orig_total - _kept_total} stale node ID(s) for scope '{scope_slug}' "
            f"({len(communities)} communities remaining)",
            file=_sys.stderr,
        )

    if not communities:
        raise ValueError(
            f"all community node IDs for scope '{scope_slug}' are stale — none exist in the graph. "
            "Re-run `graphify extract .` to regenerate."
        )

    # Clear only THIS scope's articles (not other scopes in the domain)
    # This satisfies story 50: regenerating one scope doesn't delete another's articles
    for old_article in scope_dir.glob("*.md"):
        # Keep index.md, delete everything else
        if old_article.name != "index.md":
            old_article.unlink()

    labels = community_labels or {cid: f"Community {cid}" for cid in communities}
    cohesion = cohesion or {}
    god_nodes_data = god_nodes_data or []

    # Build node->community lookup
    node_community: dict[str, int] = {n: cid for cid, nodes in communities.items() for n in nodes}

    count = 0
    used_slugs: set[str] = set()
    _slug_limit = stem_filename_budget(scope_dir, reserve=_SLUG_SUFFIX_RESERVE)

    def _unique_slug(base: str) -> str:
        slug = base
        n = 2
        while slug.lower() in used_slugs:
            slug = f"{base}_{n}"
            n += 1
        used_slugs.add(slug.lower())
        return slug

    # First pass: assign slugs (scoped to THIS scope only, satisfies story 51)
    # Two scopes can each have "Parser" community without numeric suffix
    resolver: dict[str, str] = {"index": "index"}

    community_slugs: dict[int, str] = {}
    for cid in communities:
        label = labels.get(cid, f"Community {cid}")
        slug = _unique_slug(_safe_filename(label, _slug_limit))
        community_slugs[cid] = slug
        resolver.setdefault(label, slug)

    god_articles: list[tuple[str, str]] = []
    for node_data in god_nodes_data:
        nid = node_data.get("id")
        if nid and nid in G:
            slug = _unique_slug(_safe_filename(node_data['label'], _slug_limit))
            god_articles.append((nid, slug))
            resolver.setdefault(node_data['label'], slug)

    # Second pass: render and write articles
    for cid, nodes in communities.items():
        label = labels.get(cid, f"Community {cid}")
        article = _community_article(
            G, cid, nodes, label, labels, cohesion.get(cid),
            node_community, resolver, scope_metadata, domain_slug
        )
        (scope_dir / f"{community_slugs[cid]}.md").write_text(article, encoding="utf-8")
        count += 1

    for nid, slug in god_articles:
        article = _god_node_article(G, nid, labels, node_community, resolver)
        (scope_dir / f"{slug}.md").write_text(article, encoding="utf-8")
        count += 1

    # Write scope index
    (scope_dir / "index.md").write_text(
        _community_index_md(scope_label, communities, labels, resolver),
        encoding="utf-8",
    )

    # Write the two indexes above this scope.
    #
    # Both are written on EVERY call, not only when `all_domains` is supplied.
    # The scope index we just wrote ends with a back-link to `../../index.md`
    # and the domain index links `<scope>/index.md`, so leaving either file for
    # a later orchestration step meant a run that generated a scope also
    # generated dead links out of it (slice 3.1: every relative link a wiki file
    # emits must resolve to a file that exists). Deriving them from disk when
    # the caller passes no catalog keeps sibling scopes and sibling domains in
    # the listing, so a per-scope rebuild never narrows the tree.
    domain_dir = wiki_root / domain_slug
    domain_dir.mkdir(parents=True, exist_ok=True)

    domain_scopes = (all_domains or {}).get(domain_slug, {}).get("scopes")
    if not domain_scopes:
        domain_scopes = _discover_scopes(domain_dir)
    # Link format is {scope_slug}/index.md, so the resolver maps a scope's
    # label -> "{scope_slug}/index".
    scope_resolver = {
        scope.get("label", scope.get("slug", "")): f"{scope.get('slug', '')}/index"
        for scope in domain_scopes
    }
    (domain_dir / "index.md").write_text(
        _scope_index_md(domain_label, domain_scopes, scope_resolver),
        encoding="utf-8",
    )

    domains = all_domains or _discover_domains(wiki_root)
    domain_resolver: dict[str, str] = {}
    for dslug in domains:
        dlabel = domains[dslug].get("label", dslug)
        domain_resolver[dlabel] = f"{dslug}/index"
    (wiki_root / "index.md").write_text(
        _domain_index_md(domains, domain_resolver),
        encoding="utf-8",
    )

    return count


def to_wiki(
    G: nx.Graph,
    communities: dict[int, list[str]],
    output_dir: str | Path,
    community_labels: dict[int, str] | None = None,
    cohesion: dict[int, float] | None = None,
    god_nodes_data: list[dict] | None = None,
) -> int:
    """Generate a Wikipedia-style wiki from the graph.

    Writes:
      - index.md            — agent entry point, catalog of all articles
      - <CommunityName>.md  — one article per community
      - <GodNodeLabel>.md   — one article per god node

    Returns the number of articles written (excluding index.md).
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    if not communities:
        raise ValueError(
            "communities dict is empty — refusing to clear wiki/. "
            "Run `graphify extract .` or `graphify cluster-only .` first."
        )

    # Filter stale node IDs that exist in communities but not in G.
    # Analysis JSON can drift from the graph after dedup / re-extract / update.
    # NetworkX 3.x returns DegreeView({}) for missing nodes instead of raising,
    # which crashes sorted() with TypeError; G.neighbors()/G.nodes[] also raise.
    import sys as _sys
    _g_nodes = set(G.nodes)
    _orig_total = sum(len(ns) for ns in communities.values())
    communities = {cid: [n for n in nodes if n in _g_nodes] for cid, nodes in communities.items()}
    communities = {cid: nodes for cid, nodes in communities.items() if nodes}
    _kept_total = sum(len(ns) for ns in communities.values())
    if _kept_total < _orig_total:
        print(
            f"wiki: dropped {_orig_total - _kept_total} stale node ID(s) not in graph "
            f"({len(communities)} communities remaining)",
            file=_sys.stderr,
        )

    if not communities:
        raise ValueError(
            "all community node IDs are stale — none exist in the graph. "
            "Re-run `graphify extract .` to regenerate .graphify_analysis.json."
        )

    # Clear stale .md files from previous runs to prevent orphan accumulation.
    # Community labels are LLM-generated (per skill.md Step 5) and non-deterministic
    # across runs — the same conceptual community may be named differently each time
    # (e.g. "AutoAgent Skills" → "AutoAgent Methodology"), leaving the previous file
    # as an orphan. Since to_wiki() owns wiki/ entirely (always writes the full set),
    # it can safely clear .md files at the start of each call.
    for old_article in out.glob("*.md"):
        old_article.unlink()

    labels = community_labels or {cid: f"Community {cid}" for cid in communities}
    cohesion = cohesion or {}
    god_nodes_data = god_nodes_data or []

    # Build node->community lookup once; node attrs never carry community (it lives in
    # the communities dict), so _cross_community_links and _god_node_article need this.
    node_community: dict[str, int] = {n: cid for cid, nodes in communities.items() for n in nodes}

    count = 0
    used_slugs: set[str] = set()

    # Articles are capped against THIS wiki directory, not just NAME_MAX: on
    # Windows a 200-char slug under an ordinary graphify-out/wiki/ overruns
    # MAX_PATH and write_text raises FileNotFoundError partway through the
    # export (#2655). No-op on POSIX.
    _slug_limit = stem_filename_budget(out, reserve=_SLUG_SUFFIX_RESERVE)

    def _unique_slug(base: str) -> str:
        # Fold case in the collision check: two labels differing only by case
        # (e.g. "Parser" vs "parser") resolve to one path on case-insensitive
        # filesystems (macOS/APFS, Windows/NTFS), so they must dedup against each
        # other while still emitting the original-case filename.
        slug = base
        n = 2
        while slug.lower() in used_slugs:
            slug = f"{base}_{n}"
            n += 1
        used_slugs.add(slug.lower())
        return slug

    # First pass: assign every article its slug before rendering any body, so the
    # bodies can link to one another. A link's target is the on-disk filename (the
    # slug), which differs from the label — _safe_filename turns spaces into
    # underscores and substitutes reserved chars, and a slug may pick up a numeric
    # suffix from collision dedup — so the final slug must be known up front.
    # resolver maps display label -> slug; labels with no article are absent, so
    # _md_link renders them as plain text. Communities are slugged before god nodes
    # (and setdefault keeps the first), preserving the filename-assignment order
    # the case-collision dedup relies on.
    resolver: dict[str, str] = {"index": "index"}

    community_slugs: dict[int, str] = {}
    for cid in communities:
        label = labels.get(cid, f"Community {cid}")
        slug = _unique_slug(_safe_filename(label, _slug_limit))
        community_slugs[cid] = slug
        resolver.setdefault(label, slug)

    god_articles: list[tuple[str, str]] = []  # (node_id, slug)
    for node_data in god_nodes_data:
        nid = node_data.get("id")
        if nid and nid in G:
            slug = _unique_slug(_safe_filename(node_data['label'], _slug_limit))
            god_articles.append((nid, slug))
            resolver.setdefault(node_data['label'], slug)

    # Second pass: render and write each article with the full resolver in hand.
    for cid, nodes in communities.items():
        label = labels.get(cid, f"Community {cid}")
        article = _community_article(G, cid, nodes, label, labels, cohesion.get(cid), node_community, resolver)
        (out / f"{community_slugs[cid]}.md").write_text(article, encoding="utf-8")
        count += 1

    for nid, slug in god_articles:
        article = _god_node_article(G, nid, labels, node_community, resolver)
        (out / f"{slug}.md").write_text(article, encoding="utf-8")
        count += 1

    # Index
    (out / "index.md").write_text(
        _index_md(communities, labels, god_nodes_data, G.number_of_nodes(), G.number_of_edges(), resolver),
        encoding="utf-8",
    )

    return count
