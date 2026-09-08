"""Test cost ledger accumulation across partitioned scopes.

Slice 3.19: Accumulate the token cost ledger across scopes

Coverage:
- After a 3-scope run, the total equals the sum of the three per-scope figures
- A resumed run adds to the previous total rather than resetting it
- A code-only run with no LLM calls records zero cost and still writes the file
- A failed scope's partial cost is still recorded
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest


def test_three_scope_total_equals_sum(tmp_path: Path):
    """After a 3-scope run, the total equals the sum of the three per-scope figures."""
    from graphify.scopes import save_cost_ledger, load_cost_ledger

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Simulate a 3-scope run with different token counts
    cost_data = {
        "scope_costs": [
            {"slug": "scope-a", "input_tokens": 100, "output_tokens": 50},
            {"slug": "scope-b", "input_tokens": 200, "output_tokens": 75},
            {"slug": "scope-c", "input_tokens": 300, "output_tokens": 125},
        ],
        "backend": "claude",
    }

    save_cost_ledger(cost_data, output_dir)

    # Load and verify
    ledger = load_cost_ledger(output_dir)
    assert ledger is not None

    # Check totals equal sum of per-scope figures
    expected_input = 100 + 200 + 300
    expected_output = 50 + 75 + 125
    assert ledger["total_input_tokens"] == expected_input
    assert ledger["total_output_tokens"] == expected_output

    # Verify per-scope breakdown
    assert len(ledger["per_scope"]) == 3
    assert ledger["per_scope"]["scope-a"]["input_tokens"] == 100
    assert ledger["per_scope"]["scope-a"]["output_tokens"] == 50
    assert ledger["per_scope"]["scope-b"]["input_tokens"] == 200
    assert ledger["per_scope"]["scope-b"]["output_tokens"] == 75
    assert ledger["per_scope"]["scope-c"]["input_tokens"] == 300
    assert ledger["per_scope"]["scope-c"]["output_tokens"] == 125


def test_resumed_run_adds_to_previous_total(tmp_path: Path):
    """A resumed run adds to the previous total rather than resetting it."""
    from graphify.scopes import save_cost_ledger, load_cost_ledger

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # First run with 2 scopes
    first_run_data = {
        "scope_costs": [
            {"slug": "scope-a", "input_tokens": 100, "output_tokens": 50},
            {"slug": "scope-b", "input_tokens": 200, "output_tokens": 75},
        ],
        "backend": "claude",
    }
    save_cost_ledger(first_run_data, output_dir)

    # Resumed run builds 1 more scope
    resumed_run_data = {
        "scope_costs": [
            {"slug": "scope-c", "input_tokens": 300, "output_tokens": 125},
        ],
        "backend": "claude",
    }
    save_cost_ledger(resumed_run_data, output_dir)

    # Load and verify accumulation
    ledger = load_cost_ledger(output_dir)
    assert ledger is not None

    # Totals should be cumulative
    assert ledger["total_input_tokens"] == 100 + 200 + 300
    assert ledger["total_output_tokens"] == 50 + 75 + 125

    # All three scopes should be present
    assert len(ledger["per_scope"]) == 3
    assert "scope-a" in ledger["per_scope"]
    assert "scope-b" in ledger["per_scope"]
    assert "scope-c" in ledger["per_scope"]


def test_code_only_run_records_zero_cost(tmp_path: Path):
    """A code-only run with no LLM calls records zero cost and still writes the file."""
    from graphify.scopes import save_cost_ledger, load_cost_ledger

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Code-only run with zero tokens
    cost_data = {
        "scope_costs": [
            {"slug": "scope-a", "input_tokens": 0, "output_tokens": 0},
            {"slug": "scope-b", "input_tokens": 0, "output_tokens": 0},
        ],
        "backend": None,  # No backend used
    }

    save_cost_ledger(cost_data, output_dir)

    # Verify file exists and contains zero costs
    cost_path = output_dir / "cost.json"
    assert cost_path.exists()

    ledger = load_cost_ledger(output_dir)
    assert ledger is not None
    assert ledger["total_input_tokens"] == 0
    assert ledger["total_output_tokens"] == 0
    assert ledger["backend"] is None
    assert len(ledger["per_scope"]) == 2


def test_failed_scope_partial_cost_recorded(tmp_path: Path):
    """A failed scope's partial cost is still recorded."""
    from graphify.scopes import save_cost_ledger, load_cost_ledger

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # First, two scopes succeed
    success_data = {
        "scope_costs": [
            {"slug": "scope-a", "input_tokens": 100, "output_tokens": 50},
            {"slug": "scope-b", "input_tokens": 200, "output_tokens": 75},
        ],
        "backend": "claude",
    }
    save_cost_ledger(success_data, output_dir)

    # Then a scope partially extracts (some tokens spent) before failing
    # The failure handler should still report the partial token counts
    failed_scope_data = {
        "scope_costs": [
            {"slug": "scope-c-failed", "input_tokens": 150, "output_tokens": 0},  # Partial extraction
        ],
        "backend": "claude",
    }
    save_cost_ledger(failed_scope_data, output_dir)

    # Verify the partial cost was recorded
    ledger = load_cost_ledger(output_dir)
    assert ledger is not None

    # Total includes the failed scope's partial cost
    assert ledger["total_input_tokens"] == 100 + 200 + 150
    assert ledger["total_output_tokens"] == 50 + 75 + 0

    # Failed scope is in the breakdown
    assert "scope-c-failed" in ledger["per_scope"]
    assert ledger["per_scope"]["scope-c-failed"]["input_tokens"] == 150
    assert ledger["per_scope"]["scope-c-failed"]["output_tokens"] == 0


def test_cost_ledger_accumulates_rebuild(tmp_path: Path):
    """Rebuilding the same scope accumulates its cost rather than replacing it."""
    from graphify.scopes import save_cost_ledger, load_cost_ledger

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # First build of scope-a
    first_build = {
        "scope_costs": [
            {"slug": "scope-a", "input_tokens": 100, "output_tokens": 50},
        ],
        "backend": "claude",
    }
    save_cost_ledger(first_build, output_dir)

    # Rebuild scope-a (incremental or forced)
    rebuild = {
        "scope_costs": [
            {"slug": "scope-a", "input_tokens": 30, "output_tokens": 15},
        ],
        "backend": "claude",
    }
    save_cost_ledger(rebuild, output_dir)

    # Verify cost accumulated (not replaced)
    ledger = load_cost_ledger(output_dir)
    assert ledger is not None

    assert ledger["total_input_tokens"] == 130
    assert ledger["total_output_tokens"] == 65
    assert ledger["per_scope"]["scope-a"]["input_tokens"] == 130
    assert ledger["per_scope"]["scope-a"]["output_tokens"] == 65


def test_cost_ledger_handles_missing_file(tmp_path: Path):
    """load_cost_ledger returns None when cost.json doesn't exist."""
    from graphify.scopes import load_cost_ledger

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # No cost.json exists yet
    ledger = load_cost_ledger(output_dir)
    assert ledger is None


def test_cost_ledger_handles_corrupted_file(tmp_path: Path):
    """save_cost_ledger starts fresh if existing cost.json is corrupted."""
    from graphify.scopes import save_cost_ledger, load_cost_ledger

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Write corrupted JSON
    cost_path = output_dir / "cost.json"
    cost_path.write_text("{ this is not valid JSON }", encoding="utf-8")

    # Saving new cost should start fresh
    cost_data = {
        "scope_costs": [
            {"slug": "scope-a", "input_tokens": 100, "output_tokens": 50},
        ],
        "backend": "claude",
    }
    save_cost_ledger(cost_data, output_dir)

    # Should have overwritten with valid data
    ledger = load_cost_ledger(output_dir)
    assert ledger is not None
    assert ledger["total_input_tokens"] == 100
    assert ledger["total_output_tokens"] == 50


def test_cost_ledger_includes_updated_at(tmp_path: Path):
    """Cost ledger includes an updated_at ISO timestamp."""
    from graphify.scopes import save_cost_ledger

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    cost_data = {
        "scope_costs": [
            {"slug": "scope-a", "input_tokens": 100, "output_tokens": 50},
        ],
        "backend": "claude",
    }
    save_cost_ledger(cost_data, output_dir)

    cost_path = output_dir / "cost.json"
    ledger = json.loads(cost_path.read_text(encoding="utf-8"))

    assert "updated_at" in ledger
    # Verify it's an ISO 8601 timestamp
    from datetime import datetime
    timestamp = datetime.fromisoformat(ledger["updated_at"].replace("Z", "+00:00"))
    assert timestamp is not None


def test_build_scope_returns_token_counts(tmp_path: Path):
    """build_scope returns input_tokens and output_tokens in its result dict."""
    from graphify.scopes import plan_scopes, build_scope

    # Create a minimal test repository
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "file1.py").write_text("# Simple Python file\nprint('hello')\n")
    (repo / "file2.py").write_text("# Another file\nprint('world')\n")

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Plan scopes
    files = list(repo.glob("*.py"))
    scopes = plan_scopes(files, repo, target_files_per_scope=100)
    assert len(scopes) == 1

    # Build the scope
    tokens = build_scope(
        scopes[0],
        files,
        repo,
        output_dir,
        code_only=True,
    )

    # Verify token counts are returned
    assert "input_tokens" in tokens
    assert "output_tokens" in tokens
    assert isinstance(tokens["input_tokens"], int)
    assert isinstance(tokens["output_tokens"], int)
    # Code-only run should have zero tokens
    assert tokens["input_tokens"] == 0
    assert tokens["output_tokens"] == 0


def test_build_scope_with_fallback_returns_token_counts(tmp_path: Path):
    """build_scope_with_fallback returns token counts on success."""
    from graphify.scopes import plan_scopes, build_scope_with_fallback, save_plan

    # Create a minimal test repository
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "file1.py").write_text("# Simple Python file\nprint('hello')\n")

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Plan scopes and save plan
    files = list(repo.glob("*.py"))
    plan = {
        "version": 1,
        "scan_root": str(repo),
        "strategy": "directory",
        "scopes": plan_scopes(files, repo, target_files_per_scope=100),
    }
    save_plan(plan, output_dir)

    # Build with fallback
    result = build_scope_with_fallback(
        plan["scopes"][0],
        files,
        repo,
        output_dir,
        plan,
        code_only=True,
    )

    # Verify result includes token counts
    assert result["success"] is True
    assert "input_tokens" in result
    assert "output_tokens" in result
    assert isinstance(result["input_tokens"], int)
    assert isinstance(result["output_tokens"], int)


def test_build_scope_with_fallback_returns_zero_tokens_on_failure(tmp_path: Path):
    """build_scope_with_fallback returns zero tokens when build fails."""
    from graphify.scopes import save_plan, build_scope_with_fallback

    repo = tmp_path / "repo"
    repo.mkdir()

    output_dir = tmp_path / "graphify-out"
    output_dir.mkdir()

    # Create a plan with an invalid scope
    plan = {
        "version": 1,
        "scan_root": str(repo),
        "strategy": "directory",
        "scopes": [{
            "slug": "bad-scope",
            "path": "nonexistent",
            "files": 0,
            "identity": "bad",
            "status": "pending",
        }],
    }
    save_plan(plan, output_dir)

    # Attempt to build - should fail gracefully
    result = build_scope_with_fallback(
        plan["scopes"][0],
        [],  # Empty file list will cause issues
        repo,
        output_dir,
        plan,
        code_only=True,
    )

    # Should fail but still return zero token counts
    assert result["success"] is False
    assert result["input_tokens"] == 0
    assert result["output_tokens"] == 0
