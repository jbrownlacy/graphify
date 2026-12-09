"""Cross-file resolution for Unreal asset references (.uasset / .umap).

The asset extractor (:mod:`graphify.extractors.uasset`) cannot see other files,
so every symbol a package imports becomes a placeholder node (no
``source_file``) carrying ``ue_ref`` — the engine's own object path:

    /Script/MyGame.MyCharacter            a C++ UCLASS (reflected name, no A/U prefix)
    /Script/MyGame.ItemRow                a USTRUCT    (no F prefix)
    /Script/MyGame.EWeaponType            a UENUM      (prefix kept)
    /Script/MyGame.MyCharacter:Fire       a UFUNCTION on that class
    /Game/BP/BP_Door.BP_Door_C            a Blueprint class in another asset
    /Game/BP/BP_Door.BP_Door_C:Open       a function compiled into it

This pass runs once all files are extracted and rebinds each placeholder edge
to the real node: Blueprint nodes by their ``ue_path``, C++ nodes by reflected
name (prefix restored per kind) preferring the declaring module's directory.
Anything it cannot bind unambiguously is left on the placeholder — scoped
builds join those across scopes by ``ue_ref`` (see ``scope_card``).

Placeholders whose every edge was rebound are only MARKED here; the resolver
driver may hand us a scratch node list, so ``extract()`` calls
:func:`drop_resolved_unreal_placeholders` on the real one afterwards.
"""
from __future__ import annotations

import re
from pathlib import PurePath

_RESOLVED_MARK = "_ue_resolved_away"

_CPP_SUFFIXES = (".h", ".hpp", ".hh", ".hxx", ".cpp", ".cc", ".cxx", ".inl")
_IDENT = re.compile(r"^[A-Za-z_]\w*$")
_MEMBER_RELATIONS = frozenset({"defines", "method"})

# Reflected name -> C++ spelling. UHT strips A/U from classes and F from
# structs; enums keep their declared name. The bare name is a last resort for
# types declared without the conventional prefix.
_PREFIXES = {
    "class": ("A", "U", ""),
    "struct": ("F", ""),
    "enum": ("",),
}


def _is_cpp_file(source_file: str) -> bool:
    return source_file.lower().endswith(_CPP_SUFFIXES)


def _split_script_ref(ref: str) -> tuple[str, str, str | None] | None:
    """``/Script/M.Type[:Member]`` -> (module, type, member)."""
    if not ref.startswith("/Script/"):
        return None
    module, _, rest = ref[len("/Script/"):].partition(".")
    if not module or not rest:
        return None
    type_name, _, member = rest.partition(":")
    return module, type_name, (member or None)


class _CppIndex:
    """C++ type/method lookup keyed the way reflected names need it."""

    def __init__(self, nodes: list[dict], edges: list[dict]) -> None:
        by_id = {n.get("id"): n for n in nodes}
        member_ids: set[str] = set()
        self.methods: dict[tuple[str, str], str] = {}
        # Types with a body (members or bases). The C++ extractor emits a
        # forward declaration (`class UAnimInstance;`) as a class node too;
        # binding to one would pin an engine parent onto whichever project
        # header happened to forward-declare it.
        self.with_body: set[str] = set()
        for e in edges:
            if e.get("relation") == "inherits":
                self.with_body.add(e.get("source"))
            if e.get("relation") not in _MEMBER_RELATIONS:
                continue
            self.with_body.add(e.get("source"))
            owner, member = e.get("source"), e.get("target")
            mnode = by_id.get(member)
            if mnode is None:
                continue
            member_ids.add(member)
            label = str(mnode.get("label", "")).strip("()").lstrip(".")
            self.methods.setdefault((owner, label), member)

        self.defined: dict[str, list[dict]] = {}
        self.stubs: dict[str, list[str]] = {}
        for n in nodes:
            nid, label = n.get("id"), n.get("label")
            if not nid or not isinstance(label, str) or not _IDENT.match(label):
                continue
            if n.get("ue_ref") or n.get("ue_path"):
                continue  # asset-side nodes are not C++ declarations
            sf = n.get("source_file") or ""
            if sf:
                if nid in member_ids or not _is_cpp_file(sf):
                    continue
                if PurePath(sf.replace("\\", "/")).name == label:
                    continue  # file node
                self.defined.setdefault(label, []).append(n)
            else:
                # A C++ placeholder such as the `ACharacter` base of a class
                # whose header is outside the corpus: binding the Blueprint
                # parent to it joins the two inheritance chains.
                self.stubs.setdefault(label, []).append(nid)

    def find_type(self, module: str, name: str, kind: str) -> str | None:
        spellings = [p + name for p in _PREFIXES.get(kind, ("A", "U", "F", ""))]
        candidates = {n["id"]: n for s in spellings for n in self.defined.get(s, [])}

        def in_module(n: dict) -> bool:
            return module in PurePath(str(n["source_file"]).replace("\\", "/")).parts

        # Definitions first; a body-less declaration only counts when it sits in
        # the declaring module's own directory (an empty UCLASS is legitimate).
        defined = [n for n in candidates.values() if n["id"] in self.with_body]
        if not defined:
            defined = [n for n in candidates.values() if in_module(n)]
        if defined:
            unique = {n["id"]: n for n in defined}
            if len(unique) == 1:
                return next(iter(unique))
            # Several declarations (e.g. same name in two modules): prefer the
            # one under the declaring module's directory, then the one in the
            # conventionally named header (MyCharacter.h for AMyCharacter).
            in_module = [n for n in unique.values()
                         if module in PurePath(str(n["source_file"]).replace("\\", "/")).parts]
            pool = in_module or list(unique.values())
            if len(pool) == 1:
                return pool[0]["id"]
            by_header = [n for n in pool
                         if PurePath(str(n["source_file"]).replace("\\", "/")).stem == name]
            if len(by_header) == 1:
                return by_header[0]["id"]
            return None
        stubs = {nid for s in spellings for nid in self.stubs.get(s, [])}
        return next(iter(stubs)) if len(stubs) == 1 else None

    def find_method(self, owner_nid: str, member: str) -> str | None:
        return self.methods.get((owner_nid, member))


def resolve_unreal_asset_refs(per_file, all_nodes: list[dict], all_edges: list[dict]) -> None:
    """Rebind Unreal placeholder edges to the nodes they name (in place)."""
    placeholders = {n["id"]: n for n in all_nodes
                    if n.get("ue_ref") and not n.get("source_file") and n.get("id")}
    if not placeholders:
        return

    by_ue_path: dict[str, str] = {}
    for n in all_nodes:
        ue_path = n.get("ue_path")
        if ue_path and n.get("source_file") and n.get("id"):
            by_ue_path.setdefault(ue_path.lower(), n["id"])

    cpp: _CppIndex | None = None
    memo: dict[str, str | None] = {}

    def lookup(ref: str, kind: str) -> str | None:
        nonlocal cpp
        if ref in memo:
            return memo[ref]
        hit = by_ue_path.get(ref.lower())
        if hit is None:
            parts = _split_script_ref(ref)
            if parts is not None:
                if cpp is None:
                    cpp = _CppIndex(all_nodes, all_edges)
                module, type_name, member = parts
                owner = cpp.find_type(module, type_name, "class" if member else kind)
                hit = cpp.find_method(owner, member) if (owner and member) else owner
        memo[ref] = hit
        return hit

    rebound: set[str] = set()
    still_used: set[str] = set()
    for e in all_edges:
        target = e.get("target")
        stub = placeholders.get(target)
        if stub is None:
            continue
        ref = e.get("ue_ref") or stub["ue_ref"]
        hit = lookup(ref, stub.get("ue_kind", "class"))
        if hit and hit != e.get("source"):
            e["target"] = hit
            rebound.add(target)
        else:
            still_used.add(target)

    for nid in rebound - still_used:
        placeholders[nid][_RESOLVED_MARK] = True


def drop_resolved_unreal_placeholders(all_nodes: list[dict], all_edges: list[dict]) -> None:
    """Remove placeholders the resolver bound, unless an edge still targets them."""
    if not any(n.get(_RESOLVED_MARK) for n in all_nodes):
        return
    targeted = {e.get("target") for e in all_edges} | {e.get("source") for e in all_edges}
    kept: list[dict] = []
    for n in all_nodes:
        if n.pop(_RESOLVED_MARK, False) and n.get("id") not in targeted:
            continue
        kept.append(n)
    all_nodes[:] = kept
