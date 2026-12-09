"""Unreal Engine package (.uasset / .umap) extractor.

Reads ONLY the package header (``FPackageFileSummary`` + name/import/export
tables + soft package references) of an uncooked editor asset — never the
export payloads — so it is cheap even for multi-GB maps and needs no engine.

What the header gives us, and what this module turns it into:

* the asset itself                      -> the file node (``ue_path`` = /Game/...)
* Blueprint generated classes (``*_C``) -> class nodes, ``inherits`` their parent
* functions compiled into those classes -> nodes ``defines``-d by the class
* imported ``/Script/<Module>.<Type>``  -> ``references`` (types) / ``calls``
  (functions) edges to placeholder nodes carrying ``ue_ref``; the cross-file
  resolver (:mod:`graphify.uasset_resolution`) rebinds them to the real C++
  nodes, and scope cards export/join them by ``ue_ref`` in scoped builds
* hard package imports of other assets  -> file-level ``imports`` edges
* soft package references               -> file-level ``references`` edges

What it deliberately does NOT do: decode serialized properties or Blueprint
graph pins. Calls appear because the compiled class imports each ``UFunction``
it invokes; control flow is out of reach without the engine.

Unsupported inputs degrade to a lone file node (never an error, so the
incremental manifest still stamps them): Git LFS pointer files, cooked/IoStore
packages, unknown future summary layouts.
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from graphify.extractors.base import _file_stem, _make_id

UASSET_EXTENSIONS = frozenset({".uasset", ".umap"})

_PACKAGE_TAG = 0x9E2A83C1
_PACKAGE_TAG_SWAPPED = 0xC1832A9E
_PKG_FILTER_EDITOR_ONLY = 0x80000000

# EUnrealEngineObjectUE4Version gates used by the summary / tables.
_UE4_STRING_ASSET_REFERENCES_MAP = 384
_UE4_SERIALIZE_TEXT_IN_PACKAGES = 459
_UE4_NAME_HASHES_SERIALIZED = 504
_UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS = 507
_UE4_TEMPLATE_INDEX_IN_COOKED_EXPORTS = 508
_UE4_64BIT_EXPORTMAP_SERIALSIZES = 511
_UE4_ADDED_SOFT_OBJECT_PATH = 514
_UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION_ID = 516
_UE4_NON_OUTER_PACKAGE_IMPORT = 520
_UE4_LOAD_FOR_EDITOR_GAME = 365
_UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT = 485
_UE4_LATEST = 522

# EUnrealEngineObjectUE5Version gates.
_UE5_OPTIONAL_RESOURCES = 1003
_UE5_REMOVE_OBJECT_EXPORT_PACKAGE_GUID = 1005
_UE5_TRACK_OBJECT_EXPORT_IS_INHERITED = 1006
_UE5_ADD_SOFTOBJECTPATH_LIST = 1008
_UE5_SCRIPT_SERIALIZATION_OFFSET = 1010
_UE5_METADATA_SERIALIZATION_OFFSET = 1014
_UE5_VERSE_CELLS = 1015
_UE5_PACKAGE_SAVED_HASH = 1016
_UE5_LATEST_KNOWN = 1017

# Summaries are small; tables live inside TotalHeaderSize. Cap what we will
# read so a corrupt/hostile header size cannot make us slurp a huge file.
_INITIAL_READ = 256 * 1024
_MAX_HEADER_BYTES = 256 * 1024 * 1024
_MAX_TABLE_ENTRIES = 4_000_000


class UAssetParseError(ValueError):
    """The bytes are not a package header this parser understands."""


@dataclass
class UAssetImport:
    class_package: str
    class_name: str
    outer_index: int
    object_name: str


@dataclass
class UAssetExport:
    class_index: int
    super_index: int
    outer_index: int
    object_name: str


@dataclass
class UAssetHeader:
    legacy_version: int
    ue4_version: int
    ue5_version: int
    package_flags: int
    total_header_size: int
    names: list[str] = field(default_factory=list)
    imports: list[UAssetImport] = field(default_factory=list)
    exports: list[UAssetExport] = field(default_factory=list)
    soft_package_references: list[str] = field(default_factory=list)

    # FPackageIndex: <0 -> import (-i-1), >0 -> export (i-1), 0 -> null.
    def resolve_index(self, index: int) -> UAssetImport | UAssetExport | None:
        if index < 0:
            i = -index - 1
            return self.imports[i] if i < len(self.imports) else None
        if index > 0:
            i = index - 1
            return self.exports[i] if i < len(self.exports) else None
        return None

    def import_path(self, index: int) -> str | None:
        """Full object path of an import: ``/Script/Engine.Actor``,
        ``/Game/BP/BP_Base.BP_Base_C:MyFunc``. ``None`` if malformed."""
        return self._object_path(index, set())

    def _object_path(self, index: int, seen: set[int]) -> str | None:
        if index in seen:  # cyclic outer chain in a corrupt file
            return None
        seen.add(index)
        obj = self.resolve_index(index)
        if obj is None:
            return None
        if obj.outer_index == 0:
            return obj.object_name
        outer = self.resolve_index(obj.outer_index)
        parent = self._object_path(obj.outer_index, seen)
        if parent is None or outer is None:
            return None
        # A direct child of a package joins with ".", deeper subobjects with ":".
        sep = "." if outer.outer_index == 0 else ":"
        return f"{parent}{sep}{obj.object_name}"


class _Reader:
    __slots__ = ("data", "pos")

    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data = data
        self.pos = pos

    def _take(self, n: int) -> bytes:
        end = self.pos + n
        if n < 0 or end > len(self.data):
            raise UAssetParseError("truncated package header")
        chunk = self.data[self.pos:end]
        self.pos = end
        return chunk

    def skip(self, n: int) -> None:
        self._take(n)

    def i32(self) -> int:
        return struct.unpack("<i", self._take(4))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self._take(4))[0]

    def fstring(self) -> str:
        length = self.i32()
        if length == 0:
            return ""
        if length > 0:
            if length > 1 << 20:
                raise UAssetParseError("implausible string length")
            raw = self._take(length)
            return raw.rstrip(b"\x00").decode("latin-1")
        if -length > 1 << 20:
            raise UAssetParseError("implausible string length")
        raw = self._take(-length * 2)
        return raw.decode("utf-16-le", errors="replace").rstrip("\x00")


def _skip_custom_versions(r: _Reader, legacy: int) -> None:
    count = r.i32()
    if count < 0 or count > 10_000:
        raise UAssetParseError("implausible custom version count")
    for _ in range(count):
        if legacy == -2:          # ECustomVersionSerializationFormat::Enums
            r.skip(8)
        elif legacy >= -5:        # ::Guids — guid, version, friendly name
            r.skip(20)
            r.fstring()
        else:                     # ::Optimized — guid, version
            r.skip(20)


def _check_count(count: int, offset: int, limit: int, what: str) -> None:
    if count < 0 or count > _MAX_TABLE_ENTRIES or (count and not 0 < offset < limit):
        raise UAssetParseError(f"implausible {what} table")


def _export_stride(ue4: int, ue5: int) -> int:
    size = 4 + 4                                   # Class, Super
    if ue4 >= _UE4_TEMPLATE_INDEX_IN_COOKED_EXPORTS:
        size += 4                                  # Template
    size += 4 + 8 + 4                              # Outer, ObjectName, ObjectFlags
    size += 16 if ue4 >= _UE4_64BIT_EXPORTMAP_SERIALSIZES else 8
    size += 4 * 3                                  # bForcedExport, bNotForClient, bNotForServer
    if ue5 < _UE5_REMOVE_OBJECT_EXPORT_PACKAGE_GUID:
        size += 16                                 # PackageGuid
    if ue5 >= _UE5_TRACK_OBJECT_EXPORT_IS_INHERITED:
        size += 4                                  # bIsInheritedInstance
    size += 4                                      # PackageFlags
    if ue4 >= _UE4_LOAD_FOR_EDITOR_GAME:
        size += 4                                  # bNotAlwaysLoadedForEditorGame
    if ue4 >= _UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT:
        size += 4                                  # bIsAsset
    if ue5 >= _UE5_OPTIONAL_RESOURCES:
        size += 4                                  # bGeneratePublicHash
    if ue4 >= _UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS:
        size += 4 * 5                              # preload dependency indices
    if ue5 >= _UE5_SCRIPT_SERIALIZATION_OFFSET:
        size += 16                                 # script serialization start/end
    return size


def _import_stride(ue4: int, ue5: int, editor: bool) -> int:
    size = 8 + 8 + 4 + 8                           # ClassPackage, ClassName, Outer, ObjectName
    if ue4 >= _UE4_NON_OUTER_PACKAGE_IMPORT and editor:
        size += 8                                  # PackageName
    if ue5 >= _UE5_OPTIONAL_RESOURCES:
        size += 4                                  # bImportOptional
    return size


def _pick_stride(expected: int, start: int, count: int, next_offsets: list[int],
                 minimum: int) -> int:
    """Prefer the version-derived table stride, but if the gap to the next table
    says otherwise (an engine version that grew the entry), trust the gap — only
    the leading fields are read, and those have been stable for years."""
    if count <= 0:
        return expected
    later = sorted(o for o in next_offsets if o > start)
    if not later:
        return expected
    gap = later[0] - start
    if gap == expected * count:
        return expected
    if gap % count == 0 and minimum <= gap // count <= minimum + 96:
        return gap // count
    return expected


def parse_uasset_header(data: bytes) -> UAssetHeader:
    """Parse the package summary and the tables graphify needs."""
    r = _Reader(data)
    tag = r.u32()
    if tag == _PACKAGE_TAG_SWAPPED:
        raise UAssetParseError("big-endian package")
    if tag != _PACKAGE_TAG:
        raise UAssetParseError("not an Unreal package")

    legacy = r.i32()
    if legacy >= 0 or legacy < -9:
        raise UAssetParseError(f"unsupported legacy file version {legacy}")
    if legacy != -4:
        r.i32()                                    # LegacyUE3Version
    ue4 = r.i32()
    ue5 = r.i32() if legacy <= -8 else 0
    r.i32()                                        # FileVersionLicenseeUE
    unversioned = ue4 == 0 and ue5 == 0
    if unversioned:
        # Cooked, unversioned packages: assume the newest layout we know.
        ue4, ue5 = _UE4_LATEST, (_UE5_LATEST_KNOWN if legacy <= -8 else 0)

    total_header_size = -1
    if legacy <= -9:
        # 5.6+: SavedHash + TotalHeaderSize moved ahead of the custom versions.
        r.skip(20)
        total_header_size = r.i32()
    if legacy <= -2:
        _skip_custom_versions(r, legacy)
    if total_header_size < 0:
        if ue5 >= _UE5_PACKAGE_SAVED_HASH:
            r.skip(20)
        total_header_size = r.i32()
    limit = len(data) if total_header_size <= 0 else min(total_header_size, len(data))

    r.fstring()                                    # FolderName
    package_flags = r.u32()
    editor = not (package_flags & _PKG_FILTER_EDITOR_ONLY)
    name_count, name_offset = r.i32(), r.i32()
    if ue5 >= _UE5_ADD_SOFTOBJECTPATH_LIST:
        r.skip(8)                                  # SoftObjectPaths count/offset
    if editor and ue4 >= _UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION_ID:
        r.fstring()                                # LocalizationId
    if ue4 >= _UE4_SERIALIZE_TEXT_IN_PACKAGES:
        r.skip(8)                                  # GatherableTextData count/offset
    export_count, export_offset = r.i32(), r.i32()
    import_count, import_offset = r.i32(), r.i32()
    cell_offsets: list[int] = []
    if ue5 >= _UE5_VERSE_CELLS:
        _cec, ceo, _cic, cio = r.i32(), r.i32(), r.i32(), r.i32()
        cell_offsets = [ceo, cio]
    if ue5 >= _UE5_METADATA_SERIALIZATION_OFFSET:
        r.i32()                                    # MetaDataOffset
    depends_offset = r.i32()
    soft_count = soft_offset = 0
    if ue4 >= _UE4_STRING_ASSET_REFERENCES_MAP:
        soft_count, soft_offset = r.i32(), r.i32()

    _check_count(name_count, name_offset, limit, "name")
    _check_count(import_count, import_offset, limit, "import")
    _check_count(export_count, export_offset, limit, "export")

    header = UAssetHeader(
        legacy_version=legacy, ue4_version=ue4, ue5_version=ue5,
        package_flags=package_flags, total_header_size=total_header_size,
    )

    # Name table.
    nr = _Reader(data, name_offset)
    hashes = ue4 >= _UE4_NAME_HASHES_SERIALIZED
    names = header.names
    for _ in range(name_count):
        names.append(nr.fstring())
        if hashes:
            nr.skip(4)

    def fname(rr: _Reader) -> str:
        index, number = rr.i32(), rr.i32()
        if not 0 <= index < len(names):
            raise UAssetParseError("name index out of range")
        base = names[index]
        return f"{base}_{number - 1}" if number > 0 else base

    def check_index(idx: int) -> int:
        if -idx - 1 >= import_count or idx - 1 >= export_count:
            raise UAssetParseError("object index out of range")
        return idx

    candidates = [export_offset, depends_offset, soft_offset, *cell_offsets]
    istride = _pick_stride(_import_stride(ue4, ue5, editor), import_offset,
                           import_count, candidates, 28)
    for i in range(import_count):
        ir = _Reader(data, import_offset + i * istride)
        class_package = fname(ir)
        class_name = fname(ir)
        outer = check_index(ir.i32())
        object_name = fname(ir)
        header.imports.append(UAssetImport(class_package, class_name, outer, object_name))

    has_template = ue4 >= _UE4_TEMPLATE_INDEX_IN_COOKED_EXPORTS
    estride = _pick_stride(_export_stride(ue4, ue5), export_offset, export_count,
                           [depends_offset, soft_offset, *cell_offsets], 56)
    for i in range(export_count):
        er = _Reader(data, export_offset + i * estride)
        class_index = check_index(er.i32())
        super_index = check_index(er.i32())
        if has_template:
            er.skip(4)
        outer = check_index(er.i32())
        object_name = fname(er)
        header.exports.append(UAssetExport(class_index, super_index, outer, object_name))

    # Soft package references are optional evidence: a layout we misjudged
    # here must not discard the tables parsed above.
    if 0 < soft_count <= _MAX_TABLE_ENTRIES and 0 < soft_offset < limit:
        try:
            sr = _Reader(data, soft_offset)
            for _ in range(soft_count):
                if ue4 < _UE4_ADDED_SOFT_OBJECT_PATH:
                    header.soft_package_references.append(sr.fstring())
                else:
                    header.soft_package_references.append(fname(sr))
        except UAssetParseError:
            header.soft_package_references.clear()
        if not all(p.startswith("/") for p in header.soft_package_references):
            header.soft_package_references.clear()

    return header


def read_uasset_header(path: Path) -> UAssetHeader:
    """Read just enough of *path* to parse its package header."""
    with open(path, "rb") as fh:
        data = fh.read(_INITIAL_READ)
        if data.startswith(b"version https://git-lfs"):
            raise UAssetParseError("Git LFS pointer (content not pulled)")
        try:
            return parse_uasset_header(data)
        except UAssetParseError:
            # Tables beyond the first read: retry with the whole header.
            size = _peek_total_header_size(data)
            if size is None or size <= len(data):
                raise
            fh.seek(0)
            data = fh.read(min(size, _MAX_HEADER_BYTES))
    return parse_uasset_header(data)


def _peek_total_header_size(data: bytes) -> int | None:
    try:
        r = _Reader(data)
        if r.u32() != _PACKAGE_TAG:
            return None
        legacy = r.i32()
        if legacy >= 0 or legacy < -9:
            return None
        if legacy != -4:
            r.i32()
        r.i32()
        ue5 = r.i32() if legacy <= -8 else 0
        r.i32()
        if legacy <= -9:
            r.skip(20)
            return r.i32()
        if legacy <= -2:
            _skip_custom_versions(r, legacy)
        if ue5 >= _UE5_PACKAGE_SAVED_HASH:
            r.skip(20)
        return r.i32()
    except UAssetParseError:
        return None


# ── Project layout: mount points and project-owned C++ modules ───────────────

# Directories never holding .uplugin/.Build.cs manifests worth finding; pruned
# from the layout walk so a plugin's multi-thousand-file Content/ is skipped.
_LAYOUT_PRUNE = frozenset({
    "content", "binaries", "intermediate", "saved", "deriveddatacache",
    ".git", ".vs", ".idea", "node_modules", "__externalactors__",
    "__externalobjects__",
})


@dataclass(frozen=True)
class _ProjectLayout:
    root: str
    # "/Game" -> ".../Content", "/MyPlugin" -> ".../Plugins/MyPlugin/Content"
    mounts: tuple[tuple[str, str], ...]
    # C++ module names owned by the project (Source/ + Plugins/), from .Build.cs.
    modules: frozenset[str]

    def mount_dir(self, mount: str) -> str | None:
        for m, d in self.mounts:
            if m.lower() == mount.lower():
                return d
        return None


@lru_cache(maxsize=8192)
def _dir_markers(d: str) -> tuple[bool, str | None]:
    """(has a .uproject, stem of a .uplugin) for directory *d*."""
    try:
        entries = os.listdir(d)
    except OSError:
        return False, None
    has_project = any(e.lower().endswith(".uproject") for e in entries)
    plugin = next((e[:-len(".uplugin")] for e in entries
                   if e.lower().endswith(".uplugin")), None)
    return has_project, plugin


def _find_layout_root(path: Path) -> str | None:
    """Nearest ancestor holding a .uproject; else the outermost .uplugin dir."""
    plugin_root: str | None = None
    for parent in path.parents:
        has_project, plugin = _dir_markers(str(parent))
        if has_project:
            return str(parent)
        if plugin is not None:
            plugin_root = str(parent)
    return plugin_root


@lru_cache(maxsize=64)
def _project_layout(root: str) -> _ProjectLayout:
    mounts: list[tuple[str, str]] = []
    modules: set[str] = set()
    has_project, plugin = _dir_markers(root)
    if has_project:
        mounts.append(("/Game", os.path.join(root, "Content")))
    elif plugin is not None:
        mounts.append((f"/{plugin}", os.path.join(root, "Content")))
    # Only the conventional Source/ and Plugins/ subtrees: a project can carry
    # unrelated trees (vendored engine copies, tool caches) whose manifests
    # would otherwise masquerade as project modules.
    for sub in ("Source", "Plugins"):
        top = os.path.join(root, sub)
        if not os.path.isdir(top):
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = [d for d in dirnames
                           if d.lower() not in _LAYOUT_PRUNE and not d.startswith(".")]
            for name in filenames:
                low = name.lower()
                if low.endswith(".build.cs"):
                    modules.add(name[:-len(".Build.cs")])
                elif low.endswith(".uplugin"):
                    mounts.append((f"/{name[:-len('.uplugin')]}",
                                   os.path.join(dirpath, "Content")))
    return _ProjectLayout(root=root, mounts=tuple(mounts), modules=frozenset(modules))


def _package_path(path: Path) -> str | None:
    """Long package name of an asset file: ``/Game/Maps/L_Main``."""
    for content in path.parents:
        if content.name.lower() != "content":
            continue
        owner = content.parent
        has_project, plugin = _dir_markers(str(owner))
        if has_project:
            mount = "/Game"
        elif plugin is not None:
            mount = f"/{plugin}"
        elif owner.name.lower() == "engine":
            mount = "/Engine"
        else:
            continue
        rel = path.relative_to(content).with_suffix("").as_posix()
        return f"{mount}/{rel}"
    return None


def _package_file(layout: _ProjectLayout | None, package: str) -> Path | None:
    """The on-disk .uasset/.umap behind a long package name, if in the corpus."""
    if layout is None or not package.startswith("/") or package.startswith("/Script/"):
        return None
    mount, _, rest = package[1:].partition("/")
    if not rest:
        return None
    base = layout.mount_dir(f"/{mount}")
    if base is None:
        return None
    for ext in (".uasset", ".umap"):
        candidate = Path(base, *rest.split("/")).with_suffix(ext)
        if candidate.is_file():
            return candidate
    return None


# ── Extraction ────────────────────────────────────────────────────────────────

_TYPE_IMPORT_KINDS = {"Class": "class", "ScriptStruct": "struct", "Enum": "enum"}


def _is_generated_class(class_name: str | None) -> bool:
    return bool(class_name) and class_name.endswith("GeneratedClass")


def _class_name_of(header: UAssetHeader, index: int) -> str | None:
    obj = header.resolve_index(index)
    return obj.object_name if obj is not None else None


def _script_ref_kind(header: UAssetHeader, imp: UAssetImport) -> str | None:
    """'class' / 'struct' / 'enum' / 'function' for a referenceable /Script import."""
    if imp.class_name in _TYPE_IMPORT_KINDS:
        # Types are direct children of their /Script package.
        outer = header.resolve_index(imp.outer_index)
        if outer is None or outer.outer_index != 0:
            return None
        return _TYPE_IMPORT_KINDS[imp.class_name]
    if imp.class_name == "Function" and not imp.object_name.endswith("__DelegateSignature"):
        outer = header.resolve_index(imp.outer_index)
        if outer is not None and getattr(outer, "class_name", None) == "Class":
            return "function"
    return None


def _ref_label(ref: str) -> str:
    """Readable label for a placeholder: ``Actor``, ``MyCharacter.Fire``."""
    tail = ref.rsplit(".", 1)[-1]
    return tail.replace(":", ".")


def extract_uasset(path: Path) -> dict:
    """Extract an Unreal package header into graph nodes/edges."""
    str_path = str(path)
    file_nid = _make_id(str_path)
    file_node: dict = {
        "id": file_nid, "label": path.name, "file_type": "code",
        "source_file": str_path, "source_location": None,
    }
    package = _package_path(path)
    if package:
        file_node["ue_path"] = package
    nodes: list[dict] = [file_node]
    edges: list[dict] = []

    try:
        header = read_uasset_header(path)
    except (OSError, UAssetParseError) as exc:
        # Unreadable header (LFS pointer, cooked/IoStore, future layout): keep
        # the asset visible as a lone node rather than failing the file.
        file_node["ue_unparsed"] = str(exc)
        return {"nodes": nodes, "edges": edges}

    asset_name = package.rsplit("/", 1)[-1] if package else path.stem
    if not package:
        package = f"/Game/{path.stem}"
    stem = _file_stem(path)
    root = _find_layout_root(path)
    layout = _project_layout(root) if root else None
    # Without a project root we cannot tell project modules from engine ones;
    # keep every /Script reference rather than silently dropping real links.
    project_modules = layout.modules if layout is not None else None

    seen_nodes = {file_nid}
    seen_edges: set[tuple[str, str, str]] = set()

    def add_edge(src: str, tgt: str, relation: str, **extra) -> None:
        key = (src, tgt, relation)
        if src == tgt or key in seen_edges:
            return
        seen_edges.add(key)
        edge = {"source": src, "target": tgt, "relation": relation,
                "confidence": "EXTRACTED", "source_file": str_path,
                "source_location": None, "weight": 1.0}
        edge.update(extra)
        edges.append(edge)

    def add_ref(src: str, ref: str, relation: str, kind: str) -> None:
        stub_id = _make_id("ue", ref)
        if stub_id not in seen_nodes:
            seen_nodes.add(stub_id)
            nodes.append({"id": stub_id, "label": _ref_label(ref), "file_type": "code",
                          "source_file": "", "source_location": None,
                          "ue_ref": ref, "ue_kind": kind})
        add_edge(src, stub_id, relation, ue_ref=ref)

    # Primary asset class (Blueprint, StaticMesh, World, ...).
    for exp in header.exports:
        if exp.outer_index == 0 and exp.object_name == asset_name:
            cls = _class_name_of(header, exp.class_index)
            if cls:
                file_node["ue_class"] = cls
            break

    # Blueprint generated classes and the functions compiled into them.
    class_nids: dict[int, tuple[str, str]] = {}   # export index -> (nid, ue_path)
    for i, exp in enumerate(header.exports, start=1):
        if exp.outer_index != 0 or not _is_generated_class(_class_name_of(header, exp.class_index)):
            continue
        nid = _make_id(stem, exp.object_name)
        ue_path = f"{package}.{exp.object_name}"
        class_nids[i] = (nid, ue_path)
        if nid not in seen_nodes:
            seen_nodes.add(nid)
            nodes.append({"id": nid, "label": exp.object_name, "file_type": "code",
                          "source_file": str_path, "source_location": None,
                          "ue_path": ue_path, "ue_kind": "class"})
        add_edge(file_nid, nid, "contains")

    for exp in header.exports:
        owner = class_nids.get(exp.outer_index)
        if owner is None or _class_name_of(header, exp.class_index) != "Function":
            continue
        if exp.object_name.startswith("ExecuteUbergraph_"):
            continue  # compiler-generated event-graph trampoline
        cls_nid, cls_path = owner
        nid = _make_id(stem, header.exports[exp.outer_index - 1].object_name, exp.object_name)
        if nid not in seen_nodes:
            seen_nodes.add(nid)
            nodes.append({"id": nid, "label": exp.object_name, "file_type": "code",
                          "source_file": str_path, "source_location": None,
                          "ue_path": f"{cls_path}:{exp.object_name}",
                          "ue_kind": "function", "_callable": True})
        add_edge(cls_nid, nid, "defines")

    # Parent classes: always kept, engine or not — "BP_Door inherits Actor" is
    # the single most useful fact about a Blueprint.
    parent_imports: set[int] = set()
    for i, (cls_nid, _path) in class_nids.items():
        super_index = header.exports[i - 1].super_index
        if super_index < 0:
            ref = header.import_path(super_index)
            if ref:
                parent_imports.add(super_index)
                add_ref(cls_nid, ref, "inherits", "class")
        elif super_index > 0 and super_index in class_nids:
            add_edge(cls_nid, class_nids[super_index][0], "inherits")

    # Symbol references come from the class when there is one (a Blueprint),
    # otherwise from the asset (a level, a data asset of a C++ type, ...).
    ref_source = next(iter(class_nids.values()))[0] if class_nids else file_nid

    for i, imp in enumerate(header.imports):
        index = -i - 1
        if index in parent_imports:
            continue
        ref = header.import_path(index)
        if not ref:
            continue
        if ref.startswith("/Script/"):
            if imp.class_name == "Package" or "Default__" in ref:
                continue
            kind = _script_ref_kind(header, imp)
            if kind is None:
                continue
            module = ref[len("/Script/"):].split(".", 1)[0]
            if project_modules is not None and module not in project_modules:
                continue
            add_ref(ref_source, ref, "calls" if kind == "function" else "references", kind)
            continue
        if imp.class_name == "Package":
            continue  # handled below as a file-level dependency
        if _is_generated_class(imp.class_name):
            add_ref(ref_source, ref, "references", "class")
        elif imp.class_name == "Function":
            outer = header.resolve_index(imp.outer_index)
            if outer is not None and _is_generated_class(getattr(outer, "class_name", None)):
                add_ref(ref_source, ref, "calls", "function")

    # File-level package dependencies, to assets that exist in this corpus.
    # Hard imports ride the ``imports`` relation so scoped builds link them
    # across scopes like any other module import.
    hard: set[str] = set()
    for imp in header.imports:
        if imp.class_name == "Package" and imp.outer_index == 0:
            hard.add(imp.object_name)
    for relation, packages in (("imports", sorted(hard)),
                               ("references", sorted(set(header.soft_package_references) - hard))):
        for pkg in packages:
            if pkg.lower() == package.lower():
                continue
            target = _package_file(layout, pkg)
            if target is None:
                continue
            add_edge(file_nid, _make_id(str(target)), relation, target_file=str(target))

    return {"nodes": nodes, "edges": edges}
