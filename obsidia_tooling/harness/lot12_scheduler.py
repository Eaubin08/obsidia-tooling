"""Ordonnancement directeur P01-P10, progression fractale, contrôle des 18 natures et stabilisation S0-S7."""
from __future__ import annotations

import pathlib
from typing import Any

from .storage import mutate_store, utc_now

DIRECTOR_PHASES = (
    "P01",  # Audit patrimonial initial
    "P02",  # Réunification intégrale
    "P03",  # Qualification du patrimoine réuni
    "P04",  # Raccordement et unification runtime
    "P05",  # Qualification fonctionnelle intégrée
    "P06",  # Audit de complétude
    "P07",  # Réparation et consolidation
    "P08",  # Stabilisation intermédiaire
    "P09",  # Éducation, apprentissage et progression autorisés
    "P10",  # Qualification et stabilisation globale
)

PHASE_ORDER = {p: i for i, p in enumerate(DIRECTOR_PHASES)}

FRACTAL_LEVELS = (
    "CHANTIER",
    "RUNTIME",
    "DOMAINE",
    "COMPOSANT",
    "ENSEMBLE_HISTORIQUE",
    "MECANISME",
    "CHAINE",
    "OPERATION",
)

OPERATION_NATURES = (
    "AUDIT",
    "DECOUVERTE",
    "INVENTAIRE",
    "COMPARAISON",
    "RECUPERATION",
    "REUNIFICATION",
    "RESTITUTION",
    "RACCORDEMENT",
    "UNIFICATION",
    "QUALIFICATION",
    "REPARATION",
    "STABILISATION",
    "EDUCATION",
    "APPRENTISSAGE",
    "RECHERCHE_NOUVELLE",
    "EXPLOITATION",
    "CAPITALISATION",
    "AMELIORATION_OUTILLAGE",
)

PHASE_ALLOWED_NATURES: dict[str, set[str]] = {
    "P01": {"AUDIT", "DECOUVERTE", "INVENTAIRE", "COMPARAISON", "CAPITALISATION", "AMELIORATION_OUTILLAGE"},
    "P02": {"DECOUVERTE", "INVENTAIRE", "COMPARAISON", "RECUPERATION", "REUNIFICATION", "RESTITUTION", "CAPITALISATION", "AMELIORATION_OUTILLAGE"},
    "P03": {"AUDIT", "COMPARAISON", "QUALIFICATION", "CAPITALISATION", "AMELIORATION_OUTILLAGE"},
    "P04": {"RACCORDEMENT", "UNIFICATION", "COMPARAISON", "CAPITALISATION", "AMELIORATION_OUTILLAGE"},
    "P05": {"AUDIT", "QUALIFICATION", "EXPLOITATION", "CAPITALISATION", "AMELIORATION_OUTILLAGE"},
    "P06": {"AUDIT", "INVENTAIRE", "COMPARAISON", "QUALIFICATION", "CAPITALISATION"},
    "P07": {"REPARATION", "RACCORDEMENT", "QUALIFICATION", "CAPITALISATION", "AMELIORATION_OUTILLAGE"},
    "P08": {"STABILISATION", "QUALIFICATION", "AUDIT", "CAPITALISATION"},
    "P09": {"EDUCATION", "APPRENTISSAGE", "RECHERCHE_NOUVELLE", "EXPLOITATION", "QUALIFICATION", "CAPITALISATION"},
    "P10": {"AUDIT", "QUALIFICATION", "STABILISATION", "EXPLOITATION", "CAPITALISATION"},
}

STABILIZATION_LEVELS = ("S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7")
STABILIZATION_STATES = ("STABLE", "IMMUTABLE", "FREEZE")


def check_operation_admission(
    *,
    global_phase: str,
    local_phase: str,
    operation_nature: str,
    mandate_allowed_natures: list[str] | None = None,
    authorized_adaptation: bool = False,
    is_tooling_improvement: bool = False,
    touches_business_mechanism: bool = False,
) -> dict[str, Any]:
    """Vérifie mécaniquement la compatibilité phase globale / phase locale / nature / mandat."""
    if global_phase not in PHASE_ORDER or local_phase not in PHASE_ORDER:
        return {"admitted": False, "decision": "DENY", "reason": "unknown_phase"}
    if operation_nature not in OPERATION_NATURES:
        return {"admitted": False, "decision": "DENY", "reason": "unknown_operation_nature"}

    # La phase locale ne peut pas dépasser la phase globale (ex: éducation locale P09 interdite si chantier global en P02/P03/P05)
    if PHASE_ORDER[local_phase] > PHASE_ORDER[global_phase]:
        return {
            "admitted": False,
            "decision": "DENY",
            "reason": f"local_phase_incompatible_with_global:{local_phase}>{global_phase}",
        }

    # Une amélioration d'outillage légitime ne doit pas modifier silencieusement les mécanismes métier
    if operation_nature == "AMELIORATION_OUTILLAGE" or is_tooling_improvement:
        if touches_business_mechanism:
            return {
                "admitted": False,
                "decision": "DENY",
                "reason": "tooling_improvement_cannot_mutate_business_mechanism",
            }

    if mandate_allowed_natures is not None and operation_nature not in mandate_allowed_natures:
        return {"admitted": False, "decision": "DENY", "reason": f"nature_outside_mandate:{operation_nature}"}

    allowed_in_local = PHASE_ALLOWED_NATURES.get(local_phase, set())
    if operation_nature not in allowed_in_local:
        # Exception bornée : adaptation technique autorisée pour permettre la restitution en P02
        if local_phase == "P02" and operation_nature == "REPARATION" and authorized_adaptation:
            return {"admitted": True, "decision": "ALLOW", "reason": "authorized_restitution_adaptation"}
        return {
            "admitted": False,
            "decision": "DENY",
            "reason": f"nature_forbidden_in_phase:{operation_nature}_in_{local_phase}",
            "defer_anomaly": local_phase == "P02" and operation_nature == "REPARATION",
        }

    return {"admitted": True, "decision": "ALLOW", "reason": "phase_mandate_nature_compatible"}


def transition_phase(
    store_path: pathlib.Path,
    *,
    chantier_id: str,
    target_phase: str,
    observable_evidence: dict[str, Any],
    agent_declared_only: bool = False,
) -> dict[str, Any]:
    """Valide une transition de phase uniquement sur preuves observables (jamais sur simple déclaration)."""
    if agent_declared_only or not observable_evidence or not observable_evidence.get("verified_artifact"):
        return {"ok": False, "reason": "observable_evidence_required_never_declaration_only"}
    if target_phase not in PHASE_ORDER:
        return {"ok": False, "reason": "invalid_target_phase"}

    def _tx(s: dict[str, Any]) -> dict[str, Any]:
        ch = s["chantiers"].setdefault(chantier_id, {"chantier_id": chantier_id, "phase": "P01", "history": []})
        cur = ch["phase"]
        if PHASE_ORDER[target_phase] > PHASE_ORDER[cur] + 1:
            return {"ok": False, "reason": f"phase_skip_forbidden:{cur}->{target_phase}"}
        ch["phase"] = target_phase
        ch["history"].append({"from": cur, "to": target_phase, "evidence": observable_evidence, "at": utc_now()})
        return {"ok": True, "phase": target_phase}

    return mutate_store(store_path, _tx)


def record_deferred_anomaly(store_path: pathlib.Path, *, chantier_id: str, component_id: str, phase: str, reason: str) -> dict[str, Any]:
    def _add(s: dict[str, Any]) -> dict[str, Any]:
        entry = {
            "anomaly_id": f"ANO-{len(s['deferred_anomalies']) + 1:04d}",
            "chantier_id": chantier_id,
            "component_id": component_id,
            "phase": phase,
            "reason": reason,
            "status": "DEFERRED",
            "recorded_at": utc_now(),
        }
        s["deferred_anomalies"].append(entry)
        return entry
    return mutate_store(store_path, _add)


def register_stabilization(
    store_path: pathlib.Path,
    *,
    target_id: str,
    level: str,
    state: str,
    version: str,
    scope: str,
    qualification_ref: str,
) -> dict[str, Any]:
    if level not in STABILIZATION_LEVELS or state not in STABILIZATION_STATES:
        return {"ok": False, "reason": "invalid_stabilization_level_or_state"}

    def _reg(s: dict[str, Any]) -> dict[str, Any]:
        rec = {
            "target_id": target_id,
            "level": level,
            "state": state,
            "version": version,
            "scope": scope,
            "qualification_ref": qualification_ref,
            "valid": True,
            "recorded_at": utc_now(),
        }
        s["stabilizations"][target_id] = rec
        return {"ok": True, "stabilization": rec}
    return mutate_store(store_path, _reg)


def invalidate_stabilizations_on_change(store_path: pathlib.Path, *, changed_target_id: str, new_version: str) -> dict[str, Any]:
    def _inv(s: dict[str, Any]) -> dict[str, Any]:
        invalidated: list[str] = []
        for tid, rec in s["stabilizations"].items():
            if tid == changed_target_id or changed_target_id in rec.get("scope", ""):
                if rec.get("state") == "FREEZE":
                    # FREEZE ne peut pas être muté silencieusement
                    rec["freeze_violation_attempt"] = new_version
                else:
                    rec["valid"] = False
                    rec["invalidated_by_version"] = new_version
                    rec["invalidated_at"] = utc_now()
                invalidated.append(tid)
        return {"invalidated_count": len(invalidated), "invalidated": invalidated}
    return mutate_store(store_path, _inv)
