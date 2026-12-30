"""Agents locaux déterministes (A0) exécutables pour LOT11 — aucun appel LLM."""
from __future__ import annotations

import pathlib
from typing import Any

from ..lot11_resources import (
    bind_process,
    declare_machine,
    detect_interruptions_and_prepare_recovery,
    discover_active_runtimes,
    enqueue_mission,
    estimate_operation_resources,
    observe_processes,
    release_resources,
    reserve_resources,
)
from ..storage import load_store, sha256_bytes, utc_now


def run_agent(agent_id: str, *, store_path: pathlib.Path, params: dict[str, Any] | None = None) -> dict[str, Any]:
    p = params or {}
    if agent_id == "ag-lot11-resource-inventory":
        ws = pathlib.Path(p["workspace_root"]) if p.get("workspace_root") else None
        return {"ok": True, "agent_id": agent_id, "llm_used": False, "result": declare_machine(store_path, ws)}

    if agent_id == "ag-lot11-process-observer":
        return {"ok": True, "agent_id": agent_id, "llm_used": False, "result": observe_processes(limit=int(p.get("limit", 40)))}

    if agent_id == "ag-lot11-runtime-availability":
        ws = pathlib.Path(p["workspace_root"]) if p.get("workspace_root") else None
        return {"ok": True, "agent_id": agent_id, "llm_used": False, "result": discover_active_runtimes(ws)}

    if agent_id == "ag-lot11-capability-detector":
        import obsidia_tooling as ot
        return {
            "ok": True,
            "agent_id": agent_id,
            "llm_used": False,
            "result": {
                "obsidia_tooling_version": ot.__version__,
                "ast_cache_version": ot.AST_CACHE_VERSION,
                "exports": list(ot.__all__),
            },
        }

    if agent_id == "ag-lot11-local-scheduler":
        est = estimate_operation_resources(
            file_count=int(p.get("file_count", 10)),
            total_bytes=int(p.get("total_bytes", 10240)),
            needs_ast=bool(p.get("needs_ast", True)),
        )
        enq = enqueue_mission(
            store_path,
            mission_id=str(p["mission_id"]),
            chantier_id=str(p["chantier_id"]),
            agent_id=str(p.get("target_agent_id", agent_id)),
            priority=int(p.get("priority", 50)),
            dependencies=list(p.get("dependencies", [])),
            ram_mb=est["estimated_ram_mb"],
            max_duration_sec=float(p.get("max_duration_sec", 300.0)),
        )
        return {"ok": True, "agent_id": agent_id, "llm_used": False, "result": {"estimation": est, "enqueued": enq}}

    if agent_id == "ag-lot11-resource-allocator":
        action = p.get("action", "reserve")
        if action == "release":
            res = release_resources(store_path, reservation_id=str(p["reservation_id"]), final_status=str(p.get("final_status", "RELEASED")))
        else:
            res = reserve_resources(
                store_path,
                chantier_id=str(p["chantier_id"]),
                mission_id=str(p["mission_id"]),
                agent_id=str(p.get("target_agent_id", agent_id)),
                cpu_slots=int(p.get("cpu_slots", 1)),
                ram_mb=float(p.get("ram_mb", 128.0)),
                max_concurrent_per_chantier=int(p.get("max_concurrent_per_chantier", 2)),
            )
            if res.get("ok") and p.get("pid"):
                bind_process(
                    store_path,
                    pid=int(p["pid"]),
                    mission_id=str(p["mission_id"]),
                    agent_id=str(p.get("target_agent_id", agent_id)),
                    chantier_id=str(p["chantier_id"]),
                    reservation_id=res["reservation"]["reservation_id"],
                )
        return {"ok": bool(res.get("ok")), "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot11-campaign-monitor":
        st = load_store(store_path)
        return {
            "ok": True,
            "agent_id": agent_id,
            "llm_used": False,
            "result": {
                "machines": len(st.get("machines", {})),
                "queued_missions": len(st.get("mission_queue", {})),
                "active_reservations": sum(1 for r in st.get("reservations", {}).values() if r.get("status") == "RESERVED"),
                "checked_at": utc_now(),
            },
        }

    if agent_id == "ag-lot11-persistence-recovery":
        res = detect_interruptions_and_prepare_recovery(store_path)
        return {"ok": True, "agent_id": agent_id, "llm_used": False, "result": res}

    if agent_id == "ag-lot11-integrity-verifier":
        target = pathlib.Path(p["target_file"]) if p.get("target_file") else store_path
        exists = target.is_file()
        digest = sha256_bytes(target.read_bytes()) if exists else None
        return {"ok": exists, "agent_id": agent_id, "llm_used": False, "result": {"path": str(target), "exists": exists, "sha256": digest}}

    return {"ok": False, "agent_id": agent_id, "llm_used": False, "error": "unknown_agent_id"}
