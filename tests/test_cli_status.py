"""Test partition status reporting from CLI (Slice 3.17).

Verifies:
1. Command lists every scope with slug, file count, domain, and status
2. Counts of built/cached/pending/failed scopes are reported and sum to total
3. Running in directory with no scopes.json prints clear message and exits zero
4. Output is stable enough to diff between runs with no changes

Traces PRD story 10: watching progress.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path


def test_status_lists_all_scopes_with_details(tmp_path: Path) -> None:
    """Verify status command lists every scope with slug, file count, domain, status."""
    out = tmp_path / "graphify-out"
    out.mkdir()

    # Create a partition plan with 3 scopes in different states
    plan = {
        "version": 1,
        "generated_at": "2026-08-19T10:00:00Z",
        "scan_root": "/fake/repo",
        "strategy": "manifest",
        "domains": [
            {"slug": "core", "label": "Core", "scopes": ["scope-a", "scope-b"]},
            {"slug": "tools", "label": "Tools", "scopes": ["scope-c"]},
        ],
        "scopes": [
            {
                "slug": "scope-a",
                "identity": "module:A",
                "label": "Scope A",
                "path": "a/",
                "domain": "core",
                "files": 100,
                "status": "built",
                "content_hash": "abc123",
                "built_at": "2026-08-19T10:05:00Z",
            },
            {
                "slug": "scope-b",
                "identity": "module:B",
                "label": "Scope B",
                "path": "b/",
                "domain": "core",
                "files": 200,
                "status": "cached",
            },
            {
                "slug": "scope-c",
                "identity": "module:C",
                "label": "Scope C",
                "path": "c/",
                "domain": "tools",
                "files": 50,
                "status": "pending",
            },
        ],
    }
    (out / "scopes.json").write_text(json.dumps(plan), encoding="utf-8")

    # Run status command
    result = subprocess.run(
        ["graphify", "status", "--out", str(out)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, f"status failed: {result.stderr}"

    output = result.stdout

    # Verify all scopes are listed with their details
    assert "scope-a" in output
    assert "scope-b" in output
    assert "scope-c" in output
    assert "100" in output  # files for scope-a
    assert "200" in output  # files for scope-b
    assert "50" in output  # files for scope-c
    assert "core" in output
    assert "tools" in output
    assert "built" in output
    assert "cached" in output
    assert "pending" in output


def test_status_counts_sum_to_total(tmp_path: Path) -> None:
    """Verify counts of built/cached/pending/failed sum to total scope count."""
    out = tmp_path / "graphify-out"
    out.mkdir()

    plan = {
        "version": 1,
        "generated_at": "2026-08-19T10:00:00Z",
        "scan_root": "/fake/repo",
        "strategy": "manifest",
        "domains": [],
        "scopes": [
            {"slug": "s1", "files": 10, "status": "built", "domain": "d1"},
            {"slug": "s2", "files": 20, "status": "cached", "domain": "d1"},
            {"slug": "s3", "files": 30, "status": "pending", "domain": "d1"},
            {"slug": "s4", "files": 40, "status": "failed", "domain": "d1"},
            {"slug": "s5", "files": 50, "status": "building", "domain": "d1"},
        ],
    }
    (out / "scopes.json").write_text(json.dumps(plan), encoding="utf-8")

    result = subprocess.run(
        ["graphify", "status", "--out", str(out)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    output = result.stdout

    # Verify counts are displayed
    assert "1 built" in output
    assert "1 cached" in output
    assert "1 pending" in output
    assert "1 building" in output
    assert "1 failed" in output

    # Verify total scope count
    assert "5 scopes" in output


def test_status_no_scopes_json_prints_message_and_exits_zero(tmp_path: Path) -> None:
    """Verify running status in directory with no scopes.json prints clear message and exits 0."""
    out = tmp_path / "graphify-out"
    out.mkdir()

    # No scopes.json created

    result = subprocess.run(
        ["graphify", "status", "--out", str(out)],
        capture_output=True,
        text=True,
    )

    # Exit code must be 0 (not an error condition)
    assert result.returncode == 0

    # Clear message about no partition
    output = result.stdout
    assert "No partition found" in output or "does not contain" in output
    assert "scopes.json" in output


def test_status_output_is_deterministic(tmp_path: Path) -> None:
    """Verify output is stable enough to diff between runs with no changes."""
    out = tmp_path / "graphify-out"
    out.mkdir()

    plan = {
        "version": 1,
        "generated_at": "2026-08-19T10:00:00Z",
        "scan_root": "/fake/repo",
        "strategy": "manifest",
        "domains": [{"slug": "d1", "label": "Domain 1", "scopes": ["s1", "s2"]}],
        "scopes": [
            {"slug": "s1", "files": 10, "status": "built", "domain": "d1"},
            {"slug": "s2", "files": 20, "status": "pending", "domain": "d1"},
        ],
    }
    (out / "scopes.json").write_text(json.dumps(plan), encoding="utf-8")

    # Run twice
    result1 = subprocess.run(
        ["graphify", "status", "--out", str(out)],
        capture_output=True,
        text=True,
    )
    result2 = subprocess.run(
        ["graphify", "status", "--out", str(out)],
        capture_output=True,
        text=True,
    )

    assert result1.returncode == 0
    assert result2.returncode == 0

    # Output should be identical
    assert result1.stdout == result2.stdout


def test_status_displays_strategy_and_scan_root(tmp_path: Path) -> None:
    """Verify status shows partition strategy and scan root."""
    out = tmp_path / "graphify-out"
    out.mkdir()

    plan = {
        "version": 1,
        "generated_at": "2026-08-19T10:00:00Z",
        "scan_root": "/home/user/my-project",
        "strategy": "manifest",
        "domains": [],
        "scopes": [
            {"slug": "test-scope", "files": 100, "status": "built", "domain": "d1"}
        ],
    }
    (out / "scopes.json").write_text(json.dumps(plan), encoding="utf-8")

    result = subprocess.run(
        ["graphify", "status", "--out", str(out)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    output = result.stdout

    # Verify strategy and scan root are shown
    assert "manifest" in output
    assert "/home/user/my-project" in output


def test_status_handles_empty_scopes_list(tmp_path: Path) -> None:
    """Verify status handles plan with no scopes gracefully."""
    out = tmp_path / "graphify-out"
    out.mkdir()

    plan = {
        "version": 1,
        "generated_at": "2026-08-19T10:00:00Z",
        "scan_root": "/fake/repo",
        "strategy": "directory",
        "domains": [],
        "scopes": [],
    }
    (out / "scopes.json").write_text(json.dumps(plan), encoding="utf-8")

    result = subprocess.run(
        ["graphify", "status", "--out", str(out)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    output = result.stdout

    # Should show 0 scopes
    assert "0 scopes" in output
    # Should show zero counts
    assert "0 built" in output
    assert "0 cached" in output
    assert "0 pending" in output
