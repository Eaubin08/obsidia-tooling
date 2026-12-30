"""Moteur déterministe de gestion, sélection et optimisation du contexte (LOT 08 BIS — v2.0.0)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import re
from typing import Any

from .storage import load_store, mutate_store

ENGINE_VERSION = "3.0.0-lot08ter"

VALID_TYPES = {
    "INSTRUCTION", "DECISION", "CONSTRAINT", "SOURCE_CODE", "DOCUMENTATION",
    "PROOF", "TEST_RESULT", "OPERATION", "CHECKPOINT", "RECEIPT",
    "TERMINAL_OUTPUT", "ERROR", "REFERENCE", "SUMMARY", "EXTRACT", "OTHER",
}
VALID_FIDELITIES = {"EXACT", "EXTRACT", "REFERENCE", "DERIVED", "SUMMARY", "UNKNOWN"}
VALID_PRIORITIES = {"P0", "P1", "P2", "P3", "P4"}
PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "P4": 4}
VALID_DELTA_STATES = {"ADDED", "UPDATED", "REMOVED_FROM_CONTEXT", "UNCHANGED", "INVALIDATED"}
ISOLATED_CHANTIERS = {"Brody", "P1", "World Graph Universel", "World Physique Education", "Interface Rust"}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: pathlib.Path) -> str:
    return sha256_bytes(path.read_bytes())


def stable_unit_id(unit_type: str, source: str, chantier: str, range_spec: str = "") -> str:
    raw = f"{unit_type}|{chantier}|{source}|{range_spec}"
    return "CTX-" + sha256_text(raw)[:16]


def _append_journal(store: dict[str, Any], action: str, detail: dict[str, Any]) -> None:
    store.setdefault("journal", []).append({
        "ts": now_iso(),
        "action": action,
        "detail": detail,
    })


def register_unit(
    store_path: pathlib.Path,
    *,
    unit_type: str,
    source: str,
    chantier: str,
    mission: str = "DEFAULT",
    content: str = "",
    fidelity: str = "EXACT",
    priority: str = "P1",
    criticality: str = "NORMAL",
    mandatory: bool = False,
    version: str = "1",
    range_spec: str = "",
    provenance: str = "C0",
    authority: str = "STANDARD",
    constraints: list[str] | None = None,
    dependencies: list[str] | None = None,
    selection_method: str = "MANUAL",
    inclusion_reason: str = "explicit_register",
    unit_id: str | None = None,
    agent_id: str | None = None,
    layer: str = "C1",
    decision_status: str | None = None,
    dry_run: bool = False,
    expected_version: int | None = None,
) -> dict[str, Any]:
    if unit_type not in VALID_TYPES:
        raise ValueError(f"Type d'unité invalide: {unit_type}")
    if fidelity not in VALID_FIDELITIES:
        raise ValueError(f"Fidélité invalide: {fidelity}")
    if priority not in VALID_PRIORITIES:
        raise ValueError(f"Priorité invalide: {priority}")
    if mandatory:
        priority = "P0"

    uid = unit_id or stable_unit_id(unit_type, source, chantier, range_spec)
    src_path = pathlib.Path(source) if source else None
    availability = "AVAILABLE"
    computed_hash = sha256_text(content) if content else ""
    size_bytes = len(content.encode("utf-8")) if content else 0

    if src_path and src_path.exists() and src_path.is_file() and not content and fidelity in {"EXACT", "REFERENCE"}:
        computed_hash = sha256_file(src_path)
        size_bytes = src_path.stat().st_size
    elif source and not content and fidelity == "REFERENCE" and not (src_path and src_path.exists()):
        availability = "UNAVAILABLE"

    unit = {
        "unit_id": uid,
        "layer": layer,
        "type": unit_type,
        "source": source,
        "chantier": chantier,
        "mission": mission,
        "mission_id": mission,
        "agent_id": agent_id,
        "version": version,
        "sha256": computed_hash,
        "location": source,
        "range": range_spec or "FULL",
        "size_bytes": size_bytes,
        "size_chars": len(content),
        "size_lines": len(content.splitlines()) if content else 0,
        "provenance": provenance,
        "authority": authority,
        "constraints": list(constraints or []),
        "date": now_iso(),
        "relevance": 1.0 if priority == "P0" else 0.7,
        "priority": priority,
        "criticality": criticality,
        "dependencies": list(dependencies or []),
        "freshness": "FRESH",
        "availability": availability,
        "mandatory": mandatory or priority == "P0",
        "fidelity": fidelity,
        "selection_method": selection_method,
        "inclusion_reason": inclusion_reason,
        "decision_status": decision_status,
        "delivery_state": "PREPARED",
        "content": content if fidelity != "REFERENCE" else "",
        "invalidated": False,
    }

    def _mutate(s: dict[str, Any]) -> dict[str, Any]:
        s["units"][uid] = unit
        _append_journal(s, "context-register", {"unit_id": uid, "type": unit_type, "chantier": chantier})
        return unit

    _, res = mutate_store(store_path, _mutate, expected_version=expected_version, dry_run=dry_run)
    return res


def show_unit(store_path: pathlib.Path, unit_id: str) -> dict[str, Any] | None:
    s = load_store(store_path)
    return s["units"].get(unit_id)


def list_units(store_path: pathlib.Path, chantier: str | None = None, unit_type: str | None = None) -> list[dict[str, Any]]:
    s = load_store(store_path)
    out = list(s["units"].values())
    if chantier:
        out = [u for u in out if u.get("chantier") == chantier]
    if unit_type:
        out = [u for u in out if u.get("type") == unit_type]
    return sorted(out, key=lambda x: (PRIORITY_RANK.get(x.get("priority", "P4"), 4), x["unit_id"]))


def index_source(
    store_path: pathlib.Path,
    file_path: pathlib.Path,
    chantier: str = "LOT08",
    relations: list[str] | None = None,
    symbols: list[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    p = pathlib.Path(file_path)
    if not p.exists() or not p.is_file():
        entry = {
            "source_id": "SRC-" + sha256_text(str(p))[:16],
            "path": str(p),
            "chantier": chantier,
            "availability": "UNAVAILABLE",
            "freshness": "UNKNOWN",
            "sha256": "",
            "size_bytes": 0,
            "lines": 0,
            "relations": relations or [],
            "symbols": symbols or [],
            "ranges": [],
            "indexed_at": now_iso(),
        }
    else:
        raw = p.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        auto_symbols = symbols if symbols is not None else re.findall(r"^(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)", text, flags=re.M)
        entry = {
            "source_id": "SRC-" + sha256_text(str(p.resolve()))[:16],
            "path": str(p.resolve()),
            "name": p.name,
            "chantier": chantier,
            "availability": "AVAILABLE",
            "freshness": "FRESH",
            "sha256": sha256_bytes(raw),
            "size_bytes": len(raw),
            "lines": len(text.splitlines()),
            "relations": relations or [],
            "symbols": auto_symbols,
            "ranges": [],
            "indexed_at": now_iso(),
            "state": "INDEXED",
        }

    def _mutate(s: dict[str, Any]) -> dict[str, Any]:
        s["index"][entry["source_id"]] = entry
        _append_journal(s, "source-index", {"source_id": entry["source_id"], "availability": entry["availability"]})
        return entry

    _, res = mutate_store(store_path, _mutate, dry_run=dry_run)
    return res


def refresh_source(store_path: pathlib.Path, source_id: str, dry_run: bool = False) -> dict[str, Any]:
    def _mutate(s: dict[str, Any]) -> dict[str, Any]:
        entry = s["index"].get(source_id)
        if not entry:
            raise KeyError(f"Source indexée introuvable: {source_id}")
        p = pathlib.Path(entry["path"])
        if not p.exists():
            entry["availability"] = "UNAVAILABLE"
            entry["freshness"] = "STALE"
            return {"source_id": source_id, "status": "UNAVAILABLE", "changed": True}
        raw = p.read_bytes()
        new_hash = sha256_bytes(raw)
        changed = new_hash != entry.get("sha256")
        if changed:
            text = raw.decode("utf-8", errors="replace")
            entry["sha256"] = new_hash
            entry["size_bytes"] = len(raw)
            entry["lines"] = len(text.splitlines())
            entry["freshness"] = "FRESH"
            entry["indexed_at"] = now_iso()
            for u in s["units"].values():
                if u.get("source") == entry["path"] and u.get("sha256") and u["sha256"] != new_hash:
                    u["freshness"] = "STALE"
                    u["invalidated"] = True
        _append_journal(s, "source-refresh", {"source_id": source_id, "changed": changed})
        return {"source_id": source_id, "status": "UPDATED" if changed else "UNCHANGED", "changed": changed, "sha256": new_hash}

    _, res = mutate_store(store_path, _mutate, dry_run=dry_run)
    return res


def search_sources(
    store_path: pathlib.Path,
    *,
    source_id: str | None = None,
    query: str | None = None,
    chantier: str | None = None,
    symbol: str | None = None,
    relation: str | None = None,
    sha256: str | None = None,
) -> list[dict[str, Any]]:
    s = load_store(store_path)
    results = list(s["index"].values())
    if source_id:
        results = [r for r in results if r.get("source_id") == source_id]
    if chantier:
        results = [r for r in results if r.get("chantier") == chantier]
    if symbol:
        results = [r for r in results if symbol in r.get("symbols", [])]
    if relation:
        results = [r for r in results if relation in r.get("relations", [])]
    if sha256:
        results = [r for r in results if r.get("sha256") == sha256]
    if query:
        q = query.lower()
        filtered = []
        for r in results:
            if q in r.get("path", "").lower() or any(q in sym.lower() for sym in r.get("symbols", [])):
                filtered.append(r)
                continue
            p = pathlib.Path(r.get("path", ""))
            if p.exists() and p.is_file() and q in p.read_text(encoding="utf-8", errors="replace").lower():
                filtered.append(r)
        results = filtered
    return results


def read_source_targeted(
    store_path: pathlib.Path,
    file_path: pathlib.Path,
    *,
    start_line: int | None = None,
    end_line: int | None = None,
    byte_offset: int | None = None,
    byte_length: int | None = None,
    margin: int = 0,
    chantier: str = "LOT08",
    task: str = "DEFAULT",
    reason: str = "targeted_read",
    dry_run: bool = False,
) -> dict[str, Any]:
    p = pathlib.Path(file_path)
    if not p.exists() or not p.is_file():
        return {"ok": False, "availability": "UNAVAILABLE", "error": f"Source inaccessible: {p}"}

    # Lecture atomique unique (snapshot cohérent face aux écritures concurrentes)
    raw = p.read_bytes()
    file_hash = sha256_bytes(raw)
    if byte_offset is not None and byte_length is not None:
        if byte_offset < 0 or byte_length <= 0 or byte_offset >= len(raw):
            raise ValueError(f"Plage d'octets invalide: offset={byte_offset}, length={byte_length}, total={len(raw)}")
        slice_bytes = raw[byte_offset : byte_offset + byte_length]
        extract = slice_bytes.decode("utf-8", errors="replace")
        range_spec = f"bytes:{byte_offset}-{byte_offset + len(slice_bytes)}"
    else:
        lines = raw.decode("utf-8", errors="replace").splitlines()
        s_line = 1 if start_line is None else start_line
        e_line = len(lines) if end_line is None else end_line
        if s_line < 1 or e_line < s_line or s_line > max(len(lines), 1):
            raise ValueError(f"Plage de lignes invalide: {s_line}-{e_line} (total={len(lines)})")
        eff_start = max(1, s_line - margin)
        eff_end = min(len(lines), e_line + margin)
        extract = "\n".join(lines[eff_start - 1 : eff_end])
        range_spec = f"lines:{eff_start}-{eff_end}"

    rec = {
        "read_id": "RD-" + sha256_text(f"{p.resolve()}|{file_hash}|{range_spec}|{now_iso()}")[:12],
        "source": str(p.resolve()),
        "sha256": file_hash,
        "range": range_spec,
        "size_bytes": len(extract.encode("utf-8")),
        "chantier": chantier,
        "task": task,
        "reason": reason,
        "date": now_iso(),
        "state": "READ",
        "reusable": True,
    }

    def _mutate(s: dict[str, Any]) -> None:
        s["read_history"].append(rec)
        _append_journal(s, "source-read", {"source": rec["source"], "range": range_spec})

    mutate_store(store_path, _mutate, dry_run=dry_run)
    return {
        "ok": True,
        "availability": "AVAILABLE",
        "fidelity": "EXTRACT" if (start_line or byte_offset is not None) else "EXACT",
        "source": str(p.resolve()),
        "sha256": file_hash,
        "range": range_spec,
        "content": extract,
        "extract_sha256": sha256_text(extract),
        "record": rec,
    }


def verify_source(store_path: pathlib.Path, unit_id: str) -> dict[str, Any]:
    s = load_store(store_path)
    u = s["units"].get(unit_id)
    if not u:
        return {"valid": False, "status": "UNKNOWN", "reason": "unit_not_found"}
    p = pathlib.Path(u["source"])
    if not p.exists():
        return {"valid": False, "status": "UNAVAILABLE", "reason": "source_missing"}
    current_hash = sha256_file(p)
    if u.get("sha256") and u["sha256"] != current_hash:
        return {"valid": False, "status": "STALE", "expected_sha256": u["sha256"], "current_sha256": current_hash}
    return {"valid": True, "status": "VALID", "sha256": current_hash}


def resolve_scope(
    store_path: pathlib.Path,
    *,
    active_chantier: str,
    consulted_chantier: str | None = None,
    shared_chantiers: list[str] | None = None,
    excluded_chantiers: list[str] | None = None,
) -> dict[str, Any]:
    s = load_store(store_path)
    shared = set(shared_chantiers or [])
    excluded = set(excluded_chantiers or [])
    if not active_chantier:
        return {"status": "AMBIGUOUS", "error": "chantier actif non spécifié"}
    if consulted_chantier and consulted_chantier == active_chantier:
        consulted_chantier = None

    included_units: list[str] = []
    reference_only_units: list[str] = []
    excluded_units: list[dict[str, str]] = []

    for uid, u in s["units"].items():
        ch = u.get("chantier")
        if ch in excluded or (ch in ISOLATED_CHANTIERS and ch != active_chantier and ch not in shared):
            excluded_units.append({"unit_id": uid, "chantier": ch, "reason": "out_of_scope_isolated_chantier"})
        elif ch == active_chantier:
            included_units.append(uid)
        elif ch in shared or (consulted_chantier and ch == consulted_chantier):
            reference_only_units.append(uid)
        else:
            excluded_units.append({"unit_id": uid, "chantier": ch, "reason": "non_active_chantier"})

    return {
        "status": "RESOLVED",
        "active_chantier": active_chantier,
        "consulted_chantier": consulted_chantier,
        "active_chantier_unchanged": True,
        "included_units": sorted(included_units),
        "reference_only_units": sorted(reference_only_units),
        "excluded_units": excluded_units,
    }


def classify_and_select(
    store_path: pathlib.Path,
    *,
    chantier: str,
    budget_bytes: int,
    shared_chantiers: list[str] | None = None,
    available_models: list[dict[str, Any]] | None = None,
    perimeter: dict[str, Any] | None = None,
) -> dict[str, Any]:
    s = load_store(store_path)
    scope = resolve_scope(store_path, active_chantier=chantier, shared_chantiers=shared_chantiers)
    allowed_ids = set(scope["included_units"]) | set(scope["reference_only_units"])
    candidates = [s["units"][uid] for uid in allowed_ids if not s["units"][uid].get("invalidated")]
    if perimeter is not None:
        if perimeter.get("chantier_id") != chantier:
            return {"status":"SCOPE_CONFLICT","conflict":True,"selected":[],"excluded":[],"reason":"chantier_mismatch"}
        allowed_agents = {perimeter.get("agent_id")}
        shared_ids = set(perimeter.get("explicitly_shared_unit_ids", []))
        mission = perimeter.get("mission_id")
        candidates = [u for u in candidates if (u.get("unit_id") in shared_ids or
            (u.get("agent_id") in allowed_agents and (not mission or u.get("mission_id", u.get("mission")) == mission)) or
            (not u.get("agent_id") and u.get("mission_id", u.get("mission")) == mission and perimeter.get("allow_legacy_without_agent_id") is True))]
    candidates = [u for u in candidates if not (u.get("type") == "DECISION" and u.get("decision_status") == "REJECTED")]
    candidates.sort(key=lambda u: (PRIORITY_RANK.get(u.get("priority", "P4"), 4), u["unit_id"]))

    p0_units = [u for u in candidates if u.get("priority") == "P0" or u.get("mandatory")]
    p0_bytes = sum(max(u.get("size_bytes", 0), len(u.get("content", "").encode("utf-8"))) for u in p0_units)

    if p0_bytes > budget_bytes:
        alts = []
        if available_models:
            alts = [m["id"] for m in available_models if m.get("context_bytes_est", 0) >= p0_bytes]
        return {
            "status": "P0_OVER_BUDGET",
            "conflict": True,
            "p0_bytes": p0_bytes,
            "budget_bytes": budget_bytes,
            "proposal": {
                "decomposition": "Découper la tâche en sous-lots P0 indépendants",
                "model_alternatives": alts,
                "suspend_if_no_safe_option": len(alts) == 0,
            },
            "selected": [],
            "excluded": [{"unit_id": u["unit_id"], "reason": "p0_overflow_abort"} for u in candidates],
        }

    selected: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    used = 0
    for u in candidates:
        u_bytes = max(u.get("size_bytes", 0), len(u.get("content", "").encode("utf-8")))
        if u.get("priority") == "P0" or u.get("mandatory") or used + u_bytes <= budget_bytes:
            if u["unit_id"] in scope["reference_only_units"] and u.get("fidelity") != "REFERENCE":
                u_copy = dict(u)
                u_copy["fidelity"] = "REFERENCE"
                u_copy["content"] = ""
                u_copy["inclusion_reason"] = "shared_or_consulted_reference_only"
                selected.append(u_copy)
            else:
                selected.append(u)
                used += u_bytes
        else:
            excluded.append({"unit_id": u["unit_id"], "priority": u.get("priority"), "reason": "budget_limit_reached"})

    return {
        "status": "SELECTED",
        "conflict": False,
        "chantier": chantier,
        "budget_bytes": budget_bytes,
        "used_bytes": used,
        "p0_bytes": p0_bytes,
        "selected": selected,
        "excluded": excluded,
    }


def _dedup_sort_key(item: tuple[int, dict[str, Any]]) -> tuple[int, int, int]:
    idx, u = item
    is_mand = 0 if (u.get("mandatory") or u.get("priority") == "P0") else 1
    p_rank = PRIORITY_RANK.get(u.get("priority", "P4"), 4)
    return (is_mand, p_rank, idx)


def content_identity(unit: dict[str, Any]) -> dict[str, Any]:
    content = unit.get("content", "")
    content_hash = unit.get("sha256") or (sha256_text(content) if content else "")
    return {"content_id": "CNT-" + content_hash[:24] if content_hash else "", "content_hash": content_hash,
            "unit_id": unit.get("unit_id"), "obligation_id": unit.get("obligation_id"),
            "source_id": unit.get("source_id"), "source": unit.get("source"),
            "provenance": unit.get("provenance"), "authority": unit.get("authority"),
            "meaning": unit.get("meaning"), "priority": unit.get("priority"),
            "mandatory": bool(unit.get("mandatory") or unit.get("priority") == "P0"),
            "chantier": unit.get("chantier"), "mission": unit.get("mission"),
            "agent_id": unit.get("agent_id"), "version": unit.get("version"),
            "constraints": list(unit.get("constraints", [])), "dependencies": list(unit.get("dependencies", []))}


def deduplicate_units(units: list[dict[str, Any]]) -> dict[str, Any]:
    """Mutualise uniquement le stockage physique; chaque unit? logique et obligation reste intacte."""
    logical = [dict(u) for u in units]
    content_pool: dict[str, dict[str, Any]] = {}
    refs: dict[str, list[str]] = {}
    for u in logical:
        ident = content_identity(u)
        cid = ident["content_id"]
        if cid and u.get("content"):
            content_pool.setdefault(cid, {"content_id": cid, "content_hash": ident["content_hash"], "content": u.get("content", "")})
            refs.setdefault(cid, []).append(u.get("unit_id", ""))
            u["content_id"] = cid
    contradictions = []
    by_source: dict[str, list[dict[str, Any]]] = {}
    for u in logical: by_source.setdefault(u.get("source", ""), []).append(u)
    for src, group in by_source.items():
        hashes={g.get("sha256") for g in group if g.get("sha256")}; versions={g.get("version") for g in group}
        if len(hashes)>1 and len(versions)==1 and src: contradictions.append({"source":src,"unit_ids":[g["unit_id"] for g in group],"reason":"same_version_different_hash"})
        meanings={g.get("meaning") for g in group if g.get("meaning")}
        if len(meanings)>1: contradictions.append({"source":src,"unit_ids":[g["unit_id"] for g in group],"reason":"distinct_declared_meanings_preserved"})
    logical.sort(key=lambda u: (u.get("unit_id", ""), u.get("obligation_id", "")))
    return {"kept": logical, "removed": [], "contradictions": contradictions,
            "content_pool": content_pool, "content_references": refs,
            "logical_count": len(logical), "physical_content_count": len(content_pool)}



def _pack_logical_units(units: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, list[str]]]:
    pool: dict[str, dict[str, Any]] = {}
    refs: dict[str, list[str]] = {}
    packed=[]
    for original in units:
        u=dict(original); content=u.pop("content", "")
        content_hash=u.get("sha256") or (sha256_text(content) if content else "")
        if content:
            cid="CNT-" + content_hash[:24]
            if sha256_text(content)!=content_hash:
                raise ValueError(f"Content/hash mismatch for {u.get('unit_id')}")
            pool.setdefault(cid,{"content_id":cid,"content_hash":content_hash,"content":content})
            refs.setdefault(cid,[]).append(u.get("unit_id",""))
            u["content_id"]=cid
        packed.append(u)
    return packed,pool,{k:sorted(v) for k,v in refs.items()}


def reconstruct_logical_units(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    pool=bundle.get("content_pool",{}); refs=bundle.get("content_references",{})
    units=[]; expected_refs:dict[str,list[str]]={}
    for raw in bundle.get("units",[]):
        u=dict(raw); cid=u.get("content_id")
        if cid:
            item=pool.get(cid)
            if not isinstance(item,dict): raise ValueError(f"Missing physical content {cid}")
            content=item.get("content","")
            if sha256_text(content)!=item.get("content_hash") or item.get("content_hash")!=u.get("sha256"):
                raise ValueError(f"Physical content hash mismatch {cid}")
            expected_refs.setdefault(cid,[]).append(u.get("unit_id",""))
            u["content"]=content
        units.append(u)
    normalized={k:sorted(v) for k,v in refs.items()}
    if normalized!={k:sorted(v) for k,v in expected_refs.items()} or set(pool)!=set(expected_refs):
        raise ValueError("content references do not reconstruct exactly the logical units")
    return units

def compute_delta(base_bundle: dict[str, Any] | None, current_units: list[dict[str, Any]]) -> dict[str, Any]:
    if not base_bundle or "bundle_id" not in base_bundle or "manifest" not in base_bundle:
        return {"status": "REBUILD_REQUIRED", "reason": "missing_or_corrupted_base", "units": current_units}

    base_map = {u["unit_id"]: u for u in base_bundle.get("units", [])}
    curr_map = {u["unit_id"]: u for u in current_units}
    changes: list[dict[str, Any]] = []

    for uid, cu in curr_map.items():
        if uid not in base_map:
            changes.append({"unit_id": uid, "state": "ADDED", "unit": cu})
        else:
            bu = base_map[uid]
            if cu.get("invalidated"):
                changes.append({"unit_id": uid, "state": "INVALIDATED", "unit": cu})
            elif cu.get("sha256") != bu.get("sha256") or cu.get("version") != bu.get("version") or cu.get("mandatory") != bu.get("mandatory"):
                changes.append({"unit_id": uid, "state": "UPDATED", "unit": cu})
            else:
                changes.append({"unit_id": uid, "state": "UNCHANGED"})

    for uid in base_map:
        if uid not in curr_map:
            changes.append({"unit_id": uid, "state": "REMOVED_FROM_CONTEXT", "physical_delete": False})

    return {
        "status": "DELTA_READY",
        "base_bundle_id": base_bundle["bundle_id"],
        "base_sha256": base_bundle["manifest"]["bundle_sha256"],
        "changes": changes,
    }


def _finalize_bundle_payload(core_payload: dict[str, Any], version: str = "2.0") -> dict[str, Any]:
    canonical = json.dumps(core_payload, sort_keys=True, ensure_ascii=False)
    bundle_sha = sha256_text(canonical)
    bid = "BND-" + bundle_sha[:12]
    return {
        "bundle_id": bid,
        "version": version,
        "engine_version": ENGINE_VERSION,
        "created_at": now_iso(),
        **core_payload,
        "manifest": {"bundle_sha256": bundle_sha, "unit_count": len(core_payload.get("units", []))},
    }


def apply_delta(base_bundle: dict[str, Any], delta: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(base_bundle, dict) or "bundle_id" not in base_bundle or "manifest" not in base_bundle:
        raise ValueError("Base invalide pour l'application du delta")
    if not isinstance(delta, dict) or "changes" not in delta:
        raise ValueError("Delta invalide: champ changes manquant")
    if delta.get("base_bundle_id") != base_bundle.get("bundle_id") or delta.get("base_sha256") != base_bundle.get("manifest", {}).get("bundle_sha256"):
        raise ValueError("Base incompatible pour l'application du delta")

    units_by_id = {u["unit_id"]: dict(u) for u in reconstruct_logical_units(base_bundle)}
    for ch in delta.get("changes", []):
        if not isinstance(ch, dict) or "state" not in ch or "unit_id" not in ch:
            raise ValueError("Entrée de delta invalide")
        st = ch["state"]
        uid = ch["unit_id"]
        if st not in VALID_DELTA_STATES:
            raise ValueError(f"État delta inconnu: {st}")
        if st in {"ADDED", "UPDATED"}:
            unit = ch.get("unit")
            if not isinstance(unit, dict) or "unit_id" not in unit or "type" not in unit:
                raise ValueError(f"Unité invalide pour l'état {st}: {uid}")
            units_by_id[uid] = dict(unit)
        elif st in {"REMOVED_FROM_CONTEXT", "INVALIDATED"}:
            units_by_id.pop(uid, None)

    rebuilt_units = sorted(units_by_id.values(), key=lambda u: (PRIORITY_RANK.get(u.get("priority", "P4"), 4), u["unit_id"]))
    packed_units, content_pool, content_references = _pack_logical_units(rebuilt_units)
    core_payload = {
        "schema": base_bundle.get("schema", "lot08/context_bundle/2"),
        "chantier": base_bundle["chantier"],
        "mission": base_bundle.get("mission", "LOT08"),
        "task": base_bundle["task"],
        "target_model": base_bundle["target_model"],
        "units": packed_units,
        "content_pool": content_pool,
        "content_references": content_references,
        "expected_mandatory": [
            {"unit_id": u["unit_id"], "sha256": u.get("sha256", "")}
            for u in rebuilt_units
            if u.get("mandatory") or u.get("priority") == "P0"
        ],
        "exclusions": base_bundle.get("exclusions", []),
        "contradictions": base_bundle.get("contradictions", []),
        "budget": base_bundle.get("budget", {}),
        "delivery_state": base_bundle.get("delivery_state", "PREPARED"),
    }
    rebuilt = _finalize_bundle_payload(core_payload, version=base_bundle.get("version", "2.0"))
    rebuilt["base_applied"] = base_bundle["bundle_id"]
    return rebuilt


def register_terminal_output(
    store_path: pathlib.Path,
    *,
    command: str,
    returncode: int,
    stdout: str,
    stderr: str = "",
    duration_ms: int = 0,
    structured_result: Any = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    raw_combined = f"CMD: {command}\nRC: {returncode}\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}"
    tid = "TERM-" + sha256_text(raw_combined + now_iso())[:12]
    orig_size = len(raw_combined.encode("utf-8"))

    errors = [ln for ln in (stderr.splitlines() + stdout.splitlines()) if any(k in ln.lower() for k in ("error", "fail", "exception", "traceback"))]
    if returncode != 0:
        for ln in stderr.splitlines():
            if ln.strip() and ln not in errors:
                errors.append(ln)
        if not errors:
            errors.append(f"nonzero_exit_code:{returncode}")

    warnings = [ln for ln in (stderr.splitlines() + stdout.splitlines()) if any(k in ln.lower() for k in ("warning", "critical", "attention", "deprecated"))]
    head = stdout.splitlines()[:5]
    compact_lines = [f"cmd={command}", f"returncode={returncode}", f"status={'OK' if returncode == 0 else 'FAILED'}"]
    if errors:
        compact_lines.append("errors=" + " | ".join(errors[:10]))
    if warnings:
        compact_lines.append("warnings=" + " | ".join(warnings[:10]))
    if head:
        compact_lines.append("head=" + " | ".join(head))
    compact_text = "\n".join(compact_lines)

    entry = {
        "terminal_id": tid,
        "command": command,
        "returncode": returncode,
        "status": "SUCCESS" if returncode == 0 else "FAILURE",
        "duration_ms": duration_ms,
        "raw_stdout": stdout,
        "raw_stderr": stderr,
        "structured_result": structured_result,
        "compact_output": compact_text,
        "errors_preserved": errors,
        "warnings_preserved": warnings,
        "original_size_bytes": orig_size,
        "compact_size_bytes": len(compact_text.encode("utf-8")),
        "sha256": sha256_text(raw_combined),
        "reduction_rules": ["preserve_returncode", "preserve_errors", "preserve_critical_warnings", "keep_raw_ref"],
        "date": now_iso(),
    }

    def _mutate(s: dict[str, Any]) -> dict[str, Any]:
        s["terminal_outputs"][tid] = entry
        _append_journal(s, "terminal-register", {"terminal_id": tid, "returncode": returncode})
        return entry

    _, res = mutate_store(store_path, _mutate, dry_run=dry_run)
    return res


def check_read_reuse(store_path: pathlib.Path, file_path: pathlib.Path, requested_range: str, task: str) -> dict[str, Any]:
    s = load_store(store_path)
    p = pathlib.Path(file_path)
    if not p.exists():
        return {"reusable": False, "reason": "source_unavailable"}
    cur_hash = sha256_file(p)
    resolved = str(p.resolve())
    matches = [r for r in reversed(s.get("read_history", [])) if r.get("source") == resolved]
    for r in matches:
        if r.get("sha256") != cur_hash:
            return {"reusable": False, "reason": "source_modified_sha256_mismatch", "previous_read_id": r["read_id"]}
        if r.get("range") in {"FULL", requested_range}:
            return {"reusable": True, "reason": "unchanged_and_sufficient_range", "read_id": r["read_id"], "state": r.get("state", "READ")}
    return {"reusable": False, "reason": "no_matching_prior_read"}


def estimate_budget(
    *,
    model: str,
    verified_max_capacity: int | str = "UNKNOWN",
    declared_capacity: int | str = "UNKNOWN",
    observed_context: int | str = "UNKNOWN",
    context_reserve_pct: float = 15.0,
    mandatory_bytes: int = 0,
    optional_bytes: int = 0,
    measured_tokens: int | str = "UNKNOWN",
) -> dict[str, Any]:
    return {
        "model": model,
        "verified_max_capacity": verified_max_capacity,
        "declared_capacity": declared_capacity,
        "observed_context": observed_context,
        "measured_tokens": measured_tokens,
        "unit": "bytes" if verified_max_capacity == "UNKNOWN" else "tokens_declared",
        "context_reserve_pct": context_reserve_pct,
        "credit_reserve_pct_distinct": 8.0,
        "mandatory_bytes": mandatory_bytes,
        "optional_bytes": optional_bytes,
        "quota_is_distinct_from_context": True,
        "auto_bytes_to_exact_tokens": False,
        "uncertainty": "capacity_unknown" if verified_max_capacity == "UNKNOWN" else "bounded",
    }


def build_bundle(
    store_path: pathlib.Path,
    *,
    chantier: str,
    mission: str,
    task: str,
    target_model: str,
    budget_bytes: int,
    deduplicate: bool = True,
    dry_run: bool = False,
    perimeter: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sel = classify_and_select(store_path, chantier=chantier, budget_bytes=budget_bytes, perimeter=perimeter)
    if deduplicate:
        dedup = deduplicate_units(sel["selected"])
        units = dedup["kept"]
        removed = dedup["removed"]
        contradictions = dedup["contradictions"]
    else:
        units = sel["selected"]
        removed = []
        contradictions = []

    expected_mandatory = [
        {"unit_id": u["unit_id"], "sha256": u.get("sha256", "")}
        for u in units
        if u.get("mandatory") or u.get("priority") == "P0"
    ]
    packed_units, content_pool, content_references = _pack_logical_units(units)
    core_payload = {
        "schema": "lot08/context_bundle/2",
        "chantier": chantier,
        "mission": mission,
        "task": task,
        "target_model": target_model,
        "units": packed_units,
        "content_pool": content_pool,
        "content_references": content_references,
        "expected_mandatory": expected_mandatory,
        "exclusions": sel["excluded"] + removed,
        "contradictions": contradictions,
        "budget": {
            "budget_bytes": budget_bytes,
            "used_bytes": sel.get("used_bytes", 0),
            "p0_bytes": sel.get("p0_bytes", 0),
            "status": sel["status"],
        },
        "delivery_state": "PREPARED",
    }
    bundle = _finalize_bundle_payload(core_payload, version="2.0")

    def _mutate(s: dict[str, Any]) -> dict[str, Any]:
        s["bundles"][bundle["bundle_id"]] = bundle
        _append_journal(s, "bundle-build", {"bundle_id": bundle["bundle_id"], "unit_count": len(units), "deduplicated": deduplicate})
        return bundle

    _, res = mutate_store(store_path, _mutate, dry_run=dry_run)
    return res


def verify_bundle(
    bundle: dict[str, Any],
    budget_bytes: int | None = None,
    expected_mandatory: list[dict[str, str]] | None = None,
    strict_chantier: bool = True,
) -> dict[str, Any]:
    required_keys = {"bundle_id", "schema", "chantier", "task", "target_model", "units", "manifest"}
    if not isinstance(bundle, dict) or not required_keys.issubset(bundle.keys()):
        return {"status": "CORRUPTED", "valid": False, "reason": "missing_required_bundle_fields"}

    payload_keys = [
        "schema", "chantier", "mission", "task", "target_model",
        "units", "content_pool", "content_references", "expected_mandatory", "exclusions", "contradictions", "budget", "delivery_state",
    ]
    core_payload = {k: bundle[k] for k in payload_keys if k in bundle}
    expected_sha = sha256_text(json.dumps(core_payload, sort_keys=True, ensure_ascii=False))
    if bundle.get("manifest", {}).get("bundle_sha256") != expected_sha:
        return {"status": "CORRUPTED", "valid": False, "reason": "bundle_sha256_mismatch"}

    if bundle.get("bundle_id") != "BND-" + expected_sha[:12]:
        return {"status": "CORRUPTED", "valid": False, "reason": "bundle_id_mismatch"}

    units = bundle.get("units", [])
    if bundle.get("manifest", {}).get("unit_count") != len(units):
        return {"status": "CORRUPTED", "valid": False, "reason": "unit_count_mismatch"}

    if not any(u.get("type") == "INSTRUCTION" for u in units):
        return {"status": "INCOMPLETE", "valid": False, "reason": "missing_mandatory_instruction"}
    if "content_pool" in bundle or "content_references" in bundle:
        try:
            reconstructed=reconstruct_logical_units(bundle)
            if len(reconstructed)!=len(units): raise ValueError("logical_count_mismatch")
        except (ValueError,TypeError,AttributeError) as exc:
            return {"status":"CORRUPTED","valid":False,"reason":f"content_pool_invalid:{exc}"}

    bundle_chantier = bundle.get("chantier")
    unit_by_id = {u.get("unit_id"): u for u in units}

    required_mand = list(expected_mandatory or [])
    for em in bundle.get("expected_mandatory", []):
        if em not in required_mand:
            required_mand.append(em)

    for em in required_mand:
        uid = em.get("unit_id")
        if uid not in unit_by_id:
            return {"status": "INCOMPLETE", "valid": False, "reason": f"missing_expected_mandatory:{uid}"}
        if em.get("sha256") and unit_by_id[uid].get("sha256") != em["sha256"]:
            return {"status": "CORRUPTED", "valid": False, "reason": f"mandatory_hash_mismatch:{uid}"}

    for u in units:
        if strict_chantier:
            uch = u.get("chantier")
            is_shared_ref = u.get("inclusion_reason") == "shared_or_consulted_reference_only" and u.get("fidelity") == "REFERENCE"
            if uch in ISOLATED_CHANTIERS and uch != bundle_chantier:
                return {"status": "CONFLICT", "valid": False, "reason": f"isolated_chantier_injection:{u['unit_id']}:{uch}"}
            if uch != bundle_chantier and not is_shared_ref:
                return {"status": "CONFLICT", "valid": False, "reason": f"foreign_chantier_unit:{u['unit_id']}:{uch}"}

        if u.get("mandatory") and u.get("availability") == "UNAVAILABLE":
            return {"status": "UNAVAILABLE", "valid": False, "reason": f"mandatory_unit_unavailable:{u['unit_id']}"}
        if u.get("mandatory") and u.get("fidelity") == "UNKNOWN":
            return {"status": "INCOMPLETE", "valid": False, "reason": f"mandatory_unknown_fidelity:{u['unit_id']}"}
        if u.get("freshness") == "STALE" or u.get("invalidated"):
            return {"status": "STALE", "valid": False, "reason": f"stale_unit:{u['unit_id']}"}

    if bundle.get("contradictions"):
        return {"status": "CONFLICT", "valid": False, "reason": "contradictions_present"}

    limit = budget_bytes if budget_bytes is not None else bundle.get("budget", {}).get("budget_bytes")
    used = bundle.get("budget", {}).get("used_bytes", 0)
    if limit is not None and used > limit:
        return {"status": "OVER_BUDGET", "valid": False, "reason": f"used={used} > limit={limit}"}

    return {"status": "VALID", "valid": True, "bundle_id": bundle["bundle_id"]}


def bundle_to_markdown(bundle: dict[str, Any]) -> str:
    lines = [
        f"# Paquet de contexte {bundle['bundle_id']}",
        f"- **Chantier** : {bundle['chantier']}",
        f"- **Mission** : {bundle.get('mission', 'N/A')}",
        f"- **Tâche** : {bundle['task']}",
        f"- **Modèle cible** : {bundle['target_model']}",
        f"- **SHA-256** : `{bundle['manifest']['bundle_sha256']}`",
        "",
        "## Unités sélectionnées",
    ]
    for u in reconstruct_logical_units(bundle):
        lines.append(f"### [{u['priority']}] {u['type']} — `{u['unit_id']}` ({u['fidelity']})")
        lines.append(f"- Source : `{u['source']}` ({u['range']})")
        if u.get("content"):
            lines.append("```")
            lines.append(u["content"])
            lines.append("```")
    return "\n".join(lines) + "\n"


def detect_contradictions(store_path: pathlib.Path) -> list[dict[str, Any]]:
    s = load_store(store_path)
    anomalies: list[dict[str, Any]] = []
    units = list(s["units"].values())
    rejected_decisions = {u.get("content") for u in units if u.get("type") == "DECISION" and u.get("decision_status") == "REJECTED"}
    for u in units:
        if u.get("type") == "DECISION" and u.get("decision_status") == "ACCEPTED" and u.get("content") in rejected_decisions:
            anomalies.append({"type": "REINTRODUCED_REJECTED_DECISION", "unit_id": u["unit_id"]})
        if u.get("freshness") == "STALE" or u.get("invalidated"):
            anomalies.append({"type": "STALE_SOURCE_VERSION", "unit_id": u["unit_id"]})
        if u.get("availability") == "UNAVAILABLE":
            anomalies.append({"type": "INACCESSIBLE_REFERENCE", "unit_id": u["unit_id"]})
    return anomalies


def plan_session_renewal(chantier: str, bundle_id: str | None = None) -> dict[str, Any]:
    return {
        "chantier": chantier,
        "bundle_id": bundle_id,
        "auto_clear_executed": False,
        "conversations_deleted": False,
        "steps": [
            "1. Vérifier l'état réel du chantier (LOT 05 / Git LOT 03).",
            "2. Enregistrer les opérations importantes (LOT 06).",
            "3. Vérifier les décisions et contraintes actives.",
            "4. Produire un checkpoint versionné LOT 06.",
            "5. Construire le paquet de contexte C3 LOT 08.",
            "6. Vérifier son intégrité (bundle-verify).",
            "7. Préparer une nouvelle session manuelle si nécessaire.",
            "8. Reprendre uniquement dans le périmètre autorisé.",
        ],
    }


def compute_metrics(store_path: pathlib.Path) -> dict[str, Any]:
    s = load_store(store_path)
    units = list(s["units"].values())
    terms = list(s["terminal_outputs"].values())
    orig_term = sum(t.get("original_size_bytes", 0) for t in terms)
    comp_term = sum(t.get("compact_size_bytes", 0) for t in terms)
    return {
        "schema": "lot08/metrics/2",
        "engine_version": ENGINE_VERSION,
        "units_total": len(units),
        "sources_indexed": len(s.get("index", {})),
        "sources_invalidated": sum(1 for u in units if u.get("invalidated")),
        "reads_recorded": len(s.get("read_history", [])),
        "terminal_outputs": len(terms),
        "terminal_original_bytes": orig_term,
        "terminal_compact_bytes": comp_term,
        "terminal_reduction_bytes": orig_term - comp_term,
        "bundles_built": len(s.get("bundles", {})),
        "journal_entries": len(s.get("journal", [])),
    }
