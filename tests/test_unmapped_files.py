"""Test unmapped file tracking - Slice 2.5.

Prevents silent omission of files that cannot be extracted (e.g., .ubulk
bulk-data sidecars in Unreal projects; .uasset/.umap package headers ARE
extracted, see test_uasset_extractor.py). Ensures the card reports unmapped file counts
broken down by extension, and that the HTML page displays this information.
"""

from __future__ import annotations

import json
from pathlib import Path

import networkx as nx

from graphify.scope_card import build_card


def test_scope_with_ubulk_files_reports_unmapped_count():
    """A scope containing 30 .ubulk files and 10 .cpp files reports 30 unmapped files in its card."""
    G = nx.Graph()
    # Add nodes for the 10 .cpp files that were extracted
    for i in range(10):
        G.add_node(
            f"mygame::symbol_{i}",
            label=f"Symbol{i}",
            source_file=f"Source/MyGame/Private/File{i}.cpp",
        )

    scope_entry = {
        "slug": "mygame",
        "path": "Source/MyGame",
        "identity": "module:MyGame",
        "status": "built",
    }

    # Simulate the full file list: 10 .cpp files + 30 .ubulk files
    all_scope_files = []
    for i in range(10):
        all_scope_files.append(Path(f"Source/MyGame/Private/File{i}.cpp"))
    for i in range(30):
        all_scope_files.append(Path(f"Source/MyGame/Content/Blueprint{i}.ubulk"))

    card = build_card(G, scope_entry, analysis=None, all_scope_files=all_scope_files)

    # Verify unmapped count
    assert "counts" in card
    assert "unmapped_files" in card["counts"]
    assert card["counts"]["unmapped_files"] == 30

    # Verify breakdown by extension
    assert "unmapped_by_ext" in card["counts"]
    assert card["counts"]["unmapped_by_ext"][".ubulk"] == 30


def test_unmapped_count_broken_down_by_extension():
    """The unmapped count is broken down by extension, so a reader can tell Blueprint assets from other binaries."""
    G = nx.Graph()
    # Add one extracted node
    G.add_node("test::main", label="main", source_file="main.cpp")

    scope_entry = {"slug": "test", "path": ".", "identity": "dir:.", "status": "built"}

    # Mix of unmapped file types
    all_scope_files = [
        Path("main.cpp"),  # extractable
        Path("Blueprint1.ubulk"),
        Path("Blueprint2.ubulk"),
        Path("Blueprint3.ubulk"),
        Path("binary1.dll"),
        Path("binary2.dll"),
        Path("archive.zip"),
        Path("image.bmp"),  # .bmp is not in IMAGE_EXTENSIONS
    ]

    card = build_card(G, scope_entry, analysis=None, all_scope_files=all_scope_files)

    # Total unmapped should be 7 (all except main.cpp)
    assert card["counts"]["unmapped_files"] == 7

    # Breakdown should show:
    # .ubulk: 3
    # .dll: 2
    # .zip: 1
    # .bmp: 1
    unmapped_by_ext = card["counts"]["unmapped_by_ext"]
    assert unmapped_by_ext[".ubulk"] == 3
    assert unmapped_by_ext[".dll"] == 2
    assert unmapped_by_ext[".zip"] == 1
    assert unmapped_by_ext[".bmp"] == 1


def test_scope_with_no_unmapped_files_reports_zero():
    """A scope with no unmapped files reports zero and its page makes no such claim."""
    G = nx.Graph()
    G.add_node("test::main", label="main", source_file="main.cpp")
    G.add_node("test::utils", label="utils", source_file="utils.py")

    scope_entry = {"slug": "test", "path": ".", "identity": "dir:.", "status": "built"}

    # All files are extractable
    all_scope_files = [
        Path("main.cpp"),
        Path("utils.py"),
        Path("config.json"),
        Path("README.md"),
    ]

    card = build_card(G, scope_entry, analysis=None, all_scope_files=all_scope_files)

    # No unmapped files
    assert card["counts"]["unmapped_files"] == 0
    assert card["counts"]["unmapped_by_ext"] == {}


def test_excluded_files_not_counted_as_unmapped(tmp_path):
    """Files excluded by Slice 1.4 are not counted as unmapped — they were deliberately out of scope."""
    # This test verifies the contract: excluded files (Intermediate/, Binaries/, etc.)
    # should not appear in all_scope_files at all, so they won't be counted as unmapped.
    # The detect/scan phase filters them out before they reach scope building.

    G = nx.Graph()
    G.add_node("test::main", label="main", source_file="main.cpp")

    scope_entry = {"slug": "test", "path": ".", "identity": "dir:.", "status": "built"}

    # Only files that passed the scan filter should be in all_scope_files
    # Excluded files like Intermediate/Generated.cpp never appear here
    all_scope_files = [
        Path("main.cpp"),  # extractable
        Path("Blueprint.ubulk"),  # unmapped but not excluded
    ]

    card = build_card(G, scope_entry, analysis=None, all_scope_files=all_scope_files)

    # Only .ubulk is unmapped (Intermediate files were excluded by detect, never passed to us)
    assert card["counts"]["unmapped_files"] == 1
    assert card["counts"]["unmapped_by_ext"][".ubulk"] == 1


def test_empty_file_list_produces_zero_unmapped():
    """An empty file list produces zero unmapped files."""
    G = nx.Graph()

    scope_entry = {"slug": "empty", "path": ".", "identity": "dir:.", "status": "built"}

    card = build_card(G, scope_entry, analysis=None, all_scope_files=[])

    assert card["counts"]["unmapped_files"] == 0
    assert card["counts"]["unmapped_by_ext"] == {}


def test_card_without_file_list_produces_zero_unmapped():
    """If all_scope_files is None (backward compatibility), unmapped counts are zero."""
    G = nx.Graph()
    G.add_node("test::main", label="main", source_file="main.cpp")

    scope_entry = {"slug": "test", "path": ".", "identity": "dir:.", "status": "built"}

    # Call without all_scope_files (backward compatibility)
    card = build_card(G, scope_entry, analysis=None, all_scope_files=None)

    # Should not crash, should return zero unmapped
    assert card["counts"]["unmapped_files"] == 0
    assert card["counts"]["unmapped_by_ext"] == {}


def test_extensionless_unmapped_files():
    """Files with no extension that cannot be extracted are tracked as (no extension)."""
    G = nx.Graph()

    scope_entry = {"slug": "test", "path": ".", "identity": "dir:.", "status": "built"}

    # Extensionless files that classify_file returns None for
    all_scope_files = [
        Path("Makefile"),  # Extensionless, unclassifiable
        Path("Dockerfile"),  # Extensionless, unclassifiable
        Path("README"),  # Extensionless, unclassifiable
    ]

    card = build_card(G, scope_entry, analysis=None, all_scope_files=all_scope_files)

    # All three should be unmapped
    assert card["counts"]["unmapped_files"] == 3
    assert card["counts"]["unmapped_by_ext"]["(no extension)"] == 3


def test_unmapped_by_ext_sorted_by_count_descending():
    """unmapped_by_ext dict is sorted by count (descending), then by extension (alphabetically)."""
    G = nx.Graph()

    scope_entry = {"slug": "test", "path": ".", "identity": "dir:.", "status": "built"}

    all_scope_files = [
        Path("a.ubulk"),
        Path("b.ubulk"),
        Path("c.ubulk"),
        Path("d.ubulk"),
        Path("e.ubulk"),  # 5 .ubulk
        Path("x.dll"),
        Path("y.dll"),  # 2 .dll
        Path("z.bin"),  # 1 .bin
    ]

    card = build_card(G, scope_entry, analysis=None, all_scope_files=all_scope_files)

    unmapped_by_ext = card["counts"]["unmapped_by_ext"]

    # Should be sorted by count descending
    keys = list(unmapped_by_ext.keys())
    assert keys == [".ubulk", ".dll", ".bin"]
    assert unmapped_by_ext[".ubulk"] == 5
    assert unmapped_by_ext[".dll"] == 2
    assert unmapped_by_ext[".bin"] == 1


def test_scope_html_page_displays_unmapped_count(tmp_path):
    """The scope's HTML page states the unmapped count rather than presenting the graph as complete coverage."""
    from graphify.exporters.html import render_scope_page

    # Create a simple graph
    G = nx.Graph()
    G.add_node("test::main", label="main", source_file="main.cpp", community=0)

    scope_entry = {"slug": "test-scope", "path": ".", "identity": "dir:.", "status": "built"}

    # Create a card with unmapped files
    all_scope_files = [
        Path("main.cpp"),
        Path("BP1.ubulk"),
        Path("BP2.ubulk"),
        Path("BP3.ubulk"),
    ]

    card = build_card(G, scope_entry, analysis=None, all_scope_files=all_scope_files)

    # Verify card has unmapped count
    assert card["counts"]["unmapped_files"] == 3

    # Render the HTML page
    output_html = tmp_path / "graph.html"
    communities = {0: ["test::main"]}
    render_scope_page(
        scope_slug="test-scope",
        scope_graph=G,
        scope_card=card,
        communities=communities,
        output_path=str(output_html),
        community_labels={0: "Main"},
    )

    # Read the HTML and verify it contains unmapped file information
    html_content = output_html.read_text(encoding="utf-8")

    # Check that unmapped panel is present
    assert "unmapped-panel" in html_content or "Unmapped Files" in html_content

    # Check that the count is displayed
    assert "3 files" in html_content or "3&nbsp;files" in html_content

    # Check that the extension breakdown is shown
    assert ".ubulk" in html_content


def test_scope_html_page_no_unmapped_section_when_zero(tmp_path):
    """A scope with no unmapped files does not display an unmapped files section."""
    from graphify.exporters.html import render_scope_page

    # Create a simple graph
    G = nx.Graph()
    G.add_node("test::main", label="main", source_file="main.cpp", community=0)

    scope_entry = {"slug": "test-scope", "path": ".", "identity": "dir:.", "status": "built"}

    # All files are extractable
    all_scope_files = [
        Path("main.cpp"),
        Path("utils.py"),
    ]

    card = build_card(G, scope_entry, analysis=None, all_scope_files=all_scope_files)

    # Verify no unmapped files
    assert card["counts"]["unmapped_files"] == 0

    # Render the HTML page
    output_html = tmp_path / "graph.html"
    communities = {0: ["test::main"]}
    render_scope_page(
        scope_slug="test-scope",
        scope_graph=G,
        scope_card=card,
        communities=communities,
        output_path=str(output_html),
        community_labels={0: "Main"},
    )

    # Read the HTML and verify no unmapped panel
    html_content = output_html.read_text(encoding="utf-8")

    # The unmapped panel should NOT be present
    assert "unmapped-panel" not in html_content
    assert "Unmapped Files" not in html_content
