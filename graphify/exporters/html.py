"""html — moved verbatim from graphify/export.py."""
from __future__ import annotations

from graphify.exporters.base import COMMUNITY_COLORS  # noqa: E402,F401
from pathlib import Path
import html as _html
from graphify.analyze import _node_community_map
import json
import networkx as nx
from graphify.security import sanitize_label


MAX_NODES_FOR_VIZ = 5_000

def _search_control_html(search_index_path: str) -> str:
    """Generate HTML/CSS/JS for a standalone search control.

    Args:
        search_index_path: Relative path from the page to search-index.json

    Returns:
        HTML string containing inline styles and script for search functionality.
        Works offline with no external dependencies.
    """
    return f"""
<div id="search-container">
  <input type="text" id="search-box" placeholder="Search symbols, scopes, communities..." />
  <div id="search-results"></div>
</div>

<style>
  #search-container {{
    max-width: 600px;
    margin: 0 auto 2rem;
    position: relative;
  }}
  #search-box {{
    width: 100%;
    background: #1a1a2e;
    border: 1px solid #3a3a5e;
    color: #e0e0e0;
    padding: 10px 14px;
    border-radius: 6px;
    font-size: 14px;
    outline: none;
    font-family: inherit;
  }}
  #search-box:focus {{
    border-color: #4E79A7;
  }}
  #search-results {{
    position: absolute;
    top: 100%;
    left: 0;
    right: 0;
    background: #1a1a2e;
    border: 1px solid #3a3a5e;
    border-top: none;
    border-radius: 0 0 6px 6px;
    max-height: 400px;
    overflow-y: auto;
    display: none;
    z-index: 1000;
    margin-top: -1px;
  }}
  #search-results.visible {{
    display: block;
  }}
  .search-result-item {{
    padding: 8px 14px;
    cursor: pointer;
    border-bottom: 1px solid #2a2a4e;
    transition: background 0.1s ease;
  }}
  .search-result-item:last-child {{
    border-bottom: none;
  }}
  .search-result-item:hover {{
    background: #2a2a4e;
  }}
  .search-result-name {{
    color: #e0e0e0;
    font-weight: 500;
    margin-bottom: 2px;
  }}
  .search-result-meta {{
    color: #888;
    font-size: 12px;
  }}
  .search-result-kind {{
    display: inline-block;
    padding: 2px 6px;
    border-radius: 3px;
    font-size: 11px;
    margin-right: 6px;
    font-weight: 500;
  }}
  .search-result-kind.symbol {{
    background: #4E79A7;
    color: #fff;
  }}
  .search-result-kind.community {{
    background: #A76E4E;
    color: #fff;
  }}
  .search-result-kind.scope {{
    background: #4EA77E;
    color: #fff;
  }}
  .search-no-results {{
    padding: 14px;
    color: #888;
    text-align: center;
    font-size: 13px;
  }}
</style>

<script>
(function() {{
  const searchBox = document.getElementById('search-box');
  const searchResults = document.getElementById('search-results');
  let searchIndex = null;

  // Load search index
  fetch('{search_index_path}')
    .then(resp => resp.json())
    .then(data => {{
      searchIndex = data;
    }})
    .catch(err => {{
      console.warn('Search index not available:', err);
    }});

  // Search function
  function performSearch(query) {{
    if (!searchIndex || !query.trim()) {{
      searchResults.innerHTML = '';
      searchResults.classList.remove('visible');
      return;
    }}

    const q = query.toLowerCase();
    const matches = searchIndex.records
      .filter(r => r.name.toLowerCase().includes(q))
      .slice(0, 50); // Limit to 50 results

    if (matches.length === 0) {{
      searchResults.innerHTML = '<div class="search-no-results">No results found</div>';
      searchResults.classList.add('visible');
      return;
    }}

    searchResults.innerHTML = matches.map(r => `
      <div class="search-result-item" data-url="${{r.target_page}}">
        <div class="search-result-name">${{escapeHtml(r.name)}}</div>
        <div class="search-result-meta">
          <span class="search-result-kind ${{r.kind}}">${{r.kind}}</span>
          <span>${{escapeHtml(r.scope_slug)}}</span>
        </div>
      </div>
    `).join('');

    searchResults.classList.add('visible');

    // Add click handlers
    searchResults.querySelectorAll('.search-result-item').forEach(item => {{
      item.addEventListener('click', () => {{
        window.location.href = item.dataset.url;
      }});
    }});
  }}

  function escapeHtml(text) {{
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }}

  // Event listeners
  searchBox.addEventListener('input', (e) => {{
    performSearch(e.target.value);
  }});

  // Close results when clicking outside
  document.addEventListener('click', (e) => {{
    if (!searchBox.contains(e.target) && !searchResults.contains(e.target)) {{
      searchResults.classList.remove('visible');
    }}
  }});

  // Prevent closing when clicking inside search box
  searchBox.addEventListener('click', (e) => {{
    e.stopPropagation();
    if (searchBox.value.trim()) {{
      performSearch(searchBox.value);
    }}
  }});
}})();
</script>
"""

def _viz_node_limit() -> int:
    """Return the effective viz node limit, honoring GRAPHIFY_VIZ_NODE_LIMIT env var.

    Falls back to MAX_NODES_FOR_VIZ when the env var is unset, empty, or non-integer.
    Set to 0 to disable HTML viz unconditionally (useful for CI runners).
    """
    import os
    raw = os.environ.get("GRAPHIFY_VIZ_NODE_LIMIT")
    if raw is None or not raw.strip():
        return MAX_NODES_FOR_VIZ
    try:
        return int(raw)
    except ValueError:
        return MAX_NODES_FOR_VIZ

def _html_styles() -> str:
    return """<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #0f0f1a; color: #e0e0e0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; display: flex; height: 100vh; overflow: hidden; }
  #graph { flex: 1; }
  #sidebar { width: 280px; background: #1a1a2e; border-left: 1px solid #2a2a4e; display: flex; flex-direction: column; overflow: hidden; }
  #search-wrap { padding: 12px; border-bottom: 1px solid #2a2a4e; }
  #search { width: 100%; background: #0f0f1a; border: 1px solid #3a3a5e; color: #e0e0e0; padding: 7px 10px; border-radius: 6px; font-size: 13px; outline: none; }
  #search:focus { border-color: #4E79A7; }
  #search-results { max-height: 140px; overflow-y: auto; padding: 4px 12px; border-bottom: 1px solid #2a2a4e; display: none; }
  .search-item { padding: 4px 6px; cursor: pointer; border-radius: 4px; font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .search-item:hover { background: #2a2a4e; }
  #info-panel { padding: 14px; border-bottom: 1px solid #2a2a4e; min-height: 140px; }
  #info-panel h3 { font-size: 13px; color: #aaa; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.05em; }
  #info-content { font-size: 13px; color: #ccc; line-height: 1.6; }
  #info-content .field { margin-bottom: 5px; }
  #info-content .field b { color: #e0e0e0; }
  #info-content .empty { color: #555; font-style: italic; }
  .neighbor-link { display: block; padding: 2px 6px; margin: 2px 0; border-radius: 3px; cursor: pointer; font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; border-left: 3px solid #333; }
  .neighbor-link:hover { background: #2a2a4e; }
  #neighbors-list { max-height: 160px; overflow-y: auto; margin-top: 4px; }
  #legend-wrap { flex: 1; overflow-y: auto; padding: 12px; }
  #legend-wrap h3 { font-size: 13px; color: #aaa; margin-bottom: 10px; text-transform: uppercase; letter-spacing: 0.05em; }
  .legend-item { display: flex; align-items: center; gap: 8px; padding: 4px 0; cursor: pointer; border-radius: 4px; font-size: 12px; }
  .legend-item:hover { background: #2a2a4e; padding-left: 4px; }
  .legend-item.dimmed { opacity: 0.35; }
  .legend-dot { width: 12px; height: 12px; border-radius: 50%; flex-shrink: 0; }
  .legend-label { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .legend-count { color: #666; font-size: 11px; }
  #stats { padding: 10px 14px; border-top: 1px solid #2a2a4e; font-size: 11px; color: #555; }
  #legend-controls { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; padding: 4px 0; }
  #legend-controls label { display: flex; align-items: center; gap: 6px; cursor: pointer; font-size: 12px; color: #aaa; user-select: none; }
  #legend-controls label:hover { color: #e0e0e0; }
  .legend-cb, #select-all-cb { appearance: none; -webkit-appearance: none; width: 14px; height: 14px; border: 1.5px solid #3a3a5e; border-radius: 3px; background: #0f0f1a; cursor: pointer; position: relative; flex-shrink: 0; }
  .legend-cb:checked, #select-all-cb:checked { background: #4E79A7; border-color: #4E79A7; }
  .legend-cb:checked::after, #select-all-cb:checked::after { content: ''; position: absolute; left: 3.5px; top: 1px; width: 4px; height: 7px; border: solid #fff; border-width: 0 2px 2px 0; transform: rotate(45deg); }
  #select-all-cb:indeterminate { background: #4E79A7; border-color: #4E79A7; }
  #select-all-cb:indeterminate::after { content: ''; position: absolute; left: 2px; top: 5px; width: 8px; height: 2px; background: #fff; border: none; transform: none; }
</style>"""

def _hyperedge_script(hyperedges_json: str) -> str:
    return f"""<script>
// Render hyperedges as shaded regions
const hyperedges = {hyperedges_json};
// afterDrawing passes ctx already transformed to network coordinate space.
// Draw node positions raw — no manual pan/zoom/DPR math needed.

// Andrew's monotone chain. Returns the hull in counter-clockwise order, which
// is what the perimeter must be traced in. Collinear and duplicate points
// collapse to the extremes, so degenerate member sets render as a segment
// rather than a zero-area crossed path.
function convexHull(pts) {{
    const p = pts.slice().sort((a, b) => (a.x - b.x) || (a.y - b.y));
    if (p.length < 3) return p;
    const cross = (o, a, b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
    const build = seq => {{
        const out = [];
        for (const q of seq) {{
            while (out.length >= 2 && cross(out[out.length - 2], out[out.length - 1], q) <= 0) out.pop();
            out.push(q);
        }}
        out.pop();
        return out;
    }};
    const hull = build(p).concat(build(p.slice().reverse()));
    return hull.length >= 3 ? hull : p;
}}
network.on('afterDrawing', function(ctx) {{
    hyperedges.forEach(h => {{
        const positions = h.nodes
            .map(nid => network.getPositions([nid])[nid])
            .filter(p => p !== undefined);
        if (positions.length < 2) return;
        ctx.save();
        ctx.globalAlpha = 0.12;
        ctx.fillStyle = '#6366f1';
        ctx.strokeStyle = '#6366f1';
        ctx.lineWidth = 2;
        ctx.beginPath();
        // Centroid and expanded hull in network coordinates.
        // The perimeter must follow hull order, not h.nodes order: tracing the
        // raw member order self-intersects whenever the layout does not happen
        // to place members in angular order, filling as crossed wedges.
        const cx = positions.reduce((s, p) => s + p.x, 0) / positions.length;
        const cy = positions.reduce((s, p) => s + p.y, 0) / positions.length;
        const hull = convexHull(positions);
        const expanded = hull.map(p => ({{
            x: cx + (p.x - cx) * 1.15,
            y: cy + (p.y - cy) * 1.15
        }}));
        ctx.moveTo(expanded[0].x, expanded[0].y);
        expanded.slice(1).forEach(p => ctx.lineTo(p.x, p.y));
        ctx.closePath();
        ctx.fill();
        ctx.globalAlpha = 0.4;
        ctx.stroke();
        // Label
        ctx.globalAlpha = 0.8;
        ctx.fillStyle = '#4f46e5';
        ctx.font = 'bold 11px sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText(h.label, cx, cy - 5);
        ctx.restore();
    }});
}});
</script>"""

def _html_script(nodes_json: str, edges_json: str, legend_json: str) -> str:
    return f"""<script>
const RAW_NODES = {nodes_json};
const RAW_EDGES = {edges_json};
const LEGEND = {legend_json};

// HTML-escape helper — prevents XSS when injecting graph data into innerHTML
function esc(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}}

// Build vis datasets
const nodesDS = new vis.DataSet(RAW_NODES.map(n => ({{
  id: n.id, label: n.label, color: n.color, size: n.size,
  font: n.font, title: n.title,
  _community: n.community, _community_name: n.community_name,
  _source_file: n.source_file, _file_type: n.file_type, _degree: n.degree,
}})));

const edgesDS = new vis.DataSet(RAW_EDGES.map((e, i) => ({{
  id: i, from: e.from, to: e.to,
  label: '',
  title: e.title,
  dashes: e.dashes,
  width: e.width,
  color: e.color,
  arrows: {{ to: {{ enabled: true, scaleFactor: 0.5 }} }},
}})));

const container = document.getElementById('graph');
const network = new vis.Network(container, {{ nodes: nodesDS, edges: edgesDS }}, {{
  physics: {{
    enabled: true,
    solver: 'forceAtlas2Based',
    forceAtlas2Based: {{
      gravitationalConstant: -60,
      centralGravity: 0.005,
      springLength: 120,
      springConstant: 0.08,
      damping: 0.4,
      avoidOverlap: 0.8,
    }},
    stabilization: {{ iterations: 200, fit: true }},
  }},
  interaction: {{
    hover: true,
    tooltipDelay: 100,
    hideEdgesOnDrag: true,
    navigationButtons: false,
    keyboard: false,
  }},
  nodes: {{ shape: 'dot', borderWidth: 1.5 }},
  edges: {{ smooth: {{ type: 'continuous', roundness: 0.2 }}, selectionWidth: 3 }},
}});

network.once('stabilizationIterationsDone', () => {{
  network.setOptions({{ physics: {{ enabled: false }} }});
}});

function showInfo(nodeId) {{
  const n = nodesDS.get(nodeId);
  if (!n) return;
  const neighborIds = network.getConnectedNodes(nodeId);
  const neighborItems = neighborIds.map(nid => {{
    const nb = nodesDS.get(nid);
    const color = nb ? nb.color.background : '#555';
    return `<span class="neighbor-link" style="border-left-color:${{esc(color)}}" data-nid="${{esc(nid)}}">${{esc(nb ? nb.label : nid)}}</span>`;
  }}).join('');
  document.getElementById('info-content').innerHTML = `
    <div class="field"><b>${{esc(n.label)}}</b></div>
    <div class="field">Type: ${{esc(n._file_type || 'unknown')}}</div>
    <div class="field">Community: ${{esc(n._community_name)}}</div>
    <div class="field">Source: ${{esc(n._source_file || '-')}}</div>
    <div class="field">Degree: ${{n._degree}}</div>
    ${{neighborIds.length ? `<div class="field" style="margin-top:8px;color:#aaa;font-size:11px">Neighbors (${{neighborIds.length}})</div><div id="neighbors-list">${{neighborItems}}</div>` : ''}}
  `;
}}

function focusNode(nodeId) {{
  network.focus(nodeId, {{ scale: 1.4, animation: true }});
  network.selectNodes([nodeId]);
  showInfo(nodeId);
}}

// Neighbor links use a data attribute + one delegated listener rather than an
// inline onclick. A node id/label sourced from a document or a scraped URL
// (graphify add) can contain a double-quote; dropping the stringified id
// unescaped into a quoted onclick both broke every link and allowed a hostile
// source to inject an event handler into the local report (stored XSS, #1838).
// esc() on data-nid keeps the value inside the attribute; the listener reads it
// back verbatim. Bound to document so it survives the innerHTML rebuild that
// recreates #neighbors-list on each showInfo().
document.addEventListener('click', e => {{
  const el = e.target.closest('.neighbor-link');
  if (el && el.dataset.nid !== undefined) focusNode(el.dataset.nid);
}});

// Track hovered node — hover detection is more reliable than click params
let hoveredNodeId = null;
network.on('hoverNode', params => {{
  hoveredNodeId = params.node;
  container.style.cursor = 'pointer';
}});
network.on('blurNode', () => {{
  hoveredNodeId = null;
  container.style.cursor = 'default';
}});
container.addEventListener('click', () => {{
  if (hoveredNodeId !== null) {{
    showInfo(hoveredNodeId);
    network.selectNodes([hoveredNodeId]);
  }}
}});
network.on('click', params => {{
  if (params.nodes.length > 0) {{
    showInfo(params.nodes[0]);
  }} else if (hoveredNodeId === null) {{
    document.getElementById('info-content').innerHTML = '<span class="empty">Click a node to inspect it</span>';
  }}
}});

const searchInput = document.getElementById('search');
const searchResults = document.getElementById('search-results');
searchInput.addEventListener('input', () => {{
  const q = searchInput.value.toLowerCase().trim();
  searchResults.innerHTML = '';
  if (!q) {{ searchResults.style.display = 'none'; return; }}
  const matches = RAW_NODES.filter(n => n.label.toLowerCase().includes(q)).slice(0, 20);
  if (!matches.length) {{ searchResults.style.display = 'none'; return; }}
  searchResults.style.display = 'block';
  matches.forEach(n => {{
    const el = document.createElement('div');
    el.className = 'search-item';
    el.textContent = n.label;
    el.style.borderLeft = `3px solid ${{n.color.background}}`;
    el.style.paddingLeft = '8px';
    el.onclick = () => {{
      network.focus(n.id, {{ scale: 1.5, animation: true }});
      network.selectNodes([n.id]);
      showInfo(n.id);
      searchResults.style.display = 'none';
      searchInput.value = '';
    }};
    searchResults.appendChild(el);
  }});
}});
document.addEventListener('click', e => {{
  if (!searchResults.contains(e.target) && e.target !== searchInput)
    searchResults.style.display = 'none';
}});

const hiddenCommunities = new Set();

const selectAllCb = document.getElementById('select-all-cb');

function updateSelectAllState() {{
  const total = LEGEND.length;
  const hidden = hiddenCommunities.size;
  selectAllCb.checked = hidden === 0;
  selectAllCb.indeterminate = hidden > 0 && hidden < total;
}}

function toggleAllCommunities(hide) {{
  document.querySelectorAll('.legend-item').forEach(item => {{
    hide ? item.classList.add('dimmed') : item.classList.remove('dimmed');
  }});
  document.querySelectorAll('.legend-cb').forEach(cb => {{
    cb.checked = !hide;
  }});
  LEGEND.forEach(c => {{
    if (hide) hiddenCommunities.add(c.cid); else hiddenCommunities.delete(c.cid);
  }});
  const updates = RAW_NODES.map(n => ({{ id: n.id, hidden: hide }}));
  nodesDS.update(updates);
  updateSelectAllState();
}}

const legendEl = document.getElementById('legend');
LEGEND.forEach(c => {{
  const item = document.createElement('div');
  item.className = 'legend-item';
  const cb = document.createElement('input');
  cb.type = 'checkbox';
  cb.className = 'legend-cb';
  cb.checked = true;
  cb.addEventListener('change', (e) => {{
    e.stopPropagation();
    if (cb.checked) {{
      hiddenCommunities.delete(c.cid);
      item.classList.remove('dimmed');
    }} else {{
      hiddenCommunities.add(c.cid);
      item.classList.add('dimmed');
    }}
    const updates = RAW_NODES
      .filter(n => n.community === c.cid)
      .map(n => ({{ id: n.id, hidden: !cb.checked }}));
    nodesDS.update(updates);
    updateSelectAllState();
  }});
  item.innerHTML = `<div class="legend-dot" style="background:${{c.color}}"></div>
    <span class="legend-label">${{c.label}}</span>
    <span class="legend-count">${{c.count}}</span>`;
  item.prepend(cb);
  item.onclick = (e) => {{
    if (e.target === cb) return;
    cb.checked = !cb.checked;
    cb.dispatchEvent(new Event('change'));
  }};
  legendEl.appendChild(item);
}});
</script>"""


def _html_document_title(output_path: str) -> str:
    """Return a portable label for the graph.html <title>.

    Tracked artifacts must not embed the generator host absolute path
    (regression of #433; reported again as #2598 on Windows). Keep from the
    configured output-dir bare name (``graphify-out`` / ``GRAPHIFY_OUT``
    basename) onward — portable in every case; otherwise fall back to a
    cwd-relative label, and finally the filename only.
    """
    from graphify.paths import GRAPHIFY_OUT_NAME

    raw = str(output_path).replace("\\", "/")
    # Drop Windows drive prefix so Path parts are comparable on any OS.
    if len(raw) >= 3 and raw[1] == ":" and raw[0].isalpha() and raw[2] == "/":
        raw = raw[2:]  # "/Users/..." style after drive strip
    p = Path(raw)

    parts = list(Path(raw).parts)
    # Path("C:/Users/..") on POSIX may keep "C:" as first part — strip it.
    if parts and len(parts[0]) == 2 and parts[0][1] == ":" and parts[0][0].isalpha():
        parts = parts[1:]
    # Prefer keeping from the output-dir marker onward: portable in every
    # case, whereas a cwd-relative path still leaks host/user segments when
    # the graph is built from a directory ABOVE the project (#2598 follow-up).
    marker = GRAPHIFY_OUT_NAME
    for i, part in enumerate(parts):
        if part == marker or part.startswith("graphify-out"):
            return "/".join(parts[i:])

    # No standard out-dir marker (fully custom output path): fall back to a
    # cwd-relative label when the target is under cwd, else the bare filename.
    try:
        resolved = p if p.is_absolute() else (Path.cwd() / p)
        rel = resolved.resolve().relative_to(Path.cwd().resolve())
        label = rel.as_posix()
        if label and label != ".":
            return label
    except (ValueError, OSError, RuntimeError):
        pass

    name = p.name
    return name if name else "graph.html"

def to_html(
    G: nx.Graph,
    communities: dict[int, list[str]],
    output_path: str,
    community_labels: dict[int, str] | None = None,
    member_counts: dict[int, int] | None = None,
    node_limit: int | None = None,
    learning_overlay: dict | None = None,
) -> None:
    """Generate an interactive vis.js HTML visualization of the graph.

    Features: node size by degree, click-to-inspect panel, search box,
    community filter, physics clustering by community, confidence-styled edges.
    Raises ValueError if graph exceeds MAX_NODES_FOR_VIZ.

    If member_counts is provided (aggregated community view), node sizes are
    based on community member counts rather than graph degree.

    If node_limit is set and the graph exceeds it, automatically builds an
    aggregated community-level meta-graph instead of raising ValueError.
    """
    limit = node_limit if node_limit is not None else _viz_node_limit()
    if G.number_of_nodes() > limit:
        if node_limit is not None:
            # Build aggregated community meta-graph
            from collections import Counter as _Counter
            import networkx as _nx
            print(f"Graph has {G.number_of_nodes()} nodes (above {limit} limit). Building aggregated community view...")
            node_to_community = {nid: cid for cid, members in communities.items() for nid in members}
            meta = _nx.Graph()
            for cid, members in communities.items():
                meta.add_node(str(cid), label=(community_labels or {}).get(cid, f"Community {cid}"))
            edge_counts = _Counter()
            for u, v in G.edges():
                cu, cv = node_to_community.get(u), node_to_community.get(v)
                if cu is not None and cv is not None and cu != cv:
                    edge_counts[(min(cu, cv), max(cu, cv))] += 1
            for (cu, cv), w in edge_counts.items():
                meta.add_edge(str(cu), str(cv), weight=w,
                              relation=f"{w} cross-community edges", confidence="AGGREGATED")
            if meta.number_of_nodes() <= 1:
                print("Single community - aggregated view not useful. Skipping graph.html.")
                return
            meta_communities = {cid: [str(cid)] for cid in communities}
            mc = {cid: len(members) for cid, members in communities.items()}
            # Remap hyperedges from semantic node IDs to community IDs
            raw_hyperedges = G.graph.get("hyperedges", [])
            if raw_hyperedges:
                remapped = []
                for he in raw_hyperedges:
                    he_members = he.get("nodes", [])
                    comm_ids, seen = [], set()
                    for nid in he_members:
                        c = node_to_community.get(nid)
                        if c is None:
                            continue
                        s = str(c)
                        if s in seen:
                            continue
                        seen.add(s)
                        comm_ids.append(s)
                    if len(comm_ids) < 2:
                        continue
                    remapped.append({
                        "id": he.get("id", ""),
                        "label": he.get("label") or he.get("relation", "").replace("_", " "),
                        "nodes": comm_ids,
                    })
                meta.graph["hyperedges"] = remapped
            to_html(meta, meta_communities, output_path,
                    community_labels=community_labels, member_counts=mc)
            print(f"graph.html written (aggregated: {meta.number_of_nodes()} community nodes, {meta.number_of_edges()} cross-community edges)")
            print("Tip: run with --obsidian for full node-level detail.")
            return
        raise ValueError(
            f"Graph has {G.number_of_nodes()} nodes - too large for HTML viz "
            f"(limit: {limit}). Use --no-viz, raise GRAPHIFY_VIZ_NODE_LIMIT, "
            f"or reduce input size."
        )

    node_community = _node_community_map(communities)
    degree = dict(G.degree())
    max_deg = max(degree.values(), default=1) or 1
    max_mc = (max(member_counts.values(), default=1) or 1) if member_counts else 1

    # Work-memory overlay (derived sidecar). When not passed explicitly, load it
    # best-effort from the sibling .graphify_learning.json next to the output
    # graph.html (which lives beside graph.json). Empty/missing => no learning
    # fields, so the un-annotated render is byte-identical to pre-feature.
    if learning_overlay is None:
        learning_overlay = {}
        try:
            from graphify.reflect import load_learning_overlay as _llo
            learning_overlay = _llo(Path(output_path))
        except Exception:
            learning_overlay = {}
    # Status -> ring color. preferred=green, contested=amber. Tentative gets no
    # ring (it's not yet trustworthy enough to highlight in the map).
    _RING = {"preferred": "#22c55e", "contested": "#f59e0b"}

    # Build nodes list for vis.js
    vis_nodes = []
    for node_id, data in G.nodes(data=True):
        cid = node_community.get(node_id, 0)
        color = COMMUNITY_COLORS[cid % len(COMMUNITY_COLORS)]
        label = sanitize_label(data.get("label", node_id))
        deg = degree.get(node_id, 1)
        if member_counts:
            mc = member_counts.get(cid, 1)
            size = 10 + 30 * (mc / max_mc)
            font_size = 12
        else:
            size = 10 + 30 * (deg / max_deg)
            # Only show label for high-degree nodes by default; others show on hover
            font_size = 12 if deg >= max_deg * 0.15 else 0
        node = {
            "id": node_id,
            "label": label,
            "color": {"background": color, "border": color, "highlight": {"background": "#ffffff", "border": color}},
            "size": round(size, 1),
            "font": {"size": font_size, "color": "#ffffff"},
            "title": _html.escape(label),
            "community": cid,
            "community_name": sanitize_label((community_labels or {}).get(cid, f"Community {cid}")),
            "source_file": sanitize_label(str(data.get("source_file") or "")),
            "file_type": data.get("file_type", ""),
            "degree": deg,
        }
        # Conditional learning fields — only present for annotated nodes, so
        # un-annotated output keeps the exact pre-feature node dict shape.
        entry = learning_overlay.get(str(node_id)) if learning_overlay else None
        if entry:
            status = sanitize_label(str(entry.get("status", "")))
            stale = bool(entry.get("stale"))
            node["learning_status"] = status
            node["learning_stale"] = stale
            ring = _RING.get(status)
            if ring:
                # Status-colored ring via the border; stale => desaturated +
                # dashed (vis.js supports per-node `shapeProperties.borderDashes`).
                if stale:
                    ring = "#9ca3af"
                    node["shapeProperties"] = {"borderDashes": [4, 4]}
                node["borderWidth"] = 3
                node["color"] = {
                    "background": color, "border": ring,
                    "highlight": {"background": "#ffffff", "border": ring},
                }
            # Lesson line appended to the hover title.
            if status == "contested":
                lesson = f"Lesson: contested (useful {entry.get('uses', 0)} / dead-end {entry.get('neg', 0)})"
            elif status == "preferred":
                lesson = f"Lesson: preferred source ({entry.get('uses', 0)} useful, score={entry.get('score', 0)})"
            else:
                lesson = f"Lesson: {status} ({entry.get('uses', 0)} useful)"
            if stale:
                lesson += " [code changed — re-verify]"
            node["title"] = _html.escape(label) + "\n" + _html.escape(sanitize_label(lesson))
        vis_nodes.append(node)

    # Build edges list. Restore original edge direction from _src/_tgt
    # (stashed by build.py for exactly this reason): undirected NetworkX
    # canonicalizes endpoint order, which would otherwise flip the arrow
    # for `calls` and `rationale_for` in the rendered graph (#563).
    vis_edges = []
    for u, v, data in G.edges(data=True):
        confidence = data.get("confidence", "EXTRACTED")
        relation = data.get("relation", "")
        true_src = data.get("_src", u)
        true_tgt = data.get("_tgt", v)
        vis_edges.append({
            "from": true_src,
            "to": true_tgt,
            "label": relation,
            "title": _html.escape(f"{relation} [{confidence}]"),
            "dashes": confidence != "EXTRACTED",
            "width": 2 if confidence == "EXTRACTED" else 1,
            "color": {"opacity": 0.7 if confidence == "EXTRACTED" else 0.35},
            "confidence": confidence,
        })

    # Build community legend data
    legend_data = []
    for cid in sorted((community_labels or {}).keys()):
        color = COMMUNITY_COLORS[cid % len(COMMUNITY_COLORS)]
        lbl = _html.escape(sanitize_label((community_labels or {}).get(cid, f"Community {cid}")))
        n = member_counts.get(cid, len(communities.get(cid, []))) if member_counts else len(communities.get(cid, []))
        legend_data.append({"cid": cid, "color": color, "label": lbl, "count": n})

    # Escape </script> sequences so embedded JSON cannot break out of the script tag
    def _js_safe(obj) -> str:
        return json.dumps(obj).replace("</", "<\\/")

    nodes_json = _js_safe(vis_nodes)
    edges_json = _js_safe(vis_edges)
    legend_json = _js_safe(legend_data)
    hyperedges_json = _js_safe(getattr(G, "graph", {}).get("hyperedges", []))
    title = _html.escape(sanitize_label(_html_document_title(output_path)))
    stats = f"{G.number_of_nodes()} nodes &middot; {G.number_of_edges()} edges &middot; {len(communities)} communities"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>graphify - {title}</title>
<script src="https://unpkg.com/vis-network@9.1.6/standalone/umd/vis-network.min.js"
        integrity="sha384-Ux6phic9PEHJ38YtrijhkzyJ8yQlH8i/+buBR8s3mAZOJrP1gwyvAcIYl3GWtpX1"
        crossorigin="anonymous"></script>
{_html_styles()}
</head>
<body>
<div id="graph"></div>
<div id="sidebar">
  <div id="search-wrap">
    <input id="search" type="text" placeholder="Search nodes..." autocomplete="off">
    <div id="search-results"></div>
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
{_html_script(nodes_json, edges_json, legend_json)}
{_hyperedge_script(hyperedges_json)}
</body>
</html>"""

    Path(output_path).write_text(html, encoding="utf-8")  # nosec


def render_domain_map_entry(
    domains: list[dict],
    output_path: str,
) -> None:
    """Generate the domain-map entry page (index.html) for a partitioned run.

    Shows the project as a handful of domains with links down into each one.
    Traces PRD story 17 (single entry point showing whole repo as domains) and
    story 18 (click a domain and see scopes inside it).

    Args:
        domains: List of domain dicts, each with:
            - slug: filesystem-safe identifier
            - label: human-readable name
            - scope_count: number of scopes in this domain
        output_path: Absolute path to index.html to write

    The function creates a simple HTML page with:
    - One card per domain linking to domains/<slug>.html
    - Offline-capable (no http:// or https:// resources)
    - Works with any number of domains (including 1)
    """
    from pathlib import Path as _Path

    # Build domain cards HTML
    domain_cards_html = ""
    for domain in domains:
        slug = domain["slug"]
        label = _html.escape(domain["label"])
        scope_count = domain.get("scope_count", 0)

        # Each card links to domains/<slug>.html
        domain_cards_html += f"""
    <div class="domain-card">
      <h2><a href="domains/{_html.escape(slug)}.html">{label}</a></h2>
      <p class="scope-count">{scope_count} scope{'s' if scope_count != 1 else ''}</p>
    </div>"""

    # Build the complete HTML document
    search_control = _search_control_html("search-index.json")
    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Domain Map</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: #0f0f1a;
      color: #e0e0e0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      padding: 2rem;
      min-height: 100vh;
    }}
    .header {{
      max-width: 1200px;
      margin: 0 auto 1rem;
      text-align: center;
    }}
    .header h1 {{
      font-size: 2.5rem;
      color: #ffffff;
      margin-bottom: 0.5rem;
    }}
    .header p {{
      color: #aaa;
      font-size: 1.1rem;
    }}
    .domains-grid {{
      max-width: 1200px;
      margin: 0 auto;
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
      gap: 1.5rem;
    }}
    .domain-card {{
      background: #1a1a2e;
      border: 1px solid #2a2a4e;
      border-radius: 8px;
      padding: 1.5rem;
      transition: all 0.2s ease;
    }}
    .domain-card:hover {{
      border-color: #4E79A7;
      transform: translateY(-2px);
      box-shadow: 0 4px 12px rgba(78, 121, 167, 0.2);
    }}
    .domain-card h2 {{
      font-size: 1.3rem;
      margin-bottom: 0.5rem;
    }}
    .domain-card a {{
      color: #4E79A7;
      text-decoration: none;
    }}
    .domain-card a:hover {{
      color: #6E9AC7;
      text-decoration: underline;
    }}
    .scope-count {{
      color: #888;
      font-size: 0.9rem;
    }}
  </style>
</head>
<body>
  <div class="header">
    <h1>Domain Map</h1>
    <p>Navigate your codebase by logical domains</p>
  </div>
  {search_control}
  <div class="domains-grid">
    {domain_cards_html}
  </div>
</body>
</html>"""

    # Write to disk
    _Path(output_path).write_text(html_content, encoding="utf-8")  # nosec


def render_domain_page(
    domain_slug: str,
    domain_label: str,
    scopes: list[dict],
    output_path: str,
) -> None:
    """Generate a domain detail page showing scopes within this domain.

    Args:
        domain_slug: Filesystem-safe domain identifier
        domain_label: Human-readable domain name
        scopes: List of scope dicts in this domain, each with:
            - slug: filesystem-safe scope identifier
            - label: human-readable scope name
            - path: relative path from scan root
            - files: file count
        output_path: Absolute path to domains/<slug>.html to write

    Traces PRD story 18 (click domain and see scopes inside) and story 19
    (click scope and see its node-level graph).
    """
    from pathlib import Path as _Path

    # Build scope cards HTML
    scope_cards_html = ""
    for scope in scopes:
        slug = scope["slug"]
        label = _html.escape(scope.get("label", slug))
        path = _html.escape(scope.get("path", ""))
        files = scope.get("files", 0)

        # Each card links to ../scopes/<slug>/graph.html
        scope_cards_html += f"""
    <div class="scope-card">
      <h3><a href="../scopes/{_html.escape(slug)}/graph.html">{label}</a></h3>
      <p class="scope-path">{path}</p>
      <p class="scope-stats">{files} file{'s' if files != 1 else ''}</p>
    </div>"""

    # Build the complete HTML document
    search_control = _search_control_html("../search-index.json")
    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_html.escape(domain_label)}</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: #0f0f1a;
      color: #e0e0e0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      padding: 2rem;
      min-height: 100vh;
    }}
    .header {{
      max-width: 1200px;
      margin: 0 auto 1rem;
    }}
    .breadcrumb {{
      font-size: 0.9rem;
      color: #888;
      margin-bottom: 1rem;
    }}
    .breadcrumb a {{
      color: #4E79A7;
      text-decoration: none;
    }}
    .breadcrumb a:hover {{
      text-decoration: underline;
    }}
    .header h1 {{
      font-size: 2.5rem;
      color: #ffffff;
      margin-bottom: 0.5rem;
    }}
    .scopes-grid {{
      max-width: 1200px;
      margin: 0 auto;
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(350px, 1fr));
      gap: 1.5rem;
    }}
    .scope-card {{
      background: #1a1a2e;
      border: 1px solid #2a2a4e;
      border-radius: 8px;
      padding: 1.5rem;
      transition: all 0.2s ease;
    }}
    .scope-card:hover {{
      border-color: #4E79A7;
      transform: translateY(-2px);
      box-shadow: 0 4px 12px rgba(78, 121, 167, 0.2);
    }}
    .scope-card h3 {{
      font-size: 1.2rem;
      margin-bottom: 0.5rem;
    }}
    .scope-card a {{
      color: #4E79A7;
      text-decoration: none;
    }}
    .scope-card a:hover {{
      color: #6E9AC7;
      text-decoration: underline;
    }}
    .scope-path {{
      color: #999;
      font-size: 0.85rem;
      margin-bottom: 0.3rem;
      font-family: 'Courier New', monospace;
    }}
    .scope-stats {{
      color: #888;
      font-size: 0.85rem;
    }}
  </style>
</head>
<body>
  <div class="header">
    <div class="breadcrumb">
      <a href="../index.html">Domains</a> / {_html.escape(domain_label)}
    </div>
    <h1>{_html.escape(domain_label)}</h1>
  </div>
  {search_control}
  <div class="scopes-grid">
    {scope_cards_html}
  </div>
</body>
</html>"""

    # Write to disk
    _Path(output_path).write_text(html_content, encoding="utf-8")  # nosec


def render_scope_page(
    scope_slug: str,
    scope_graph: nx.Graph,
    scope_card: dict,
    communities: dict[int, list[str]],
    output_path: str,
    community_labels: dict[int, str] | None = None,
) -> None:
    """Render a scope's graph page with its cross-scope coupling panel.

    Generates scopes/<slug>/graph.html showing node-level detail plus a panel
    listing peer modules sourced from card.json's cross_scope field.

    Traces PRD stories 21 (coupling panel with counts), 22 (panel entries link to
    peer scope pages), and 23 (out-of-scope call targets produce no stub nodes).

    Args:
        scope_slug: Filesystem-safe scope identifier
        scope_graph: The scope's NetworkX graph (with qualified node IDs)
        scope_card: The scope's card dict (from build_card) with cross_scope field
        communities: Community assignments {cid: [node_id, ...]}
        output_path: Absolute path to scopes/<slug>/graph.html to write
        community_labels: Optional community labels {cid: "Label"}

    The function generates:
    - Node-level graph visualization (not community aggregates) for scopes under MAX_NODES_FOR_VIZ
    - Cross-scope coupling panel showing peer scopes with in/out edge counts
    - Each coupling panel entry links to ../../scopes/<peer_slug>/graph.html
    - Panel states "No cross-scope coupling" when cross_scope is empty
    - No stub nodes for out-of-scope targets (they're filtered out during build)
    """
    from pathlib import Path as _Path

    # Build cross-scope coupling panel HTML
    cross_scope = scope_card.get("cross_scope", {})
    coupling_html = ""

    if cross_scope:
        # Sort peers by total coupling (in + out) descending
        peers_sorted = sorted(
            cross_scope.items(),
            key=lambda p: p[1].get("in", 0) + p[1].get("out", 0),
            reverse=True
        )

        for peer_slug, counts in peers_sorted:
            in_count = counts.get("in", 0)
            out_count = counts.get("out", 0)
            peer_label = _html.escape(counts.get("label", peer_slug))

            coupling_html += f"""
        <div class="coupling-item">
          <a href="../../scopes/{_html.escape(peer_slug)}/graph.html">{peer_label}</a>
          <div class="coupling-counts">
            <span class="count-out" title="References from this scope to {peer_label}">{out_count} out</span>
            <span class="count-in" title="References from {peer_label} to this scope">{in_count} in</span>
          </div>
        </div>"""
    else:
        coupling_html = """
        <p class="coupling-empty">No cross-scope coupling</p>"""

    # Build unmapped files panel HTML
    counts = scope_card.get("counts", {})
    unmapped_count = counts.get("unmapped_files", 0)
    unmapped_by_ext = counts.get("unmapped_by_ext", {})
    unmapped_html = ""

    if unmapped_count > 0:
        # Show breakdown by extension
        ext_items = []
        for ext, count in unmapped_by_ext.items():
            ext_items.append(f'<div class="unmapped-ext">{_html.escape(ext)}: <span class="unmapped-count">{count}</span></div>')

        unmapped_html = f"""
    <div id="unmapped-panel">
      <h3>Unmapped Files</h3>
      <p class="unmapped-note">{unmapped_count} file{"s" if unmapped_count != 1 else ""} in this scope cannot be extracted (binary formats, unsupported extensions).</p>
      <div id="unmapped-breakdown">
        {''.join(ext_items)}
      </div>
    </div>"""

    # Use the existing to_html function to render the graph visualization
    # This ensures we get the standard vis.js graph with all the features
    # We'll render to a temporary location and extract/modify the HTML content
    import tempfile
    temp_dir = _Path(tempfile.mkdtemp())
    temp_html = temp_dir / "temp_graph.html"

    try:
        # Render the graph using the existing to_html function
        to_html(
            scope_graph,
            communities,
            str(temp_html),
            community_labels=community_labels,
            node_limit=_viz_node_limit(),
        )

        # Read the generated HTML
        temp_content = temp_html.read_text(encoding="utf-8")

        # Build the coupling panel HTML
        coupling_panel_html = f"""
    <div id="coupling-panel">
      <h3>Cross-Scope Coupling</h3>
      <div id="coupling-list">
        {coupling_html}
      </div>
    </div>"""

        # Build panels HTML (coupling + unmapped if present)
        panels_html = coupling_panel_html
        if unmapped_html:
            panels_html += unmapped_html

        # Inject panels between info-panel and legend-wrap
        if '<div id="legend-wrap">' in temp_content:
            modified_content = temp_content.replace(
                '<div id="legend-wrap">',
                panels_html + '\n  <div id="legend-wrap">'
            )
        else:
            # Fallback: use the original content unchanged
            modified_content = temp_content

        # Add global search functionality by injecting search index loading into existing search
        # The existing search box searches within the current graph's nodes
        # We'll enhance it to also search the global index and provide navigation links
        search_index_script = """
  <script>
  // Load global search index for cross-scope navigation
  (function() {
    let globalSearchIndex = null;
    fetch('../../search-index.json')
      .then(resp => resp.json())
      .then(data => { globalSearchIndex = data; })
      .catch(err => { console.warn('Global search index not available:', err); });

    // Enhance the existing search to show global results when no local matches
    const originalSearch = document.getElementById('search');
    if (originalSearch) {
      const searchResults = document.getElementById('search-results');
      let searchTimeout = null;

      originalSearch.addEventListener('input', function(e) {
        clearTimeout(searchTimeout);
        const query = e.target.value.toLowerCase().trim();

        // Only add global results if no local nodes match and we have a query
        searchTimeout = setTimeout(() => {
          if (query && globalSearchIndex && searchResults) {
            // Check if there are local results
            const hasLocalResults = searchResults.children.length > 0;

            // If no local results, show global search results
            if (!hasLocalResults) {
              const matches = globalSearchIndex.records
                .filter(r => r.name.toLowerCase().includes(query))
                .slice(0, 20);

              if (matches.length > 0) {
                searchResults.style.display = 'block';
                searchResults.innerHTML = '<div style="padding: 4px 6px; color: #888; font-size: 11px; border-bottom: 1px solid #2a2a4e;">Global Results:</div>' +
                  matches.map(r => `
                    <div class="search-item" style="cursor: pointer;" onclick="window.location.href='../../' + '${r.target_page}'">
                      ${escapeHtml(r.name)} <span style="color: #888; font-size: 10px;">(${r.kind} in ${escapeHtml(r.scope_slug)})</span>
                    </div>
                  `).join('');
              }
            }
          }
        }, 150);
      });
    }

    function escapeHtml(text) {
      const div = document.createElement('div');
      div.textContent = text;
      return div.innerHTML;
    }
  })();
  </script>
"""
        # Inject the search index script before </body>
        if '</body>' in modified_content:
            modified_content = modified_content.replace('</body>', search_index_script + '\n</body>')
        else:
            modified_content += search_index_script

        # Add CSS for coupling panel and unmapped panel
        coupling_styles = """
  #coupling-panel { padding: 14px; border-bottom: 1px solid #2a2a4e; max-height: 200px; overflow-y: auto; }
  #coupling-panel h3 { font-size: 13px; color: #aaa; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.05em; }
  #coupling-list { display: flex; flex-direction: column; gap: 6px; }
  .coupling-item { display: flex; justify-content: space-between; align-items: center; padding: 6px 8px; border-radius: 4px; background: #0f0f1a; border: 1px solid #2a2a4e; }
  .coupling-item:hover { border-color: #4E79A7; background: #1a1a2e; }
  .coupling-item a { color: #4E79A7; text-decoration: none; font-size: 12px; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .coupling-item a:hover { color: #6E9AC7; text-decoration: underline; }
  .coupling-counts { display: flex; gap: 8px; font-size: 11px; }
  .count-out { color: #f59e0b; }
  .count-in { color: #22c55e; }
  .coupling-empty { color: #555; font-style: italic; font-size: 12px; margin: 0; }
  #unmapped-panel { padding: 14px; border-bottom: 1px solid #2a2a4e; background: #0a0a12; }
  #unmapped-panel h3 { font-size: 13px; color: #aaa; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.05em; }
  .unmapped-note { color: #999; font-size: 12px; margin-bottom: 10px; }
  #unmapped-breakdown { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 6px; }
  .unmapped-ext { font-size: 12px; color: #ccc; background: #0f0f1a; padding: 6px 8px; border-radius: 4px; border: 1px solid #2a2a4e; }
  .unmapped-count { color: #f59e0b; font-weight: 600; }
"""

        # Inject coupling styles into the <style> section
        if '</style>' in modified_content:
            modified_content = modified_content.replace(
                '</style>',
                coupling_styles + '\n</style>'
            )

        # Write the final HTML
        _Path(output_path).write_text(modified_content, encoding="utf-8")  # nosec

    finally:
        # Clean up temp directory
        import shutil
        shutil.rmtree(temp_dir, ignore_errors=True)


def write_redirect_pages(scope_entry: dict, output_dir: Path) -> None:
    """Write redirect HTML files for a scope's previous slugs.

    When a scope is renamed, create redirect pages at each old slug location
    that point to the new location. This ensures links in old documentation,
    saved URLs, and pull requests continue to work.

    Traces PRD story 30: "As an engineer following a link in output generated
    last month, I want it to still resolve after a package was renamed, so that
    saved links and links in old pull requests do not rot."

    Args:
        scope_entry: Scope entry dict with:
            - slug: Current slug
            - previous_slugs: List of old slugs (if any)
            - label: Scope label for display
        output_dir: Base output directory (e.g., graphify-out/)

    The function:
    - Creates scopes/<old_slug>/graph.html for each previous slug
    - Each redirect uses meta refresh + JavaScript for immediate navigation
    - Content explains both old and new slug names for clarity
    - Scopes with no previous slugs produce no redirect files
    """
    previous_slugs = scope_entry.get("previous_slugs", [])
    if not previous_slugs:
        return

    current_slug = scope_entry["slug"]
    scope_label = scope_entry.get("label", current_slug)

    for old_slug in previous_slugs:
        # Old location should redirect to new location
        old_dir = output_dir / "scopes" / old_slug
        old_html = old_dir / "graph.html"

        # Relative path from old to new (always ../../scopes/<new>/graph.html)
        new_url = f"../../scopes/{current_slug}/graph.html"

        # Create redirect HTML
        redirect_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="0; url={_html.escape(new_url)}">
<title>Moved: {_html.escape(scope_label)}</title>
<style>
body {{
  background: #15171a;
  color: #e8e8ea;
  font-family: -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  max-width: 40rem;
  margin: 3rem auto;
  padding: 2rem;
}}
h1 {{ color: #8ab0ff; }}
a {{ color: #8ab0ff; }}
code {{ background: #1e2126; padding: 0.2em 0.4em; border-radius: 3px; }}
</style>
<script>
// Immediate redirect via JavaScript as backup
window.location.href = {json.dumps(new_url)};
</script>
</head>
<body>
<h1>Scope Moved</h1>
<p>The scope <strong>{_html.escape(scope_label)}</strong> has been renamed.</p>
<p>Old slug: <code>{_html.escape(old_slug)}</code></p>
<p>New slug: <code>{_html.escape(current_slug)}</code></p>
<p>Redirecting to <a href="{_html.escape(new_url)}">{_html.escape(new_url)}</a>...</p>
<p>If you are not redirected automatically, please click the link above.</p>
</body>
</html>
"""

        # Write redirect file
        old_dir.mkdir(parents=True, exist_ok=True)
        old_html.write_text(redirect_html, encoding="utf-8")

