"""Inventaire, évaluation multidimensionnelle de maturité et file autonome de qualifications (stdlib, 0 LLM)."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import subprocess
import time
from typing import Any

from .capitalisation import (
    _canonical_hash,
    _utc_now,
    prepare_preuves_publication,
    record_capitalisation_checkpoint,
)

INITIAL_SCOPES = (
    "P1",
    "Brody",
    "Obsidure",
    "Education",
    "Universal_World_Graph",
    "GPS_Defense_Aviation",
    "Harness_Inter_IA",
    "Obsidia_Tooling",
)

MATURITY_DIMENSIONS = (
    "patrimoniale",
    "architecturale",
    "fonctionnelle",
    "cognitive",
    "epistemique",
    "memorielle",
    "scientifique",
    "educative",
    "linguistique",
    "cooperative",
    "operationnelle",
    "probatoire",
)

MATURITY_LEVELS = (
    "DECLARE",
    "PRESENT",
    "REUNI",
    "RACCORDE",
    "EXECUTE_NATIVEMENT",
    "CONSOMME_FONCTIONNELLEMENT",
    "INFLUENCE_DEMONTREE",
    "QUALIFIE",
    "STABILISE",
    "EXPLOITE_REELLEMENT",
)

MATURITY_TO_EVIDENCE_V1 = {
    "DECLARE": "DECLARATION",
    "PRESENT": "PRESENCE",
    "REUNI": "PRESENCE",
    "RACCORDE": "EXECUTION",
    "EXECUTE_NATIVEMENT": "EXECUTION",
    "CONSOMME_FONCTIONNELLEMENT": "FUNCTIONAL_CONSUMPTION",
    "INFLUENCE_DEMONTREE": "FUNCTIONAL_CONSUMPTION",
    "QUALIFIE": "QUALIFICATION",
    "STABILISE": "QUALIFICATION",
    "EXPLOITE_REELLEMENT": "REAL_EXPLOITATION",
}

QUAL_STATES = (
    "PREUVE_EXISTANTE_VALIDE",
    "PREUVE_A_CORROBORER",
    "PREUVE_OBSOLETE",
    "TEST_DISPONIBLE_NON_EXECUTE",
    "TEST_ECHOUE",
    "DEPENDANCE_MANQUANTE",
    "TEST_ABSENT",
    "EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE",
    "QUALIFICATION_DIFFERE",
)


def build_maturity_contract() -> dict[str, Any]:
    return {
        "schema": "obsidia/maturity-contract/1",
        "initial_scopes": list(INITIAL_SCOPES),
        "dimensions": list(MATURITY_DIMENSIONS),
        "maturity_levels": list(MATURITY_LEVELS),
        "compatibility_v1": MATURITY_TO_EVIDENCE_V1,
        "qualification_states": list(QUAL_STATES),
        "rules": {
            "no_synthetic_global_score_when_denominator_unknown": True,
            "never_auto_repair_during_audit_or_qualification": True,
            "continue_independent_missions_when_one_blocked": True,
            "zero_llm_required": True,
        },
    }


def evaluate_object_maturity(
    *,
    object_id: str,
    scope: str,
    engine: str,
    organ: str,
    family: str,
    dimension_levels: dict[str, str],
    denominator_known: bool = False,
) -> dict[str, Any]:
    """Évalue un objet sur les dimensions applicables sans inventer de pourcentage si le dénominateur est inconnu."""
    for dim, lvl in dimension_levels.items():
        if dim not in MATURITY_DIMENSIONS:
            raise ValueError(f"Unknown dimension: {dim}")
        if lvl not in MATURITY_LEVELS:
            raise ValueError(f"Unknown maturity level: {lvl}")

    return {
        "object_id": object_id,
        "scope": scope,
        "engine": engine,
        "organ": organ,
        "family": family,
        "dimension_levels": dimension_levels,
        "evidence_v1_mapping": {d: MATURITY_TO_EVIDENCE_V1[l] for d, l in dimension_levels.items()},
        "global_score": "UNKNOWN_DENOMINATOR" if not denominator_known else round(
            sum(MATURITY_LEVELS.index(l) for l in dimension_levels.values()) / (max(1, len(dimension_levels)) * (len(MATURITY_LEVELS) - 1)),
            4,
        ),
    }


def summarize_maturity_profiles(profiles: list[dict[str, Any]]) -> dict[str, Any]:
    """Agrège mécaniquement les profils par chantier, moteur, organe, famille et dimension."""
    by_scope: dict[str, int] = {}
    by_engine: dict[str, int] = {}
    by_organ: dict[str, int] = {}
    by_family: dict[str, int] = {}
    by_dimension: dict[str, dict[str, int]] = {}

    for p in profiles:
        by_scope[p["scope"]] = by_scope.get(p["scope"], 0) + 1
        by_engine[p["engine"]] = by_engine.get(p["engine"], 0) + 1
        by_organ[p["organ"]] = by_organ.get(p["organ"], 0) + 1
        by_family[p["family"]] = by_family.get(p["family"], 0) + 1
        for dim, lvl in p["dimension_levels"].items():
            d = by_dimension.setdefault(dim, {})
            d[lvl] = d.get(lvl, 0) + 1

    return {
        "schema": "obsidia/maturity-summary/1",
        "total_objects": len(profiles),
        "by_scope": by_scope,
        "by_engine": by_engine,
        "by_organ": by_organ,
        "by_family": by_family,
        "by_dimension": by_dimension,
    }


def classify_qualification_item(
    item: dict[str, Any],
    *,
    current_source_sha256: str | None,
    current_deps_hash: str | None,
    current_params_hash: str | None,
) -> str:
    """Classe une qualification selon la correspondance exacte preuve/sources/dépendances/paramètres."""
    if item.get("authority_required") and not item.get("authority_granted", False):
        return "EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE"
    if item.get("missing_dependencies"):
        return "DEPENDANCE_MANQUANTE"
    if not item.get("command"):
        return "TEST_ABSENT"
    if item.get("deferred"):
        return "QUALIFICATION_DIFFERE"

    proof = item.get("existing_proof")
    if proof:
        if proof.get("passed") is False:
            return "TEST_ECHOUE"
        same_src = proof.get("source_sha256") == current_source_sha256
        same_deps = proof.get("deps_hash") == current_deps_hash
        same_params = proof.get("params_hash") == current_params_hash
        if same_src and same_deps and same_params:
            return "PREUVE_EXISTANTE_VALIDE" if proof.get("corroborated", True) else "PREUVE_A_CORROBORER"
        return "PREUVE_OBSOLETE"

    return "TEST_DISPONIBLE_NON_EXECUTE"


def enqueue_qualification(
    queue_path: pathlib.Path,
    *,
    qual_id: str,
    scope: str,
    command: list[str] | None,
    cwd: str | None,
    source_sha256: str | None,
    deps_hash: str | None = "default",
    params_hash: str | None = "default",
    priority: int = 50,
    authority_required: bool = False,
    authority_granted: bool = True,
    missing_dependencies: list[str] | None = None,
    existing_proof: dict[str, Any] | None = None,
    deferred: bool = False,
) -> dict[str, Any]:
    data = json.loads(queue_path.read_text(encoding="utf-8")) if queue_path.exists() else {"schema": "obsidia/qual-queue/1", "items": {}, "missing_proof_obligations": []}
    item = {
        "qual_id": qual_id,
        "scope": scope,
        "command": command,
        "cwd": cwd,
        "source_sha256": source_sha256,
        "deps_hash": deps_hash,
        "params_hash": params_hash,
        "priority": priority,
        "authority_required": authority_required,
        "authority_granted": authority_granted,
        "missing_dependencies": missing_dependencies or [],
        "existing_proof": existing_proof,
        "deferred": deferred,
        "auto_repair_allowed": False,
    }
    item["state"] = classify_qualification_item(
        item,
        current_source_sha256=source_sha256,
        current_deps_hash=deps_hash,
        current_params_hash=params_hash,
    )
    data["items"][qual_id] = item
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return item


def run_qualification_queue(
    *,
    queue_path: pathlib.Path,
    registry_path: pathlib.Path,
    max_seconds: float | None = None,
    public_preuves_root: pathlib.Path | None = None,
    target_branch: str = "integration/capitalisation-scientifique",
) -> dict[str, Any]:
    """Exécute la file autonome sans LLM (sans timeout court arbitraire, continue si un item est bloqué)."""
    t0 = time.monotonic()
    data = json.loads(queue_path.read_text(encoding="utf-8"))
    items = sorted(data["items"].values(), key=lambda x: (-int(x.get("priority", 50)), x["qual_id"]))

    executed = 0
    reused = 0
    blocked_or_missing: list[dict[str, str]] = []
    failed = 0

    for item in items:
        if max_seconds is not None and (time.monotonic() - t0) >= max_seconds:
            break
        st = item["state"]
        if st == "PREUVE_EXISTANTE_VALIDE":
            reused += 1
            continue
        if st in ("EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE", "DEPENDANCE_MANQUANTE", "TEST_ABSENT", "QUALIFICATION_DIFFERE"):
            blocked_or_missing.append({"qual_id": item["qual_id"], "scope": item["scope"], "state": st})
            continue
        if st in ("TEST_DISPONIBLE_NON_EXECUTE", "PREUVE_OBSOLETE", "PREUVE_A_CORROBORER"):
            cmd = item.get("command")
            if not cmd:
                blocked_or_missing.append({"qual_id": item["qual_id"], "scope": item["scope"], "state": "TEST_ABSENT"})
                continue
            proc = subprocess.run(cmd, cwd=item.get("cwd"), capture_output=True, text=True, stdin=subprocess.DEVNULL)
            executed += 1
            passed = proc.returncode == 0
            if not passed:
                failed += 1
            item["existing_proof"] = {
                "passed": passed,
                "returncode": proc.returncode,
                "source_sha256": item["source_sha256"],
                "deps_hash": item["deps_hash"],
                "params_hash": item["params_hash"],
                "corroborated": True,
                "executed_at": _utc_now(),
                "raw_stdout_sha256": hashlib.sha256(proc.stdout.encode("utf-8", errors="replace")).hexdigest(),
            }
            item["state"] = "PREUVE_EXISTANTE_VALIDE" if passed else "TEST_ECHOUE"

    data["missing_proof_obligations"] = blocked_or_missing
    queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    # Capitalisation automatique par périmètre
    cap_entry = record_capitalisation_checkpoint(
        registry_path,
        chantier_id="P1",
        branch=target_branch,
        commit="local-qual-queue",
        phase="P05",
        objective="Qualification autonome file persistante (0 LLM)",
        capabilities_added_or_connected=["maturity_qualification", "qualification_queue"],
        engines_and_organs=["maturity_qualification.py", "capitalisation.py"],
        demonstrated_results=[
            {"name": "queue_run", "evidence_level": "QUALIFICATION", "detail": f"executed={executed}, reused={reused}, failed={failed}, blocked={len(blocked_or_missing)}"}
        ],
        unmet_objectives=[b["qual_id"] for b in blocked_or_missing],
        failures_and_limits=[f"failed={failed}", f"blocked_or_missing={len(blocked_or_missing)}"],
        remaining_obligations=[f"OBL-{b['qual_id']}:{b['state']}" for b in blocked_or_missing],
        architectural_changes=[],
        metrics={"executed": executed, "reused": reused, "failed": failed, "blocked": len(blocked_or_missing), "llm_calls": 0},
        attested_relations=[{"producer": "maturity_qualification", "consumer": "capitalisation"}],
        proof_refs=[{"path": str(queue_path.name), "sha256": _canonical_hash(data), "evidence_level": "QUALIFICATION"}],
    )

    pub_res = None
    if public_preuves_root is not None:
        pub_res = prepare_preuves_publication(entry=cap_entry, public_preuves_root=public_preuves_root, target_branch=target_branch)

    return {
        "schema": "obsidia/qual-queue-run/1",
        "executed": executed,
        "reused": reused,
        "failed": failed,
        "blocked_or_missing": blocked_or_missing,
        "auto_repair_allowed": False,
        "llm_calls": 0,
        "capitalisation_sha256": cap_entry["entry_sha256"],
        "publication": pub_res,
    }


def generate_architectural_map_md(*, summary: dict[str, Any], missing_obligations: list[dict[str, str]]) -> str:
    lines = [
        "# Cartographie Architecturale & Preuves Manquantes",
        "",
        f"- **Objets évalués** : {summary['total_objects']}",
        f"- **Périmètres** : {summary['by_scope']}",
        f"- **Moteurs** : {summary['by_engine']}",
        f"- **Organes** : {summary['by_organ']}",
        f"- **Familles** : {summary['by_family']}",
        "",
        "## Preuves manquantes / différées / soumises à autorité",
    ]
    for m in missing_obligations:
        lines.append(f"- `{m['qual_id']}` ({m['scope']}) -> **{m['state']}**")
    lines.append("")
    return "\n".join(lines)
