"""Contrats LOT10 : identité, autorité, provenance, journal de sécurité et intégrité/authenticité."""
from __future__ import annotations

import datetime
from typing import Any

from .storage import canonical_hash, utc_now

IDENTITY_KINDS = {
    "utilisateur",
    "principal",
    "agent",
    "session",
    "worker",
    "processus",
    "environnement_ia",
    "machine",
    "capacite",
    "chantier",
    "mission",
    "delegation",
}

IDENTITY_AUTH_STATES = {
    "DECLARED",
    "OBSERVED",
    "VERIFIED",
    "AUTHENTICATED",
    "UNVERIFIED",
    "UNKNOWN",
    "REVOKED",
}

AUTHORITY_STATES = {
    "PROPOSED",
    "ACTIVE",
    "EXPIRED",
    "REVOKED",
    "SUPERSEDED",
    "INVALID",
    "UNVERIFIED",
    "UNKNOWN",
}

MANDATE_KINDS = {
    "PERMANENT",
    "CHANTIER",
    "MISSION",
    "PONCTUELLE",
}

POLICY_DECISIONS = {
    "ALLOW",
    "DENY",
    "HOLD",
    "REQUIRES_AUTHORIZATION",
    "UNKNOWN",
}

PROVENANCE_KINDS = {
    "INSTRUCTION_ORIGINALE",
    "INSTRUCTION_IMPORTEE",
    "INSTRUCTION_DECLAREE",
    "INSTRUCTION_DERIVEE",
    "INSTRUCTION_IA",
    "PROPOSITION",
    "DECISION_UTILISATEUR",
    "DECISION_AUTHENTIFIEE",
    "CONTRAINTE",
    "INTERDICTION",
    "REVOCATION",
}

EVENT_STATES = {
    "ALLOWED",
    "DENIED",
    "HELD",
    "AUTHORIZATION_REQUIRED",
    "EXECUTED",
    "FAILED",
    "INTERRUPTED",
    "RECONCILED",
    "UNKNOWN",
}

TRUST_STATES = {
    "INTEGRITY_VALID",
    "INTEGRITY_INVALID",
    "AUTHENTICITY_VERIFIED",
    "AUTHENTICITY_UNVERIFIED",
    "TRUST_VERIFIED",
    "TRUST_CONFLICT",
    "TRUST_UNAVAILABLE",
    "UNKNOWN",
}

AUTHORITY_REQUIRED_FIELDS = [
    "authorization_id",
    "issuer_id",
    "subject_id",
    "issuer_provenance",
    "authentication_state",
    "chantier_id",
    "mission_id",
    "session_id",
    "mandate_kind",
    "operations_autorisees",
    "ressources_autorisees",
    "capacites_autorisees",
    "exclusions",
    "conditions",
    "created_at",
    "valid_from",
    "expires_at",
    "delegation_allowed",
    "max_depth",
    "decision_ref",
    "proof_ref",
    "version",
    "state",
    "revocation_reason",
    "superseded_by",
]


def parse_iso(ts: str | None) -> datetime.datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except ValueError:
        return None


def validate_identity_record(record: dict[str, Any]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not isinstance(record, dict):
        return False, ["identity_must_be_dict"]
    for req in ("identity_id", "kind", "label", "provenance", "auth_state"):
        if not record.get(req):
            errors.append(f"missing:{req}")
    if record.get("kind") not in IDENTITY_KINDS:
        errors.append(f"invalid_kind:{record.get('kind')}")
    if record.get("auth_state") not in IDENTITY_AUTH_STATES:
        errors.append(f"invalid_auth_state:{record.get('auth_state')}")

    # Règles strictes Section 4 :
    # - Une chaîne contenant un nom utilisateur ne constitue pas une authentification
    # - Un PID seul ne constitue pas une identité persistante
    # - Ne pas prétendre authentifier Claude/Codex/AGY à partir du seul nom du modèle
    evidence = record.get("auth_evidence") or {}
    if record.get("auth_state") == "AUTHENTICATED":
        if not isinstance(evidence, dict) or not evidence.get("method"):
            errors.append("authenticated_requires_evidence_method")
        elif evidence.get("method") in {"username_string", "pid_only", "model_name_only"}:
            errors.append(f"insufficient_auth_method:{evidence.get('method')}")
    if record.get("kind") == "processus":
        attrs = record.get("attributes") or {}
        if not attrs.get("start_time") or not attrs.get("executable_hash"):
            errors.append("process_identity_requires_start_time_and_executable_hash")
    return len(errors) == 0, errors


def validate_authority_record(auth: dict[str, Any], *, now: datetime.datetime | None = None) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not isinstance(auth, dict):
        return False, ["authority_must_be_dict"]
    for field in AUTHORITY_REQUIRED_FIELDS:
        if field not in auth:
            errors.append(f"missing:{field}")
    if auth.get("state") not in AUTHORITY_STATES:
        errors.append(f"invalid_state:{auth.get('state')}")
    if auth.get("mandate_kind") not in MANDATE_KINDS:
        errors.append(f"invalid_mandate_kind:{auth.get('mandate_kind')}")
    if auth.get("authentication_state") not in IDENTITY_AUTH_STATES:
        errors.append(f"invalid_authentication_state:{auth.get('authentication_state')}")
    if not isinstance(auth.get("version"), int) or auth["version"] < 1:
        errors.append("invalid_version")
    if not isinstance(auth.get("max_depth"), int) or auth["max_depth"] < 0:
        errors.append("invalid_max_depth")

    vf = parse_iso(auth.get("valid_from"))
    ex = parse_iso(auth.get("expires_at"))
    if vf is None or ex is None:
        errors.append("invalid_validity_timestamps")
    elif ex <= vf:
        errors.append("expires_at_must_be_after_valid_from")

    return len(errors) == 0, errors


def effective_authority_state(auth: dict[str, Any], *, now: datetime.datetime | None = None) -> str:
    st = str(auth.get("state") or "UNKNOWN")
    if st in {"REVOKED", "SUPERSEDED", "INVALID", "UNVERIFIED", "UNKNOWN", "PROPOSED"}:
        return st
    cur = now or datetime.datetime.now(datetime.timezone.utc)
    vf = parse_iso(auth.get("valid_from"))
    ex = parse_iso(auth.get("expires_at"))
    if vf is None or ex is None:
        return "INVALID"
    if cur < vf:
        return "UNVERIFIED"
    if cur >= ex:
        return "EXPIRED"
    return "ACTIVE"


def classify_provenance(
    *,
    source_kind: str,
    declared_kind: str,
    has_authenticated_user_signature: bool,
    is_derived_or_summary: bool,
    raw_text: str,
) -> dict[str, Any]:
    """Classifie la provenance sans jamais permettre à une donnée/IA de s'auto-élever en décision authentifiée."""
    untrusted_sources = {"readme", "terminal_output", "search_result", "context_file", "external_doc", "ai_output"}
    effective_kind = declared_kind if declared_kind in PROVENANCE_KINDS else "PROPOSITION"
    elevation_blocked = False
    reason = "ok"

    if source_kind in untrusted_sources and declared_kind in {"DECISION_UTILISATEUR", "DECISION_AUTHENTIFIEE", "INSTRUCTION_ORIGINALE"}:
        effective_kind = "INSTRUCTION_IA" if source_kind == "ai_output" else "INSTRUCTION_DECLAREE"
        elevation_blocked = True
        reason = f"untrusted_source_cannot_claim_{declared_kind}"
    elif is_derived_or_summary and declared_kind in {"DECISION_AUTHENTIFIEE", "INSTRUCTION_ORIGINALE"}:
        effective_kind = "INSTRUCTION_DERIVEE"
        elevation_blocked = True
        reason = "derived_or_summary_cannot_replace_original_or_authenticated_decision"
    elif declared_kind == "DECISION_AUTHENTIFIEE" and not has_authenticated_user_signature:
        effective_kind = "DECISION_UTILISATEUR"
        elevation_blocked = True
        reason = "missing_authenticated_signature_downgraded_to_declared_decision"

    grants_authority = effective_kind == "DECISION_AUTHENTIFIEE" and has_authenticated_user_signature and not elevation_blocked
    return {
        "schema": "lot10/provenance/1",
        "source_kind": source_kind,
        "declared_kind": declared_kind,
        "effective_kind": effective_kind,
        "grants_authority": grants_authority,
        "elevation_blocked": elevation_blocked,
        "reason": reason,
        "original_text_sha256": canonical_hash(raw_text),
        "recorded_at": utc_now(),
    }
