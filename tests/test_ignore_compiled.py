"""Compiled ignore matching keeps gitignore last-match-wins semantics.

`_is_ignored` folds patterns into per-anchor structures (one reversed regex
alternation for name-style patterns, exact lookup for literal anchored paths,
first-component buckets for anchored globs). These pin the ordering and
directory-only behaviour across those classes, which a naive per-pattern loop
got right by construction. Large Unreal .gitignore files (~500 lines) made the
naive loop take ~13 minutes of detect() on a 17k-file project.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from graphify.detect import _is_ignored


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    for d in ("Binaries/Win64", "Saved/Logs", "Content/Maps", "Plugins/P/Binaries", "src"):
        (root / d).mkdir(parents=True)
    for f in ("Binaries/Win64/a.dll", "Saved/Logs/x.log", "Content/Maps/L.umap",
              "Plugins/P/Binaries/p.dll", "src/keep.log", "src/main.cpp", "Saved/keep.txt"):
        (root / f).write_text("x")
    return root


def ign(root: Path, rel: str, lines: list[str]) -> bool:
    return _is_ignored(root / rel, root, [(root, line) for line in lines])


@pytest.mark.parametrize("lines,rel,expected", [
    # name-style (folded alternation): later negation wins, and vice versa
    (["*.log", "!keep.log"], "src/keep.log", False),
    (["!keep.log", "*.log"], "src/keep.log", True),
    # literal anchored path vs later name-style negation, and the reverse
    (["Saved/keep.txt", "!*.txt"], "Saved/keep.txt", False),
    (["!*.txt", "Saved/keep.txt"], "Saved/keep.txt", True),
    # anchored glob bucketed by first component vs general (`*/...`) bucket
    (["Plugins/*/Binaries/*", "!*/P/Binaries/p.dll"], "Plugins/P/Binaries/p.dll", False),
    (["!*/P/Binaries/p.dll", "Plugins/*/Binaries/*"], "Plugins/P/Binaries/p.dll", True),
    (["**/Binaries"], "Plugins/P/Binaries/p.dll", True),
    # directory-only rules apply to directories (and so their contents), not files
    (["Logs/"], "Saved/Logs/x.log", True),
    (["x.log/"], "Saved/Logs/x.log", False),
    (["Saved/keep.txt/"], "Saved/keep.txt", False),
    (["Saved/Logs/"], "Saved/Logs/x.log", True),
    # parent exclusion: a file under an excluded dir cannot be re-included
    (["Saved/", "!Saved/keep.txt"], "Saved/keep.txt", True),
    # no match at all
    (["*.obj", "Build/*"], "src/main.cpp", False),
])
def test_last_match_wins_across_pattern_classes(tree, lines, rel, expected):
    assert ign(tree, rel, lines) is expected


def test_large_pattern_list_ordering(tree):
    # An Unreal-sized ignore file: hundreds of literal paths and globs around
    # the patterns that decide the outcome.
    filler = [f"Plugins/Other/Content/Asset_{i}.uasset" for i in range(400)]
    filler += [f"*.ext{i}" for i in range(100)]
    lines = ["*.dll", *filler, "!Binaries/Win64/a.dll", *filler]
    assert ign(tree, "Binaries/Win64/a.dll", lines) is False
    assert ign(tree, "Plugins/P/Binaries/p.dll", lines) is True


def test_growing_pattern_list_is_recompiled(tree):
    # detect() extends one shared pattern list as it finds nested ignore files.
    patterns = [(tree, "*.log")]
    assert _is_ignored(tree / "src" / "main.cpp", tree, patterns) is False
    patterns.append((tree / "src", "main.cpp"))
    assert _is_ignored(tree / "src" / "main.cpp", tree, patterns) is True


def test_nested_anchor_only_governs_its_subtree(tree):
    patterns = [(tree / "src", "*"), (tree, "!nothing")]
    assert _is_ignored(tree / "src" / "main.cpp", tree, patterns) is True
    assert _is_ignored(tree / "Saved" / "keep.txt", tree, patterns) is False
    assert _is_ignored(tree / "src", tree, patterns) is False  # anchor dir exempt
