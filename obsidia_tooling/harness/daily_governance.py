"""Gouvernance quotidienne déterministe (stdlib uniquement) : décide quoi exécuter, dans quel ordre et si un LLM est requis."""
from __future__ import annotations

from typing import Any

PHASE_SEQUENCE = ("P01", "P02", "P03", "P04", "P05", "P06", "P07", "P08", "P09", "P10")

PHASE_CAPABILITY_PLAN: dict[str, dict[str, Any]] = {
    "P01": {"order": 1, "nature": "AUDIT", "capabilities": ["build_runtime_snapshot", "scan_heritage_source"], "proof_required": "snapshot_sha256", "llm_needed": False},
    "P02": {"order": 2, "nature": "REUNIFICATION", "capabilities": ["copy_faithful_batch", "export_portable_bundle"], "proof_required": "faithful_copy_sha256", "llm_needed": False},
    "P03": {"order": 3, "nature": "QUALIFICATION", "capabilities": ["build_patrimonial_graph", "verify_tdd_cycle"], "proof_required": "test_exit_0", "llm_needed": False},
    "P04": {"order": 4, "nature": "RACCORDEMENT", "capabilities": ["dispatch_coordinated_task", "reserve_resources"], "proof_required": "consumer_probe_edges", "llm_needed": False},
    "P05": {"order": 5, "nature": "QUALIFICATION", "capabilities": ["run_prequalification", "verify_behavior_preserved"], "proof_required": "cumulative_suite_pass", "llm_needed": False},
    "P06": {"order": 6, "nature": "AUDIT", "capabilities": ["evaluate_closure_completeness", "build_op05_full_audit"], "proof_required": "completeness_report", "llm_needed": False},
    "P07": {"order": 7, "nature": "REPARATION", "capabilities": ["resolve_deferred_anomaly", "verify_completion_evidence"], "proof_required": "red_green_evidence", "llm_needed": False},
    "P08": {"order": 8, "nature": "STABILISATION", "capabilities": ["register_stabilization", "seal_campaign_directory"], "proof_required": "sealed_manifest_sha256", "llm_needed": False},
    "P09": {"order": 9, "nature": "EDUCATION", "capabilities": ["design_novel_research"], "proof_required": "founder_mandate_and_eval", "llm_needed": True},
    "P10": {"order": 10, "nature": "QUALIFICATION", "capabilities": ["build_freeze_decision_dossier"], "proof_required": "founder_freeze_authority", "llm_needed": False},
}


def compute_daily_execution_plan(
    *,
    chantier_id: str,
    current_phase: str,
    has_unresolved_exception: bool = False,
    requires_founder_decision: bool = False,
    remaining_quota_pct: float | None = None,
) -> dict[str, Any]:
    """Détermine mécaniquement ce qui peut être exécuté, dans quel ordre, sous quelles contraintes et quand un LLM est requis."""
    if current_phase not in PHASE_CAPABILITY_PLAN:
        return {"admitted": False, "reason": f"unknown_phase:{current_phase}", "llm_needed": False}

    spec = PHASE_CAPABILITY_PLAN[current_phase]
    llm_needed = bool(spec["llm_needed"] or has_unresolved_exception)
    llm_reason = (
        "unresolved_exception_beyond_deterministic_A0" if has_unresolved_exception
        else ("generative_or_novel_design_phase" if spec["llm_needed"] else "none_deterministic_A0_sufficient")
    )

    constraints = [
        "KX108_MUTATION=FALSE",
        "BRODY_MUTATION=FALSE",
        "OTHER_RUNS_INTERRUPTED=FALSE",
        "GLOBAL_CONFIG_MUTATION=FALSE",
        "DEPLOYMENT=NONE",
        "RELEASE=HOLD",
    ]
    if current_phase == "P02":
        constraints.append("PREMATURE_REPAIR_BLOCKED_DEFER_ANOMALIES")
    if remaining_quota_pct is None:
        constraints.append("CLOUD_LLM_DENIED_ON_UNKNOWN_TELEMETRY")

    return {
        "schema": "obsidia-tooling/daily-execution-plan/1",
        "admitted": True,
        "chantier_id": chantier_id,
        "current_phase": current_phase,
        "allowed_nature": spec["nature"],
        "execution_order": list(PHASE_SEQUENCE),
        "selected_capabilities": spec["capabilities"],
        "required_proof": spec["proof_required"],
        "constraints": constraints,
        "llm_needed": llm_needed,
        "llm_reason": llm_reason,
        "requires_founder_decision": requires_founder_decision or (current_phase == "P10"),
        "llm_calls": 0,
    }
