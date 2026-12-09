"""Hub and god-node ranking ignores noise and demotes test code.

Prevents: whole-repo reports whose god nodes are test helpers (`_write()`,
`_labels()`), a CHANGELOG title, or community hubs named after imported stdlib
types (`Path`, `Counter`), and reports listing a dozen communities with the
same label because a document is duplicated across generated copies.
"""

from __future__ import annotations

import networkx as nx

from graphify.analyze import god_nodes
from graphify.cluster import label_communities_by_hub
from graphify.scope_link import link_scopes


def _fan(G: nx.Graph, hub: str, n: int, relation: str = "calls", prefix: str = "") -> None:
    for i in range(n):
        leaf = f"{prefix or hub}_leaf{i}"
        G.add_node(leaf, label=f"leaf{i}()", source_file=G.nodes[hub]["source_file"])
        G.add_edge(hub, leaf, relation=relation)


def test_test_helper_ranks_after_product_code():
    G = nx.Graph()
    G.add_node("helper", label="_write()", source_file="tests/conftest.py")
    G.add_node("core", label="parse()", source_file="pkg/core.py")
    _fan(G, "helper", 50)
    _fan(G, "core", 10)

    labels = [n["label"] for n in god_nodes(G, top_n=1)]
    assert labels == ["parse()"]


def test_test_nodes_fill_remaining_slots():
    """A graph of only tests still reports its own hubs."""
    G = nx.Graph()
    G.add_node("helper", label="_write()", source_file="tests/conftest.py")
    _fan(G, "helper", 5)
    assert [n["label"] for n in god_nodes(G, top_n=1)] == ["_write()"]


def test_changelog_title_is_not_a_god_node():
    G = nx.Graph()
    G.add_node("cl", label="Changelog", source_file="CHANGELOG.md")
    G.add_node("api", label="Client", source_file="pkg/client.py")
    _fan(G, "cl", 40, relation="contains")
    _fan(G, "api", 12)

    assert [n["label"] for n in god_nodes(G, top_n=1)] == ["Client"]


def test_class_with_methods_is_still_a_god_node():
    """Only contains-dominated nodes are containers; real hubs with mixed edges stay."""
    G = nx.Graph()
    G.add_node("cls", label="Engine", source_file="pkg/engine.py")
    _fan(G, "cls", 8, relation="contains")
    _fan(G, "cls", 8, relation="calls", prefix="callers")
    assert [n["label"] for n in god_nodes(G, top_n=1)] == ["Engine"]


def test_community_hub_skips_stdlib_placeholder():
    G = nx.Graph()
    G.add_node("path", label="Path", source_file="")
    G.add_node("load", label="load_config()", source_file="pkg/config.py")
    G.add_node("save", label="save_config()", source_file="pkg/config.py")
    for n in ("load", "save"):
        G.add_edge(n, "path", relation="references")
    G.add_edge("load", "save", relation="calls")
    G.add_node("x", label="x()", source_file="pkg/config.py")
    G.add_edge("x", "path", relation="references")

    labels = label_communities_by_hub(G, {0: ["path", "load", "save", "x"]})
    assert labels[0] in {"load_config", "save_config"}


def test_community_of_only_noise_falls_back_to_highest_degree():
    G = nx.Graph()
    G.add_node("path", label="Path", source_file="")
    G.add_node("any", label="Any", source_file="")
    G.add_edge("path", "any")
    labels = label_communities_by_hub(G, {0: ["path", "any"]})
    assert labels[0] in {"Path", "Any"}


def test_duplicate_community_labels_are_disambiguated():
    G = nx.Graph()
    communities = {}
    for cid, src in enumerate(["docs/skill-codex.md", "docs/skill-aider.md", "x/a/skill.md", "x/a/skill.md"]):
        hub = f"h{cid}"
        G.add_node(hub, label="What You Must Do", source_file=src)
        leaves = []
        for i in range(3):
            leaf = f"{hub}_{i}"
            G.add_node(leaf, label=f"step {cid}.{i}", source_file=src)
            G.add_edge(hub, leaf, relation="references")
            leaves.append(leaf)
        communities[cid] = [hub, *leaves]

    labels = label_communities_by_hub(G, communities)
    # Same source file twice: no path tail separates them, so the community id does.
    assert labels[2] == "What You Must Do (x/a/skill.md) #2"
    assert labels[3] == "What You Must Do (x/a/skill.md) #3"
    assert len(set(labels.values())) == 4


def test_duplicate_labels_fall_back_to_extension_when_paths_tie():
    G = nx.Graph()
    communities = {}
    sources = [
        "skills/codex/references/query.md",
        "skills/amp/references/query.md",
        "skills/skill-codex.md",
        "fixtures/sample.java",
        "fixtures/sample.kt",
    ]
    for cid, src in enumerate(sources):
        hub = f"h{cid}"
        G.add_node(hub, label="Reference", source_file=src)
        G.add_node(f"{hub}_leaf", label=f"leaf {cid}", source_file=src)
        G.add_edge(hub, f"{hub}_leaf", relation="references")
        communities[cid] = [hub, f"{hub}_leaf"]

    labels = label_communities_by_hub(G, communities)
    # Extensions only come in when no extension-free tail separates the group,
    # which the sample.java / sample.kt pair forces here.
    assert labels == {
        0: "Reference (codex/references/query.md)",
        1: "Reference (amp/references/query.md)",
        2: "Reference (skills/skill-codex.md)",
        3: "Reference (fixtures/sample.java)",
        4: "Reference (fixtures/sample.kt)",
    }


def test_duplicate_labels_with_same_stem_use_parent_directories():
    G = nx.Graph()
    communities = {}
    for cid, src in enumerate(["skills/codex/references/query.md", "skills/amp/references/query.md"]):
        hub = f"h{cid}"
        G.add_node(hub, label="Reference", source_file=src)
        communities[cid] = [hub]
    assert label_communities_by_hub(G, communities) == {
        0: "Reference (codex/references/query)",
        1: "Reference (amp/references/query)",
    }


def test_unique_labels_are_unchanged():
    G = nx.Graph()
    G.add_node("a", label="alpha()", source_file="pkg/a.py")
    G.add_node("b", label="beta()", source_file="pkg/b.py")
    assert label_communities_by_hub(G, {0: ["a"], 1: ["b"]}) == {0: "alpha", 1: "beta"}


def test_global_god_nodes_rank_test_scopes_last():
    cards = [
        {
            "slug": "tests",
            "path": "tests",
            "exports": [],
            "unresolved_refs": [],
            "god_nodes": [{"id": "tests::w", "label": "_write()", "degree": 90}],
        },
        {
            "slug": "pkg",
            "path": "pkg",
            "exports": [],
            "unresolved_refs": [],
            "god_nodes": [{"id": "pkg::p", "label": "parse()", "degree": 20}],
        },
    ]
    ranked = [n["label"] for n in link_scopes(cards)["global_god_nodes"]]
    assert ranked == ["parse()", "_write()"]
