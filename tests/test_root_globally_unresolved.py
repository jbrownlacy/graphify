"""Test globally unresolved reference reporting at root - Slice 2.2.

Prevents the diagnostics layer from:
- Reporting the same globally unresolved symbol multiple times (once per scope)
- Reporting symbols that DO resolve in another scope
- Missing the list of scopes that need each symbol
- Emitting an empty warning section when there are no unresolved symbols
"""

from __future__ import annotations

from graphify.diagnostics import format_globally_unresolved_report
from graphify.scope_link import link_scopes


def test_symbol_referenced_in_two_scopes_appears_once():
    """A name referenced in two different scopes and exported by none appears
    exactly once in the root report, not once per scope."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["MissingType"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": [],
        "unresolved_refs": ["MissingType"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_c = {
        "slug": "utils",
        "exports": ["SomeOtherType"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b, card_c])
    globally_unresolved = result["globally_unresolved"]

    # MissingType appears exactly once in the output
    assert len(globally_unresolved) == 1
    assert globally_unresolved[0]["symbol"] == "MissingType"

    # Both scopes that need it are listed
    scopes_needing = globally_unresolved[0]["scopes_needing"]
    assert len(scopes_needing) == 2
    assert "renderer" in scopes_needing
    assert "engine-core" in scopes_needing


def test_symbol_resolved_in_another_scope_not_reported():
    """A name referenced in scope A and exported by scope B does not appear
    in the globally unresolved list at all."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["FSceneView"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["FSceneView"],
        "unresolved_refs": [],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])
    globally_unresolved = result["globally_unresolved"]

    # FSceneView is resolved by engine-core, so it should NOT appear
    assert len(globally_unresolved) == 0


def test_report_names_referencing_scopes():
    """The report names the referencing scopes for each unresolved name."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["TypeA", "TypeB"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": [],
        "unresolved_refs": ["TypeB"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_c = {
        "slug": "utils",
        "exports": [],
        "unresolved_refs": ["TypeC"],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b, card_c])
    globally_unresolved = result["globally_unresolved"]

    # Three unresolved symbols
    assert len(globally_unresolved) == 3

    # Find each symbol
    type_a = next(u for u in globally_unresolved if u["symbol"] == "TypeA")
    type_b = next(u for u in globally_unresolved if u["symbol"] == "TypeB")
    type_c = next(u for u in globally_unresolved if u["symbol"] == "TypeC")

    # TypeA referenced only by renderer
    assert type_a["scopes_needing"] == ["renderer"]

    # TypeB referenced by both renderer and engine-core
    assert len(type_b["scopes_needing"]) == 2
    assert "renderer" in type_b["scopes_needing"]
    assert "engine-core" in type_b["scopes_needing"]

    # TypeC referenced only by utils
    assert type_c["scopes_needing"] == ["utils"]


def test_zero_unresolved_produces_no_warning_section():
    """Zero globally unresolved names produces no warning section rather than
    an empty one."""
    card_a = {
        "slug": "renderer",
        "exports": ["TypeA"],
        "unresolved_refs": ["TypeB"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": ["TypeB"],
        "unresolved_refs": ["TypeA"],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])
    globally_unresolved = result["globally_unresolved"]

    # All references resolve - no globally unresolved symbols
    assert len(globally_unresolved) == 0

    # Format the report
    report = format_globally_unresolved_report(globally_unresolved)

    # Report should be empty string, not an empty section
    assert report == ""


def test_format_report_includes_scope_counts():
    """The formatted report includes scope counts and scope names."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["MissingType"],
        "cross_scope": {},
        "god_nodes": [],
    }
    card_b = {
        "slug": "engine-core",
        "exports": [],
        "unresolved_refs": ["MissingType"],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a, card_b])
    globally_unresolved = result["globally_unresolved"]

    report = format_globally_unresolved_report(globally_unresolved)

    # Report should contain the section header
    assert "## Globally Unresolved References" in report

    # Report should mention the symbol
    assert "MissingType" in report

    # Report should mention both scopes
    assert "renderer" in report
    assert "engine-core" in report

    # Report should indicate it's referenced by 2 scopes
    assert "2 scopes" in report


def test_format_report_single_scope():
    """When only one scope references a symbol, format appropriately."""
    card_a = {
        "slug": "renderer",
        "exports": [],
        "unresolved_refs": ["MissingType"],
        "cross_scope": {},
        "god_nodes": [],
    }

    result = link_scopes([card_a])
    globally_unresolved = result["globally_unresolved"]

    report = format_globally_unresolved_report(globally_unresolved)

    # Report should use singular form for single scope
    assert "MissingType" in report
    assert "referenced by scope: renderer" in report
    assert "scopes:" not in report  # Plural form should not appear


def test_format_report_truncates_long_scope_lists():
    """When many scopes reference a symbol, truncate the list for readability."""
    cards = []
    for i in range(10):
        cards.append({
            "slug": f"scope-{i}",
            "exports": [],
            "unresolved_refs": ["CommonMissingType"],
            "cross_scope": {},
            "god_nodes": [],
        })

    result = link_scopes(cards)
    globally_unresolved = result["globally_unresolved"]

    report = format_globally_unresolved_report(globally_unresolved)

    # Report should mention it's referenced by 10 scopes
    assert "10 scopes" in report

    # Report should truncate the list (shows first 5, mentions remaining)
    assert "5 more" in report or "more)" in report


def test_format_report_sorts_by_reference_count():
    """Symbols referenced by more scopes appear first in the report."""
    cards = []

    # Create 5 scopes that all reference HighlyUsedType
    for i in range(5):
        cards.append({
            "slug": f"scope-a-{i}",
            "exports": [],
            "unresolved_refs": ["HighlyUsedType"],
            "cross_scope": {},
            "god_nodes": [],
        })

    # Create 1 scope that references RareType
    cards.append({
        "slug": "scope-b",
        "exports": [],
        "unresolved_refs": ["RareType"],
        "cross_scope": {},
        "god_nodes": [],
    })

    result = link_scopes(cards)
    globally_unresolved = result["globally_unresolved"]

    report = format_globally_unresolved_report(globally_unresolved)

    # HighlyUsedType should appear before RareType in the report
    highly_used_pos = report.find("HighlyUsedType")
    rare_pos = report.find("RareType")

    assert highly_used_pos > 0
    assert rare_pos > 0
    assert highly_used_pos < rare_pos


def test_empty_cards_list_produces_empty_report():
    """Empty input produces empty globally_unresolved and empty report."""
    result = link_scopes([])
    globally_unresolved = result["globally_unresolved"]

    assert len(globally_unresolved) == 0

    report = format_globally_unresolved_report(globally_unresolved)
    assert report == ""


def test_max_symbols_parameter_limits_output():
    """The max_symbols parameter limits the number of symbols in the report."""
    cards = []

    # Create 10 different unresolved symbols
    for i in range(10):
        cards.append({
            "slug": f"scope-{i}",
            "exports": [],
            "unresolved_refs": [f"MissingType{i}"],
            "cross_scope": {},
            "god_nodes": [],
        })

    result = link_scopes(cards)
    globally_unresolved = result["globally_unresolved"]

    # Request only 3 symbols in the report
    report = format_globally_unresolved_report(globally_unresolved, max_symbols=3)

    # Report should mention truncation
    assert "7 more unresolved symbols" in report or "truncated" in report

    # Count how many symbols are actually listed (should be 3)
    symbol_lines = [line for line in report.split("\n") if line.startswith("- `")]
    assert len(symbol_lines) == 3
