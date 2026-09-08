"""Slice 3.16: skill.md must describe partitioning, not subfolder selection.

The skill orchestration instructions must reflect the partitioned workflow:
- No interactive subdirectory gate
- No manual community label curation step
- Large-corpus guidance states the partition that will be produced
- Honesty rule restated as a guarantee (no rendered graph > 5000 nodes)
"""
from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_PATH = REPO_ROOT / "graphify" / "skill.md"


def test_skill_no_subdirectory_selection_instructions():
    """The skill must not instruct ranking subdirectories and waiting for user choice."""
    skill = SKILL_PATH.read_text(encoding="utf-8")

    # Should NOT contain instructions to rank and ask user to choose subfolder
    assert "rank by count, show the top 5" not in skill.lower()
    assert "ask which subfolder to run on" not in skill.lower()
    assert "wait for the user's answer" not in skill

    # Should NOT contain the old top-5 subdirectory selection pattern
    assert "top 5 first-level subdirectories by file count" not in skill


def test_skill_no_manual_community_label_instructions():
    """The skill must not instruct hand-writing community label mappings."""
    skill = SKILL_PATH.read_text(encoding="utf-8")

    # Should NOT contain instructions to manually write community labels
    assert "write a 2-5 word plain-language name" not in skill
    assert "LABELS_DICT" not in skill
    assert "Replace `LABELS_DICT` with the actual dict" not in skill

    # Should NOT have Step 5 as "Label communities" with manual curation
    assert "### Step 5 - Label communities\n\nRead `graphify-out/.graphify_analysis.json`" not in skill


def test_skill_large_corpus_states_partition_plan():
    """Large-corpus guidance must state the partition that will be produced."""
    skill = SKILL_PATH.read_text(encoding="utf-8")

    # Should describe partitioning along build system boundaries
    assert "partitioned along build system boundaries" in skill.lower() or "will be partitioned" in skill.lower()

    # Should mention build systems (Unreal, npm, Cargo, etc.)
    assert any(term in skill for term in ["Unreal modules", "npm workspaces", "Cargo crates", ".NET projects"])

    # Should mention cross-scope call recovery
    assert "cross-scope" in skill.lower()

    # Should mention visualization limits / 5000 nodes
    assert "5,000 nodes" in skill or "5000 nodes" in skill


def test_skill_honesty_rule_is_guarantee_not_warning():
    """The honesty rule must guarantee no graph exceeds 5000 nodes, not warn about it."""
    skill = SKILL_PATH.read_text(encoding="utf-8")

    # Find the Honesty Rules section
    assert "## Honesty Rules" in skill
    honesty_section_start = skill.index("## Honesty Rules")

    # Extract a reasonable section (next 1000 chars should cover the rules)
    honesty_section = skill[honesty_section_start:honesty_section_start + 1000]

    # Should guarantee, not warn
    assert "guarantee" in honesty_section.lower() or "will not exceed" in honesty_section.lower() or "stay under" in honesty_section.lower()

    # Should mention 5000 nodes
    assert "5,000 nodes" in honesty_section or "5000 nodes" in honesty_section

    # Should NOT say "without warning the user" (the old warning pattern)
    assert "without warning the user" not in honesty_section

    # Should mention partitioning ensures the limit
    assert "partitioning" in honesty_section.lower() or "by construction" in honesty_section.lower()


def test_skill_deterministic_labeling_mentioned():
    """The skill should mention deterministic/hub-based labeling for communities."""
    skill = SKILL_PATH.read_text(encoding="utf-8")

    # Should mention deterministic labeling
    assert "deterministic" in skill.lower()
    assert "hub-based" in skill.lower() or "hub based" in skill.lower()

    # Should mention stability across runs
    assert "stable" in skill.lower()


def test_skill_still_contains_core_pipeline_steps():
    """The skill must still contain the essential pipeline steps."""
    skill = SKILL_PATH.read_text(encoding="utf-8")

    # Core steps should still be present
    essential_steps = [
        "### Step 1 - Ensure graphify is installed",
        "### Step 2 - Detect files",
        "### Step 3 - Extract entities and relationships",
        "### Step 4 - Build graph, cluster, analyze, generate outputs",
        "### Step 6 - Generate Obsidian vault (opt-in) + HTML",
        "### Step 9 - Save manifest, update cost tracker, clean up, and report",
        "## Honesty Rules",
    ]

    for step in essential_steps:
        assert step in skill, f"Missing essential step: {step}"


def test_skill_step5_exists_but_deterministic():
    """Step 5 should still exist but describe deterministic labeling, not manual."""
    skill = SKILL_PATH.read_text(encoding="utf-8")

    # Step 5 should exist with the exact heading (for compatibility with existing tests)
    assert "### Step 5 - Label communities" in skill

    # Should be about deterministic generation
    step5_start = skill.index("### Step 5 - Label communities")
    step5_section = skill[step5_start:step5_start + 800]

    assert "deterministic" in step5_section.lower()
    assert "hub-based" in step5_section.lower() or "stable" in step5_section.lower()

    # Should NOT have manual curation instructions
    # Check for the specific phrase that was in the old manual curation step
    assert "write a 2-5 word" not in step5_section.lower()
    assert "LABELS_DICT" not in step5_section
