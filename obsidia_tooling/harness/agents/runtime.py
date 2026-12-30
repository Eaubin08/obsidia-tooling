"""Runtime commun local-first LOT09 : agents, capacités, bus de missions, délégations, routage et reprise."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import time
import uuid
from typing import Any

from .contracts import (
    CAPABILITY_STATES,
    LIFECYCLE_STATES,
    validate_agent_definition,
    validate_capability_contract,
    validate_exchange_payload,
    validate_mission_contract,
)
from .storage import NoWrite, canonical_hash, load_store, machine_id, mutate_store


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _log(store: dict[str, Any], event: str, details: dict[str, Any]) -> None:
    store.setdefault("journal", []).append({"ts": now_iso(), "event": event, "details": details})


def agent_register(store_path: pathlib.Path, definition: dict[str, Any]) -> dict[str, Any]:
    ok, errs = validate_agent_definition(definition)
    if not ok:
        return {"ok": False, "errors": errs}
    aid = definition["identite"]["agent_id"]
    rec = {"definition": definition, "sha256": canonical_hash(definition), "registered_at": now_iso(), "validated": True}

    def mut(st: dict[str, Any]) -> dict[str, Any]:
        st.setdefault("agents", {})[aid] = rec
        _log(st, "agent_register", {"agent_id": aid, "sha256": rec["sha256"]})
        return {"ok": True, "agent_id": aid, "sha256": rec["sha256"]}

    _, res = mutate_store(store_path, mut)
    return res


def agent_list(store_path: pathlib.Path) -> dict[str, Any]:
    st = load_store(store_path)
    items = [
        {"agent_id": k, "famille": v["definition"]["identite"]["famille"], "version": v["definition"]["identite"]["version"], "sha256": v["sha256"]}
        for k, v in sorted(st.get("agents", {}).items())
    ]
    return {"ok": True, "count": len(items), "agents": items}


def agent_inspect(store_path: pathlib.Path, agent_id: str) -> dict[str, Any]:
    st = load_store(store_path)
    rec = st.get("agents", {}).get(agent_id)
    if not rec:
        return {"ok": False, "error": "agent_not_found", "agent_id": agent_id}
    return {"ok": True, "agent_id": agent_id, **rec}


def agent_validate(definition: dict[str, Any]) -> dict[str, Any]:
    ok, errs = validate_agent_definition(definition)
    return {"ok": ok, "errors": errs}


def capability_register(store_path: pathlib.Path, cap: dict[str, Any]) -> dict[str, Any]:
    ok, errs = validate_capability_contract(cap)
    if not ok:
        return {"ok": False, "errors": errs}
    cid = cap["capability_id"]

    def mut(st: dict[str, Any]) -> dict[str, Any]:
        st.setdefault("capabilities", {})[cid] = cap
        _log(st, "capability_register", {"capability_id": cid, "state": cap["etat_disponibilite"]})
        return {"ok": True, "capability_id": cid, "etat_disponibilite": cap["etat_disponibilite"]}

    _, res = mutate_store(store_path, mut)
    return res


def capability_list(store_path: pathlib.Path) -> dict[str, Any]:
    st = load_store(store_path)
    caps = list(st.get("capabilities", {}).values())
    return {"ok": True, "count": len(caps), "capabilities": caps}


def capability_inspect(store_path: pathlib.Path, capability_id: str) -> dict[str, Any]:
    st = load_store(store_path)
    cap = st.get("capabilities", {}).get(capability_id)
    if not cap:
        return {"ok": False, "error": "capability_not_found", "capability_id": capability_id}
    return {"ok": True, "capability": cap}


def capability_resolve(store_path: pathlib.Path, agent_id: str) -> dict[str, Any]:
    st = load_store(store_path)
    ag = st.get("agents", {}).get(agent_id)
    if not ag:
        return {"ok": False, "error": "agent_not_found", "agent_id": agent_id}
    req_caps = ag["definition"]["capacites"].get("capacites_autorisees", [])
    reg = st.get("capabilities", {})
    resolved, missing, unavail = [], [], []
    for cid in req_caps:
        c = reg.get(cid)
        if not c:
            missing.append(cid)
        elif c["etat_disponibilite"] in {"EXECUTABLE", "QUALIFIED"}:
            resolved.append(c)
        else:
            unavail.append({"capability_id": cid, "etat": c["etat_disponibilite"]})
    return {"ok": len(missing) == 0 and len(unavail) == 0, "agent_id": agent_id, "resolved": resolved, "missing": missing, "unavailable": unavail}


def mission_create(store_path: pathlib.Path, mission: dict[str, Any]) -> dict[str, Any]:
    m = dict(mission)
    m.setdefault("machine_id", machine_id())
    m.setdefault("etat", "DECLARED")
    ok, errs = validate_mission_contract(m)
    if not ok:
        return {"ok": False, "errors": errs}
    mid = m["mission_id"]

    def mut(st: dict[str, Any]) -> dict[str, Any]:
        if mid in st.get("missions", {}):
            return NoWrite({"ok": False, "error": "mission_already_exists", "mission_id": mid})
        m["history"] = [{"ts": now_iso(), "from": None, "to": m["etat"], "reason": "created"}]
        m["operations_done"] = []
        m["owner_worker"] = None
        st.setdefault("missions", {})[mid] = m
        _log(st, "mission_create", {"mission_id": mid, "agent_id": m["agent_id"]})
        return {"ok": True, "mission_id": mid, "etat": m["etat"]}

    _, res = mutate_store(store_path, mut)
    return res


def mission_inspect(store_path: pathlib.Path, mission_id: str) -> dict[str, Any]:
    st = load_store(store_path)
    m = st.get("missions", {}).get(mission_id)
    if not m:
        return {"ok": False, "error": "mission_not_found", "mission_id": mission_id}
    return {"ok": True, "mission": m}


def _transition(st: dict[str, Any], m: dict[str, Any], new_state: str, reason: str) -> None:
    if new_state not in LIFECYCLE_STATES:
        raise ValueError(f"État invalide: {new_state}")
    old = m.get("etat")
    m["etat"] = new_state
    m.setdefault("history", []).append({"ts": now_iso(), "from": old, "to": new_state, "reason": reason})
    _log(st, "mission_transition", {"mission_id": m["mission_id"], "from": old, "to": new_state, "reason": reason})


def mission_validate(store_path: pathlib.Path, mission_id: str) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        ag = st.get("agents", {}).get(m["agent_id"])
        if not ag:
            _transition(st, m, "BLOCKED", "agent_not_registered")
            return {"ok": False, "error": "agent_not_registered", "etat": m["etat"]}
        # Check capability permissions: mission cannot exceed agent's authorized capabilities
        ag_caps = set(ag["definition"]["capacites"].get("capacites_autorisees", []))
        req_caps = set(m.get("capacites_autorisees", []))
        if not req_caps.issubset(ag_caps):
            _transition(st, m, "HOLD", "capability_exceeds_agent_definition")
            return {"ok": False, "error": "capability_exceeds_agent_definition", "unauthorized": sorted(req_caps - ag_caps)}
        # Check every requested capability is EXECUTABLE or QUALIFIED
        reg = st.get("capabilities", {})
        for cid in req_caps:
            cap = reg.get(cid)
            if not cap or cap["etat_disponibilite"] not in {"EXECUTABLE", "QUALIFIED"}:
                _transition(st, m, "BLOCKED", f"capability_not_executable:{cid}")
                return {"ok": False, "error": f"capability_not_executable:{cid}"}
        _transition(st, m, "VALIDATED", "contract_and_capabilities_verified")
        _transition(st, m, "READY", "ready_for_routing_or_queue")
        return {"ok": True, "mission_id": mission_id, "etat": m["etat"]}

    _, res = mutate_store(store_path, mut)
    return res


def mission_route(store_path: pathlib.Path, mission_id: str) -> dict[str, Any]:
    """Routage local-first : 1. déterministe, 2. Obsidia/Obsidure, 3. modèle local, 4. cloud autorisé, 5. HOLD."""
    st = load_store(store_path)
    m = st.get("missions", {}).get(mission_id)
    if not m:
        return {"ok": False, "error": "mission_not_found"}
    ag = st.get("agents", {}).get(m["agent_id"])
    if not ag:
        return {"ok": False, "error": "agent_not_found"}
    fam = ag["definition"]["identite"]["famille"]
    if fam == "A0":
        route = {"tier": "1_DETERMINISTIC", "family": "A0", "llm_used": False, "action": "EXECUTE_LOCAL_DETERMINISTIC"}
    else:
        route = {"tier": "5_HANDOFF_OR_HOLD", "family": fam, "llm_used": False, "action": "HOLD_EXTERNAL_EXECUTION_NOT_ENABLED"}
    return {"ok": True, "mission_id": mission_id, "route": route}


def mission_queue(store_path: pathlib.Path, mission_id: str) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        if m["etat"] not in {"READY", "PAUSED", "INTERRUPTED"}:
            return NoWrite({"ok": False, "error": f"cannot_queue_from:{m['etat']}"})
        _transition(st, m, "QUEUED", "queued_on_local_bus")
        return {"ok": True, "mission_id": mission_id, "etat": m["etat"]}

    _, res = mutate_store(store_path, mut)
    return res


def mission_reserve(store_path: pathlib.Path, mission_id: str, worker_id: str) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        if m.get("owner_worker") and m["owner_worker"] != worker_id and m["etat"] in {"RESERVED", "RUNNING"}:
            return NoWrite({"ok": False, "error": "mission_already_reserved", "owner_worker": m["owner_worker"]})
        if m["etat"] not in {"QUEUED", "READY", "INTERRUPTED", "PAUSED"}:
            return NoWrite({"ok": False, "error": f"cannot_reserve_from:{m['etat']}"})
        m["owner_worker"] = worker_id
        st.setdefault("workers", {})[worker_id] = {"worker_id": worker_id, "pid": os.getpid(), "machine_id": machine_id(), "mission_id": mission_id, "last_heartbeat": now_iso(), "status": "RESERVED"}
        _transition(st, m, "RESERVED", f"reserved_by:{worker_id}")
        return {"ok": True, "mission_id": mission_id, "worker_id": worker_id, "etat": m["etat"]}

    _, res = mutate_store(store_path, mut)
    return res


def mission_start(store_path: pathlib.Path, mission_id: str, worker_id: str) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        if m.get("owner_worker") not in {None, worker_id}:
            return NoWrite({"ok": False, "error": "owned_by_other_worker", "owner_worker": m.get("owner_worker")})
        m["owner_worker"] = worker_id
        st.setdefault("workers", {})[worker_id] = {"worker_id": worker_id, "pid": os.getpid(), "machine_id": machine_id(), "mission_id": mission_id, "last_heartbeat": now_iso(), "status": "RUNNING"}
        _transition(st, m, "RUNNING", f"started_by:{worker_id}")
        return {"ok": True, "mission_id": mission_id, "etat": m["etat"]}

    _, res = mutate_store(store_path, mut)
    return res


def mission_heartbeat(store_path: pathlib.Path, mission_id: str, worker_id: str, progress: str = "alive") -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        if m.get("owner_worker") != worker_id:
            return NoWrite({"ok": False, "error": "worker_mismatch"})
        w = st.setdefault("workers", {}).setdefault(worker_id, {"worker_id": worker_id})
        w["last_heartbeat"] = now_iso()
        w["progress"] = progress
        m["last_heartbeat"] = w["last_heartbeat"]
        return {"ok": True, "mission_id": mission_id, "worker_id": worker_id, "ts": w["last_heartbeat"]}

    _, res = mutate_store(store_path, mut)
    return res


def mission_pause(store_path: pathlib.Path, mission_id: str, reason: str = "user_pause") -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        _transition(st, m, "PAUSED", reason)
        return {"ok": True, "mission_id": mission_id, "etat": m["etat"]}

    _, res = mutate_store(store_path, mut)
    return res


def mission_resume(store_path: pathlib.Path, mission_id: str, worker_id: str) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        if m["etat"] not in {"PAUSED", "INTERRUPTED", "RESERVED"}:
            return NoWrite({"ok": False, "error": f"cannot_resume_from:{m['etat']}"})
        m["owner_worker"] = worker_id
        _transition(st, m, "RUNNING", f"resumed_by:{worker_id}")
        return {"ok": True, "mission_id": mission_id, "etat": m["etat"], "operations_done": m.get("operations_done", [])}

    _, res = mutate_store(store_path, mut)
    return res


def mission_cancel(store_path: pathlib.Path, mission_id: str, reason: str = "cancelled") -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        _transition(st, m, "HOLD", reason)
        return {"ok": True, "mission_id": mission_id, "etat": m["etat"]}

    _, res = mutate_store(store_path, mut)
    return res


def mission_status(store_path: pathlib.Path, mission_id: str) -> dict[str, Any]:
    st = load_store(store_path)
    m = st.get("missions", {}).get(mission_id)
    if not m:
        return {"ok": False, "error": "mission_not_found"}
    return {"ok": True, "mission_id": mission_id, "etat": m["etat"], "owner_worker": m.get("owner_worker"), "operations_done": m.get("operations_done", [])}


from .mission_execution import mission_execute

def mission_result(store_path: pathlib.Path, mission_id: str) -> dict[str, Any]:
    st = load_store(store_path)
    m = st.get("missions", {}).get(mission_id)
    if not m:
        return {"ok": False, "error": "mission_not_found"}
    return {"ok": True, "mission_id": mission_id, "etat": m["etat"], "result": m.get("result"), "proof_sha256": m.get("proof_sha256")}


from .mission_execution import mission_verify

def mission_receipt(store_path: pathlib.Path, mission_id: str) -> dict[str, Any]:
    st = load_store(store_path)
    m = st.get("missions", {}).get(mission_id)
    if not m:
        return {"ok": False, "error": "mission_not_found"}
    rid = m.get("receipt_id")
    if not rid or rid not in st.get("receipts", {}):
        return {"ok": False, "error": "receipt_not_found"}
    return {"ok": True, "receipt": st["receipts"][rid]}


def delegate_create(
    store_path: pathlib.Path,
    *,
    delegation_id: str,
    parent_mission_id: str,
    target_agent_id: str,
    objectif: str,
    criteres_acceptation: list[str],
    capacites_demandees: list[str],
    max_depth: int = 3,
) -> dict[str, Any]:
    if not objectif or not criteres_acceptation:
        return {"ok": False, "error": "objective_and_acceptance_criteria_required"}

    def mut(st: dict[str, Any]) -> dict[str, Any]:
        pm = st.get("missions", {}).get(parent_mission_id)
        if not pm:
            return NoWrite({"ok": False, "error": "parent_mission_not_found"})
        # Guard 1: No implicit perimeter expansion
        parent_caps = set(pm.get("capacites_autorisees", []))
        if not set(capacites_demandees).issubset(parent_caps):
            return NoWrite({"ok": False, "error": "implicit_perimeter_expansion_forbidden", "unauthorized": sorted(set(capacites_demandees) - parent_caps)})
        # Guard 2: Depth & Cycle detection
        depth = int(pm.get("delegation_depth", 0)) + 1
        if depth > max_depth:
            return NoWrite({"ok": False, "error": "max_delegation_depth_exceeded", "depth": depth})
        chain = list(pm.get("delegation_chain", [pm["agent_id"]]))
        if target_agent_id in chain:
            return NoWrite({"ok": False, "error": "delegation_cycle_detected", "chain": chain + [target_agent_id]})

        del_rec = {
            "delegation_id": delegation_id,
            "parent_mission_id": parent_mission_id,
            "from_agent_id": pm["agent_id"],
            "target_agent_id": target_agent_id,
            "objectif": objectif,
            "criteres_acceptation": criteres_acceptation,
            "capacites_demandees": capacites_demandees,
            "depth": depth,
            "chain": chain + [target_agent_id],
            "state": "REQUESTED",
            "created_at": now_iso(),
        }
        st.setdefault("delegations", {})[delegation_id] = del_rec
        _log(st, "delegate_create", {"delegation_id": delegation_id, "parent": parent_mission_id, "target": target_agent_id})
        return {"ok": True, "delegation": del_rec}

    _, res = mutate_store(store_path, mut)
    return res


def delegate_accept(store_path: pathlib.Path, delegation_id: str) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        d = st.get("delegations", {}).get(delegation_id)
        if not d:
            return NoWrite({"ok": False, "error": "delegation_not_found"})
        d["state"] = "ACCEPTED"
        d["accepted_at"] = now_iso()
        return {"ok": True, "delegation_id": delegation_id, "state": "ACCEPTED"}

    _, res = mutate_store(store_path, mut)
    return res


def delegate_reject(store_path: pathlib.Path, delegation_id: str, reason: str = "rejected") -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        d = st.get("delegations", {}).get(delegation_id)
        if not d:
            return NoWrite({"ok": False, "error": "delegation_not_found"})
        d["state"] = "REJECTED"
        d["reason"] = reason
        return {"ok": True, "delegation_id": delegation_id, "state": "REJECTED", "reason": reason}

    _, res = mutate_store(store_path, mut)
    return res


def delegate_result(store_path: pathlib.Path, delegation_id: str, result_payload: dict[str, Any]) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        d = st.get("delegations", {}).get(delegation_id)
        if not d:
            return NoWrite({"ok": False, "error": "delegation_not_found"})
        if d["state"] != "ACCEPTED":
            return NoWrite({"ok": False, "error": f"delegation_not_accepted:{d['state']}"})
        d["state"] = "RESULT_SUBMITTED"
        d["result"] = result_payload
        d["result_sha256"] = canonical_hash(result_payload)
        return {"ok": True, "delegation_id": delegation_id, "result_sha256": d["result_sha256"]}

    _, res = mutate_store(store_path, mut)
    return res


def delegate_verify(store_path: pathlib.Path, delegation_id: str, verifier_agent_id: str) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        d = st.get("delegations", {}).get(delegation_id)
        if not d:
            return NoWrite({"ok": False, "error": "delegation_not_found"})
        if verifier_agent_id == d["target_agent_id"]:
            return NoWrite({"ok": False, "error": "self_independent_qualification_forbidden"})
        if d.get("state") != "RESULT_SUBMITTED" or not d.get("result_sha256"):
            return NoWrite({"ok": False, "error": "no_submitted_result"})
        actual = canonical_hash(d["result"])
        if actual != d["result_sha256"]:
            return NoWrite({"ok": False, "error": "result_hash_mismatch"})
        d["state"] = "QUALIFIED"
        d["verified_by"] = verifier_agent_id
        return {"ok": True, "delegation_id": delegation_id, "state": "QUALIFIED", "verified_by": verifier_agent_id}

    _, res = mutate_store(store_path, mut)
    return res


def worker_list(store_path: pathlib.Path) -> dict[str, Any]:
    st = load_store(store_path)
    return {"ok": True, "workers": list(st.get("workers", {}).values())}


def worker_status(store_path: pathlib.Path, worker_id: str) -> dict[str, Any]:
    st = load_store(store_path)
    w = st.get("workers", {}).get(worker_id)
    if not w:
        return {"ok": False, "error": "worker_not_found"}
    return {"ok": True, "worker": w}


def checkpoint_create(store_path: pathlib.Path, mission_id: str, next_step: str) -> dict[str, Any]:
    def mut(st: dict[str, Any]) -> dict[str, Any]:
        m = st.get("missions", {}).get(mission_id)
        if not m:
            return NoWrite({"ok": False, "error": "mission_not_found"})
        ckp_id = f"CKP-{mission_id}-{len(st.get('checkpoints', {}))+1}"
        ckp = {
            "checkpoint_id": ckp_id,
            "mission_id": mission_id,
            "etat": m["etat"],
            "operations_done": list(m.get("operations_done", [])),
            "next_step": next_step,
            "created_at": now_iso(),
        }
        ckp["sha256"] = canonical_hash(ckp)
        st.setdefault("checkpoints", {})[ckp_id] = ckp
        m["checkpoint"] = ckp_id
        return {"ok": True, "checkpoint": ckp}

    _, res = mutate_store(store_path, mut)
    return res


def handoff_export(store_path: pathlib.Path, mission_id: str, direction: str, mode: str, out_path: pathlib.Path) -> dict[str, Any]:
    st = load_store(store_path)
    m = st.get("missions", {}).get(mission_id)
    if not m:
        return {"ok": False, "error": "mission_not_found"}
    payload = {
        "schema": "lot09/handoff/1",
        "handoff_id": f"HND-{mission_id}-{uuid.uuid4().hex[:6]}",
        "direction": direction,
        "mode": mode,
        "mission_id": mission_id,
        "agent_id": m["agent_id"],
        "chantier_id": m["chantier_id"],
        "probleme": m["objectif"],
        "contexte_minimal": {"checkpoint": m.get("checkpoint"), "etat": m.get("etat")},
        "operations_deja_realisees": m.get("operations_done", []),
        "preuves": [m.get("proof_sha256")] if m.get("proof_sha256") else [],
        "incertitudes": [],
        "niveau_N0_N4": "N1",
        "resultat_attendu": m["resultat_attendu"],
        "contraintes": m["exclusions"],
    }
    ok, errs = validate_exchange_payload(payload)
    if not ok:
        return {"ok": False, "errors": errs}
    payload["sha256"] = canonical_hash(payload)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"ok": True, "handoff_id": payload["handoff_id"], "file": str(out_path), "sha256": payload["sha256"]}


def handoff_import(store_path: pathlib.Path, file_path: pathlib.Path) -> dict[str, Any]:
    if not file_path.exists():
        return {"ok": False, "error": "file_not_found"}
    payload = json.loads(file_path.read_text(encoding="utf-8"))
    expected = payload.pop("sha256", None)
    actual = canonical_hash(payload)
    if not expected or expected != actual:
        return {"ok": False, "error": "handoff_sha256_mismatch"}
    ok, errs = validate_exchange_payload(payload)
    if not ok:
        return {"ok": False, "errors": errs}
    payload["sha256"] = expected

    def mut(st: dict[str, Any]) -> dict[str, Any]:
        st.setdefault("handoffs", {})[payload["handoff_id"]] = payload
        return {"ok": True, "handoff_id": payload["handoff_id"], "direction": payload["direction"], "mode": payload["mode"]}

    _, res = mutate_store(store_path, mut)
    return res


def registry_verify(store_path: pathlib.Path) -> dict[str, Any]:
    try:
        st = load_store(store_path)
    except Exception as exc:
        return {"ok": False, "error": f"store_corrupted:{exc}"}
    bad_agents = [aid for aid, rec in st.get("agents", {}).items() if canonical_hash(rec["definition"]) != rec.get("sha256")]
    return {
        "ok": len(bad_agents) == 0,
        "agents_count": len(st.get("agents", {})),
        "capabilities_count": len(st.get("capabilities", {})),
        "missions_count": len(st.get("missions", {})),
        "tampered_agents": bad_agents,
    }
