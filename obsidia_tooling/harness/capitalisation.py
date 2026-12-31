"""Moteur générique de capitalisation scientifique et technique (stdlib uniquement, 0 LLM)."""
from __future__ import annotations

import datetime
import hashlib
import json
import pathlib
import re
from typing import Any

from .push_guard import ZERO_SHA, evaluate_ref_update

CAPITALISATION_CONTRACT_SCHEMA = "obsidia/capitalisation-contract/1"
CANONICAL_CONTRACT_REF = "Eaubin08/obsidia-tooling#obsidia/capitalisation-contract/1"

INITIAL_CHANTIERS = (
    "P1",
    "Brody",
    "Education",
    "Universal_World_Graph",
    "GPS_Defense_Aviation",
)

EVIDENCE_LEVELS = (
    "DECLARATION",
    "PRESENCE",
    "EXECUTION",
    "FUNCTIONAL_CONSUMPTION",
    "QUALIFICATION",
    "REAL_EXPLOITATION",
)

SECRET_PATTERN = re.compile(
    r"(?:api[_-]?key|secret|password|token|private_key|ghp_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{10,})",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def build_capitalisation_contract() -> dict[str, Any]:
    return {
        "schema": CAPITALISATION_CONTRACT_SCHEMA,
        "canonical_reference": CANONICAL_CONTRACT_REF,
        "shared_repos": ["Eaubin08/obsidia-tooling", "Eaubin08/obsidia-preuves"],
        "private_repo": "Eaubin08/obsidia-preuves-private",
        "initial_chantiers": list(INITIAL_CHANTIERS),
        "evidence_levels": list(EVIDENCE_LEVELS),
        "rules": {
            "distinguish_evidence_levels": True,
            "never_mix_chantier_metrics": True,
            "publish_limits_and_negative_results": True,
            "unavailable_data_remains_unknown": True,
            "no_secret_in_public_preuves": True,
            "no_auto_merge_main_or_force_push": True,
            "no_arbitrary_patrimonial_cap": True,
            "incremental_exhaustion_required": True,
            "no_sampling_presented_as_exhaustive": True,
            "distinguish_exhaustive_inventory_from_guarded_execution": True,
        },
        "semantic_object_fields": [
            "what_it_is",
            "what_it_does",
            "how_it_does_it",
            "why_it_exists_in_architecture",
            "mechanisms_algorithms_dimensions",
            "inputs_outputs_dependencies",
            "producers_consumers",
            "attested_functional_relations",
            "demonstrated_and_undemonstrated_capabilities",
            "scientific_and_operational_metrics",
            "proofs_counterexamples_limits",
            "multidimensional_maturity",
            "versions_and_evolution",
            "conservation_connection_qualification_obligations",
        ],
    }


def verify_contract_coherence(tooling_contract_path: pathlib.Path, preuves_contract_path: pathlib.Path) -> dict[str, Any]:
    """Vérifie la cohérence exacte du contrat commun versionné entre Tooling et Obsidia Preuves."""
    c1 = json.loads(tooling_contract_path.read_text(encoding="utf-8"))
    c2 = json.loads(preuves_contract_path.read_text(encoding="utf-8"))
    h1, h2 = _canonical_hash(c1), _canonical_hash(c2)
    coherent = (
        c1.get("schema") == CAPITALISATION_CONTRACT_SCHEMA
        and c1.get("canonical_reference") == CANONICAL_CONTRACT_REF
        and h1 == h2
    )
    return {"coherent": coherent, "tooling_sha256": h1, "preuves_sha256": h2, "canonical_reference": CANONICAL_CONTRACT_REF}


def contains_sensitive_content(payload: Any) -> bool:
    blob = json.dumps(payload, ensure_ascii=False)
    return bool(SECRET_PATTERN.search(blob))


def record_capitalisation_checkpoint(
    registry_path: pathlib.Path,
    *,
    chantier_id: str,
    branch: str,
    commit: str,
    phase: str,
    objective: str,
    capabilities_added_or_connected: list[str],
    engines_and_organs: list[str],
    demonstrated_results: list[dict[str, Any]],
    unmet_objectives: list[str],
    failures_and_limits: list[str],
    remaining_obligations: list[str],
    architectural_changes: list[str],
    metrics: dict[str, Any],
    attested_relations: list[dict[str, str]],
    proof_refs: list[dict[str, str]],
    visibility: str = "PUBLIC",
) -> dict[str, Any]:
    """Enregistre un checkpoint cumulatif par chantier et calcule le delta depuis le checkpoint précédent."""
    if visibility not in ("PUBLIC", "PRIVATE"):
        raise ValueError(f"Unsupported visibility: {visibility}")
    for res in demonstrated_results:
        if res.get("evidence_level") not in EVIDENCE_LEVELS:
            raise ValueError(f"Invalid evidence_level in result: {res.get('evidence_level')}")

    if registry_path.exists():
        reg = json.loads(registry_path.read_text(encoding="utf-8"))
    else:
        reg = {
            "schema": "obsidia/capitalisation-registry/1",
            "contract_ref": CANONICAL_CONTRACT_REF,
            "chantiers": {c: {"chantier_id": c, "checkpoints": []} for c in INITIAL_CHANTIERS},
        }

    ch = reg["chantiers"].setdefault(chantier_id, {"chantier_id": chantier_id, "checkpoints": []})
    history: list[dict[str, Any]] = ch["checkpoints"]
    prev = history[-1] if history else None

    prev_caps = set(prev.get("capabilities_added_or_connected", [])) if prev else set()
    prev_limits = set(prev.get("failures_and_limits", [])) if prev else set()
    prev_obls = set(prev.get("remaining_obligations", [])) if prev else set()
    prev_res_count = len(prev.get("demonstrated_results", [])) if prev else 0

    delta = {
        "previous_index": len(history) - 1 if prev else None,
        "new_capabilities": sorted(set(capabilities_added_or_connected) - prev_caps),
        "new_limits": sorted(set(failures_and_limits) - prev_limits),
        "resolved_obligations": sorted(prev_obls - set(remaining_obligations)) if prev else [],
        "newly_opened_obligations": sorted(set(remaining_obligations) - prev_obls),
        "demonstrated_results_delta": len(demonstrated_results) - prev_res_count,
    }

    entry = {
        "index": len(history),
        "recorded_at": _utc_now(),
        "chantier_id": chantier_id,
        "branch": branch,
        "commit": commit,
        "phase": phase,
        "objective": objective,
        "visibility": visibility,
        "capabilities_added_or_connected": capabilities_added_or_connected,
        "engines_and_organs": engines_and_organs,
        "demonstrated_results": demonstrated_results,
        "unmet_objectives": unmet_objectives,
        "failures_and_limits": failures_and_limits,
        "remaining_obligations": remaining_obligations,
        "architectural_changes": architectural_changes,
        "metrics": metrics,
        "attested_relations": attested_relations,
        "proof_refs": proof_refs,
        "delta_from_previous": delta,
    }
    entry["entry_sha256"] = _canonical_hash(entry)
    history.append(entry)

    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")
    return entry


def generate_chantier_markdown_diff(entry: dict[str, Any]) -> str:
    """Génère de façon déterministe (0 LLM) le différentiel documentaire d'un checkpoint."""
    lines = [
        f"# Capitalisation — {entry['chantier_id']} (checkpoint #{entry['index']})",
        "",
        f"- **Date** : {entry['recorded_at']}",
        f"- **Branche / Commit** : `{entry['branch']}` / `{entry['commit']}`",
        f"- **Phase** : `{entry['phase']}`",
        f"- **Objectif** : {entry['objective']}",
        f"- **Empreinte** : `{entry['entry_sha256']}`",
        "",
        "## Résultats démontrés (avec niveau de preuve)",
    ]
    for r in entry["demonstrated_results"]:
        lines.append(f"- **[{r['evidence_level']}]** {r['name']} : {r.get('detail', '')}")
    lines += ["", "## Objectifs non atteints, limites et échecs"]
    for u in entry["unmet_objectives"]:
        lines.append(f"- Objectif non atteint : {u}")
    for fl in entry["failures_and_limits"]:
        lines.append(f"- Limite / échec : {fl}")
    lines += ["", "## Obligations restantes"]
    for ob in entry["remaining_obligations"]:
        lines.append(f"- {ob}")
    lines += ["", "## Évolution depuis le checkpoint précédent"]
    d = entry["delta_from_previous"]
    lines.append(f"- Nouvelles capacités : {d['new_capabilities']}")
    lines.append(f"- Obligations résolues : {d['resolved_obligations']}")
    lines.append(f"- Nouvelles limites : {d['new_limits']}")
    lines.append("")
    return "\n".join(lines)


def prepare_preuves_publication(
    *,
    entry: dict[str, Any],
    public_preuves_root: pathlib.Path,
    private_preuves_root: pathlib.Path | None = None,
    target_branch: str = "integration/capitalisation-scientifique",
    local_sha: str = "a" * 40,
    remote_sha: str = ZERO_SHA,
) -> dict[str, Any]:
    """Prépare la mise à jour documentaire dans obsidia-preuves (ou privé si PRIVATE/sensible), sous contrôle push_guard."""
    guard = evaluate_ref_update(
        local_ref=f"refs/heads/{target_branch}",
        local_sha=local_sha,
        remote_ref=f"refs/heads/{target_branch}",
        remote_sha=remote_sha,
        fast_forward=True if remote_sha != ZERO_SHA else None,
    )
    if guard["decision"] != "ALLOW":
        return {"published": False, "decision": "DENY", "reason": f"push_guard:{guard['reasons']}"}

    if entry.get("visibility") == "PRIVATE" or contains_sensitive_content(entry):
        if private_preuves_root is None:
            return {"published": False, "decision": "ROUTED_TO_PRIVATE_NO_ROOT", "reason": "sensitive_or_private_blocked_from_public"}
        dest = private_preuves_root / "capitalisation" / entry["chantier_id"]
    else:
        dest = public_preuves_root / "capitalisation" / entry["chantier_id"]

    dest.mkdir(parents=True, exist_ok=True)
    reg_file = dest / "checkpoints_cumulatifs.json"
    hist = json.loads(reg_file.read_text(encoding="utf-8")) if reg_file.exists() else {"chantier_id": entry["chantier_id"], "entries": []}
    if not any(x.get("entry_sha256") == entry["entry_sha256"] for x in hist["entries"]):
        hist["entries"].append(entry)
    reg_file.write_text(json.dumps(hist, indent=2, ensure_ascii=False), encoding="utf-8")

    md_file = dest / f"CP_{entry['index']:04d}.md"
    md_file.write_text(generate_chantier_markdown_diff(entry), encoding="utf-8")

    return {
        "published": True,
        "decision": "ALLOW",
        "scope": "PRIVATE" if (entry.get("visibility") == "PRIVATE" or contains_sensitive_content(entry)) else "PUBLIC",
        "files_written": [str(reg_file), str(md_file)],
    }
