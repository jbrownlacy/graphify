"""Quick verification of cross-scope wiki link functionality."""
from pathlib import Path
import networkx as nx
from graphify.wiki import to_partitioned_wiki


def make_test_graph(prefix, external_refs):
    """Create a test graph with cross-scope references."""
    G = nx.Graph()
    G.add_node(f"{prefix}__n1", label="parse", file_type="code", source_file="parser.py")
    G.add_node(f"{prefix}__n2", label="validate", file_type="code", source_file="parser.py")

    for ext_ref in external_refs:
        label = ext_ref.split("__")[-1]
        G.add_node(ext_ref, label=label)  # No source_file

    G.add_edge(f"{prefix}__n1", f"{prefix}__n2", relation="calls")
    for ext_ref in external_refs:
        G.add_edge(f"{prefix}__n1", ext_ref, relation="calls")

    return G


def main():
    tmp = Path("D:/Repos/graphify/test_wiki_output")
    tmp.mkdir(exist_ok=True)

    G_a = make_test_graph("scope-a", ["scope-b__Logger", "scope-b__Config"])
    communities_a = {0: ["scope-a__n1", "scope-a__n2"]}
    labels_a = {0: "Parsing"}

    scope_metadata = {
        "scope-b": {
            "label": "Scope B",
            "domain_slug": "domain-alpha",
        }
    }

    count = to_partitioned_wiki(
        scope_slug="scope-a",
        domain_slug="domain-alpha",
        domain_label="Alpha Domain",
        scope_label="Scope A",
        G=G_a,
        communities=communities_a,
        wiki_root=tmp,
        community_labels=labels_a,
        scope_metadata=scope_metadata,
    )

    print(f"Wrote {count} articles")

    article_path = tmp / "domain-alpha" / "scope-a" / "Parsing.md"
    if article_path.exists():
        content = article_path.read_text()
        print("\nArticle content:")
        print(content)

        if "### Dependencies on Other Scopes" in content:
            print("\n✓ Cross-scope section found!")
        else:
            print("\n✗ Cross-scope section NOT found")

        if "[Scope B](../scope-b/index.md)" in content:
            print("✓ Link to Scope B found!")
        else:
            print("✗ Link to Scope B NOT found")
    else:
        print(f"Article not found at {article_path}")


if __name__ == "__main__":
    main()
