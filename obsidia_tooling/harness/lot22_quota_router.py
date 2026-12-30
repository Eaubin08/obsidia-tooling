"""Moteur LOT22 — Allocation dynamique des quotas et modèles (déterministe -> natif -> local -> cloud)."""
from __future__ import annotations

from typing import Any

PRIORITY_LADDER = ("deterministic_a0", "specialized_native", "local_model", "cloud_llm")


def select_execution_tier(
    *,
    deterministic_available: bool,
    native_specialized_available: bool,
    local_model_available: bool,
    remaining_quota_pct: float | None,
    min_reserve_pct: float = 8.0,
) -> dict[str, Any]:
    """Choisit le niveau d'exécution selon la hiérarchie LOT22 et la réserve de 8 %."""
    quota_status = "UNKNOWN" if remaining_quota_pct is None else (
        "RESERVE_REACHED" if remaining_quota_pct <= min_reserve_pct else "AVAILABLE"
    )
    if deterministic_available:
        return {"tier": "deterministic_a0", "allowed": True, "quota_status": quota_status, "llm_calls": 0}
    if native_specialized_available:
        return {"tier": "specialized_native", "allowed": True, "quota_status": quota_status, "llm_calls": 0}
    if local_model_available:
        return {"tier": "local_model", "allowed": True, "quota_status": quota_status, "llm_calls": 1}
    if remaining_quota_pct is not None and remaining_quota_pct <= min_reserve_pct:
        return {
            "tier": "cloud_llm",
            "allowed": False,
            "decision": "HOLD_RESERVE_8PCT",
            "quota_status": quota_status,
            "remaining_quota_pct": remaining_quota_pct,
        }
    return {
        "tier": "cloud_llm",
        "allowed": True,
        "quota_status": quota_status,
        "remaining_quota_pct": remaining_quota_pct if remaining_quota_pct is not None else "UNKNOWN",
    }
