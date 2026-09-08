# RFC: output layout for scope-partitioned builds

Status: draft. No code changes proposed here — this fixes the *contract* (what
lands on disk, what it contains, what links to what) so the renderer and
pipeline work can proceed against a stable target.

Companion to the partitioned-build design: `detect` → scope discovery →
per-scope build → cross-scope link → domain clustering. This document covers
only the artifacts.

## Vocabulary

| Term | Meaning | Typical count in a large repo |
|---|---|---|
| **node** | a symbol, file, or concept — unchanged from today | 10⁵–10⁶ |
| **community** | Leiden partition *within* one scope — unchanged from today | 10–200 per scope |
| **scope** | one build unit: a package, plugin, module, or `.csproj`/`Cargo.toml`/`package.json` workspace member. Falls back to a directory cut targeting ~2–5k files | 50–500 |
| **domain** | Leiden partition over the scope meta-graph — a group of scopes that talk to each other | 5–40 |

Three navigable levels: **domain → scope → community**. Nodes hang off
communities as they do today.

## Governing rules

1. **Small repos are byte-identical to today.** Below the partition threshold
   nothing in this document applies: `graphify-out/` keeps exactly its current
   shape. Partitioning is a mode, not a rewrite.
2. **`graph.json` never disappears and never changes meaning for its
   consumers.** In partitioned mode it becomes the *index graph* — every scope
   node, every file-level node, every cross-scope edge, and no symbol-level
   detail. `query`, `serve`, `affected`, `watch`, the merge driver, and the
   PreToolUse hook keep working unmodified, at coarser granularity, and fault
   in symbol detail from `scopes/<slug>/graph.json` on demand.
3. **Every artifact is under its renderer's existing cap.** The index graph
   stays under `MAX_NODES_FOR_VIZ` (5,000) by construction; each scope graph
   does too, because that is what the partition targets.
4. **Artifacts appear as they are produced.** A scope's files are written the
   moment that scope finishes, and the root index is rewritten each time. The
   map fills in during the run and is readable before the run completes.
5. **One entry point.** `graphify-out/index.html` for humans, `wiki/index.md`
   for agents. Neither requires knowing the scope names in advance.

## The tree

```
graphify-out/
├── index.html                     NEW  human entry point — the domain map
├── graph.json                          index graph (scopes + files + cross-scope edges)
├── GRAPH_REPORT.md                     root report: domains, cross-domain coupling, global god nodes
├── GRAPH_TREE.html                     whole-repo collapsible tree, colored by domain
├── scopes.json                    NEW  partition plan + per-scope build status
├── search-index.json              NEW  static search corpus for every HTML page
├── manifest.json                       unchanged — per-file hashes for incremental
├── cost.json                           unchanged — cumulative token ledger
│
├── domains/
│   └── <domain-slug>.html         NEW  scopes in this domain, as a graph
│   └── <domain-slug>.md           NEW  prose summary + links down to its scopes
│
├── scopes/
│   └── <scope-slug>/
│       ├── card.json              NEW  the scope's public interface (see below)
│       ├── graph.json                  full symbol-level graph for this scope only
│       ├── graph.html                  vis.js viz, node-level, under the 5k cap
│       ├── GRAPH_REPORT.md             the report you get today, scoped
│       ├── callflow.html               Mermaid call-flow, 15 sections over THIS scope
│       └── .analysis.json              communities/cohesion/gods for this scope
│
├── wiki/                               one crawlable tree, hierarchy in the paths
│   ├── index.md                        domains only — not 3,000 bullets
│   └── <domain-slug>/
│       ├── index.md                    scopes in this domain
│       └── <scope-slug>/
│           ├── index.md                communities in this scope
│           ├── <Community>.md          the article you get today, unchanged in shape
│           └── <GodNode>.md
│
├── obsidian/                           vault mirroring wiki/'s folder structure
├── cache/                              unchanged — ast/, semantic/, semantic-deep/, stat-index.json
├── converted/                          unchanged — office/Workspace markdown sidecars
├── memory/                             unchanged — work-memory docs
└── reflections/                        unchanged — LESSONS.md
```

Dot-prefixed scratch files (`.graphify_python`, `.graphify_root`,
`.graphify_analysis.json`, `.graphify_labels.json`, `.graphify_semantic_marker`,
`.needs_update`) keep their current names and locations. Per-scope analysis
moves inside the scope dir as `.analysis.json` so the root one is unambiguous.

## Why `wiki/` is one tree and not one-per-scope

The alternative — `scopes/<slug>/wiki/` — keeps each scope wholly
self-contained. Rejected because the wiki is a *corpus*: agents crawl it from
`index.md`, `graphify export wiki` writes it as a unit, and the Obsidian vault
is a straight folder mirror of it. Splitting it across scope directories means
the vault has no single root and cross-scope article links have to walk up two
levels for every hop.

The cost of this choice: a scope's artifacts live in two places
(`scopes/<slug>/` for machine data and HTML, `wiki/<domain>/<slug>/` for prose).
`card.json` carries both paths so nothing has to infer them.

## What each new file contains

### `scopes.json` — the partition plan

Written once at the start of the run, updated as scopes complete. This is what
makes the run resumable and the progress visible.

```json
{
  "version": 1,
  "generated_at": "2026-08-15T20:21:00Z",
  "scan_root": "D:/Repos/example",
  "strategy": "manifest",
  "threshold": {"files": 500, "target_files_per_scope": 3000},
  "domains": [
    {"slug": "rendering", "label": "Rendering", "scopes": ["engine-render", "engine-rhi"]}
  ],
  "scopes": [
    {
      "slug": "engine-render",
      "identity": "manifest:Renderer",
      "previous_slugs": ["runtime-renderer"],
      "label": "Engine/Render",
      "path": "Engine/Source/Runtime/Renderer",
      "discovered_by": "Renderer.Build.cs",
      "domain": "rendering",
      "files": 2841,
      "status": "built",
      "content_hash": "9f2c1a7b4e08d3f6",
      "built_at": "2026-08-15T20:24:11Z"
    },
    {"slug": "engine-rhi", "identity": "manifest:RHI", "label": "Engine/RHI", "files": 1204, "status": "pending"}
  ]
}
```

`status` is one of `pending` / `building` / `built` / `cached` / `failed`.
A `failed` scope keeps its prior artifacts and is reported honestly in the root
report rather than silently omitted — same discipline as the existing
`_extraction_incomplete` shrink guard.

### `scopes/<slug>/card.json` — the scope's public interface

Small, bounded, and the only per-scope file the cross-scope link phase reads.
Never contains the scope's full node list.

```json
{
  "slug": "engine-render",
  "label": "Engine/Render",
  "domain": "rendering",
  "path": "Engine/Source/Runtime/Renderer",
  "wiki_path": "wiki/rendering/engine-render/",
  "counts": {"files": 2841, "nodes": 19204, "edges": 41880, "communities": 74},
  "health": {"cohesion_mean": 0.21, "dangling_edges": 0, "ambiguous_pct": 4},
  "god_nodes": [{"id": "…", "label": "FSceneRenderer", "degree": 412}],
  "exports": ["FSceneRenderer", "FMeshPassProcessor", "…"],
  "unresolved_refs": ["FRHICommandList", "…"],
  "cross_scope": [
    {"scope": "engine-rhi", "out": 318, "in": 42},
    {"scope": "engine-core", "out": 90, "in": 1104}
  ]
}
```

`exports` and `unresolved_refs` are the join keys: phase 2 matches one scope's
unresolved refs against every other scope's exports to mint cross-scope edges,
without loading any scope's full graph.

## Scope identity and renames

**Decided: keep a rename history rather than orphaning directories.** Sweeping
unknown scope directories on full builds is simpler but throws away the
incremental cache on every refactor, which is exactly when a large repo can
least afford a full rebuild.

This needs an identity key that is stable across *both* directory moves and
content edits. `content_hash` is not that key — it changes on every commit, so
using it for rename detection would make every edited scope look like a new
one. Two separate fields:

| Field | Changes when | Used for |
|---|---|---|
| `identity` | the scope is genuinely a different unit | rename detection |
| `content_hash` | any member file changes | rebuild / cache decisions |

`identity` resolves in order:

1. **`manifest:<declared-name>`** — the name the build system declares:
   `package.json` `name`, `[package] name` in `Cargo.toml`, `.csproj`
   `AssemblyName`, `go.mod` module path, an Unreal `.Build.cs` module name.
   Survives both moves and edits. This is the common case.
2. **`path:<relative-path>`** for a directory-cut scope with no manifest, with
   rename detected by member-file overlap: if a new scope shares > 0.7 Jaccard
   similarity of member paths with a previous scope, it is that scope renamed.
3. **`hash:<content_hash>`** as a last resort for a scope that is neither
   manifest-declared nor overlapping — treated as new.

On a rebuild, a scope whose `identity` matches a previous entry with a
different slug is **renamed, not rebuilt**: `scopes/<old>/` → `scopes/<new>/`
and `wiki/<domain>/<old>/` → `wiki/<domain>/<new>/`, the old slug is appended
to `previous_slugs`, and only pages that reference it are regenerated. A scope
that also changed domains moves its wiki directory across domains in the same
step.

`previous_slugs` is retained so stale external links (a bookmark, a link in a
PR description) can be resolved rather than 404'd.

### `search-index.json` — one corpus, every page

Flat array, loaded once by every HTML page, so search keeps working when the
graph is spread across hundreds of documents. Bounded to labels and locations —
not bodies.

```json
[{"l": "FSceneRenderer", "k": "node", "s": "engine-render", "h": "scopes/engine-render/graph.html#n=…"},
 {"l": "Rendering",      "k": "domain", "h": "domains/rendering.html"}]
```

Short keys because this file is loaded by the browser and gets large. At ~10⁵
entries it is a few MB; above that it should shard per domain, with the root
index loading only the domain + scope entries and faulting the rest in.

### `graph.json` — the index graph, in partitioned mode

Same node-link schema as today. What changes is *what is in it*:

- one node per scope (`type: "scope"`), carrying the card's counts
- every file-level node, with `scope` as a new attribute
- no symbol-level nodes
- cross-scope edges, weighted by the number of underlying symbol edges

Plus a metadata block so consumers can detect the mode and drill down:

```json
{"graph": {"partitioned": true, "scope_index": "scopes.json", "levels": ["domain", "scope", "community"]}}
```

A consumer that ignores this block gets a valid, coherent, coarse graph — which
is the point.

## Cross-scope edges live only in the index

**Decided: cross-scope edges are written once, into the root `graph.json`.**
They are not mirrored into the endpoint scopes' graphs. A scope graph contains
intra-scope edges and nothing else.

The alternative — mirroring each cross-scope edge into both endpoint scopes —
would make a scope graph self-contained offline, at the cost of storing every
such edge twice and keeping the two copies consistent across independent
incremental rebuilds. Two scopes rebuilt at different times would disagree
about their shared edges, and reconciling that is a distributed-consistency
problem the rest of this design carefully avoids.

Three consequences that must be handled, or this decision silently degrades the
output:

1. **A scope's `graph.html` cannot draw its outbound edges.** It shows
   intra-scope structure only. The cross-scope panel — sourced from
   `card.json`'s `cross_scope` tallies, not from the graph — is what carries
   that information, which is why it is mandatory on every scope page rather
   than a nice-to-have. Do not mint phantom stub nodes for out-of-scope
   targets; an unresolved-looking stub is worse than an honest panel.
2. **Per-scope health diagnostics must not count out-of-scope references as
   dangling.** `diagnose_extraction` flags dangling and missing endpoints
   (`diagnostics.py`), and an edge into another scope looks exactly like one.
   Left alone, every scope in a healthy repo lights up a `GRAPH HEALTH
   WARNING`, which trains people to ignore the gate. Per-scope diagnostics run
   with the scope's `unresolved_refs` as an allowlist; genuinely unresolvable
   refs — those matching no other scope's `exports` after the link phase — are
   reported at the root, once, where they are actionable.
3. **Anything that traverses across scopes goes through the index.** `affected`,
   `path`, and impact analysis resolve at file-level granularity on the root
   graph first, then fault in the relevant scope graphs for symbol detail. A
   traversal run against a single scope graph is correct but bounded to that
   scope, and should say so rather than implying the trail ends there.

## The link graph

Every arrow below is a real href/relative-link that must exist. This is the part
that determines whether the split is navigable or just filed.

**Visual (HTML):**

```
index.html ──────► domains/<d>.html ──────► scopes/<s>/graph.html ──────► source file
     │                    │                          │
     │                    │                          └──► wiki/<d>/<s>/<Community>.md
     ├──────────────► GRAPH_TREE.html ────────────────┘  (tree leaf → scope graph)
     └──────────────► scopes/<s>/callflow.html
```

Every page carries: a breadcrumb back up the chain, the shared search box, and
— on scope pages — an explicit **cross-scope panel** listing inbound and
outbound edge counts with links to the peer scopes. That panel is not optional.
Partitioning hides coupling by construction, and the coupling is what people
open the map to find.

**Prose (Markdown):**

```
GRAPH_REPORT.md ─► domains/<d>.md ─► scopes/<s>/GRAPH_REPORT.md
wiki/index.md ───► wiki/<d>/index.md ─► wiki/<d>/<s>/index.md ─► <Community>.md ◄─► <Community>.md
                                                              └► <GodNode>.md
```

Community-to-community links keep the existing `resolver` mechanism
(`wiki.py:339-360`), now scoped to one directory — which also removes the
current global slug collisions, where two scopes each having a `Parser`
community produced `Parser_2`.

## Progressive write order

What the user sees, in order, during one root-level run:

1. `scopes.json` — every scope `pending`. Partition plan is visible immediately.
2. `index.html` — domain map with placeholder tiles, greyed until built.
3. Per scope, as it completes: `card.json`, `graph.json`, `graph.html`,
   `GRAPH_REPORT.md`, `.analysis.json`, its wiki directory. `scopes.json`
   flips it to `built`; `index.html` is rewritten and the tile lights up.
4. After the last scope: cross-scope link pass → root `graph.json`,
   `GRAPH_TREE.html`, `search-index.json`.
5. Domain clustering → `domains/*`, root `GRAPH_REPORT.md`, final `index.html`.

Steps 1–3 are the answer to "group the information into smaller logical sections
as it progresses" — sections are readable long before the whole map exists.

## Size budgets

Targets for implementation, not hard caps. Each is chosen to keep a browser
responsive and a context window viable.

| Artifact | Target | Enforced by |
|---|---|---|
| root `graph.json` | < 20 MB, < 5,000 viz nodes | partition target; scope-node aggregation |
| `scopes/*/graph.json` | < 30 MB | ~2–5k files per scope |
| any `graph.html` | < 8 MB | the 5,000-node cap it already has |
| `search-index.json` | < 8 MB | shard per domain above that |
| any `GRAPH_REPORT.md` | < 100 KB | existing section caps in `report.py` |
| any wiki article | < 20 KB | existing caps: 25 nodes, 12 links, 20 sources |

## Settled

- **Scope identity** — rename history, keyed on a manifest-declared name that
  survives edits, not on `content_hash`. See *Scope identity and renames*.
- **Cross-scope edges** — written once into the root index, never mirrored into
  scope graphs. See *Cross-scope edges live only in the index*.

## Open questions

1. **`to_wiki`'s wipe-on-write.** It clears `out.glob("*.md")` on every call
   (`wiki.py:319-323`) to avoid orphans from non-deterministic LLM labels. Must
   narrow to the per-scope directory for incremental writes. Defaulting to
   `label_communities_by_hub` (deterministic) largely dissolves the underlying
   problem and should probably land first.
2. **Global vs local god nodes.** `analyze.god_nodes(G)` on the index graph sees
   file-level degree only; a symbol load-bearing across 40 scopes tops no single
   scope's list. Proposed: compute global god nodes from summed cross-scope
   degree during the link phase, surface them in the root report, and keep
   per-scope lists clearly labeled as local.
3. **Domain labels.** `label_communities_by_hub` names a domain after its
   highest-degree member, which for a domain of scopes yields a scope name
   ("Engine/Render") rather than a concept ("Rendering"). Acceptable for v1;
   an opt-in LLM pass over ~20 domains is cheap and can refine it.
