"""Explorable graph.html for graphs above the viz node limit.

The page embeds every node and edge in a compact columnar payload but hands
vis.js only a working set, so the node limit caps what is *drawn*, not what the
page holds.

Layout is fixed at export time. Every community gets a disc sized to hold all
of its members, the discs are packed without overlap (each placed against the
community it shares most edges with), and every member has a home slot on a
sunflower spiral inside its disc. Two slot assignments are embedded and the
user picks one in the sidebar (remembered across visits): "busiest at the
centre" orders slots by degree; "linked nodes together" keeps members that
share edges near each other (see :func:`linked_slot_order`). Because any
node's position is known without drawing it, the page can draw exactly what is
in view:

* zoomed out, each community is one node (edges between them merged);
* scrolling in far enough for nodes to be legible draws the members whose
  slots fall inside the viewport (highest degree first if they exceed the
  budget), and panning or zooming swaps them as the view moves;
* double-click a community to pin its busiest members open regardless of
  zoom, or a node to draw its neighbours; the least recently used pins give
  way when the budget runs out.

Search covers the whole payload, so any node can be reached without ever
drawing more than the limit.
"""
from __future__ import annotations

import html as _html
import math
from collections import defaultdict
from pathlib import Path

import networkx as nx

from graphify.analyze import _node_community_map
from graphify.exporters.base import COMMUNITY_COLORS
from graphify.exporters.html import (
    _html_document_title,
    _html_styles,
    _hyperedge_script,
    _js_safe,
)
from graphify.security import sanitize_label

# Status -> ring colour, mirroring the full view.
_RING_STATUSES = ("preferred", "contested")

# Distance between neighbouring member slots, in canvas units.
SPACING = 22.0
_GOLDEN_ANGLE = 2.399963229728653
# Clear space between packed community discs.
_DISC_GAP = 2 * SPACING


def expand_step(limit: int) -> int:
    """Members pinned per explicit expansion ("show more" adds another step)."""
    return max(50, limit // 5)


def community_node_size(count: int, max_count: int) -> float:
    """Radius of a collapsed community node (mirrored by the page)."""
    return round(14 + 36 * math.sqrt(count / max(1, max_count)), 1)


def disc_geometry(count: int, max_count: int) -> tuple[float, float]:
    """(k0, radius) of a community's disc.

    Member of rank r sits at SPACING * sqrt(r + k0) from the centre; k0 keeps
    the first ring clear of the community node drawn at the centre.
    """
    k0 = ((community_node_size(count, max_count) + 8) / SPACING) ** 2
    radius = SPACING * math.sqrt(max(0, count - 1) + k0) + SPACING
    return k0, radius


def member_offset(rank: int, k0: float) -> tuple[float, float]:
    r = SPACING * math.sqrt(rank + k0)
    th = rank * _GOLDEN_ANGLE
    return r * math.cos(th), r * math.sin(th)


def pack_discs(radii: list[float], weights: list[dict[int, int]]) -> list[tuple[float, float]]:
    """Place discs without overlap, each next to its most-connected placed peer.

    Largest first. A disc is tried on rings around its anchor (the placed disc
    it shares most edges with, else the first placed), at evenly spaced angles,
    widening the ring until a free spot turns up. A uniform grid keeps the
    overlap test local. Deterministic for a given input.
    """
    n = len(radii)
    order = sorted(range(n), key=lambda i: (-radii[i], i))
    small = sorted(radii)[n // 2] if n else SPACING
    cell = max(4 * SPACING, 2 * small)
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    pos: list[tuple[float, float] | None] = [None] * n

    def cells(x: float, y: float, r: float):
        for gx in range(math.floor((x - r) / cell), math.floor((x + r) / cell) + 1):
            for gy in range(math.floor((y - r) / cell), math.floor((y + r) / cell) + 1):
                yield gx, gy

    def free(x: float, y: float, r: float) -> bool:
        seen = set()
        for key in cells(x, y, r + _DISC_GAP):
            for j in grid.get(key, ()):
                if j in seen:
                    continue
                seen.add(j)
                xj, yj = pos[j]  # type: ignore[misc]
                lim = r + radii[j] + _DISC_GAP
                if (x - xj) ** 2 + (y - yj) ** 2 < lim * lim:
                    return False
        return True

    # Per anchor, the ring (distance, angle) where a disc last found room.
    # Inner rings fill up as discs pile onto the same anchor; rescanning them
    # from scratch every time made packing quadratic (minutes for a few
    # thousand communities), so the search resumes at the last success.
    ring_from: dict[int, tuple[float, float]] = {}
    first = None
    for i in order:
        r = radii[i]
        if first is None:
            x, y = 0.0, 0.0
            first = i
        else:
            anchor = first
            best = -1
            for j, w in weights[i].items():
                if pos[j] is not None and (w > best or (w == best and j < anchor)):
                    anchor, best = j, w
            ax, ay = pos[anchor]  # type: ignore[misc]
            d = radii[anchor] + r + _DISC_GAP
            base = (i * _GOLDEN_ANGLE) % (2 * math.pi)
            last = ring_from.get(anchor)
            if last is not None and last[0] >= d:
                # Discs come largest first, so this one fits wherever the
                # previous one did: carry on around that ring from there.
                d, base = last
            while True:
                samples = max(12, int(2 * math.pi * d / max(r, SPACING)))
                found = None
                for s in range(samples):
                    th = base + 2 * math.pi * s / samples
                    cx, cy = ax + d * math.cos(th), ay + d * math.sin(th)
                    if free(cx, cy, r):
                        found = (cx, cy, th)
                        break
                if found:
                    x, y, th = found
                    ring_from[anchor] = (d, th)
                    break
                d += max(r, SPACING)
        pos[i] = (round(x, 1), round(y, 1))
        for key in cells(x, y, r):
            grid[key].append(i)
    return pos  # type: ignore[return-value]


def _slot_xy(n: int, k0: float):
    import numpy as np
    k = np.arange(n)
    r = SPACING * np.sqrt(k + k0)
    th = k * _GOLDEN_ANGLE
    return np.stack([r * np.cos(th), r * np.sin(th)], axis=1)


def _mean_edge_length(order, src, dst, slot_xy) -> float:
    import numpy as np
    slot = np.empty(len(order), dtype=np.int64)
    slot[np.asarray(order)] = np.arange(len(order))
    d = slot_xy[slot[src]] - slot_xy[slot[dst]]
    return float(np.hypot(d[:, 0], d[:, 1]).mean())


def _hilbert_index(x, y, bits: int = 16):
    """Hilbert-curve distance of integer points in [0, 2**bits)."""
    import numpy as np
    side = 1 << bits
    x = x.astype(np.int64).copy()
    y = y.astype(np.int64).copy()
    d = np.zeros_like(x)
    s = side >> 1
    while s > 0:
        rx = (x & s) > 0
        ry = (y & s) > 0
        d += s * s * ((3 * rx.astype(np.int64)) ^ ry.astype(np.int64))
        flip = ~ry & rx
        x = np.where(flip, side - 1 - x, x)
        y = np.where(flip, side - 1 - y, y)
        swap = ~ry
        x, y = np.where(swap, y, x), np.where(swap, x, y)
        s >>= 1
    return d


def _bfs_hilbert_order(n: int, edges: list[tuple[int, int]], slot_xy):
    """Cuthill-McKee order laid along a Hilbert curve through the slots.

    The breadth-first order keeps tight groups (a class and its methods, a
    clique) contiguous; the Hilbert curve turns a contiguous run into a
    compact blob. Best on trees, grids and clustered communities.
    """
    import numpy as np
    g = nx.Graph()
    g.add_nodes_from(range(n))
    g.add_edges_from(edges)
    seq = np.fromiter(nx.utils.reverse_cuthill_mckee_ordering(g), dtype=np.int64, count=n)
    lo = slot_xy.min(axis=0)
    span = float(np.ptp(slot_xy, axis=0).max()) or 1.0
    q = ((slot_xy - lo) / span * ((1 << 16) - 1)).astype(np.int64)
    by_curve = np.argsort(_hilbert_index(q[:, 0], q[:, 1]), kind="stable")
    order = np.empty(n, dtype=np.int64)
    order[by_curve] = seq
    return order


def _spectral_order(n: int, src, dst, seed: int):
    """Smooth 2-D embedding snapped onto the slots ring by ring.

    Two coordinates per member from deflated power iteration on the lazy
    random walk (spectral-style, numpy only), then matched onto the sunflower
    slots: innermost embedding radius to innermost slots, by angle within
    each ring. Best on hub-heavy communities, where breadth-first layers
    explode.
    """
    import numpy as np
    deg = np.bincount(src, minlength=n) + np.bincount(dst, minlength=n) + 1.0
    rng = np.random.default_rng(seed)
    vecs = []
    for _ in range(2):
        x = rng.standard_normal(n)
        for _ in range(120):
            ax = np.bincount(src, weights=x[dst], minlength=n) + np.bincount(dst, weights=x[src], minlength=n)
            x = 0.5 * (x + (ax + x) / deg)
            # Deflate the trivial constant vector and earlier coordinates
            # (D-orthogonal, matching the random walk's stationary weights).
            x = x - (x @ deg) / deg.sum()
            for v in vecs:
                x = x - ((x * deg) @ v) / ((v * deg) @ v) * v
            norm = np.sqrt((x * x * deg).sum())
            if norm == 0:
                break
            x = x / norm
        vecs.append(x)
    emb = np.stack(vecs, axis=1)
    emb = emb - emb.mean(axis=0)
    spread = emb.std(axis=0)
    spread[spread == 0] = 1.0
    emb = emb / spread
    radius = np.hypot(emb[:, 0], emb[:, 1])
    angle = np.arctan2(emb[:, 1], emb[:, 0])
    by_radius = np.lexsort((np.arange(n), radius))
    slot_angle = (np.arange(n) * _GOLDEN_ANGLE + math.pi) % (2 * math.pi) - math.pi
    order = np.empty(n, dtype=np.int64)
    ring = max(8, int(math.sqrt(n)))
    for start in range(0, n, ring):
        slots = np.arange(start, min(n, start + ring))
        nodes = by_radius[start:start + len(slots)]
        slots = slots[np.lexsort((slots, slot_angle[slots]))]
        nodes = nodes[np.lexsort((nodes, angle[nodes]))]
        order[slots] = nodes
    return order


def linked_slot_order(n: int, local_edges: list[tuple[int, int]], k0: float, seed: int) -> list[int]:
    """Slot assignment that keeps linked members of a community near each other.

    Members are numbered 0..n-1 (their degree rank); ``local_edges`` are the
    community's internal edges in that numbering. Returns ``order`` where
    ``order[k]`` is the member placed at slot ``k`` of the disc, so the disc
    keeps its uniform, overlap-free spacing.

    Two arrangements are built (a Cuthill-McKee order along a Hilbert curve,
    and a spectral embedding snapped to the slots) and the one with the
    shorter mean edge length wins: neither is best on every shape of graph.
    Deterministic for a given input.
    """
    import numpy as np

    if n <= 3 or not local_edges:
        return list(range(n))
    e = np.asarray(local_edges, dtype=np.int64)
    src, dst = e[:, 0], e[:, 1]
    slot_xy = _slot_xy(n, k0)
    best, best_len = list(range(n)), _mean_edge_length(np.arange(n), src, dst, slot_xy)
    for candidate in (_bfs_hilbert_order(n, local_edges, slot_xy), _spectral_order(n, src, dst, seed)):
        length = _mean_edge_length(candidate, src, dst, slot_xy)
        if length < best_len:
            best, best_len = candidate.tolist(), length
    return best


def build_explorable_payload(
    G: nx.Graph,
    communities: dict[int, list[str]],
    community_labels: dict[int, str] | None,
    limit: int,
    learning_overlay: dict | None = None,
) -> dict:
    """Compact, index-based description of the whole graph for the page.

    Nodes are referred to by position. Per-node columns: ``labels``, ``comm``
    (community id), ``deg``, ``file``/``type`` (indexes into the ``files``/
    ``types`` string tables). ``edges`` is flat ``[src, tgt, rel, conf, ...]``
    with rel/conf indexing ``rels``/``confs`` and src/tgt in true direction.
    ``members`` lists each community's node indexes by descending degree (its
    rank; slot order of the "by importance" arrangement). ``linked`` lists the
    same nodes in slot order of the "by links" arrangement, where linked
    members sit near each other (see :func:`linked_slot_order`). ``legend`` carries each
    community's disc: centre ``x``/``y``, radius ``r``, spiral offset ``k0``
    and collapsed node ``size``.
    """
    node_community = _node_community_map(communities)
    ids = list(G.nodes())
    index = {nid: i for i, nid in enumerate(ids)}
    degree = dict(G.degree())

    def table():
        values: list[str] = []
        lookup: dict[str, int] = {}

        def intern(value: str) -> int:
            pos = lookup.get(value)
            if pos is None:
                pos = lookup[value] = len(values)
                values.append(value)
            return pos
        return values, intern

    files, file_ix = table()
    types, type_ix = table()
    rels, rel_ix = table()
    confs, conf_ix = table()

    labels: list[str] = []
    comm: list[int] = []
    deg: list[int] = []
    file_col: list[int] = []
    type_col: list[int] = []
    members: dict[int, list[int]] = defaultdict(list)
    learn: dict[int, list] = {}
    overlay = learning_overlay or {}

    for i, nid in enumerate(ids):
        data = G.nodes[nid]
        cid = node_community.get(nid, 0)
        labels.append(sanitize_label(data.get("label", nid)))
        comm.append(cid)
        deg.append(degree.get(nid, 0))
        file_col.append(file_ix(sanitize_label(str(data.get("source_file") or ""))))
        type_col.append(type_ix(str(data.get("file_type") or "")))
        members[cid].append(i)
        entry = overlay.get(str(nid)) if overlay else None
        if entry:
            status = sanitize_label(str(entry.get("status", "")))
            stale = bool(entry.get("stale"))
            if status == "contested":
                lesson = f"Lesson: contested (useful {entry.get('uses', 0)} / dead-end {entry.get('neg', 0)})"
            elif status == "preferred":
                lesson = f"Lesson: preferred source ({entry.get('uses', 0)} useful, score={entry.get('score', 0)})"
            else:
                lesson = f"Lesson: {status} ({entry.get('uses', 0)} useful)"
            if stale:
                lesson += " [code changed — re-verify]"
            learn[i] = [status if status in _RING_STATUSES else "", stale, sanitize_label(lesson)]

    edges: list[int] = []
    for u, v, data in G.edges(data=True):
        # Undirected graphs canonicalise endpoint order; _src/_tgt keep the
        # true direction for the arrow (#563).
        s = index.get(data.get("_src", u), index[u])
        t = index.get(data.get("_tgt", v), index[v])
        edges += (
            s, t,
            rel_ix(str(data.get("relation", ""))),
            conf_ix(str(data.get("confidence", "EXTRACTED"))),
        )

    cids = sorted(members)
    position = {cid: p for p, cid in enumerate(cids)}
    max_count = max((len(m) for m in members.values()), default=1)
    geometry = [disc_geometry(len(members[cid]), max_count) for cid in cids]
    weights: list[dict[int, int]] = [defaultdict(int) for _ in cids]
    for k in range(0, len(edges), 4):
        a, b = position[comm[edges[k]]], position[comm[edges[k + 1]]]
        if a != b:
            weights[a][b] += 1
            weights[b][a] += 1
    centres = pack_discs([r for _, r in geometry], weights)

    ranked = {cid: sorted(members[cid], key=lambda i: (-deg[i], labels[i])) for cid in cids}
    local = [0] * len(labels)
    for cid in cids:
        for r, i in enumerate(ranked[cid]):
            local[i] = r
    internal: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for k in range(0, len(edges), 4):
        s, t = edges[k], edges[k + 1]
        if s != t and comm[s] == comm[t]:
            internal[comm[s]].append((local[s], local[t]))

    legend = []
    member_lists = []
    linked_lists = []
    for p, cid in enumerate(cids):
        order = ranked[cid]
        member_lists.append([cid, order])
        slots = linked_slot_order(len(order), internal.get(cid, []), k0=geometry[p][0], seed=p)
        linked_lists.append([cid, [order[r] for r in slots]])
        k0, radius = geometry[p]
        legend.append({
            "cid": cid,
            "color": COMMUNITY_COLORS[cid % len(COMMUNITY_COLORS)],
            "label": sanitize_label((community_labels or {}).get(cid, f"Community {cid}")),
            "count": len(order),
            "x": centres[p][0],
            "y": centres[p][1],
            "r": round(radius, 1),
            "k0": round(k0, 4),
            "size": community_node_size(len(order), max_count),
        })

    hyperedges = []
    for he in getattr(G, "graph", {}).get("hyperedges", []) or []:
        nodes = [index[n] for n in he.get("nodes", []) if n in index]
        if len(nodes) >= 2:
            hyperedges.append({
                "label": sanitize_label(he.get("label") or str(he.get("relation", "")).replace("_", " ")),
                "nodes": nodes,
            })

    return {
        "budget": limit,
        "step": expand_step(limit),
        "spacing": SPACING,
        "labels": labels,
        "comm": comm,
        "deg": deg,
        "file": file_col,
        "type": type_col,
        "files": files,
        "types": types,
        "rels": rels,
        "confs": confs,
        "edges": edges,
        "members": member_lists,
        "linked": linked_lists,
        "legend": legend,
        "learn": learn,
        "hyperedges": hyperedges,
    }


_EXPLORE_STYLES = """
  #explore-panel { padding: 10px 14px; border-bottom: 1px solid #2a2a4e; font-size: 12px; color: #aaa; }
  #explore-panel .hint { color: #777; font-size: 11px; margin-bottom: 8px; line-height: 1.45; }
  #explore-panel .row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .gx-btn { background: #0f0f1a; border: 1px solid #3a3a5e; color: #ccc; padding: 3px 8px; border-radius: 4px; font-size: 11px; cursor: pointer; }
  .gx-btn:hover { border-color: #4E79A7; color: #fff; }
  #drawn-count { margin-left: auto; color: #777; font-size: 11px; }
  #info-content .actions { display: flex; gap: 6px; flex-wrap: wrap; margin: 6px 0; }
  .search-meta { color: #777; font-size: 10px; margin-left: 4px; }
  .gx-select { background: #0f0f1a; border: 1px solid #3a3a5e; color: #ccc; padding: 2px 4px; border-radius: 4px; font-size: 11px; }
"""

# Plain string (not an f-string) so the JS keeps its own braces; the payload is
# substituted for __GRAPHIFY_DATA__.
_EXPLORE_SCRIPT = r"""<script>
const D = __GRAPHIFY_DATA__;

// HTML-escape helper — graph data only reaches innerHTML through this.
function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}

const N = D.labels.length;
const LABELS = D.labels, COMM = D.comm, DEG = D.deg, EDGES = D.edges;
const EC = EDGES.length / 4;
const LOWER = LABELS.map(s => s.toLowerCase());
const BUDGET = D.budget, STEP = D.step, SP = D.spacing;
const LEGEND = D.legend;
const LEG = new Map(LEGEND.map(c => [c.cid, c]));
const LEARN = D.learn || {};
const RING = { preferred: '#22c55e', contested: '#f59e0b' };
const RANK = new Int32Array(N);
const MEMBERS = new Map();
D.members.forEach(([cid, list]) => { MEMBERS.set(cid, list); list.forEach((i, r) => { RANK[i] = r; }); });
const HIDDEN = 0x7fffffff;
const LPOS = new Int32Array(N);   // node -> position of its community in LEGEND
LEGEND.forEach((c, p) => { for (const i of MEMBERS.get(c.cid) || []) LPOS[i] = p; });
const ADJ = new Array(N);
for (let i = 0; i < N; i++) ADJ[i] = [];
for (let k = 0; k < EC; k++) {
  const s = EDGES[4 * k], t = EDGES[4 * k + 1];
  ADJ[s].push(k);
  if (t !== s) ADJ[t].push(k);
}
const MAX_DEG = DEG.reduce((m, d) => Math.max(m, d), 1);

// Fixed home slot of every node: a sunflower spiral inside its community's
// disc. Which node gets which slot depends on the arrangement: "importance"
// puts the busiest at the centre, "links" keeps linked nodes near each other
// (both computed at export). Known without drawing the node.
const ARRANGEMENTS = { importance: D.members, links: D.linked || D.members };
const SLOT = new Int32Array(N);
const BYSLOT = new Map();   // community -> node indexes in slot order
let arrangement = 'importance';
function applyArrangement(name) {
  arrangement = ARRANGEMENTS[name] ? name : 'importance';
  ARRANGEMENTS[arrangement].forEach(([cid, list]) => {
    BYSLOT.set(cid, list);
    list.forEach((i, k) => { SLOT[i] = k; });
  });
}
try { applyArrangement(localStorage.getItem('graphify-arrange') || 'importance'); }
catch (e) { applyArrangement('importance'); }
function home(i) {
  const c = LEGEND[LPOS[i]];
  const k = SLOT[i];
  const r = SP * Math.sqrt(k + c.k0), th = k * 2.399963229728653;
  return { x: c.x + r * Math.cos(th), y: c.y + r * Math.sin(th) };
}

// ── What is drawn ────────────────────────────────────────────────────────────
// shown: community -> how many of its top-degree members are pinned open.
// loose: nodes pinned on their own (search hits, pulled-in neighbours).
// recent: LRU order over 'c:<cid>' / 'n:<idx>' pins; the oldest give way
//   first when a new pin needs room.
// inView: nodes drawn because their slot is on screen (recomputed on every
//   zoom/pan; never pinned, never evicts a pin).
const shown = new Map();
const loose = new Set();
const recent = new Map();
const inView = new Set();
const hiddenCommunities = new Set();

function touch(key) { recent.delete(key); recent.set(key, true); }
function colorOf(cid) { const c = LEG.get(cid); return c ? c.color : '#888888'; }
function viaShown(i) { const s = shown.get(COMM[i]); return s !== undefined && RANK[i] < s; }
function isPinned(i) { return viaShown(i) || loose.has(i); }
function isDrawn(i) { return !hiddenCommunities.has(COMM[i]) && (isPinned(i) || inView.has(i)); }
function ownerKey(i) { return viaShown(i) ? 'c:' + COMM[i] : 'n:' + i; }

// Members drawn per community, and the total including community nodes.
function countDrawn() {
  const per = new Map();
  let n = 0;
  const add = cid => { n++; per.set(cid, (per.get(cid) || 0) + 1); };
  for (const [cid, s] of shown) {
    if (hiddenCommunities.has(cid)) continue;
    n += s; per.set(cid, (per.get(cid) || 0) + s);
  }
  for (const i of loose) if (!hiddenCommunities.has(COMM[i]) && !viaShown(i)) add(COMM[i]);
  for (const i of inView) if (!hiddenCommunities.has(COMM[i]) && !isPinned(i)) add(COMM[i]);
  for (const c of LEGEND) {
    if (!hiddenCommunities.has(c.cid) && (per.get(c.cid) || 0) < c.count) n++;
  }
  return n;
}

function evict(key) {
  recent.delete(key);
  const id = Number(key.slice(2));
  if (key[0] === 'c') shown.delete(id); else loose.delete(id);
}

// Make room for a new pin: in-view nodes go first (the next view pass refills
// whatever room is left), then the least recently used pins.
function enforceBudget(protect) {
  if (countDrawn() > BUDGET) inView.clear();
  while (countDrawn() > BUDGET) {
    let victim = null;
    for (const key of recent.keys()) if (!protect.has(key)) { victim = key; break; }
    if (victim === null) break;
    evict(victim);
  }
  // Only protected pins left and still over (a community bigger than the
  // budget): pin fewer of its members.
  let over = countDrawn() - BUDGET;
  for (const key of protect) {
    if (over <= 0) break;
    if (key[0] !== 'c') continue;
    const cid = Number(key.slice(2));
    const s = shown.get(cid);
    if (s === undefined) continue;
    const cut = Math.min(s, over);
    if (s - cut > 0) shown.set(cid, s - cut); else { shown.delete(cid); recent.delete(key); }
    over -= cut;
  }
}

// ── vis.js views ─────────────────────────────────────────────────────────────
function nodeView(i) {
  const color = colorOf(COMM[i]);
  const deg = DEG[i];
  const p = home(i);
  const v = {
    id: 'n' + i, label: LABELS[i], title: LABELS[i], x: p.x, y: p.y,
    size: Math.round((4 + 8 * Math.sqrt(deg / MAX_DEG)) * 10) / 10,
    color: { background: color, border: color, highlight: { background: '#ffffff', border: color } },
    // Small labels only render once zoomed in (vis skips text under ~5px).
    font: { size: RANK[i] < 12 ? 12 : 4, color: '#ffffff' },
  };
  const L = LEARN[i];
  if (L) {
    let ring = RING[L[0]];
    if (ring) {
      if (L[1]) { ring = '#9ca3af'; v.shapeProperties = { borderDashes: [4, 4] }; }
      v.borderWidth = 3;
      v.color = { background: color, border: ring, highlight: { background: '#ffffff', border: ring } };
    }
    v.title = LABELS[i] + '\n' + L[2];
  }
  return v;
}

function commView(cid, remaining) {
  const c = LEG.get(cid);
  const color = colorOf(cid);
  const partial = remaining < c.count;
  return {
    id: 'c' + cid, x: c.x, y: c.y, fixed: true,
    label: partial ? `${c.label} (+${remaining} more)` : `${c.label} (${c.count})`,
    title: `${c.label}: ${c.count} nodes. Scroll in to see them, or double-click to pin the busiest open.`,
    shape: 'dot', size: c.size, borderWidth: 3,
    shapeProperties: { borderDashes: [6, 4] },
    color: { background: color + '66', border: color, highlight: { background: color, border: '#ffffff' } },
    font: { size: 14, color: '#ffffff' },
  };
}

function edgeView(k) {
  const conf = D.confs[EDGES[4 * k + 3]];
  const extracted = conf === 'EXTRACTED';
  return {
    id: 'e' + k, from: 'n' + EDGES[4 * k], to: 'n' + EDGES[4 * k + 1],
    title: `${D.rels[EDGES[4 * k + 2]]} [${conf}]`,
    dashes: !extracted, width: extracted ? 1.5 : 1,
    color: { opacity: extracted ? 0.6 : 0.3 },
    arrows: { to: { enabled: true, scaleFactor: 0.4 } },
  };
}

function aggView(id, from, to, count) {
  return {
    id, from, to,
    title: `${count} edge${count === 1 ? '' : 's'}`,
    dashes: false, width: Math.min(8, 1 + Math.log2(count)),
    color: { opacity: 0.3 },
    arrows: { to: { enabled: false } },
  };
}

const nodesDS = new vis.DataSet();
const edgesDS = new vis.DataSet();
const aggCounts = new Map();
const container = document.getElementById('graph');
const network = new vis.Network(container, { nodes: nodesDS, edges: edgesDS }, {
  physics: { enabled: false },
  interaction: { hover: true, tooltipDelay: 100, hideEdgesOnDrag: true, hideEdgesOnZoom: true, navigationButtons: false, keyboard: false },
  nodes: { shape: 'dot', borderWidth: 1.5 },
  edges: { smooth: false, selectionWidth: 3 },
});

// Reconcile the vis datasets with the drawn state.
function render() {
  const wantN = new Map();
  for (const [cid, s] of shown) {
    if (hiddenCommunities.has(cid)) continue;
    const list = MEMBERS.get(cid) || [];
    for (let r = 0; r < s && r < list.length; r++) wantN.set('n' + list[r], list[r]);
  }
  for (const i of loose) if (!hiddenCommunities.has(COMM[i])) wantN.set('n' + i, i);
  for (const i of inView) if (!hiddenCommunities.has(COMM[i])) wantN.set('n' + i, i);
  const per = new Map();
  for (const i of wantN.values()) per.set(COMM[i], (per.get(COMM[i]) || 0) + 1);
  const wantC = new Map();
  for (const c of LEGEND) {
    if (hiddenCommunities.has(c.cid)) continue;
    const remaining = c.count - (per.get(c.cid) || 0);
    if (remaining > 0) wantC.set('c' + c.cid, [c.cid, remaining]);
  }

  // Every edge lands on its endpoints' representatives: the node itself when
  // drawn, else its community node; edges touching a community node merge.
  // Numeric representatives keep this loop allocation-free: a drawn node is
  // its index (>= 0), a community node is -(legend position + 1).
  const drawn = new Uint8Array(N);
  for (const i of wantN.values()) drawn[i] = 1;
  const commRep = new Int32Array(LEGEND.length).fill(HIDDEN);
  LEGEND.forEach((c, p) => { if (wantC.has('c' + c.cid)) commRep[p] = -(p + 1); });
  const wantE = new Map();
  const aggNum = new Map();
  const W = N + LEGEND.length + 1;
  for (let k = 0; k < EC; k++) {
    const s = EDGES[4 * k], t = EDGES[4 * k + 1];
    const a = drawn[s] ? s : commRep[LPOS[s]];
    const b = drawn[t] ? t : commRep[LPOS[t]];
    if (a === HIDDEN || b === HIDDEN || a === b) continue;
    if (a >= 0 && b >= 0) { wantE.set('e' + k, k); continue; }
    const lo = a < b ? a : b, hi = a < b ? b : a;
    const key = (lo + LEGEND.length) * W + (hi + LEGEND.length);
    aggNum.set(key, (aggNum.get(key) || 0) + 1);
  }
  const visId = r => r >= 0 ? 'n' + r : 'c' + LEGEND[-r - 1].cid;
  const agg = new Map();
  for (const [key, count] of aggNum) {
    const lo = Math.floor(key / W) - LEGEND.length, hi = key % W - LEGEND.length;
    const from = visId(lo), to = visId(hi);
    agg.set('a' + from + '|' + to, [from, to, count]);
  }

  const removeN = nodesDS.getIds().filter(id => !wantN.has(id) && !wantC.has(id));
  const addN = [];
  for (const [id, i] of wantN) if (!nodesDS.get(id)) addN.push(nodeView(i));
  const addC = [], updC = [];
  for (const [id, [cid, remaining]] of wantC) (nodesDS.get(id) ? updC : addC).push(commView(cid, remaining));

  const removeE = edgesDS.getIds().filter(id => !wantE.has(id) && !agg.has(id));
  for (const id of removeE) aggCounts.delete(id);
  const addE = [], updE = [];
  for (const [id, k] of wantE) if (!edgesDS.get(id)) addE.push(edgeView(k));
  for (const [id, [from, to, count]] of agg) {
    const before = aggCounts.get(id);
    if (before === count) continue;
    aggCounts.set(id, count);
    (before === undefined ? addE : updE).push(aggView(id, from, to, count));
  }

  edgesDS.remove(removeE);
  nodesDS.remove(removeN);
  nodesDS.add(addN.concat(addC));
  nodesDS.update(updC);
  edgesDS.add(addE);
  edgesDS.update(updE);
  document.getElementById('drawn-count').textContent =
    `${wantN.size + wantC.size} / ${BUDGET} drawn`;
}

// ── Scroll / pan: draw what is in view ───────────────────────────────────────
// Once slots are at least MIN_SLOT_PX apart on screen (enough for nodes to show
// as dots; slots never overlap at any zoom), every member whose slot lies
// inside the viewport is drawn; if that is more than the room left after pins,
// the highest-degree ones win, so hubs appear first and the rest fill in as
// the user zooms closer. Zooming back out below the threshold returns to the
// community view.
const MIN_SLOT_PX = 2.5;
let autoZoom = true;
let detailTimer = null;
function scheduleDetail() {
  if (!autoZoom) return;
  clearTimeout(detailTimer);
  detailTimer = setTimeout(updateView, 120);
}

function viewBox() {
  const w = container.clientWidth, h = container.clientHeight;
  const a = network.DOMtoCanvas({ x: 0, y: 0 }), b = network.DOMtoCanvas({ x: w, y: h });
  return { x0: Math.min(a.x, b.x), y0: Math.min(a.y, b.y), x1: Math.max(a.x, b.x), y1: Math.max(a.y, b.y) };
}

// Members whose home slot lies inside the view box. Slot radius grows with
// slot index, so only the slot band between the box's nearest and farthest
// distance from each disc centre needs testing.
function membersInBox(vb) {
  const out = [];
  LEGEND.forEach(c => {
    if (hiddenCommunities.has(c.cid)) return;
    const dx = Math.max(vb.x0 - c.x, 0, c.x - vb.x1), dy = Math.max(vb.y0 - c.y, 0, c.y - vb.y1);
    const dmin = Math.hypot(dx, dy);
    if (dmin > c.r) return;
    const fx = Math.max(Math.abs(c.x - vb.x0), Math.abs(c.x - vb.x1));
    const fy = Math.max(Math.abs(c.y - vb.y0), Math.abs(c.y - vb.y1));
    const dmax = Math.min(c.r, Math.hypot(fx, fy));
    const list = BYSLOT.get(c.cid) || [];
    const lo = Math.max(0, Math.floor((dmin / SP) ** 2 - c.k0));
    const hi = Math.min(list.length - 1, Math.ceil((dmax / SP) ** 2 - c.k0));
    for (let k = lo; k <= hi; k++) {
      const p = home(list[k]);
      if (p.x >= vb.x0 && p.x <= vb.x1 && p.y >= vb.y0 && p.y <= vb.y1) out.push(list[k]);
    }
  });
  return out;
}

function updateView() {
  const before = new Set(inView);
  const next = [];
  inView.clear();
  if (autoZoom && network.getScale() * SP >= MIN_SLOT_PX) {
    const cands = membersInBox(viewBox()).filter(i => !isPinned(i));
    let room = BUDGET - countDrawn();
    if (cands.length > room) cands.sort((a, b) => (DEG[b] - DEG[a]) || (a - b));
    for (const i of cands) { if (room <= 0) break; next.push(i); room--; }
  }
  const same = next.length === before.size && next.every(i => before.has(i));
  next.forEach(i => inView.add(i));
  // Filling a community completely removes its node, which can leave the
  // count a little under budget, never over; trim the tail if it ever is.
  while (countDrawn() > BUDGET && next.length) inView.delete(next.pop());
  if (!same) render();
}

network.on('zoom', scheduleDetail);
network.on('dragEnd', scheduleDetail);

// Faint disc per community so the user can see where to scroll.
network.on('beforeDrawing', ctx => {
  const scale = network.getScale();
  ctx.save();
  for (const c of LEGEND) {
    if (hiddenCommunities.has(c.cid) || c.r * scale < 6) continue;
    ctx.beginPath();
    ctx.arc(c.x, c.y, c.r, 0, 2 * Math.PI);
    ctx.globalAlpha = 0.07;
    ctx.fillStyle = c.color;
    ctx.fill();
    ctx.globalAlpha = 0.35;
    ctx.lineWidth = 1.5 / scale;
    ctx.strokeStyle = c.color;
    ctx.stroke();
  }
  ctx.restore();
});

// ── Actions ──────────────────────────────────────────────────────────────────
function neighbours(i) {
  const seen = new Set();
  for (const k of ADJ[i]) {
    const s = EDGES[4 * k], t = EDGES[4 * k + 1];
    seen.add(s === i ? t : s);
  }
  seen.delete(i);
  return [...seen].sort((a, b) => DEG[b] - DEG[a]);
}

// After a pin changes, redraw and let the view pass refill any room left.
function afterPin() { render(); scheduleDetail(); }

function expandCommunity(cid) {
  const c = LEG.get(cid);
  if (!c) return;
  if (hiddenCommunities.has(cid)) setCommunityHidden(cid, false, true);
  shown.set(cid, Math.min(c.count, (shown.get(cid) || 0) + STEP));
  touch('c:' + cid);
  enforceBudget(new Set(['c:' + cid]));
  afterPin();
  showInfo('c' + cid);
}

function collapseCommunity(cid) {
  shown.delete(cid);
  recent.delete('c:' + cid);
  for (const i of [...loose]) if (COMM[i] === cid) { loose.delete(i); recent.delete('n:' + i); }
  afterPin();
  showInfo('c' + cid);
}

function collapseAll() {
  shown.clear(); loose.clear(); recent.clear(); inView.clear();
  afterPin();
  clearInfo();
}

function showNeighbours(i) {
  if (!isPinned(i)) loose.add(i);
  const own = ownerKey(i);
  touch(own);
  const protect = new Set([own]);
  for (const j of neighbours(i).filter(j => !isPinned(j) && !hiddenCommunities.has(COMM[j])).slice(0, STEP)) {
    loose.add(j); touch('n:' + j); protect.add('n:' + j);
  }
  enforceBudget(protect);
  afterPin();
  showInfo('n' + i);
}

function removeNode(i) {
  loose.delete(i);
  recent.delete('n:' + i);
  afterPin();
  clearInfo();
}

function focusIdx(i) {
  if (hiddenCommunities.has(COMM[i])) setCommunityHidden(COMM[i], false, true);
  if (!isPinned(i)) {
    loose.add(i);
    touch('n:' + i);
    enforceBudget(new Set(['n:' + i]));
  } else {
    touch(ownerKey(i));
  }
  render();
  network.focus('n' + i, { scale: Math.max(network.getScale(), 1.2), animation: false });
  scheduleDetail();
  network.selectNodes(['n' + i]);
  showInfo('n' + i);
}

// ── Side panel ───────────────────────────────────────────────────────────────
const infoEl = document.getElementById('info-content');
function clearInfo() { infoEl.innerHTML = '<span class="empty">Click a node to inspect it</span>'; }
function linkFor(j) {
  return `<span class="neighbor-link" style="border-left-color:${esc(colorOf(COMM[j]))}" data-nid="${j}">${esc(LABELS[j])}</span>`;
}
function btn(act, arg, text) {
  return `<button class="gx-btn" data-act="${act}" data-arg="${arg}">${esc(text)}</button>`;
}

function showInfo(id) {
  if (!id) { clearInfo(); return; }
  const num = Number(id.slice(1));
  if (id[0] === 'c') {
    const c = LEG.get(num);
    if (!c) return;
    const s = Math.min(shown.get(num) || 0, c.count);
    const actions = btn('zoomto', num, 'Zoom to')
      + (s < c.count ? btn('expand', num, s ? `Pin ${Math.min(STEP, c.count - s)} more` : `Pin busiest ${Math.min(STEP, c.count)}`) : '')
      + (s ? btn('collapse', num, 'Unpin') : '');
    const top = (MEMBERS.get(num) || []).slice(0, 50);
    infoEl.innerHTML = `
      <div class="field"><b>${esc(c.label)}</b></div>
      <div class="field">Community: ${c.count} nodes, ${s} pinned</div>
      <div class="actions">${actions}</div>
      <div class="field" style="margin-top:8px;color:#aaa;font-size:11px">Top members</div>
      <div id="neighbors-list">${top.map(linkFor).join('')}</div>`;
    return;
  }
  const i = num;
  const nb = neighbours(i);
  const hidden = nb.filter(j => !isDrawn(j)).length;
  const c = LEG.get(COMM[i]);
  const actions = (hidden ? btn('neighbours', i, `Show neighbours (${Math.min(hidden, STEP)})`) : '')
    + (shown.has(COMM[i]) ? btn('collapse', COMM[i], 'Unpin community') : '')
    + (loose.has(i) && !viaShown(i) ? btn('remove', i, 'Unpin') : '');
  const more = nb.length > 100 ? `<div class="field" style="color:#666;font-size:11px">…and ${nb.length - 100} more</div>` : '';
  infoEl.innerHTML = `
    <div class="field"><b>${esc(LABELS[i])}</b></div>
    <div class="field">Type: ${esc(D.types[D.type[i]] || 'unknown')}</div>
    <div class="field">Community: <span class="neighbor-link" style="display:inline;border-left-color:${esc(colorOf(COMM[i]))}" data-cid="${COMM[i]}">${esc(c ? c.label : COMM[i])}</span></div>
    <div class="field">Source: ${esc(D.files[D.file[i]] || '-')}</div>
    <div class="field">Degree: ${DEG[i]}</div>
    <div class="actions">${actions}</div>
    ${nb.length ? `<div class="field" style="margin-top:8px;color:#aaa;font-size:11px">Neighbors (${nb.length})</div><div id="neighbors-list">${nb.slice(0, 100).map(linkFor).join('')}</div>${more}` : ''}`;
}

function zoomToCommunity(cid) {
  const c = LEG.get(cid);
  if (!c) return;
  const w = container.clientWidth || 800, h = container.clientHeight || 600;
  const scale = Math.max(MIN_SLOT_PX / SP, 0.9 * Math.min(w, h) / (2 * c.r));
  network.moveTo({ position: { x: c.x, y: c.y }, scale, animation: false });
  scheduleDetail();
}

// Delegated listeners read indexes back from data attributes rather than
// inline handlers, so no graph text is ever parsed as script (#1838).
document.addEventListener('click', e => {
  const link = e.target.closest('.neighbor-link');
  if (link && link.dataset.nid !== undefined) { focusIdx(Number(link.dataset.nid)); return; }
  if (link && link.dataset.cid !== undefined) { showInfo('c' + Number(link.dataset.cid)); return; }
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const arg = Number(b.dataset.arg);
  switch (b.dataset.act) {
    case 'expand': expandCommunity(arg); break;
    case 'collapse': collapseCommunity(arg); break;
    case 'neighbours': showNeighbours(arg); break;
    case 'remove': removeNode(arg); break;
    case 'zoomto': zoomToCommunity(arg); break;
    case 'collapse-all': collapseAll(); break;
    case 'fit': network.fit({ animation: false }); scheduleDetail(); break;
  }
});

network.on('click', params => {
  if (params.nodes.length > 0) showInfo(params.nodes[0]); else clearInfo();
});
network.on('doubleClick', params => {
  if (!params.nodes.length) return;
  const id = params.nodes[0];
  if (id[0] === 'c') expandCommunity(Number(id.slice(1)));
  else showNeighbours(Number(id.slice(1)));
});
network.on('hoverNode', () => { container.style.cursor = 'pointer'; });
network.on('blurNode', () => { container.style.cursor = 'default'; });

// Search runs over every node, drawn or not; picking a hit draws it.
const searchInput = document.getElementById('search');
const searchResults = document.getElementById('search-results');
searchInput.addEventListener('input', () => {
  const q = searchInput.value.toLowerCase().trim();
  searchResults.innerHTML = '';
  if (!q) { searchResults.style.display = 'none'; return; }
  const matches = [];
  for (let i = 0; i < N && matches.length < 20; i++) if (LOWER[i].includes(q)) matches.push(i);
  if (!matches.length) { searchResults.style.display = 'none'; return; }
  searchResults.style.display = 'block';
  matches.forEach(i => {
    const el = document.createElement('div');
    el.className = 'search-item';
    el.textContent = LABELS[i];
    const meta = document.createElement('span');
    meta.className = 'search-meta';
    const c = LEG.get(COMM[i]);
    meta.textContent = c ? c.label : '';
    el.appendChild(meta);
    el.style.borderLeft = `3px solid ${colorOf(COMM[i])}`;
    el.style.paddingLeft = '8px';
    el.onclick = () => {
      focusIdx(i);
      searchResults.style.display = 'none';
      searchInput.value = '';
    };
    searchResults.appendChild(el);
  });
});
document.addEventListener('click', e => {
  if (!searchResults.contains(e.target) && e.target !== searchInput)
    searchResults.style.display = 'none';
});

// ── Community filter ─────────────────────────────────────────────────────────
const selectAllCb = document.getElementById('select-all-cb');
const legendRows = new Map();
function updateSelectAllState() {
  const hidden = hiddenCommunities.size;
  selectAllCb.checked = hidden === 0;
  selectAllCb.indeterminate = hidden > 0 && hidden < LEGEND.length;
}
function setCommunityHidden(cid, hide, skipRender) {
  if (hide) hiddenCommunities.add(cid); else hiddenCommunities.delete(cid);
  const row = legendRows.get(cid);
  if (row) { row.cb.checked = !hide; row.item.classList.toggle('dimmed', hide); }
  updateSelectAllState();
  if (!skipRender) afterPin();
}
function toggleAllCommunities(hide) {
  LEGEND.forEach(c => setCommunityHidden(c.cid, hide, true));
  afterPin();
}
const legendEl = document.getElementById('legend');
LEGEND.forEach(c => {
  const item = document.createElement('div');
  item.className = 'legend-item';
  const cb = document.createElement('input');
  cb.type = 'checkbox';
  cb.className = 'legend-cb';
  cb.checked = true;
  cb.addEventListener('change', e => { e.stopPropagation(); setCommunityHidden(c.cid, !cb.checked); });
  const dot = document.createElement('div');
  dot.className = 'legend-dot';
  dot.style.background = c.color;
  const label = document.createElement('span');
  label.className = 'legend-label';
  label.textContent = c.label;
  const count = document.createElement('span');
  count.className = 'legend-count';
  count.textContent = c.count;
  item.append(cb, dot, label, count);
  item.onclick = e => {
    if (e.target === cb) return;
    cb.checked = !cb.checked;
    cb.dispatchEvent(new Event('change'));
  };
  legendRows.set(c.cid, { item, cb });
  legendEl.appendChild(item);
});

// Switching arrangement moves every drawn member to its new slot and
// recomputes what is in view; the choice is remembered for next time.
function setArrangement(name) {
  applyArrangement(name);
  arrangeSel.value = arrangement;
  try { localStorage.setItem('graphify-arrange', arrangement); } catch (e) {}
  const moved = [];
  for (const id of nodesDS.getIds()) if (id[0] === 'n') moved.push({ id, ...home(Number(id.slice(1))) });
  nodesDS.update(moved);
  updateView();
}
const arrangeSel = document.getElementById('arrange');
arrangeSel.value = arrangement;
arrangeSel.addEventListener('change', e => setArrangement(e.target.value));

document.getElementById('auto-zoom').addEventListener('change', e => {
  autoZoom = e.target.checked;
  if (!autoZoom) { inView.clear(); render(); } else scheduleDetail();
});

// Hyperedges follow their members to whatever represents them right now.
function hyperMemberIds(h) {
  const out = new Set();
  for (const i of h.nodes) {
    if (nodesDS.get('n' + i)) out.add('n' + i);
    else if (nodesDS.get('c' + COMM[i])) out.add('c' + COMM[i]);
  }
  return [...out];
}

render();
network.fit({ animation: false });
</script>"""


def write_explorable_html(
    G: nx.Graph,
    communities: dict[int, list[str]],
    output_path: str,
    community_labels: dict[int, str] | None,
    limit: int,
    learning_overlay: dict | None = None,
) -> None:
    payload = build_explorable_payload(G, communities, community_labels, limit, learning_overlay)
    title = _html.escape(sanitize_label(_html_document_title(output_path)))
    n_comms = len(payload["legend"])
    stats = (
        f"{G.number_of_nodes()} nodes &middot; {G.number_of_edges()} edges &middot; "
        f"{n_comms} communities"
    )
    styles = _html_styles().replace("</style>", _EXPLORE_STYLES + "</style>")
    script = _EXPLORE_SCRIPT.replace("__GRAPHIFY_DATA__", _js_safe(payload))
    hyper = _hyperedge_script(_js_safe(payload["hyperedges"]), member_ids_js="hyperMemberIds(h)")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>graphify - {title}</title>
<script src="https://unpkg.com/vis-network@9.1.6/standalone/umd/vis-network.min.js"
        integrity="sha384-Ux6phic9PEHJ38YtrijhkzyJ8yQlH8i/+buBR8s3mAZOJrP1gwyvAcIYl3GWtpX1"
        crossorigin="anonymous"></script>
{styles}
</head>
<body>
<div id="graph"></div>
<div id="sidebar">
  <div id="search-wrap">
    <input id="search" type="text" placeholder="Search all {G.number_of_nodes()} nodes..." autocomplete="off">
    <div id="search-results"></div>
  </div>
  <div id="explore-panel">
    <div class="hint">Large graph: at most {limit} nodes are drawn at once. Each circle is a community.
      Scroll to zoom in and the nodes in view appear (busiest first); pan to move through them,
      zoom out to return to communities. Double-click a community to pin its busiest nodes open,
      or a node to bring in its neighbours.</div>
    <div class="row" style="margin-bottom:6px">
      <label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" id="auto-zoom" checked> Show nodes in view</label>
    </div>
    <div class="row" style="margin-bottom:6px">
      <label for="arrange">Inside communities:</label>
      <select id="arrange" class="gx-select">
        <option value="importance">busiest at the centre</option>
        <option value="links">linked nodes together</option>
      </select>
    </div>
    <div class="row">
      <button class="gx-btn" data-act="collapse-all" data-arg="0">Unpin all</button>
      <button class="gx-btn" data-act="fit" data-arg="0">Fit</button>
      <span id="drawn-count"></span>
    </div>
  </div>
  <div id="info-panel">
    <h3>Node Info</h3>
    <div id="info-content"><span class="empty">Click a node to inspect it</span></div>
  </div>
  <div id="legend-wrap">
    <h3>Communities</h3>
    <div id="legend-controls">
      <label><input type="checkbox" id="select-all-cb" checked onchange="toggleAllCommunities(!this.checked)">Select All</label>
    </div>
    <div id="legend"></div>
  </div>
  <div id="stats">{stats}</div>
</div>
{script}
{hyper}
</body>
</html>"""
    Path(output_path).write_text(html, encoding="utf-8")  # nosec
