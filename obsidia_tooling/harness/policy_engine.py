"""Moteur de politiques, matrice de permissions, délégation et évaluateur PRE/POST LOT10."""
from __future__ import annotations

import csv
import datetime
import pathlib
from typing import Any

from .contracts import (
    POLICY_DECISIONS,
    effective_authority_state,
    parse_iso,
)
from .scope_resolver import detect_target_change, is_within_allowed_scopes, resolve_resource_path
from .storage import canonical_hash, new_id, utc_now

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_MATRIX_PATH = pathlib.Path(__file__).with_name("matrice_permissions.csv")

WRITE_OPS = {
    "ecriture_fichier",
    "creation_fichier",
    "deplacement_fichier",
    "suppression_fichier",
    "modification_configuration",
}
GIT_BRANCH_OPS = {"creation_commit", "push", "merge", "reecriture_git"}
SYSCONFIG_OPS = {"modification_configuration", "installation"}


def load_permission_matrix(path: pathlib.Path | None = None) -> dict[str, dict[str, str]]:
    target = path or DEFAULT_MATRIX_PATH
    rows: dict[str, dict[str, str]] = {}
    with open(target, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        for row in reader:
            op = (row.get("operation") or "").strip()
            if op:
                rows[op] = dict(row)
    return rows


def evaluate_permission(
    *,
    operation: str,
    authorization: dict[str, Any] | None,
    resource_path: str | None = None,
    base_dir: str | pathlib.Path | None = None,
    git_branch: str | None = None,
    capability: str | None = None,
    matrix: dict[str, dict[str, str]] | None = None,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Évalue déterministement une permission sans appel à un LLM."""
    mat = matrix or load_permission_matrix()
    if operation not in mat:
        return {
            "decision": "UNKNOWN",
            "reason": f"unknown_operation:{operation}",
            "operation": operation,
        }
    policy_row = mat[operation]

    if authorization is None:
        return {
            "decision": "DENY",
            "reason": "missing_authorization",
            "operation": operation,
            "policy_uncertainty": policy_row.get("incertitude"),
        }

    eff_state = effective_authority_state(authorization, now=now)
    if eff_state == "PROPOSED":
        return {"decision": "REQUIRES_AUTHORIZATION", "reason": "authorization_only_proposed", "operation": operation}
    if eff_state == "EXPIRED":
        return {"decision": "DENY", "reason": "authorization_expired", "operation": operation}
    if eff_state == "REVOKED":
        return {"decision": "DENY", "reason": "authorization_revoked", "operation": operation}
    if eff_state in {"SUPERSEDED", "INVALID"}:
        return {"decision": "DENY", "reason": f"authorization_{eff_state.lower()}", "operation": operation}
    if eff_state in {"UNVERIFIED", "UNKNOWN"}:
        return {"decision": "HOLD", "reason": f"authorization_{eff_state.lower()}", "operation": operation}

    # Authentification de l'émetteur
    if authorization.get("authentication_state") in {"UNVERIFIED", "UNKNOWN", "REVOKED"}:
        return {
            "decision": "REQUIRES_AUTHORIZATION",
            "reason": f"issuer_authentication_state:{authorization.get('authentication_state')}",
            "operation": operation,
        }

    # Exclusions explicites
    exclusions = set(authorization.get("exclusions") or [])
    if operation in exclusions or "ALL" in exclusions:
        return {"decision": "DENY", "reason": f"operation_explicitly_excluded:{operation}", "operation": operation}

    # Règle : une permission de lecture ne permet pas une écriture ;
    # une permission d'exécution ne permet pas une modification de configuration système.
    allowed_ops = set(authorization.get("operations_autorisees") or [])
    if operation not in allowed_ops:
        if operation in WRITE_OPS and "lecture_fichier" in allowed_ops:
            return {"decision": "DENY", "reason": "read_permission_does_not_grant_write", "operation": operation}
        if operation in SYSCONFIG_OPS and "execution_commande" in allowed_ops:
            return {"decision": "DENY", "reason": "exec_permission_does_not_grant_sysconfig_change", "operation": operation}
        return {"decision": "DENY", "reason": f"operation_not_in_authorization:{operation}", "operation": operation}

    # Vérification de capacité si fournie
    allowed_caps = set(authorization.get("capacites_autorisees") or [])
    req_cap = capability or policy_row.get("capacite_technique")
    if req_cap and allowed_caps and req_cap not in allowed_caps:
        return {"decision": "DENY", "reason": f"capability_not_authorized:{req_cap}", "operation": operation}

    # Règle : une permission Git sur une branche ne s'étend pas aux autres branches
    if operation in GIT_BRANCH_OPS:
        conds = authorization.get("conditions") or {}
        allowed_branches = conds.get("git_branches")
        if allowed_branches is not None:
            if not git_branch or git_branch not in set(allowed_branches):
                return {
                    "decision": "DENY",
                    "reason": f"git_branch_not_authorized:{git_branch}",
                    "allowed_branches": allowed_branches,
                    "operation": operation,
                }

    # Vérification du périmètre ressource
    scope_info = None
    if resource_path is not None:
        allowed_roots = list(authorization.get("ressources_autorisees") or [])
        excluded_roots = list((authorization.get("conditions") or {}).get("excluded_roots") or [])
        allow_unc = bool((authorization.get("conditions") or {}).get("allow_unc", False))
        allow_sym = bool((authorization.get("conditions") or {}).get("allow_symlinks", False))
        res_info = resolve_resource_path(resource_path, base_dir=base_dir)
        scope_check = is_within_allowed_scopes(
            res_info,
            allowed_roots,
            allow_unc=allow_unc,
            allow_symlinks=allow_sym,
            excluded_roots=excluded_roots,
        )
        if not scope_check.get("allowed"):
            return {
                "decision": "DENY",
                "reason": f"scope_violation:{scope_check.get('reason')}",
                "scope": scope_check,
                "operation": operation,
            }
        scope_info = {"resolved": res_info, "scope_check": scope_check}

    return {
        "decision": "ALLOW",
        "reason": "authorized_by_active_mandate",
        "operation": operation,
        "authorization_id": authorization.get("authorization_id"),
        "mandate_kind": authorization.get("mandate_kind"),
        "scope_info": scope_info,
        "expected_proof": policy_row.get("preuve_attendue"),
        "expected_receipt": policy_row.get("recu_attendu"),
    }


def check_delegation(
    *,
    parent_auth: dict[str, Any],
    child_auth: dict[str, Any],
    delegation_chain: list[str] | None = None,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Vérifie qu'une sous-mission ne reçoit qu'un sous-ensemble strict de la mission principale."""
    parent_state = effective_authority_state(parent_auth, now=now)
    if parent_state != "ACTIVE":
        return {"allowed": False, "reason": f"parent_authorization_not_active:{parent_state}"}

    if not parent_auth.get("delegation_allowed"):
        return {"allowed": False, "reason": "parent_forbids_delegation"}

    parent_depth = int(parent_auth.get("max_depth", 0))
    child_depth = int(child_auth.get("max_depth", 0))
    if parent_depth <= 0:
        return {"allowed": False, "reason": "delegation_depth_exhausted"}
    if child_depth > parent_depth - 1:
        return {"allowed": False, "reason": "child_max_depth_exceeds_parent_minus_one"}

    # Cycles
    chain = list(delegation_chain or [])
    subj = child_auth.get("subject_id")
    if subj in chain or subj == parent_auth.get("subject_id"):
        return {"allowed": False, "reason": "delegation_cycle_detected"}

    # Expiration: ne peut pas prolonger implicitement une autorisation expirée ou au-delà du parent
    p_exp = parse_iso(parent_auth.get("expires_at"))
    c_exp = parse_iso(child_auth.get("expires_at"))
    if p_exp is None or c_exp is None or c_exp > p_exp:
        return {"allowed": False, "reason": "child_expiration_exceeds_parent"}

    # Opérations, capacités, ressources : sous-ensemble strict
    p_ops = set(parent_auth.get("operations_autorisees") or [])
    c_ops = set(child_auth.get("operations_autorisees") or [])
    if not c_ops.issubset(p_ops):
        return {"allowed": False, "reason": "child_operations_exceed_parent", "extra": sorted(c_ops - p_ops)}

    p_caps = set(parent_auth.get("capacites_autorisees") or [])
    c_caps = set(child_auth.get("capacites_autorisees") or [])
    if p_caps and not c_caps.issubset(p_caps):
        return {"allowed": False, "reason": "child_capabilities_exceed_parent", "extra": sorted(c_caps - p_caps)}

    p_excl = set(parent_auth.get("exclusions") or [])
    c_excl = set(child_auth.get("exclusions") or [])
    if not p_excl.issubset(c_excl):
        return {"allowed": False, "reason": "child_must_inherit_all_parent_exclusions"}

    p_roots = list(parent_auth.get("ressources_autorisees") or [])
    c_roots = list(child_auth.get("ressources_autorisees") or [])
    for cr in c_roots:
        info = resolve_resource_path(cr)
        chk = is_within_allowed_scopes(info, p_roots)
        if not chk.get("allowed"):
            return {"allowed": False, "reason": f"child_resource_outside_parent_scope:{cr}"}

    return {
        "allowed": True,
        "reason": "delegation_subset_verified",
        "remaining_depth": child_depth,
    }


def build_security_event(
    *,
    actor: str,
    identity_id: str,
    chantier_id: str,
    mission_id: str,
    session_id: str,
    operation: str,
    resource: str,
    authorization_id: str | None,
    decision: str,
    reason: str,
    policy_version: str = "1.0.0",
    proof_ref: str | None = None,
    result_state: str = "ALLOWED",
    trust_state: str = "UNKNOWN",
    incident_id: str | None = None,
) -> dict[str, Any]:
    return {
        "event_id": new_id("EVT"),
        "date": utc_now(),
        "acteur": actor,
        "identite": identity_id,
        "chantier": chantier_id,
        "mission": mission_id,
        "session": session_id,
        "operation": operation,
        "ressource": resource,
        "autorisation": authorization_id,
        "decision": decision,
        "motif": reason,
        "politique_appliquee": "lot10/matrice_permissions",
        "version": policy_version,
        "preuve": proof_ref,
        "resultat": result_state,
        "etat_confiance": trust_state,
        "incident_associe": incident_id,
    }


def pre_operation_check(
    *,
    actor: str,
    identity: dict[str, Any] | None,
    authorization: dict[str, Any] | None,
    operation: str,
    resource_path: str | None = None,
    base_dir: str | pathlib.Path | None = None,
    git_branch: str | None = None,
    capability: str | None = None,
) -> dict[str, Any]:
    if identity is None or identity.get("auth_state") in {"REVOKED", "UNKNOWN"}:
        decision = "DENY" if (identity and identity.get("auth_state") == "REVOKED") else "REQUIRES_AUTHORIZATION"
        reason = "identity_missing_or_revoked"
        eval_res = {"decision": decision, "reason": reason, "operation": operation}
    else:
        eval_res = evaluate_permission(
            operation=operation,
            authorization=authorization,
            resource_path=resource_path,
            base_dir=base_dir,
            git_branch=git_branch,
            capability=capability,
        )

    dec = eval_res["decision"]
    res_state = {
        "ALLOW": "ALLOWED",
        "DENY": "DENIED",
        "HOLD": "HELD",
        "REQUIRES_AUTHORIZATION": "AUTHORIZATION_REQUIRED",
        "UNKNOWN": "UNKNOWN",
    }.get(dec, "UNKNOWN")

    ev = build_security_event(
        actor=actor,
        identity_id=identity.get("identity_id") if identity else "UNKNOWN",
        chantier_id=(authorization or {}).get("chantier_id", "UNKNOWN"),
        mission_id=(authorization or {}).get("mission_id", "UNKNOWN"),
        session_id=(authorization or {}).get("session_id", "UNKNOWN"),
        operation=operation,
        resource=resource_path or "",
        authorization_id=(authorization or {}).get("authorization_id"),
        decision=dec,
        reason=eval_res["reason"],
        result_state=res_state,
        trust_state="UNKNOWN",
    )
    return {"evaluation": eval_res, "event": ev}


def post_operation_check(
    *,
    pre_event: dict[str, Any],
    observed_operation: str,
    observed_resource: str | None,
    initial_scope_info: dict[str, Any] | None = None,
    base_dir: str | pathlib.Path | None = None,
    receipt: dict[str, Any] | None = None,
    expected_proof_sha256: str | None = None,
) -> dict[str, Any]:
    anomalies: list[str] = []
    if pre_event.get("decision") != "ALLOW":
        anomalies.append("execution_without_pre_allow_out_of_adapter")
    if observed_operation != pre_event.get("operation"):
        anomalies.append("observed_operation_mismatch")
    if initial_scope_info and observed_resource:
        toctou = detect_target_change(initial_scope_info, observed_resource, base_dir=base_dir)
        if toctou.get("changed"):
            anomalies.append(f"post_validation_target_changed:{toctou.get('reason')}")
    if receipt is None or not isinstance(receipt, dict):
        anomalies.append("missing_execution_receipt")
    elif expected_proof_sha256 and receipt.get("proof_sha256") != expected_proof_sha256:
        anomalies.append("receipt_proof_sha256_mismatch")

    compliant = len(anomalies) == 0
    ev = build_security_event(
        actor=pre_event.get("acteur", "UNKNOWN"),
        identity_id=pre_event.get("identite", "UNKNOWN"),
        chantier_id=pre_event.get("chantier", "UNKNOWN"),
        mission_id=pre_event.get("mission", "UNKNOWN"),
        session_id=pre_event.get("session", "UNKNOWN"),
        operation=observed_operation,
        resource=observed_resource or "",
        authorization_id=pre_event.get("autorisation"),
        decision=pre_event.get("decision", "UNKNOWN"),
        reason="post_check_compliant" if compliant else ";".join(anomalies),
        proof_ref=(receipt or {}).get("proof_sha256"),
        result_state="EXECUTED" if compliant else "FAILED",
        trust_state="INTEGRITY_VALID" if compliant else "TRUST_CONFLICT",
    )
    return {"compliant": compliant, "anomalies": anomalies, "event": ev}
