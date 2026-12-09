"""Unreal Engine package (.uasset/.umap) extraction and Blueprint <-> C++ linking.

Packages here are synthesised byte-for-byte in the editor (uncooked) layouts the
parser supports — legacy file version -8 (UE 5.0–5.5: SavedHash after the custom
versions, when present) and -9 (UE 5.6+: SavedHash + TotalHeaderSize ahead of
them). The layouts were checked against real 5.4/5.6/5.8 editor assets.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

import networkx as nx
import pytest

from graphify.detect import FileType, classify_file, count_words
from graphify.extract import _mask_unreal_macros, extract
from graphify.extractors.uasset import (
    UAssetParseError,
    _export_stride,
    extract_uasset,
    parse_uasset_header,
)
from graphify.scope_card import build_card
from graphify.scope_link import link_scopes

TAG = 0x9E2A83C1


# ── package builder ──────────────────────────────────────────────────────────

def _fstr(s: str) -> bytes:
    if not s:
        return struct.pack("<i", 0)
    raw = s.encode("latin-1") + b"\x00"
    return struct.pack("<i", len(raw)) + raw


def build_package(
    *,
    imports: list[tuple[str, str, int, str]],
    exports: list[tuple[int, int, int, str]],
    soft_refs: list[str] = (),
    legacy: int = -8,
    ue5: int = 1012,
) -> bytes:
    """imports: (class_package, class_name, outer_index, object_name)
    exports: (class_index, super_index, outer_index, object_name)"""
    names: list[str] = []

    def nid(name: str) -> int:
        if name not in names:
            names.append(name)
        return names.index(name)

    def fname(name: str) -> bytes:
        return struct.pack("<ii", nid(name), 0)

    import_blob = b"".join(
        fname(cp) + fname(cn) + struct.pack("<i", outer) + fname(on)
        + fname("None") + struct.pack("<i", 0)            # PackageName, bImportOptional
        for cp, cn, outer, on in imports
    )
    estride = _export_stride(522, ue5)
    export_blob = b""
    for cls, sup, outer, name in exports:
        entry = struct.pack("<iiii", cls, sup, 0, outer) + fname(name)
        export_blob += entry + b"\x00" * (estride - len(entry))
    soft_blob = b"".join(fname(p) for p in soft_refs)
    name_blob = b"".join(_fstr(n) + b"\x00\x00\x00\x00" for n in names)

    def summary(total: int, name_off: int, imp_off: int, exp_off: int,
                dep_off: int, soft_off: int) -> bytes:
        out = struct.pack("<Iiiii", TAG, legacy, 864, 522, ue5) + struct.pack("<i", 0)
        custom = struct.pack("<i", 1) + b"\x11" * 16 + struct.pack("<i", 7)
        if legacy <= -9:
            out += b"\xab" * 20 + struct.pack("<i", total) + custom
        else:
            out += custom
            if ue5 >= 1016:
                out += b"\xab" * 20
            out += struct.pack("<i", total)
        out += _fstr("None") + struct.pack("<I", 0)
        out += struct.pack("<ii", len(names), name_off)
        out += struct.pack("<ii", 0, 0)                    # soft object paths
        out += _fstr("")                                   # localization id
        out += struct.pack("<ii", 0, 0)                    # gatherable text
        out += struct.pack("<iiii", len(exports), exp_off, len(imports), imp_off)
        if ue5 >= 1015:
            out += struct.pack("<iiii", 0, dep_off, 0, dep_off)
        if ue5 >= 1014:
            out += struct.pack("<i", 0)
        out += struct.pack("<i", dep_off)
        out += struct.pack("<ii", len(soft_refs), soft_off)
        return out + b"\x00" * 64                          # remaining summary fields

    head_len = len(summary(0, 0, 0, 0, 0, 0))
    name_off = head_len
    imp_off = name_off + len(name_blob)
    exp_off = imp_off + len(import_blob)
    dep_off = exp_off + len(export_blob)
    soft_off = dep_off
    total = soft_off + len(soft_blob)
    head = summary(total, name_off, imp_off, exp_off, dep_off, soft_off)
    assert len(head) == head_len
    return head + name_blob + import_blob + export_blob + soft_blob + b"\x00" * 32


# A Blueprint BP_Hero_C : /Script/Proj.HeroBase, calling HeroBase::Fire and
# KismetSystemLibrary::PrintString, importing a sibling Blueprint package.
HERO_IMPORTS = [
    ("/Script/CoreUObject", "Package", 0, "/Script/Engine"),          # -1
    ("/Script/CoreUObject", "Package", 0, "/Script/Proj"),            # -2
    ("/Script/CoreUObject", "Class", -1, "Blueprint"),                # -3
    ("/Script/CoreUObject", "Class", -1, "BlueprintGeneratedClass"),  # -4
    ("/Script/CoreUObject", "Class", -2, "HeroBase"),                 # -5
    ("/Script/CoreUObject", "Function", -5, "Fire"),                  # -6
    ("/Script/CoreUObject", "Class", -1, "KismetSystemLibrary"),      # -7
    ("/Script/CoreUObject", "Function", -7, "PrintString"),           # -8
    ("/Script/CoreUObject", "Class", -1, "Function"),                 # -9
    ("/Script/CoreUObject", "Package", 0, "/Game/BP/BP_Pickup"),      # -10
    ("/Script/Engine", "BlueprintGeneratedClass", -10, "BP_Pickup_C"),  # -11
    ("/Script/CoreUObject", "ScriptStruct", -2, "LootRow"),           # -12
    ("/Script/CoreUObject", "Enum", -2, "EHeroState"),                # -13
    ("/Script/Proj", "HeroBase", -2, "Default__HeroBase"),            # -14
    ("/Script/Engine", "SceneComponent", -14, "Root"),                # -15
]
HERO_EXPORTS = [
    (-3, 0, 0, "BP_Hero"),                                  # 1
    (-4, -5, 0, "BP_Hero_C"),                               # 2
    (-9, 0, 2, "ExecuteUbergraph_BP_Hero"),                 # 3
    (-9, 0, 2, "Jump Twice"),                               # 4
]


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "Proj"
    (root / "Source" / "Proj" / "Public").mkdir(parents=True)
    (root / "Content" / "BP").mkdir(parents=True)
    (root / "Proj.uproject").write_text("{}", encoding="utf-8")
    (root / "Source" / "Proj" / "Proj.Build.cs").write_text(
        "public class Proj : ModuleRules {}", encoding="utf-8")
    return root


def _write_hero(root: Path, **kw) -> Path:
    hero = root / "Content" / "BP" / "BP_Hero.uasset"
    hero.write_bytes(build_package(imports=HERO_IMPORTS, exports=HERO_EXPORTS,
                                   soft_refs=["/Game/BP/BP_Hero", "/Game/BP/BP_Pickup"], **kw))
    pickup = root / "Content" / "BP" / "BP_Pickup.uasset"
    pickup.write_bytes(build_package(
        imports=[("/Script/CoreUObject", "Package", 0, "/Script/Engine"),
                 ("/Script/CoreUObject", "Class", -1, "Actor"),
                 ("/Script/CoreUObject", "Class", -1, "BlueprintGeneratedClass")],
        exports=[(-3, -2, 0, "BP_Pickup_C")], **kw))
    return hero


# ── header parsing ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("legacy,ue5", [(-8, 1012), (-8, 1017), (-9, 1017)])
def test_header_tables_parse_for_each_summary_layout(legacy, ue5):
    data = build_package(imports=HERO_IMPORTS, exports=HERO_EXPORTS,
                         soft_refs=["/Game/BP/BP_Pickup"], legacy=legacy, ue5=ue5)
    h = parse_uasset_header(data)
    assert (h.legacy_version, h.ue5_version) == (legacy, ue5)
    assert [e.object_name for e in h.exports] == [e[3] for e in HERO_EXPORTS]
    assert h.import_path(-6) == "/Script/Proj.HeroBase:Fire"
    assert h.import_path(-11) == "/Game/BP/BP_Pickup.BP_Pickup_C"
    assert h.import_path(h.exports[1].super_index) == "/Script/Proj.HeroBase"
    assert h.soft_package_references == ["/Game/BP/BP_Pickup"]


def test_non_package_bytes_are_rejected():
    with pytest.raises(UAssetParseError):
        parse_uasset_header(b"\x00" * 128)


@pytest.mark.parametrize("content", [
    b"version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 12\n",
    b"not an unreal package at all" * 4,
])
def test_unreadable_asset_degrades_to_lone_file_node(tmp_path, content):
    root = _project(tmp_path)
    f = root / "Content" / "BP" / "Broken.uasset"
    f.write_bytes(content)
    r = extract_uasset(f)
    assert "error" not in r                       # still stamped, not retried forever
    assert [n["label"] for n in r["nodes"]] == ["Broken.uasset"]
    assert r["nodes"][0]["ue_unparsed"]
    assert r["edges"] == []


# ── per-file extraction ──────────────────────────────────────────────────────

def test_blueprint_class_functions_and_references(tmp_path):
    root = _project(tmp_path)
    r = extract_uasset(_write_hero(root))
    nodes = {n["id"]: n for n in r["nodes"]}
    by_label = {n["label"]: n for n in r["nodes"]}

    file_node = by_label["BP_Hero.uasset"]
    assert file_node["ue_path"] == "/Game/BP/BP_Hero"
    assert file_node["ue_class"] == "Blueprint"
    cls = by_label["BP_Hero_C"]
    assert cls["ue_path"] == "/Game/BP/BP_Hero.BP_Hero_C"
    assert "Jump Twice" in by_label
    assert "ExecuteUbergraph_BP_Hero" not in by_label   # compiler trampoline

    rels = {(nodes[e["source"]]["label"], e["relation"], e.get("ue_ref") or e.get("target_file"))
            for e in r["edges"]}
    assert ("BP_Hero_C", "inherits", "/Script/Proj.HeroBase") in rels
    assert ("BP_Hero_C", "calls", "/Script/Proj.HeroBase:Fire") in rels
    assert ("BP_Hero_C", "references", "/Script/Proj.LootRow") in rels
    assert ("BP_Hero_C", "references", "/Script/Proj.EHeroState") in rels
    assert ("BP_Hero_C", "references", "/Game/BP/BP_Pickup.BP_Pickup_C") in rels
    assert ("BP_Hero_C", "defines", None) in rels
    # Engine refs are dropped (only project modules), CDO subobjects too.
    assert not any(ref and "KismetSystemLibrary" in ref for _, _, ref in rels)
    assert not any(ref and "Default__" in ref for _, _, ref in rels)
    # Hard package import -> file-level `imports` with a target_file stamp;
    # the soft self-reference is dropped and the soft sibling ref is not
    # duplicated as `references` once it is already a hard import.
    pickup_file = str(root / "Content" / "BP" / "BP_Pickup.uasset")
    file_edges = [(e["relation"], e.get("target_file")) for e in r["edges"]
                  if e["source"] == file_node["id"] and e["relation"] != "contains"]
    assert file_edges == [("imports", pickup_file)]


def test_engine_parent_is_kept(tmp_path):
    root = _project(tmp_path)
    _write_hero(root)
    r = extract_uasset(root / "Content" / "BP" / "BP_Pickup.uasset")
    refs = {e.get("ue_ref") for e in r["edges"] if e["relation"] == "inherits"}
    assert refs == {"/Script/Engine.Actor"}


# ── cross-file resolution (whole-repo extract) ───────────────────────────────

HERO_BASE_H = """\
#pragma once
#include "CoreMinimal.h"
#include "GameFramework/Character.h"
#include "HeroBase.generated.h"

UENUM(BlueprintType)
enum class EHeroState : uint8 { Idle UMETA(DisplayName="Idle (default)"), Dead };

USTRUCT(BlueprintType)
struct PROJ_API FLootRow
{
	GENERATED_BODY()
	UPROPERTY(EditAnywhere, meta=(ClampMin="0"))
	int32 Weight = 1;
};

UCLASS(Blueprintable, meta=(ShortTooltip="Base (hero)"))
class PROJ_API AHeroBase : public ACharacter
{
	GENERATED_BODY()
public:
	UFUNCTION(BlueprintCallable, Category="Combat")
	void Fire(float Power);
};
"""


INVENTORY_H = """\
#pragma once
#include "Inventory.generated.h"
class AHeroBase;
class AActor;
UCLASS()
class PROJ_API UInventory : public UObject
{
	GENERATED_BODY()
	AHeroBase* Owner;
};
"""


def test_blueprint_refs_bind_to_cpp_and_blueprint_nodes(tmp_path):
    pytest.importorskip("tree_sitter_cpp")
    root = _project(tmp_path)
    header = root / "Source" / "Proj" / "Public" / "HeroBase.h"
    header.write_text(HERO_BASE_H, encoding="utf-8")
    hero = _write_hero(root)
    pickup = root / "Content" / "BP" / "BP_Pickup.uasset"

    # Another header forward-declares the class: must not steal the binding.
    other = root / "Source" / "Proj" / "Public" / "Inventory.h"
    other.write_text(INVENTORY_H, encoding="utf-8")

    r = extract([header, other, hero, pickup], root=root, cache_root=tmp_path / "cache",
                parallel=False)
    nodes = {n["id"]: n for n in r["nodes"]}

    def edge(src_label, relation, ref):
        hits = [e for e in r["edges"] if e["relation"] == relation and e.get("ue_ref") == ref
                and nodes[e["source"]]["label"] == src_label]
        assert len(hits) == 1, (src_label, relation, ref, hits)
        return nodes[hits[0]["target"]]

    base = edge("BP_Hero_C", "inherits", "/Script/Proj.HeroBase")
    assert base["label"] == "AHeroBase" and base["source_file"].endswith("HeroBase.h")
    fire = edge("BP_Hero_C", "calls", "/Script/Proj.HeroBase:Fire")
    assert fire["label"] == "Fire" and fire["source_file"].endswith("HeroBase.h")
    assert edge("BP_Hero_C", "references", "/Script/Proj.LootRow")["label"] == "FLootRow"
    # The C++ extractor emits no enum nodes, so enum refs stay placeholders
    # (scoped builds still carry them as unresolved refs).
    assert edge("BP_Hero_C", "references", "/Script/Proj.EHeroState").get("ue_ref")
    pickup_cls = edge("BP_Hero_C", "references", "/Game/BP/BP_Pickup.BP_Pickup_C")
    assert pickup_cls["ue_path"] == "/Game/BP/BP_Pickup.BP_Pickup_C"

    # Bound placeholders are gone; the engine parent stays a placeholder.
    placeholders = {n["ue_ref"] for n in r["nodes"] if n.get("ue_ref")}
    assert placeholders == {"/Script/Engine.Actor", "/Script/Proj.EHeroState"}
    # The C++ class itself parsed as a class with its base (UE macros masked).
    assert any(e["relation"] == "inherits" and nodes[e["source"]]["label"] == "AHeroBase"
               and nodes.get(e["target"], {}).get("label") == "ACharacter" for e in r["edges"])
    # The hard package import resolved to the sibling asset's file node.
    pickup_file_id = next(n["id"] for n in r["nodes"] if n["label"] == "BP_Pickup.uasset")
    assert any(e["relation"] == "imports" and e["target"] == pickup_file_id
               and nodes[e["source"]]["label"] == "BP_Hero.uasset" for e in r["edges"])


# ── UE macro masking for the C++ extractor ───────────────────────────────────

def test_mask_unreal_macros_preserves_layout():
    src = HERO_BASE_H.encode()
    masked = _mask_unreal_macros(src)
    assert masked is not None and len(masked) == len(src)
    assert masked.count(b"\n") == src.count(b"\n")
    text = masked.decode()
    for macro in ("UCLASS", "USTRUCT", "UENUM", "UFUNCTION", "UPROPERTY", "UMETA",
                  "GENERATED_BODY", "PROJ_API", "ShortTooltip"):
        assert macro not in text
    assert re.search(r"class +AHeroBase : public ACharacter", text)
    assert "void Fire(float Power);" in text


def test_mask_unreal_macros_ignores_plain_cpp():
    assert _mask_unreal_macros(b"class Foo { public: void Bar(); };\n") is None


# ── detection ────────────────────────────────────────────────────────────────

def test_detect_classifies_assets_and_skips_external_actors(tmp_path):
    root = _project(tmp_path)
    hero = _write_hero(root)
    assert classify_file(hero) == FileType.CODE
    assert classify_file(root / "Content" / "Maps" / "L_Main.umap") == FileType.CODE
    ext = root / "Content" / "__ExternalActors__" / "Maps" / "L_Main" / "0" / "AB" / "XYZ.uasset"
    assert classify_file(ext) is None
    assert count_words(hero) == 0


# ── scope cards (scoped builds link by ue_ref) ───────────────────────────────

def test_scope_cards_join_unreal_refs_by_object_path():
    content = nx.DiGraph()
    content.add_node("c::bp", label="BP_Hero_C", source_file="Content/BP/BP_Hero.uasset",
                     ue_path="/Game/BP/BP_Hero.BP_Hero_C")
    content.add_node("c::stub", label="HeroBase", source_file="",
                     ue_ref="/Script/Proj.HeroBase")
    content_card = build_card(content, {"slug": "content", "path": "Content",
                                        "identity": "dir:Content"})
    assert "/Script/Proj.HeroBase" in content_card["unresolved_refs"]
    assert "HeroBase" not in content_card["unresolved_refs"]
    assert "/Game/BP/BP_Hero.BP_Hero_C" in content_card["unreal_exports"]

    module = nx.DiGraph()
    module.add_node("m::cls", label="AHeroBase", source_file="Source/Proj/Public/HeroBase.h")
    module.add_node("m::fire", label="Fire", source_file="Source/Proj/Public/HeroBase.h")
    module.add_node("m::enum", label="EHeroState", source_file="Source/Proj/Public/HeroBase.h")
    module.add_node("m::priv", label="AHidden", source_file="Source/Proj/Private/Hidden.h")
    module.add_edge("m::cls", "m::fire", relation="defines")
    module_card = build_card(module, {"slug": "proj", "path": "Source/Proj",
                                      "identity": "module:Proj"})
    exports = set(module_card["unreal_exports"])
    assert exports == {"/Script/Proj.HeroBase", "/Script/Proj.HeroBase:Fire",
                       "/Script/Proj.EHeroState"}   # no method-as-type, no Private/
    assert not any(e.startswith("/") for e in module_card["exports"])  # label contract intact

    # The linker joins the placeholder to the module across scopes.
    linked = link_scopes([content_card, module_card])
    edges = {(e["from_scope"], e["to_scope"]): e["symbols"] for e in linked["cross_scope_edges"]}
    assert edges == {("content", "proj"): ["/Script/Proj.HeroBase"]}
