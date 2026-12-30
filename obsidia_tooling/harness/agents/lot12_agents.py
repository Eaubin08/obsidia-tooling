"""Agents déterministes (A0) de contrôle mécanique LOT12 — sans appel LLM."""
from __future__ import annotations

import pathlib
from typing import Any

from ..lot12_scheduler import (
    check_operation_admission,
    invalidate_stabilizations_on_change,
    record_deferred_anomaly,
    register_stabilization,
    transition_phase,
)
from ..lot12_guard import resolve_destination_safe, verify_before_closure
from ..lot12_obligations import evaluate_closure_completeness, register_obligation
from ..storage import load_store, utc_now


def run_lot12_agent(agent_id: str, *, store_path: pathlib.Path, params: dict[str, Any] | None = None) -> dict[str, Any]:
    p = params or {}
    if agent_id == "ag-lot12-phase-controller":
        res = check_operation_admission(
            global_phase=str(p["global_phase"]),
            local_phase=str(p["local_phase"]),
            operation_nature=str(p["operation_nature"]),
            mandate_allowed_natures=p.get("mandate_allowed_natures"),
        )
        return {"ok": res["admitted"], "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot12-obligation-verifier":
        res = register_obligation(store_path, **p)
        return {"ok": res["ok"], "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot12-completeness-controller":
        res = evaluate_closure_completeness(load_store(store_path))
        return {"ok": res["closure_allowed"], "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot12-destination-resolver":
        res = resolve_destination_safe(pathlib.Path(p["destination"]), [pathlib.Path(x) for x in p["allowed_roots"]])
        return {"ok": res["ok"], "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot12-dependency-verifier":
        avail = bool(p.get("dependencies_available", False))
        return {"ok": avail, "agent_id": agent_id, "llm_used": False, "result": {"dependencies_available": avail}}

    if agent_id == "ag-lot12-progression-controller":
        res = transition_phase(
            store_path,
            chantier_id=str(p["chantier_id"]),
            target_phase=str(p["target_phase"]),
            observable_evidence=dict(p.get("observable_evidence") or {}),
            agent_declared_only=bool(p.get("agent_declared_only", False)),
        )
        return {"ok": res["ok"], "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot12-deferred-anomaly-manager":
        res = record_deferred_anomaly(
            store_path,
            chantier_id=str(p["chantier_id"]),
            component_id=str(p["component_id"]),
            phase=str(p["phase"]),
            reason=str(p["reason"]),
        )
        return {"ok": True, "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot12-cumulative-qualifier":
        st = load_store(store_path)
        return {"ok": True, "agent_id": agent_id, "llm_used": False, "result": {"obligations_count": len(st.get("obligations", {})), "checked_at": utc_now()}}

    if agent_id == "ag-lot12-stabilization-tracker":
        if p.get("action") == "invalidate":
            res = invalidate_stabilizations_on_change(store_path, changed_target_id=str(p["target_id"]), new_version=str(p["new_version"]))
            return {"ok": True, "agent_id": agent_id, "llm_used": False, "result": res}
        res = register_stabilization(
            store_path,
            target_id=str(p["target_id"]),
            level=str(p["level"]),
            state=str(p["state"]),
            version=str(p["version"]),
            scope=str(p["scope"]),
            qualification_ref=str(p["qualification_ref"]),
        )
        return {"ok": res["ok"], "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot12-closure-controller":
        res = verify_before_closure(store_path)
        return {"ok": res["closure_allowed"], "agent_id": agent_id, "llm_used": False, "result": res}

    return {"ok": False, "agent_id": agent_id, "llm_used": False, "error": "unknown_agent_id"}
