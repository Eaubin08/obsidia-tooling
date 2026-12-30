"""Garde mécanique LOT12 raccordé à LOT10 (frontière commune) et LOT11 (ressources)."""
from __future__ import annotations

import pathlib
from typing import Any

from .lot12_scheduler import check_operation_admission, record_deferred_anomaly
from .lot12_obligations import evaluate_closure_completeness
from .storage import load_store, mutate_store, utc_now

LOT12_ROOT = pathlib.Path(__file__).resolve().parent.parent
DESKTOP = LOT12_ROOT.parent


def resolve_destination_safe(dest_path: pathlib.Path, allowed_roots: list[pathlib.Path]) -> dict[str, Any]:
    resolved = dest_path.resolve()
    ok = any(resolved == r.resolve() or resolved.is_relative_to(r.resolve()) for r in allowed_roots)
    return {"ok": ok, "resolved": str(resolved), "reason": "destination_within_scope" if ok else "destination_outside_scope"}


def admit_and_guard_operation(
    lot12_store: pathlib.Path,
    *,
    operation_id: str,
    chantier_id: str,
    global_phase: str,
    local_phase: str,
    operation_nature: str,
    mandate_allowed_natures: list[str] | None,
    destination: pathlib.Path,
    allowed_roots: list[pathlib.Path],
    dependencies_available: bool,
    resources_available: bool,
    lot10_gate_allow: bool,
    authorized_adaptation: bool = False,
    is_tooling_improvement: bool = False,
    touches_business_mechanism: bool = False,
    component_id: str = "generic",
) -> dict[str, Any]:
    """Contrôle mécanique complet avant tout effet métier (sans confirmation humaine répétitive)."""
    # 1. Phase, nature & mandat
    adm = check_operation_admission(
        global_phase=global_phase,
        local_phase=local_phase,
        operation_nature=operation_nature,
        mandate_allowed_natures=mandate_allowed_natures,
        authorized_adaptation=authorized_adaptation,
        is_tooling_improvement=is_tooling_improvement,
        touches_business_mechanism=touches_business_mechanism,
    )
    if not adm["admitted"]:
        if adm.get("defer_anomaly"):
            record_deferred_anomaly(
                lot12_store,
                chantier_id=chantier_id,
                component_id=component_id,
                phase=local_phase,
                reason=adm["reason"],
            )
        return {"admitted": False, "decision": "DENY", "reason": adm["reason"], "human_confirmation_required": False}

    # 2. Destination
    dst = resolve_destination_safe(destination, allowed_roots)
    if not dst["ok"]:
        return {"admitted": False, "decision": "DENY", "reason": dst["reason"], "human_confirmation_required": False}

    # 3. Dépendances & ressources
    if not dependencies_available:
        return {"admitted": False, "decision": "HOLD", "reason": "dependency_unavailable", "human_confirmation_required": False}
    if not resources_available:
        return {"admitted": False, "decision": "HOLD", "reason": "resources_unavailable", "human_confirmation_required": False}

    # 4. Frontière commune LOT10
    if not lot10_gate_allow:
        return {"admitted": False, "decision": "DENY", "reason": "lot10_execution_boundary_denied", "human_confirmation_required": False}

    # 5. Anti-rejeu / prévention double lancement atomique
    def _consume(s: dict[str, Any]) -> dict[str, Any]:
        consumed = s.setdefault("consumed_operations", {})
        if operation_id in consumed:
            return {"ok": False, "reason": "operation_replay_rejected"}
        consumed[operation_id] = {"chantier_id": chantier_id, "nature": operation_nature, "at": utc_now()}
        s.setdefault("effect_records", []).append({"operation_id": operation_id, "chantier_id": chantier_id, "at": utc_now()})
        return {"ok": True}

    c_res = mutate_store(lot12_store, _consume)
    if not c_res["ok"]:
        return {"admitted": False, "decision": "DENY", "reason": c_res["reason"], "human_confirmation_required": False}

    return {
        "admitted": True,
        "decision": "ALLOW",
        "reason": "mechanical_guard_admitted",
        "human_confirmation_required": False,
        "lot10_boundary_required": True,
    }


def verify_before_closure(lot12_store: pathlib.Path) -> dict[str, Any]:
    st = load_store(lot12_store)
    comp = evaluate_closure_completeness(st)
    return {
        "closure_allowed": comp["closure_allowed"],
        "blocker_count": comp["blocker_count"],
        "blockers": comp["blockers"],
        "deferred_anomalies_count": len(st.get("deferred_anomalies", [])),
    }
