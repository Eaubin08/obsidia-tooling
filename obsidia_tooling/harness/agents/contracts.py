"""Validation des contrats déclaratifs, capacités, missions, délégations et échanges."""
from __future__ import annotations

from typing import Any

FAMILIES = {"A0", "A1", "A2", "A3"}
CAPABILITY_STATES = {"DECLARED", "IMPLEMENTED", "EXECUTABLE", "QUALIFIED", "UNAVAILABLE", "UNKNOWN"}
LIFECYCLE_STATES = {
    "DECLARED", "VALIDATED", "READY", "QUEUED", "RESERVED", "RUNNING",
    "WAITING_DEPENDENCY", "WAITING_MODEL", "PAUSED", "INTERRUPTED",
    "BLOCKED", "HANDOFF_READY", "COMPLETED", "PARTIAL", "FAILED", "HOLD",
}
AGENT_SECTIONS = [
    "identite", "mission", "regles", "contraintes", "capacites",
    "runtime", "modele", "autorite", "entrees", "sorties", "preuves", "cycle_de_vie",
]
MISSION_REQUIRED_FIELDS = [
    "mission_id", "agent_id", "chantier_id", "campaign_id", "run_id", "session_id",
    "machine_id", "demandeur", "autorite_declaree", "objectif", "entrees",
    "capacites_autorisees", "operations_autorisees", "exclusions", "ressources",
    "duree", "dependances", "resultat_attendu", "criteres_acceptation",
    "preuves_attendues", "checkpoint", "etat", "reference_confiance", "politique_reprise",
]
EXCHANGE_DIRECTIONS = {"CLOUD_TO_LOCAL", "LOCAL_TO_CLOUD", "LOCAL_TO_LOCAL", "CLOUD_TO_CLOUD"}
EXCHANGE_MODES = {"SIMULATION", "PREPARATION", "REAL_TRANSMISSION", "REAL_RESPONSE"}


def validate_agent_definition(defn: dict[str, Any]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not isinstance(defn, dict):
        return False, ["definition_must_be_dict"]
    for sec in AGENT_SECTIONS:
        if sec not in defn or not isinstance(defn[sec], dict):
            errors.append(f"missing_or_invalid_section:{sec}")
    if errors:
        return False, errors

    ident = defn["identite"]
    for k in ("agent_id", "nom", "version", "famille", "role_canonique"):
        if not ident.get(k):
            errors.append(f"identite_missing:{k}")
    if ident.get("famille") not in FAMILIES:
        errors.append(f"invalid_family:{ident.get('famille')}")

    auth = defn["autorite"]
    if auth.get("self_grant_permissions") is True:
        errors.append("self_grant_permissions_forbidden")
    if auth.get("auto_qualification_interdite") is not True:
        errors.append("auto_qualification_must_be_forbidden")
    if not auth.get("decision_authority"):
        errors.append("decision_authority_required")

    rt = defn["runtime"]
    if rt.get("processus_permanent") is True and rt.get("mode_invocation") != "DAEMON_OPTIONAL":
        errors.append("permanent_process_not_allowed_by_default")

    mod = defn["modele"]
    if ident.get("famille") == "A0" and mod.get("llm_requis") is True:
        errors.append("A0_deterministic_agent_cannot_require_llm")

    return len(errors) == 0, errors


def validate_capability_contract(cap: dict[str, Any]) -> tuple[bool, list[str]]:
    req = [
        "capability_id", "nom", "version", "composant", "emplacement", "interface",
        "entrees", "sorties", "dependances", "contraintes", "autorisations_necessaires",
        "effets_de_bord", "besoin_llm", "environnement_execution", "etat_disponibilite",
        "niveau_qualification", "preuves", "limites",
    ]
    errors = [f"missing:{k}" for k in req if k not in cap]
    if cap.get("etat_disponibilite") not in CAPABILITY_STATES:
        errors.append(f"invalid_state:{cap.get('etat_disponibilite')}")
    return len(errors) == 0, errors


def validate_mission_contract(mission: dict[str, Any]) -> tuple[bool, list[str]]:
    errors = [f"missing:{k}" for k in MISSION_REQUIRED_FIELDS if k not in mission]
    if mission.get("etat") not in LIFECYCLE_STATES:
        errors.append(f"invalid_lifecycle_state:{mission.get('etat')}")
    if not mission.get("objectif"):
        errors.append("empty_objectif")
    if not mission.get("criteres_acceptation"):
        errors.append("empty_criteres_acceptation")
    return len(errors) == 0, errors


def validate_exchange_payload(payload: dict[str, Any]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if payload.get("direction") not in EXCHANGE_DIRECTIONS:
        errors.append("invalid_direction")
    if payload.get("mode") not in EXCHANGE_MODES:
        errors.append("invalid_mode")
    if payload.get("direction") == "LOCAL_TO_CLOUD":
        for k in ("probleme", "contexte_minimal", "operations_deja_realisees", "preuves", "incertitudes", "niveau_N0_N4", "resultat_attendu", "contraintes"):
            if k not in payload:
                errors.append(f"local_to_cloud_missing:{k}")
    return len(errors) == 0, errors
