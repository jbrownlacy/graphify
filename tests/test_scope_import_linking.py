"""Import-based cross-scope linking for directory scopes.

Prevents: a directory-partitioned repo producing no cross-scope edges even when
one scope imports another's modules (e.g. tests/ importing the package). The
extractor drops calls to callees outside the extracted file set and build()
prunes import edges whose target is in another scope, so the card has to carry
the import targets and the linker has to join them against module IDs.
"""

from __future__ import annotations

from pathlib import Path

import networkx as nx

from graphify.scope_card import build_card, load_card
from graphify.scope_link import link_scopes
from graphify.scopes import build_scope, collect_external_imports


# --- collect_external_imports ------------------------------------------------


def test_collect_external_imports_keeps_only_dangling_import_targets():
    extraction = {
        "nodes": [{"id": "pkg_a"}, {"id": "pkg_b"}],
        "edges": [
            {"source": "pkg_a", "target": "pkg_b", "relation": "imports_from"},  # internal
            {"source": "pkg_a", "target": "json", "relation": "imports"},
            {"source": "pkg_a", "target": "lib_core", "relation": "imports_from"},
            {"source": "pkg_a", "target": "lib_core", "relation": "imports"},  # dup
            {"source": "pkg_a", "target": "lib_lazy", "relation": "dynamic_import"},
            {"source": "pkg_a", "target": "some_fn", "relation": "calls"},  # not an import
        ],
    }
    assert collect_external_imports(extraction) == ["json", "lib_core", "lib_lazy"]


# --- build_card ----------------------------------------------------------------


def _scope_graph() -> nx.Graph:
    G = nx.Graph()
    G.add_node("lib::lib_core", label="core.py", source_file="lib/core.py", local_id="lib_core")
    G.add_node(
        "lib::lib_core_parse", label="parse()", source_file="lib/core.py", local_id="lib_core_parse"
    )
    G.add_node("lib::lib_init", label="__init__.py", source_file="lib/__init__.py", local_id="lib_init")
    G.add_node("lib::path", label="Path", source_file="", local_id="path")
    return G


def test_card_lists_module_ids_with_package_alias():
    card = build_card(_scope_graph(), {"slug": "lib", "path": "lib"})
    # File nodes only, plus the package ID for the __init__.py initialiser.
    assert card["export_modules"] == ["lib", "lib_core", "lib_init"]


def test_card_unresolved_imports_exclude_own_modules():
    card = build_card(
        _scope_graph(),
        {"slug": "lib", "path": "lib"},
        external_imports=["json", "lib_core", "app_main"],
    )
    assert card["unresolved_imports"] == ["app_main", "json"]


def test_directory_scope_with_subpath_exports_all_symbols():
    """A non-root directory scope (no Public/Private layout) exports everything."""
    card = build_card(_scope_graph(), {"slug": "lib", "path": "lib", "identity": "dir:lib"})
    assert "parse()" in card["exports"]


def test_unreal_module_identity_still_filters_to_public():
    G = nx.Graph()
    G.add_node("m::a", label="FPublicThing", source_file="Source/M/Public/A.h")
    G.add_node("m::b", label="FHidden", source_file="Source/M/Classes/B.h")
    card = build_card(G, {"slug": "m", "path": "Source/M", "identity": "module:M"})
    assert card["exports"] == ["FPublicThing"]


# --- link_scopes ---------------------------------------------------------------


def _card(slug, *, modules=(), imports=(), exports=(), refs=()):
    return {
        "slug": slug,
        "exports": list(exports),
        "unresolved_refs": list(refs),
        "export_modules": list(modules),
        "unresolved_imports": list(imports),
        "god_nodes": [],
    }


def test_import_creates_cross_scope_edge():
    cards = [
        _card("tests", imports=["lib_core", "json", "pytest"]),
        _card("lib", modules=["lib_core", "lib"]),
    ]
    result = link_scopes(cards)

    assert result["cross_scope_edges"] == [
        {
            "from_scope": "tests",
            "to_scope": "lib",
            "symbols": ["lib_core"],
            "provenance": ["import"],
        }
    ]
    # Stdlib/third-party imports are not repo symbols and must not be reported.
    assert result["globally_unresolved"] == []
    assert result["updated_cards"][0]["cross_scope"] == {"lib": {"out": 1, "in": 0}}


def test_import_and_symbol_join_share_one_edge_with_both_provenances():
    cards = [
        _card("app", imports=["lib_core"], refs=["Parser"]),
        _card("lib", modules=["lib_core"], exports=["Parser"]),
    ]
    edges = link_scopes(cards)["cross_scope_edges"]
    assert len(edges) == 1
    assert edges[0]["symbols"] == ["Parser", "lib_core"]
    assert edges[0]["provenance"] == ["symbol_join", "import"]


def test_import_only_edge_is_not_labelled_symbol_join_by_declared_deps():
    cards = [
        _card("game", imports=["engine_core"]),
        _card("engine", modules=["engine_core"]),
    ]
    entries = [
        {"slug": "game", "identity": "module:Game", "private_deps": ["Engine"]},
        {"slug": "engine", "identity": "module:Engine"},
    ]
    edges = link_scopes(cards, scope_entries=entries)["cross_scope_edges"]
    assert edges[0]["provenance"] == ["import", "declared_private"]


def test_symbol_defined_in_own_scope_makes_no_self_edge():
    """A ref the scope itself exports resolves locally, even if another scope also exports it."""
    cards = [
        _card("tests", exports=["HttpClient"], refs=["HttpClient"]),
        _card("other", exports=["HttpClient"]),
    ]
    result = link_scopes(cards)
    assert result["cross_scope_edges"] == []
    assert result["ambiguous_symbols"] == []
    assert result["globally_unresolved"] == []


def test_cards_without_import_fields_still_link():
    """Cards written before this change (no import fields) keep working."""
    cards = [
        {"slug": "a", "exports": [], "unresolved_refs": ["X"], "god_nodes": []},
        {"slug": "b", "exports": ["X"], "unresolved_refs": [], "god_nodes": []},
    ]
    edges = link_scopes(cards)["cross_scope_edges"]
    assert edges == [{"from_scope": "a", "to_scope": "b", "symbols": ["X"]}]


# --- end to end ----------------------------------------------------------------


def test_two_directory_python_project_links_tests_to_package(tmp_path: Path):
    """The regression: tests/ importing the package must yield a cross-scope edge."""
    root = tmp_path / "proj"
    (root / "mypkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "mypkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "mypkg" / "core.py").write_text(
        "def parse(text):\n    return text.split()\n", encoding="utf-8"
    )
    (root / "tests" / "test_core.py").write_text(
        "import json\n"
        "from mypkg.core import parse\n"
        "from mypkg import core\n\n"
        "def test_parse():\n    assert parse('a b') == ['a', 'b']\n",
        encoding="utf-8",
    )
    files = [
        Path("mypkg/__init__.py"),
        Path("mypkg/core.py"),
        Path("tests/test_core.py"),
    ]
    out = tmp_path / "graphify-out"
    scopes = [
        {"slug": "mypkg", "path": "mypkg", "identity": "dir:mypkg"},
        {"slug": "tests", "path": "tests", "identity": "dir:tests"},
    ]
    for scope in scopes:
        build_scope(scope, files, root, out, code_only=True)

    cards = [load_card(out, s["slug"]) for s in scopes]
    assert "mypkg_core" in cards[0]["export_modules"]
    assert "mypkg_core" in cards[1]["unresolved_imports"]

    edges = link_scopes(cards, scope_entries=scopes)["cross_scope_edges"]
    tests_to_pkg = [e for e in edges if (e["from_scope"], e["to_scope"]) == ("tests", "mypkg")]
    assert len(tests_to_pkg) == 1
    assert "mypkg_core" in tests_to_pkg[0]["symbols"]
    assert "import" in tests_to_pkg[0]["provenance"]
    # Nothing points the other way.
    assert not [e for e in edges if e["from_scope"] == "mypkg"]
