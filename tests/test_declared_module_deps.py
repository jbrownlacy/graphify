"""Slice 1.10 - Seed cross-scope edges from declared module dependencies.

Prevents: Missing cross-scope edges when C++ symbol resolution is weak.
Ensures: Module dependencies declared in .Build.cs become cross-scope edges.
"""

from __future__ import annotations

from pathlib import Path

from graphify.scope_card import build_card
from graphify.scope_link import link_scopes
from graphify.scopes import plan_scopes


def test_public_dependency_produces_declared_edge(tmp_path: Path) -> None:
    """Module listing RenderCore in PublicDependencyModuleNames produces one edge to RenderCore scope."""
    # Create a minimal Unreal fixture with two modules where one depends on the other
    project_root = tmp_path / "TestProject"
    project_root.mkdir()

    # Create .uproject
    (project_root / "TestProject.uproject").write_text("{}")

    # Create module A (depends on module B)
    module_a_dir = project_root / "Source" / "ModuleA"
    module_a_dir.mkdir(parents=True)
    (module_a_dir / "ModuleA.Build.cs").write_text("""
public class ModuleA : ModuleRules {
    public ModuleA(ReadOnlyTargetRules Target) : base(Target) {
        PublicDependencyModuleNames.AddRange(new string[] { "ModuleB" });
    }
}
""")
    (module_a_dir / "Public" / "dummy.h").mkdir(parents=True)
    (module_a_dir / "Public" / "dummy.h").write_text("// dummy")

    # Create module B
    module_b_dir = project_root / "Source" / "ModuleB"
    module_b_dir.mkdir(parents=True)
    (module_b_dir / "ModuleB.Build.cs").write_text("""
public class ModuleB : ModuleRules {
    public ModuleB(ReadOnlyTargetRules Target) : base(Target) { }
}
""")
    (module_b_dir / "Public" / "dummy.h").mkdir(parents=True)
    (module_b_dir / "Public" / "dummy.h").write_text("// dummy")

    # Plan scopes
    all_files = list(project_root.rglob("*"))
    all_files = [f for f in all_files if f.is_file()]

    scope_entries = plan_scopes(all_files, project_root, target_files_per_scope=1000)

    # Build minimal cards (no actual graphs, just scope info)
    cards = []
    for entry in scope_entries:
        card = {
            "slug": entry["slug"],
            "label": entry["slug"].replace("-", " ").title(),
            "domain": "",
            "path": entry["path"],
            "wiki_path": "",
            "counts": {"nodes": 0, "edges": 0},
            "health": {},
            "god_nodes": [],
            "exports": [],
            "unresolved_refs": [],
            "cross_scope": {},
        }
        cards.append(card)

    # Link scopes with declared dependencies
    result = link_scopes(cards, scope_entries)

    # Verify: one edge from ModuleA to ModuleB with declared_public provenance
    edges = result["cross_scope_edges"]
    module_a_slug = next(e["slug"] for e in scope_entries if "ModuleA" in e["identity"])
    module_b_slug = next(e["slug"] for e in scope_entries if "ModuleB" in e["identity"])

    matching_edges = [
        e for e in edges
        if e["from_scope"] == module_a_slug and e["to_scope"] == module_b_slug
    ]

    assert len(matching_edges) == 1, f"Expected 1 edge from ModuleA to ModuleB, got {len(matching_edges)}"
    edge = matching_edges[0]
    assert "provenance" in edge, "Edge should have provenance field"
    assert "declared_public" in edge["provenance"], f"Expected declared_public in provenance, got {edge['provenance']}"


def test_private_dependency_produces_distinct_edge(tmp_path: Path) -> None:
    """Dependency in PrivateDependencyModuleNames produces an edge distinguishable from public."""
    project_root = tmp_path / "TestProject"
    project_root.mkdir()
    (project_root / "TestProject.uproject").write_text("{}")

    # Module with private dependency
    module_a_dir = project_root / "Source" / "ModuleA"
    module_a_dir.mkdir(parents=True)
    (module_a_dir / "ModuleA.Build.cs").write_text("""
public class ModuleA : ModuleRules {
    public ModuleA(ReadOnlyTargetRules Target) : base(Target) {
        PrivateDependencyModuleNames.AddRange(new string[] { "ModuleB" });
    }
}
""")
    (module_a_dir / "Public" / "dummy.h").mkdir(parents=True)
    (module_a_dir / "Public" / "dummy.h").write_text("// dummy")

    module_b_dir = project_root / "Source" / "ModuleB"
    module_b_dir.mkdir(parents=True)
    (module_b_dir / "ModuleB.Build.cs").write_text("""
public class ModuleB : ModuleRules { }
""")
    (module_b_dir / "Public" / "dummy.h").mkdir(parents=True)
    (module_b_dir / "Public" / "dummy.h").write_text("// dummy")

    all_files = list(project_root.rglob("*"))
    all_files = [f for f in all_files if f.is_file()]
    scope_entries = plan_scopes(all_files, project_root, target_files_per_scope=1000)

    cards = []
    for entry in scope_entries:
        card = {
            "slug": entry["slug"],
            "label": entry["slug"],
            "domain": "",
            "path": entry["path"],
            "wiki_path": "",
            "counts": {"nodes": 0, "edges": 0},
            "health": {},
            "god_nodes": [],
            "exports": [],
            "unresolved_refs": [],
            "cross_scope": {},
        }
        cards.append(card)

    result = link_scopes(cards, scope_entries)
    edges = result["cross_scope_edges"]

    module_a_slug = next(e["slug"] for e in scope_entries if "ModuleA" in e["identity"])
    module_b_slug = next(e["slug"] for e in scope_entries if "ModuleB" in e["identity"])

    matching_edge = next(
        (e for e in edges if e["from_scope"] == module_a_slug and e["to_scope"] == module_b_slug),
        None
    )

    assert matching_edge is not None, "Expected edge from ModuleA to ModuleB"
    assert "declared_private" in matching_edge["provenance"], \
        f"Expected declared_private in provenance, got {matching_edge['provenance']}"


def test_declared_dependency_to_missing_module_is_unresolved(tmp_path: Path) -> None:
    """Declared dependency naming a module absent from the scan is recorded as unresolved."""
    project_root = tmp_path / "TestProject"
    project_root.mkdir()
    (project_root / "TestProject.uproject").write_text("{}")

    # Module depending on non-existent module
    module_a_dir = project_root / "Source" / "ModuleA"
    module_a_dir.mkdir(parents=True)
    (module_a_dir / "ModuleA.Build.cs").write_text("""
public class ModuleA : ModuleRules {
    public ModuleA(ReadOnlyTargetRules Target) : base(Target) {
        PublicDependencyModuleNames.AddRange(new string[] { "NonExistentModule" });
    }
}
""")
    (module_a_dir / "Public" / "dummy.h").mkdir(parents=True)
    (module_a_dir / "Public" / "dummy.h").write_text("// dummy")

    all_files = list(project_root.rglob("*"))
    all_files = [f for f in all_files if f.is_file()]
    scope_entries = plan_scopes(all_files, project_root, target_files_per_scope=1000)

    cards = []
    for entry in scope_entries:
        card = {
            "slug": entry["slug"],
            "label": entry["slug"],
            "domain": "",
            "path": entry["path"],
            "wiki_path": "",
            "counts": {"nodes": 0, "edges": 0},
            "health": {},
            "god_nodes": [],
            "exports": [],
            "unresolved_refs": [],
            "cross_scope": {},
        }
        cards.append(card)

    result = link_scopes(cards, scope_entries)

    # Verify: NonExistentModule appears in globally_unresolved
    globally_unresolved = result["globally_unresolved"]
    unresolved_symbols = [entry["symbol"] for entry in globally_unresolved]

    assert "@module:NonExistentModule" in unresolved_symbols, \
        f"Expected @module:NonExistentModule in unresolved, got {unresolved_symbols}"


def test_declared_and_symbol_join_edge_carries_both_provenances(tmp_path: Path) -> None:
    """Pair with both declared dependency and symbol-join edge yields one edge with both provenances."""
    project_root = tmp_path / "TestProject"
    project_root.mkdir()
    (project_root / "TestProject.uproject").write_text("{}")

    # Module A depends on B and also references a symbol from B
    module_a_dir = project_root / "Source" / "ModuleA"
    module_a_dir.mkdir(parents=True)
    (module_a_dir / "ModuleA.Build.cs").write_text("""
public class ModuleA : ModuleRules {
    public ModuleA(ReadOnlyTargetRules Target) : base(Target) {
        PublicDependencyModuleNames.AddRange(new string[] { "ModuleB" });
    }
}
""")
    (module_a_dir / "Public" / "dummy.h").mkdir(parents=True)
    (module_a_dir / "Public" / "dummy.h").write_text("// dummy")

    module_b_dir = project_root / "Source" / "ModuleB"
    module_b_dir.mkdir(parents=True)
    (module_b_dir / "ModuleB.Build.cs").write_text("""
public class ModuleB : ModuleRules { }
""")
    (module_b_dir / "Public" / "dummy.h").mkdir(parents=True)
    (module_b_dir / "Public" / "dummy.h").write_text("// dummy")

    all_files = list(project_root.rglob("*"))
    all_files = [f for f in all_files if f.is_file()]
    scope_entries = plan_scopes(all_files, project_root, target_files_per_scope=1000)

    # Build cards with a symbol reference from A to B
    cards = []
    for entry in scope_entries:
        card = {
            "slug": entry["slug"],
            "label": entry["slug"],
            "domain": "",
            "path": entry["path"],
            "wiki_path": "",
            "counts": {"nodes": 0, "edges": 0},
            "health": {},
            "god_nodes": [],
            "exports": [],
            "unresolved_refs": [],
            "cross_scope": {},
        }

        # ModuleA has an unresolved ref to FSceneView
        if "ModuleA" in entry["identity"]:
            card["unresolved_refs"] = ["FSceneView"]

        # ModuleB exports FSceneView
        if "ModuleB" in entry["identity"]:
            card["exports"] = ["FSceneView"]

        cards.append(card)

    result = link_scopes(cards, scope_entries)
    edges = result["cross_scope_edges"]

    module_a_slug = next(e["slug"] for e in scope_entries if "ModuleA" in e["identity"])
    module_b_slug = next(e["slug"] for e in scope_entries if "ModuleB" in e["identity"])

    matching_edge = next(
        (e for e in edges if e["from_scope"] == module_a_slug and e["to_scope"] == module_b_slug),
        None
    )

    assert matching_edge is not None, "Expected edge from ModuleA to ModuleB"
    assert "symbol_join" in matching_edge["provenance"], \
        f"Expected symbol_join in provenance, got {matching_edge['provenance']}"
    assert "declared_public" in matching_edge["provenance"], \
        f"Expected declared_public in provenance, got {matching_edge['provenance']}"
    # Should be exactly ONE edge, not two
    all_matching = [
        e for e in edges
        if e["from_scope"] == module_a_slug and e["to_scope"] == module_b_slug
    ]
    assert len(all_matching) == 1, f"Expected exactly 1 edge, got {len(all_matching)}"


def test_module_with_no_dependencies_produces_no_declared_edges(tmp_path: Path) -> None:
    """Module declaring no dependencies produces no declared edges and does not raise."""
    project_root = tmp_path / "TestProject"
    project_root.mkdir()
    (project_root / "TestProject.uproject").write_text("{}")

    # Module with no dependencies
    module_a_dir = project_root / "Source" / "ModuleA"
    module_a_dir.mkdir(parents=True)
    (module_a_dir / "ModuleA.Build.cs").write_text("""
public class ModuleA : ModuleRules {
    public ModuleA(ReadOnlyTargetRules Target) : base(Target) {
        // No dependencies
    }
}
""")
    (module_a_dir / "Public" / "dummy.h").mkdir(parents=True)
    (module_a_dir / "Public" / "dummy.h").write_text("// dummy")

    all_files = list(project_root.rglob("*"))
    all_files = [f for f in all_files if f.is_file()]
    scope_entries = plan_scopes(all_files, project_root, target_files_per_scope=1000)

    cards = []
    for entry in scope_entries:
        card = {
            "slug": entry["slug"],
            "label": entry["slug"],
            "domain": "",
            "path": entry["path"],
            "wiki_path": "",
            "counts": {"nodes": 0, "edges": 0},
            "health": {},
            "god_nodes": [],
            "exports": [],
            "unresolved_refs": [],
            "cross_scope": {},
        }
        cards.append(card)

    # Should not raise
    result = link_scopes(cards, scope_entries)

    # No declared edges
    edges = result["cross_scope_edges"]
    module_a_slug = next(e["slug"] for e in scope_entries if "ModuleA" in e["identity"])

    declared_edges = [
        e for e in edges
        if e["from_scope"] == module_a_slug and "declared_public" in e.get("provenance", [])
    ]

    assert len(declared_edges) == 0, f"Expected no declared edges from ModuleA, got {len(declared_edges)}"


def test_existing_unreal_fixture_has_declared_edges() -> None:
    """Verify the existing Unreal fixture produces declared edges from MyGameEditor to MyGame."""
    fixture_path = Path(__file__).parent / "fixtures" / "unreal"

    # Get all files in the fixture
    all_files = list(fixture_path.rglob("*"))
    all_files = [f for f in all_files if f.is_file()]

    # Plan scopes
    scope_entries = plan_scopes(all_files, fixture_path, target_files_per_scope=1000)

    # Verify we found modules
    module_identities = [e["identity"] for e in scope_entries if "module:" in e["identity"]]
    assert "module:MyGame" in module_identities, f"Expected MyGame module in {module_identities}"
    assert "module:MyGameEditor" in module_identities, f"Expected MyGameEditor module in {module_identities}"

    # Build minimal cards
    cards = []
    for entry in scope_entries:
        card = {
            "slug": entry["slug"],
            "label": entry["slug"],
            "domain": "",
            "path": entry["path"],
            "wiki_path": "",
            "counts": {"nodes": 0, "edges": 0},
            "health": {},
            "god_nodes": [],
            "exports": [],
            "unresolved_refs": [],
            "cross_scope": {},
        }
        cards.append(card)

    # Link scopes
    result = link_scopes(cards, scope_entries)

    # Find MyGameEditor -> MyGame edge
    editor_slug = next(e["slug"] for e in scope_entries if e["identity"] == "module:MyGameEditor")
    game_slug = next(e["slug"] for e in scope_entries if e["identity"] == "module:MyGame")

    matching_edge = next(
        (e for e in result["cross_scope_edges"]
         if e["from_scope"] == editor_slug and e["to_scope"] == game_slug),
        None
    )

    assert matching_edge is not None, \
        f"Expected edge from MyGameEditor to MyGame in {result['cross_scope_edges']}"
    assert "provenance" in matching_edge, "Edge should have provenance"
    assert "declared_private" in matching_edge["provenance"], \
        f"MyGameEditor privately depends on MyGame, expected declared_private in {matching_edge['provenance']}"


def test_non_unreal_tree_produces_symbol_join_edges_only(tmp_path: Path) -> None:
    """Non-Unreal tree produces symbol-join edges alone, unchanged."""
    # Create a simple directory-based tree (no .uproject)
    project_root = tmp_path / "GenericProject"
    project_root.mkdir()

    (project_root / "src" / "main.py").mkdir(parents=True)
    (project_root / "src" / "main.py").write_text("print('hello')")
    (project_root / "lib" / "utils.py").mkdir(parents=True)
    (project_root / "lib" / "utils.py").write_text("def helper(): pass")

    all_files = list(project_root.rglob("*.py"))
    scope_entries = plan_scopes(all_files, project_root, target_files_per_scope=1000)

    # Verify: should be directory-based scopes (no manifest)
    assert all(e["strategy"] == "directory" for e in scope_entries), \
        "Expected directory strategy for non-Unreal tree"

    # Build cards with a symbol reference
    cards = []
    for entry in scope_entries:
        card = {
            "slug": entry["slug"],
            "label": entry["slug"],
            "domain": "",
            "path": entry["path"],
            "wiki_path": "",
            "counts": {"nodes": 0, "edges": 0},
            "health": {},
            "god_nodes": [],
            "exports": [],
            "unresolved_refs": [],
            "cross_scope": {},
        }

        # src scope has unresolved ref
        if "src" in entry["path"]:
            card["unresolved_refs"] = ["helper"]

        # lib scope exports helper
        if "lib" in entry["path"]:
            card["exports"] = ["helper"]

        cards.append(card)

    result = link_scopes(cards, scope_entries)
    edges = result["cross_scope_edges"]

    # Verify: edges exist and have symbol_join provenance (or no provenance if none were declared)
    # Since this is not Unreal, no declared edges should exist
    for edge in edges:
        # If provenance exists, it should only be symbol_join
        if "provenance" in edge:
            assert "symbol_join" in edge["provenance"], \
                f"Expected symbol_join only, got {edge['provenance']}"
            assert "declared_public" not in edge["provenance"], \
                "Non-Unreal tree should not have declared edges"
        # Edges created from unresolved refs should have symbols
        assert len(edge.get("symbols", [])) > 0, "Symbol-join edge should have symbols"
