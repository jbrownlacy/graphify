"""Explorable graph.html for graphs above the viz node limit.

Above the limit the page embeds the whole graph but draws only a working set.
The Python side is checked through the embedded payload; the page logic is
driven in Node against a stub vis.js/DOM (skipped when Node is not installed),
asserting after every action that the drawn set respects the budget, every
drawn edge has drawn endpoints, and no edge is lost or double counted.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import networkx as nx
import pytest

from graphify.exporters.html import to_html
from graphify.exporters.html_explore import build_explorable_payload, expand_step


def _graph(n_comms: int = 12, per: int = 60, seed: int = 7):
    import random
    rng = random.Random(seed)
    G = nx.Graph()
    communities: dict[int, list[str]] = {}
    for c in range(n_comms):
        size = per if c else per * 4          # one community bigger than any step
        ids = [f"c{c}_n{i}" for i in range(size)]
        communities[c] = ids
        for i, nid in enumerate(ids):
            G.add_node(nid, label=f"Node {c}.{i}", source_file=f"src/m{c}.py", file_type="code")
        for i in range(1, size):
            G.add_edge(ids[i], ids[rng.randrange(i)], relation="calls", confidence="EXTRACTED")
    nodes = list(G.nodes())
    for _ in range(n_comms * per // 3):
        u, v = rng.sample(nodes, 2)
        G.add_edge(u, v, relation="references", confidence="INFERRED", _src=v, _tgt=u)
    if n_comms >= 3:
        G.graph["hyperedges"] = [{"label": "group", "nodes": [communities[1][0], communities[2][0], "missing"]}]
    labels = {c: f"Comm <{c}>" for c in communities}
    return G, communities, labels


def _payload(html: str) -> dict:
    m = re.search(r"const D = (\{.*?\});\n", html, re.DOTALL)
    assert m, "explorable payload not found"
    return json.loads(m.group(1))


def test_under_limit_keeps_full_view(tmp_path):
    G, comms, labels = _graph(n_comms=2, per=10)
    out = tmp_path / "graph.html"
    to_html(G, comms, str(out), community_labels=labels, node_limit=1000)
    text = out.read_text(encoding="utf-8")
    assert "const RAW_NODES" in text and "const D = " not in text


@pytest.mark.parametrize("node_limit", [300, None])
def test_over_limit_writes_explorable_page(tmp_path, monkeypatch, node_limit):
    monkeypatch.setenv("GRAPHIFY_VIZ_NODE_LIMIT", "300")
    G, comms, labels = _graph()
    out = tmp_path / "graph.html"
    to_html(G, comms, str(out), community_labels=labels, node_limit=node_limit)
    text = out.read_text(encoding="utf-8")
    assert "const RAW_NODES" not in text
    data = _payload(text)
    assert data["budget"] == 300 and data["step"] == expand_step(300)
    # Every node and edge is present, not just a summary.
    assert len(data["labels"]) == G.number_of_nodes()
    assert len(data["edges"]) == 4 * G.number_of_edges()
    assert sorted(c["count"] for c in data["legend"]) == sorted(len(m) for m in comms.values())
    # Labels go into JSON raw (escaped at render time) and cannot close the script.
    assert "Comm <0>" in json.dumps(data) and "</script>" not in text.split("const D = ")[1].split(";\n")[0]


def test_limit_zero_disables(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAPHIFY_VIZ_NODE_LIMIT", "0")
    G, comms, labels = _graph(n_comms=2, per=10)
    with pytest.raises(ValueError):
        to_html(G, comms, str(tmp_path / "graph.html"), community_labels=labels)


def test_payload_members_ordered_and_edges_directed():
    G, comms, labels = _graph()
    data = build_explorable_payload(G, comms, labels, 300)
    deg = data["deg"]
    for cid, members in data["members"]:
        assert all(data["comm"][i] == cid for i in members)
        assert [deg[i] for i in members] == sorted((deg[i] for i in members), reverse=True)
    # _src/_tgt restore the true direction of the INFERRED edges.
    ids = list(G.nodes())
    edges = data["edges"]
    for k in range(0, len(edges), 4):
        u, v = ids[edges[k]], ids[edges[k + 1]]
        attrs = G.edges[u, v]
        if "_src" in attrs:
            assert (attrs["_src"], attrs["_tgt"]) == (u, v)
    # Hyperedge members resolve to indexes; unknown ids are dropped.
    assert data["hyperedges"] == [{"label": "group", "nodes": [ids.index(comms[1][0]), ids.index(comms[2][0])]}]


def test_single_community_still_renders(tmp_path):
    G, comms, labels = _graph(n_comms=1, per=100)
    out = tmp_path / "graph.html"
    to_html(G, comms, str(out), community_labels=labels, node_limit=50)
    assert out.exists() and "const D = " in out.read_text(encoding="utf-8")


def test_discs_do_not_overlap_and_hold_their_members():
    import math
    from graphify.exporters.html_explore import member_offset
    G, comms, labels = _graph(n_comms=30, per=40)
    data = build_explorable_payload(G, comms, labels, 300)
    discs = data["legend"]
    for a in range(len(discs)):
        for b in range(a + 1, len(discs)):
            da, db = discs[a], discs[b]
            assert math.hypot(da["x"] - db["x"], da["y"] - db["y"]) >= da["r"] + db["r"]
    for disc, (cid, members) in zip(discs, data["members"]):
        assert disc["cid"] == cid
        # every slot lies inside the disc, and the first ring clears the
        # community node drawn at the centre
        assert all(math.hypot(*member_offset(r, disc["k0"])) <= disc["r"] for r in range(len(members)))
        assert math.hypot(*member_offset(0, disc["k0"])) > disc["size"]


def test_linked_arrangement_is_a_permutation_that_shortens_edges():
    import numpy as np
    from graphify.exporters.html_explore import _slot_xy, _mean_edge_length
    G, comms, labels = _graph(n_comms=6, per=150)
    data = build_explorable_payload(G, comms, labels, 300)
    ranked = dict((cid, m) for cid, m in data["members"])
    edges = data["edges"]
    for disc, (cid, linked) in zip(data["legend"], data["linked"]):
        assert sorted(linked) == sorted(ranked[cid])          # same nodes, new slots
        local_rank = {node: r for r, node in enumerate(ranked[cid])}
        internal = [(local_rank[edges[k]], local_rank[edges[k + 1]]) for k in range(0, len(edges), 4)
                    if edges[k] in local_rank and edges[k + 1] in local_rank]
        e = np.asarray(internal)
        xy = _slot_xy(len(linked), disc["k0"])
        by_importance = _mean_edge_length(np.arange(len(linked)), e[:, 0], e[:, 1], xy)
        by_links = _mean_edge_length([local_rank[n] for n in linked], e[:, 0], e[:, 1], xy)
        assert by_links <= by_importance        # never worse: importance is a candidate
    # On clustered communities the gain is large.
    import networkx as nx
    from graphify.exporters.html_explore import disc_geometry, linked_slot_order
    cave = nx.connected_caveman_graph(30, 20)
    rank = sorted(cave.nodes(), key=lambda v: (-cave.degree(v), v))
    pos = {v: r for r, v in enumerate(rank)}
    internal = [(pos[a], pos[b]) for a, b in cave.edges()]
    n = len(rank)
    k0, _ = disc_geometry(n, n)
    e = np.asarray(internal)
    xy = _slot_xy(n, k0)
    order = linked_slot_order(n, internal, k0=k0, seed=0)
    assert _mean_edge_length(order, e[:, 0], e[:, 1], xy) < 0.4 * _mean_edge_length(np.arange(n), e[:, 0], e[:, 1], xy)


def test_packing_is_deterministic_and_scales():
    import time
    from graphify.exporters.html_explore import pack_discs
    radii = [500.0, 300.0] + [40.0] * 3000
    weights = [dict() for _ in radii]
    weights[5] = {1: 3}
    t = time.time()
    first = pack_discs(radii, weights)
    assert time.time() - t < 10
    assert first == pack_discs(radii, weights)


# ── Page logic, driven in Node ───────────────────────────────────────────────

_STUB = r"""
const vm = require('vm');
const fs = require('fs');
const scripts = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));

class DataSet {
  constructor() { this.m = new Map(); }
  get(id) { return this.m.get(id) || null; }
  getIds() { return [...this.m.keys()]; }
  add(items) { for (const it of [].concat(items)) { if (this.m.has(it.id)) throw new Error('dup ' + it.id); this.m.set(it.id, {...it}); } }
  update(items) { for (const it of [].concat(items)) this.m.set(it.id, {...(this.m.get(it.id) || {}), ...it}); }
  remove(ids) { for (const id of [].concat(ids)) this.m.delete(id); }
}
const handlers = {};
const view = { x: 0, y: 0, scale: 1 };
class Network {
  constructor(el, data) { this.data = data; }
  getPositions(ids) {
    const out = {};
    for (const [id, n] of this.data.nodes.m) if (!ids || ids.includes(id)) out[id] = { x: n.x || 0, y: n.y || 0 };
    return out;
  }
  setOptions() {} stabilize() {} fit() {} focus() {} selectNodes() {}
  moveTo(o) { if (o.position) { view.x = o.position.x; view.y = o.position.y; } if (o.scale) view.scale = o.scale; }
  getScale() { return view.scale; }
  DOMtoCanvas(p) { return { x: (p.x - 400) / view.scale + view.x, y: (p.y - 300) / view.scale + view.y }; }
  on(ev, cb) { handlers[ev] = cb; } once(ev, cb) { handlers[ev] = cb; }
}
function el() {
  return { innerHTML: '', textContent: '', style: {}, dataset: {}, children: [], checked: true, clientWidth: 800, clientHeight: 600,
    classList: { add() {}, remove() {}, toggle() {} },
    appendChild(c) { this.children.push(c); }, append(...c) { this.children.push(...c); },
    addEventListener() {}, contains() { return false; }, dispatchEvent() {} };
}
const els = {};
const document = {
  getElementById(id) { return els[id] || (els[id] = el()); },
  createElement() { return el(); },
  addEventListener() {},
};
const ctx = vm.createContext({ vis: { DataSet, Network }, document, console, Event: function() {}, els, handlers, view, setTimeout: () => 0, clearTimeout: () => {} });
for (const s of scripts) vm.runInContext(s, ctx);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), ctx);
"""

_CHECK = r"""
function check(tag) {
  const ids = new Set(nodesDS.getIds());
  for (const e of edgesDS.m.values())
    if (!ids.has(e.from) || !ids.has(e.to)) throw new Error(tag + ': dangling edge ' + e.id);
  const visible = LEGEND.filter(c => !hiddenCommunities.has(c.cid)).length;
  if (ids.size > Math.max(BUDGET, visible)) throw new Error(tag + ': drawn ' + ids.size + ' > budget');
  // every visible node is drawn or folded into its drawn community node
  for (let i = 0; i < N; i++) {
    if (hiddenCommunities.has(COMM[i])) { if (ids.has('n' + i)) throw new Error(tag + ': hidden drawn'); continue; }
    if (!ids.has('n' + i) && !ids.has('c' + COMM[i])) throw new Error(tag + ': node ' + i + ' unrepresented');
  }
  // edge conservation: drawn individual edges + aggregated counts == every
  // visible edge whose endpoints have different representatives
  const rep = i => ids.has('n' + i) ? 'n' + i : 'c' + COMM[i];
  let expected = 0;
  for (let k = 0; k < EC; k++) {
    const s = EDGES[4 * k], t = EDGES[4 * k + 1];
    if (hiddenCommunities.has(COMM[s]) || hiddenCommunities.has(COMM[t])) continue;
    if (rep(s) !== rep(t)) expected++;
  }
  let got = 0;
  for (const e of edgesDS.m.values()) got += e.id[0] === 'e' ? 1 : Number(e.title.split(' ')[0]);
  if (got !== expected) throw new Error(tag + ': edges ' + got + ' != ' + expected);
  return ids.size;
}
"""

_DRIVER = _CHECK + r"""
const out = {};
out.initial = check('initial');
out.initialComms = nodesDS.getIds().filter(id => id[0] === 'c').length;
const big = LEGEND.reduce((a, c) => c.count > a.count ? c : a);
expandCommunity(big.cid); out.afterBig = check('big');
out.bigShown = shown.get(big.cid);
for (const c of LEGEND) { expandCommunity(c.cid); check('expand ' + c.cid); }
out.afterAll = check('all');
out.lruKeptLast = shown.has(LEGEND[LEGEND.length - 1].cid);
out.lruDroppedFirst = !shown.has(LEGEND[0].cid);
const hub = MEMBERS.get(big.cid)[0];
showNeighbours(hub); out.afterNeighbours = check('neighbours');
out.neighboursDrawn = neighbours(hub).every(j => isDrawn(j));
const far = MEMBERS.get(LEGEND[1].cid).slice(-1)[0];
focusIdx(far); check('focus'); out.focusDrawn = nodesDS.get('n' + far) !== null;
setCommunityHidden(LEGEND[2].cid, true); check('hide');
collapseCommunity(big.cid); check('collapse');
toggleAllCommunities(true); out.allHidden = check('hide all');
toggleAllCommunities(false); check('show all');
collapseAll(); out.final = check('collapse all');
showInfo('c' + big.cid); showInfo('n' + hub);
out.infoEscaped = !els['info-content'].innerHTML.includes('<' + big.cid + '>');
handlers.doubleClick({ nodes: ['c' + big.cid] }); check('dblclick');
out.drawnText = els['drawn-count'].textContent;
console.log(JSON.stringify(out));
"""


_ZOOM_DRIVER = _CHECK + r"""
const out = {};
const inBox = (p, vb) => p.x >= vb.x0 && p.x <= vb.x1 && p.y >= vb.y0 && p.y <= vb.y1;
// zoomed out: only community nodes
view.scale = 0.01; view.x = 0; view.y = 0; updateView();
out.zoomedOut = [inView.size, check('zoomed out')];
// zoom onto a community: every node whose slot is in view is drawn, at its slot
const target = LEGEND[5];
view.x = target.x; view.y = target.y; view.scale = 1.5; updateView(); check('zoom in');
let vb = viewBox();
const should = [];
for (let i = 0; i < N; i++) if (inBox(home(i), vb)) should.push(i);
out.zoomIn = {
  inView: inView.size, should: should.length,
  allDrawn: should.every(i => nodesDS.get('n' + i) !== null),
  onlyInBox: [...inView].every(i => inBox(home(i), vb)),
  atSlot: [...inView].every(i => { const n = nodesDS.get('n' + i), h = home(i); return Math.abs(n.x - h.x) < 1e-6 && Math.abs(n.y - h.y) < 1e-6; }),
};
// pan to another community: the view swaps
const other = LEGEND[7];
view.x = other.x; view.y = other.y; updateView(); check('pan');
vb = viewBox();
out.pan = {
  inView: inView.size,
  stale: [...inView].filter(i => !inBox(home(i), vb)).length,
  oldGone: should.filter(i => !inBox(home(i), vb)).every(i => nodesDS.get('n' + i) === null),
};
// crowded view right at the legibility threshold: budget holds, busiest win
const cx = LEGEND.reduce((s, c) => s + c.x, 0) / LEGEND.length;
const cy = LEGEND.reduce((s, c) => s + c.y, 0) / LEGEND.length;
view.x = cx; view.y = cy; view.scale = MIN_SLOT_PX / SP + 1e-6; updateView();
const drawnCount = check('crowded');
vb = viewBox();
const boxed = [];
for (let i = 0; i < N; i++) if (inBox(home(i), vb)) boxed.push(i);
const drawnSet = boxed.filter(i => nodesDS.get('n' + i) !== null);
const skipped = boxed.filter(i => nodesDS.get('n' + i) === null);
out.crowded = {
  boxed: boxed.length, drawn: drawnCount,
  minDrawnDeg: drawnSet.reduce((m, i) => Math.min(m, DEG[i]), Infinity),
  maxSkippedDeg: skipped.reduce((m, i) => Math.max(m, DEG[i]), -1),
};
// below the threshold nothing is drawn by view
view.scale = MIN_SLOT_PX / SP - 1e-3; updateView(); check('just below');
out.belowThreshold = inView.size;
// pins survive zooming out
expandCommunity(LEGEND[3].cid);
view.scale = 0.01; updateView(); check('pinned, zoomed out');
out.pinKept = shown.has(LEGEND[3].cid) && nodesDS.get('n' + MEMBERS.get(LEGEND[3].cid)[0]) !== null;
// pinning makes room by dropping in-view nodes, never by exceeding the budget
view.x = cx; view.y = cy; view.scale = MIN_SLOT_PX / SP + 1e-6; updateView();
for (const c of LEGEND) { expandCommunity(c.cid); updateView(); check('pin ' + c.cid); }
out.maxAfterPins = nodesDS.getIds().length;
// switching arrangement moves drawn members to their new slots and the view
// follows the new slots
collapseAll();
view.x = target.x; view.y = target.y; view.scale = 1.5; updateView();
const beforeIds = new Set(inView);
setArrangement('links');
check('links');
vb = viewBox();
out.links = {
  arrangement, moved: [...beforeIds].some(i => !inView.has(i)),
  atSlot: nodesDS.getIds().filter(id => id[0] === 'n').every(id => { const i = Number(id.slice(1)), n = nodesDS.get(id), h = home(i); return Math.abs(n.x - h.x) < 1e-6 && Math.abs(n.y - h.y) < 1e-6; }),
  onlyInBox: [...inView].every(i => inBox(home(i), vb)),
  complete: (() => { let all = 0; for (let i = 0; i < N; i++) if (inBox(home(i), vb)) all++; return all === inView.size; })(),
};
setArrangement('importance'); check('back to importance');
out.back = arrangement;
// the toggle turns view-driven drawing off
collapseAll(); view.x = target.x; view.y = target.y; view.scale = 1.5; updateView();
const beforeOff = inView.size;
autoZoom = false; updateView();
out.toggle = [beforeOff, inView.size];
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_scrolling_draws_what_is_in_view(tmp_path):
    res = _run_page(tmp_path, _ZOOM_DRIVER)
    assert res["zoomedOut"] == [0, 12]
    z = res["zoomIn"]
    assert z["inView"] == z["should"] > 0 and z["allDrawn"] and z["onlyInBox"] and z["atSlot"]
    assert res["pan"]["inView"] > 0 and res["pan"]["stale"] == 0 and res["pan"]["oldGone"]
    c = res["crowded"]
    assert c["boxed"] > c["drawn"] and c["drawn"] <= 300      # more in view than fits
    assert c["minDrawnDeg"] >= c["maxSkippedDeg"]              # busiest first
    assert res["belowThreshold"] == 0
    assert res["pinKept"]
    assert res["maxAfterPins"] <= 300
    assert res["toggle"][0] > 0 and res["toggle"][1] == 0
    links = res["links"]
    assert links["arrangement"] == "links" and links["moved"]
    assert links["atSlot"] and links["onlyInBox"] and links["complete"]
    assert res["back"] == "importance"


def _run_page(tmp_path, driver: str) -> dict:
    G, comms, labels = _graph()
    out = tmp_path / "graph.html"
    to_html(G, comms, str(out), community_labels=labels, node_limit=300)
    html = out.read_text(encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    assert len(scripts) == 2
    (tmp_path / "scripts.json").write_text(json.dumps(scripts), encoding="utf-8")
    (tmp_path / "stub.js").write_text(_STUB, encoding="utf-8")
    (tmp_path / "driver.js").write_text(driver, encoding="utf-8")
    r = subprocess.run(
        ["node", str(tmp_path / "stub.js"), str(tmp_path / "scripts.json"), str(tmp_path / "driver.js")],
        capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_page_logic_in_node(tmp_path):
    G, comms, labels = _graph()
    out = tmp_path / "graph.html"
    to_html(G, comms, str(out), community_labels=labels, node_limit=300)
    html = out.read_text(encoding="utf-8")
    scripts = [s for s in re.findall(r"<script>(.*?)</script>", html, re.DOTALL)]
    assert len(scripts) == 2
    (tmp_path / "scripts.json").write_text(json.dumps(scripts), encoding="utf-8")
    (tmp_path / "stub.js").write_text(_STUB, encoding="utf-8")
    (tmp_path / "driver.js").write_text(_DRIVER, encoding="utf-8")
    r = subprocess.run(
        ["node", str(tmp_path / "stub.js"), str(tmp_path / "scripts.json"), str(tmp_path / "driver.js")],
        capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, r.stderr
    res = json.loads(r.stdout.strip().splitlines()[-1])
    assert res["initial"] == res["initialComms"] == len(comms)
    assert res["bigShown"] == expand_step(300)  # first expansion is one step
    assert res["afterAll"] <= 300
    assert res["lruKeptLast"] and res["lruDroppedFirst"]
    assert res["neighboursDrawn"] and res["focusDrawn"]
    assert res["allHidden"] == 0
    assert res["final"] == len(comms)
    assert res["infoEscaped"]
    assert res["drawnText"].endswith("/ 300 drawn")
