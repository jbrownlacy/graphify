# graphify Benchmarks

How graphify performs as conversational long-term memory and as a
code-intelligence layer, measured on an open harness with competing systems run
under identical conditions (same model, same budgets, same grader).

Last updated: 2026-08-23.

## Summary

graphify's deterministic graph plus hybrid retrieval has the best retrieval
recall on LOCOMO of any system tested, the best LOCOMO QA accuracy per dollar,
ties for the best LongMemEval score, and builds its index with zero LLM credits.
Every system was run on the same harness with one shared model (Kimi K2.6),
identical budgets, and a judge blind-validated against a second independent judge
(90.6% agreement, Cohen's kappa 0.81).

Highlights:
- LOCOMO retrieval recall@10 of 0.497, about 10x mem0 (0.048) and above BM25 (0.362).
- LOCOMO QA accuracy of 45.3%: +18 points over mem0, +14 over BM25, and within
  4.4 points of supermemory at about a tenth of supermemory's ingest cost.
- LongMemEval-S of 76%, tied for best with dense RAG.
- Zero LLM credits to build the graph, and about 11x cheaper memory ingest than
  supermemory ($1.40 vs $15.67).
- Partitioned mode builds a 2.07M-node graph over the whole Unreal Engine 5.8.1
  source tree (93,212 files, 2,296 scopes) in 76 minutes on one desktop, also
  with zero LLM credits.

## Results at a glance

| Suite | Dataset (n) | Metric | graphify | Field |
|---|---|---|---|---|
| Memory | LOCOMO (300) | QA accuracy | 45.3% | supermemory 49.7% (11x ingest cost), bm25 31.3%, mem0 27.3% |
| Memory | LOCOMO (300) | recall@10 | 0.497 | bm25 0.362, mem0 0.048 |
| Memory | LongMemEval-S (50) | QA accuracy | 76% | dense RAG 76%, hybrid 74%, mem0 70% |
| Cost | LOCOMO ingest | USD | ~$1.40 | supermemory $15.67, mem0 $3.48 |
| Cost | graph build | LLM credits | $0 | n/a |
| Scale | UE 5.8.1 (93,212 files) | partitioned build | 2.07M nodes / 3.43M edges in 76 min, $0 | n/a |

## Harness

graphify's own harness. Competing systems (mem0, supermemory) are run as
adapters inside it, so every system sees the same model, token budget, and
grader.

```
ingest  ->  index  ->  search  ->  answer  ->  grade
(build)     (store)    (retrieve)  (Kimi K2.6) (key-fact coverage)
```

- Memory suite (`memory/`): graphify's graph retrieval vs dedicated memory
  systems (mem0, supermemory) and classic baselines (BM25, dense RAG,
  hybrid RRF). mem0 and supermemory run self-hosted as adapters, wired through
  a proxy so their LLM calls also use Kimi K2.6.
- Code suite (`crosstool/`): a fixed coding agent (Claude Opus 4.8, at most 14
  turns, a grep/read/list floor plus one code-intelligence tool) answers graded
  questions on ERPNext, a roughly 1M-LOC production repo
  ([frappe/erpnext](https://github.com/frappe/erpnext)), with a temporal
  sub-suite of 689 weekly AST checkpoints from 2011 to 2026.

## Datasets

- LOCOMO (`locomo10.json`, n=300): multi-session conversational QA.
- LongMemEval-S (n=50, English subset): long-horizon conversational memory.
- ERPNext: a large real-world Python codebase for code intelligence.

LOCOMO and LongMemEval are the same academic datasets other memory systems
report on, so results are cross-referenceable. Datasets are not redistributed;
the harness documents the expected local layout.

## Judge and grading

Answers are graded by Kimi K2.6 against a gold set of atomic key facts a correct
answer must contain:

```
coverage = (covered + 0.5 * partial) / total
```

Every verdict cites a verbatim quote from the answer, so grades are auditable
rather than one opaque score.

Judge validation: the judge was blind-validated against a second, independent
judge on a sampled set at 90.6% agreement, Cohen's kappa 0.81 (substantial
agreement). Most published memory benchmarks disclose no judge validation at
all; we publish ours so the grading itself can be audited.

## Fairness rules

- One model for every LLM role: Kimi K2.6 via Moonshot.
- One shared local embedder where the system allows it: BGE-m3 (1024-d,
  multilingual).
- Identical token budgets. Every run writes a spend ledger and respects
  `--max-spend`.
- Graphs build AST-only with no LLM (an unset API key produces zero credits);
  embeddings use a local deterministic model.

## Results: conversational memory

### LOCOMO (n=300)

Sorted by recall@10.

| System | QA accuracy | recall@10 | Ingest cost |
|---|---|---|---|
| **graphify** (graph-expand) | **45.3%** | **0.497** | ~$1.40 |
| hybrid RRF | 43.3% | 0.493 | $0 (shared index) |
| graphify (SurrealDB engine) | 43.3% | 0.485 | $0 (shared index) |
| dense RAG | 41.3% | 0.439 | $0 (shared index) |
| BM25 | 31.3% | 0.362 | $0 (shared index) |
| supermemory | 49.7% | 0.149* | $15.67 |
| mem0 | 27.3% | 0.048 | $3.48 |

Bold marks graphify's primary configuration, not the column maximum. Baselines
retrieve from the same harness-built index, so they incur no separate ingest
cost.

`*` Retrieval-recall is embedder-confounded: supermemory's self-host locks in
its own 768-d English-only embedder rather than the shared BGE-m3. The
QA-accuracy axis (a shared Kimi reader and judge over each system's hits) is the
clean comparison.

Reading: supermemory scores a few points higher on raw QA, but at about 11x the
ingest cost ($15.67 vs $1.40) and with about 3x worse retrieval recall. graphify
has the best retrieval recall on LOCOMO of any system tested, the best QA of the
systems on the shared embedder, and does it for about a tenth of supermemory's
cost. It retrieves the right memory about 10x more often than mem0 and answers
+18 points more accurately. A seed-only ablation (no graph expansion) still
scores 42.7% at $1.40 ingest, so most of the accuracy holds at the cheapest
setting.

### LongMemEval-S (n=50)

| System | QA accuracy | recall@10 |
|---|---|---|
| **graphify** (graph-expand) | **76%** | **0.844** |
| dense RAG | 76% | 0.848 |
| graphify (SurrealDB engine) | 74% | 0.833 |
| hybrid RRF | 74% | 0.822 |
| BM25 | 70% | 0.710 |
| mem0 | 70% | 0.344 |

graphify ties dense RAG for the best QA accuracy (76%); dense RAG edges it on
recall (0.848 vs 0.844). Both retrieve far more than mem0 (recall 0.344).

## Results: code intelligence

On ERPNext (a roughly 1M-LOC production repo), giving a fixed coding agent one
graphify tool lifts key-fact coverage across the graded question set (n=6) from
70.8% (a grep and read baseline) to 82.0%, at about 140K tokens per query.
graphify pays for itself in accuracy against searching raw files, and avoids the
context-stuffing anti-pattern of packing the whole repo into every turn (which
costs roughly 20x the tokens for lower coverage).

## Results: temporal (15 years of ERPNext)

689 weekly AST checkpoints, 2011 to 2026, built deterministically with no LLM.

| Checkpoint | Nodes | Edges | Files |
|---|---|---|---|
| 2011-06-08 | 3,069 | 2,900 | 1,032 |
| 2026-06-24 | 22,620 | 48,710 | 3,758 |

The graph grows about 7x in nodes and 17x in edges across the span. As the
codebase grows, plain lexical retrieval finds less of the answer while graph and
semantic retrieval scale with it, and the AST extraction itself stays stable.

## Results: whole-project partitioned builds

Partitioned mode (`--partition`) splits a repository into scopes discovered from
its build manifests, builds each scope independently, and links them through a
root index. These two runs measure it on real Unreal Engine codebases: the engine
itself, which is an order of magnitude larger than the ERPNext checkpoints above,
and a private game project at typical studio scale.

Both runs were AST-only (`--code-only`, no API key), non-interactive, and cost
zero LLM credits. Machine for both: AMD Ryzen 9 9950X (16 cores, 32 threads),
125.6 GB RAM, Windows 11 Enterprise. The two runs were executed sequentially, not
concurrently, so the wall-clock figures are uncontended.

### Unreal Engine 5.8.1

Engine build: `++UE5+Release-5.8`, version 5.8.1, changelist 56057345, promoted
build, non-licensee. Scanned subtrees: `Engine/Source` and `Engine/Plugins`. The
engine install itself was treated as read-only; output was written outside the
install directory via `--out`.

Excluded, and why:

- `Engine/Source/ThirdParty` - vendored upstream libraries, not covered by any
  `.Build.cs` module, so they produce scopes that describe other people's code.
- Build and asset outputs: `Binaries/`, `Intermediate/`, `Content/`,
  `DerivedDataCache/`, `Saved/`.
- Non-source engine top-level directories: `Engine/Build`, `Engine/Config`,
  `Engine/Documentation`, `Engine/Extras`, `Engine/Platforms`,
  `Engine/Programs`, `Engine/Shaders`.

`Engine/Source/Programs` was kept (only the top-level `Engine/Programs` is
excluded). This is a stated scope reduction, not a silent one: the run covers
engine and plugin first-party source, not the whole engine install.

| Measure | Value |
|---|---|
| Code files found by scan | 93,212 |
| Files seen by the partitioner | 96,181 |
| Files not classified into a scope (unmapped) | 7,505 |
| Domains | 21 |
| Scopes | 2,296 |
| Nodes | 2,069,586 |
| Edges | 3,431,892 |
| Cross-scope edges | 802,854 |
| Root index graph | 103,011 nodes / 674,598 edges |
| Wall-clock, total | 4,541 s (75 min 41 s) |
| Wall-clock, orchestrator-reported | 3,638 s |
| Wall-clock, scan and classify | ~904 s |
| Output | 150,927 files, 7.55 GB |
| LLM credits | $0 |
| Exit code | 0, no interactive prompt |

The partitioner sees a slightly wider file set than the code-file scan (96,181 vs
93,212); both are reported as measured rather than reconciled.

Against the 2026-06-24 ERPNext checkpoint (3,758 files / 22,620 nodes / 48,710
edges), this run is 24.8x the files, 91.5x the nodes, and 70.5x the edges. The
"order of magnitude larger" bar is met on all three axes.

#### Size budgets

Six of the spec's artifact budgets are breached at this scale. Reported in full
rather than glossed:

| Artifact | Budget | Worst observed | Over budget |
|---|---|---|---|
| Root index graph (bytes) | 20 MB | 368 MB (385,856,845 B) | 18.4x |
| Root index visualised nodes | 5,000 | 103,011 | 20.6x |
| Search index per shard | 8 MB | 125.6 MB (131,727,633 B), single shard | 15.7x |
| Per-scope graph | 30 MB | 182,443,211 B | 10 of 2,296 scopes over |
| Graph HTML page | 8 MB | 9,183,946 B | 3 of 2,296 over |
| `GRAPH_REPORT.md` | 100 KB | 714,102 B | 50 of 2,297 over |
| Wiki article | 20 KB | 219,764 B | 84 of 137,123 over |

Notes on the breaches:

- The root index adds one node per file, so its node count tracks the corpus
  directly; at 93K files it cannot fit a 5,000-node visualisation budget without
  a summarisation step.
- Search-index sharding is not implemented yet, so the whole index lands in one
  shard. The 8 MB figure is a per-shard budget, so this breach is an artifact of
  the missing sharding rather than of index size alone.
- Of the 10 over-budget per-scope graphs, 2 are directory-cut scopes (8,258 and
  6,336 files) and 8 are `-subN` slices of oversize engine modules (CoreUObject,
  Engine, Renderer, Chaos, UnrealEd, Niagara). The oversize-module split fires,
  but not aggressively enough to hold 30 MB on the largest engine modules.
- Domain pages held: 21 pages, largest 169,095 B, zero breaches.

### A private UE 5.8 game project

A private UE 5.8 game project (6 plugins, 15 modules), scanned over its game
source and plugin trees only, not the engine. Reproducible by pinning the project
to Perforce changelist 769018 and running the same partitioned AST-only command.
Project identifiers are withheld.

| Measure | Value |
|---|---|
| Code files | 1,007 |
| Files not classified into a scope (unmapped) | 19 |
| Domains | 5 |
| Scopes | 17 |
| Nodes | 13,862 |
| Edges | 21,968 |
| Cross-scope edges | 64 |
| Root index graph | 1,043 nodes / 53 edges |
| Wall-clock, total | 34.4 s |
| Wall-clock, orchestrator-reported | 22.2 s |
| Output | 1,261 files, 47.9 MB |
| LLM credits | $0 |
| Exit code | 0, no interactive prompt |

Size budgets: one breach, a single scope wiki `index.md` at 38,417 B against the
20 KB budget. Everything else held, including the root graph (483,288 B), the
largest per-scope graph (11,709,407 B against 30 MB), the largest graph HTML page
(7,107,273 B against 8 MB), the largest `GRAPH_REPORT.md` (99,803 B against
100 KB), and the search index (1,189,514 B in a single shard).

This project is smaller than the ERPNext checkpoint, so it is not the
order-of-magnitude datapoint; it is included as a whole-project run at typical
game-project scale, where a full partitioned build finishes in about half a
minute.

## Cost and token economics

- Graph construction costs zero LLM credits. graphify extracts with tree-sitter
  (deterministic, about 40 languages) and a local embedder, so building the
  index uses no API tokens. Most memory and semantic-retrieval systems pay a
  per-document LLM ingest cost.
- Memory ingest is about 11x cheaper: graphify's LOCOMO ingest runs around
  $1.40 against supermemory's $15.67.
- Every number here is backed by a per-run spend ledger in the harness output.

## Reproducing

Set `MOONSHOT_API_KEY`. Datasets are fetched to the local layout documented in
the harness. Each run respects `--max-spend` and writes a spend ledger.

```bash
# Memory (LOCOMO). This invokes the SurrealDB-engine row (43.3%); the
# graph-expand headline (45.3%) is a separate adapter in the same harness.
python memory/runner.py --phase 3 --split locomo --n 300 \
  --adapters graphify_v1_surreal --cn natural --workers 6 --max-spend 15

# Code cross-tool (ERPNext)
python crosstool/run.py --repo erpnext --max-spend <budget>
```

The whole-project partitioned runs need no API key and no harness. For the
Unreal Engine 5.8.1 figures, with `<ENGINE>` the engine directory of a UE 5.8.1
install and `<OUT>` a writable directory outside it:

```bash
graphify extract "<ENGINE>" --out "<OUT>" --code-only --partition \
  --exclude "/Source/ThirdParty/" \
  --exclude "/Binaries/" --exclude "/Build/" --exclude "/Config/" \
  --exclude "/Content/" --exclude "/DerivedDataCache/" \
  --exclude "/Documentation/" --exclude "/Extras/" \
  --exclude "/Intermediate/" --exclude "/Platforms/" \
  --exclude "/Programs/" --exclude "/Saved/" --exclude "/Shaders/" \
  --exclude "Content/" --exclude "Binaries/" \
  --exclude "Intermediate/" --exclude "DerivedDataCache/" --exclude "Saved/"
```

`--out DIR` writes to `DIR/graphify-out/` and anchors the AST cache there, so the
scanned tree stays untouched.
