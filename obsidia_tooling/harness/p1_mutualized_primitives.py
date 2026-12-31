"""Primitives génériques mutualisées depuis P1 (NATIVE20H-N, CONVERGENCE01-03) pour Obsidia Tooling (stdlib, 0 LLM)."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
from typing import Any

from .capitalisation import _utc_now
from .operational09_engine import classify_discovery_source_scope

P1_CAPABILITY_CORRESPONDENCE = (
    {
        "p1_source": "native20_gitinfo_engine.py + native_workstation_convergence.py",
        "tooling_primitive": "observe_git_source",
        "harness_consumer": "run_op09_orchestrator.py (exploit_discovery_sources)",
        "classification": "reellement_mutualisee",
        "observed_effect": "Observation branche/commit/worktree et détection travaux concurrents sans écriture",
    },
    {
        "p1_source": "native_workstation_inventory.py + native20_inventory_full_engine.py",
        "tooling_primitive": "classify_and_attach_inventory",
        "harness_consumer": "run_op09_orchestrator.py",
        "classification": "reellement_mutualisee",
        "observed_effect": "Rattachement par organisation, chantier, moteur et machine en préservant l'indépendance des périmètres",
    },
    {
        "p1_source": "native_workstation_bindings.py",
        "tooling_primitive": "record_workstation_binding",
        "harness_consumer": "queues/PC_FIXE/op09/workstation_bindings.json",
        "classification": "reellement_mutualisee",
        "observed_effect": "Rattachements persistants chantier<->machine<->venv avec frontière authorization_to_execute=False",
    },
    {
        "p1_source": "native_workstation_local.py",
        "tooling_primitive": "observe_local_sessions_and_runs",
        "harness_consumer": "run_op09_orchestrator.py (protection runs actifs)",
        "classification": "reellement_mutualisee",
        "observed_effect": "Détection des runs actifs et checkpoints locaux sans lecture de secrets",
    },
    {
        "p1_source": "native_workstation_composed.py + native_workstation_connected.py",
        "tooling_primitive": "build_consumption_chain_record",
        "harness_consumer": "operational09_engine.py / concordance_matrix.py",
        "classification": "reellement_mutualisee",
        "observed_effect": "Séparation brute entre observation, projection, rattachement, composition et consommation effective",
    },
    {
        "p1_source": "P1_CONVERGENCE_01.py + P1_CONVERGENCE_02.py + CONVERGENCE03.json",
        "tooling_primitive": "ingest_convergence_summaries",
        "harness_consumer": "145_OP09_BIS_P1_CONVERGENCE_INDEX.json",
        "classification": "reellement_mutualisee",
        "observed_effect": "Reprise des index statiques CONVERGENCE01-03 en conservant leurs limites (1434 appels statiques != relations attestées)",
    },
    {
        "p1_source": "native20_intent_guard/brody/orchestration/readonly_intent_guard.py + native_workstation_intent.py",
        "tooling_primitive": "N/A (gouvernance constitutionnelle P1)",
        "harness_consumer": "Garde constitutionnel P1",
        "classification": "specifique_p1",
        "observed_effect": "Conservé sous gouvernance P1 sans importation de contrats commerciaux dans le Harness",
    },
    {
        "p1_source": "obsidia_p1_canonical_runtime_v1.py (installateurs P1)",
        "tooling_primitive": "N/A (non exécuté sur Harness)",
        "harness_consumer": "Aucun",
        "classification": "soumise_autorite",
        "observed_effect": "Installateurs P1 jamais exécutés sur le runtime Harness (P1_RUNTIME_MUTATION=FALSE)",
    },
)


def observe_git_source(repo_path: pathlib.Path) -> dict[str, Any]:
    """Primitive inspirée de native20_gitinfo_engine : observe branche, commit et état dirty sans mutation."""
    if not (repo_path / ".git").exists():
        return {"is_git": False, "branch": None, "commit": None, "dirty": False, "concurrent_work_detected": False}
    b = subprocess.run(["git", "-C", str(repo_path), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=10)
    c = subprocess.run(["git", "-C", str(repo_path), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10)
    s = subprocess.run(["git", "-C", str(repo_path), "status", "--porcelain"], capture_output=True, text=True, timeout=10)
    dirty_lines = [ln for ln in s.stdout.splitlines() if ln.strip()] if s.returncode == 0 else []
    return {
        "is_git": True,
        "branch": b.stdout.strip() if b.returncode == 0 else None,
        "commit": c.stdout.strip() if c.returncode == 0 else None,
        "dirty": len(dirty_lines) > 0,
        "dirty_count": len(dirty_lines),
        "concurrent_work_detected": len(dirty_lines) > 0,
    }


def classify_and_attach_inventory(raw_path: str, *, machine_id: str = "PC_FIXE") -> dict[str, Any]:
    """Primitive inspirée de native_workstation_inventory : rattache une source à son organisation et périmètre."""
    scope = classify_discovery_source_scope(raw_path)
    return {
        "organization": "Obsidia",
        "chantier": scope,
        "machine": machine_id,
        "location": raw_path,
        "independent_scope": True,
    }


def record_workstation_binding(
    *,
    bindings_path: pathlib.Path,
    binding_id: str,
    chantier: str,
    machine: str,
    environment: str,
    source_path: str,
    authorization_to_execute: bool = False,
) -> dict[str, Any]:
    """Primitive inspirée de native_workstation_bindings : association déclarative persistante sans autorisation implicite."""
    data = json.loads(bindings_path.read_text(encoding="utf-8-sig")) if bindings_path.is_file() else {"schema": "obsidia/workstation-bindings/1", "bindings": {}}
    data["bindings"][binding_id] = {
        "binding_id": binding_id,
        "chantier": chantier,
        "machine": machine,
        "environment": environment,
        "source_path": source_path,
        "authorization_to_execute": bool(authorization_to_execute),
        "revoked": False,
        "updated_at": _utc_now(),
    }
    bindings_path.parent.mkdir(parents=True, exist_ok=True)
    bindings_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data["bindings"][binding_id]


def observe_local_sessions_and_runs(*, logs_dir: pathlib.Path, p1_root: pathlib.Path | None = None) -> dict[str, Any]:
    """Primitive inspirée de native_workstation_local : détecte les runs actifs et checkpoints sans lire de secrets."""
    active_pids: list[dict[str, str]] = []
    if logs_dir.is_dir():
        for pf in sorted(logs_dir.glob("*.pid")):
            active_pids.append({"pid_file": pf.name, "pid": pf.read_text(encoding="utf-8", errors="ignore").strip()})
    p1_present = p1_root is not None and p1_root.is_dir()
    return {
        "schema": "obsidia/local-run-observation/1",
        "observed_at": _utc_now(),
        "active_pid_files": active_pids,
        "p1_runtime_present_protected": p1_present,
        "secrets_read": False,
    }


def build_consumption_chain_record(
    *,
    historical_source: str,
    capability: str,
    producer: str,
    consumer: str | None,
    dependency: str,
    qualification_id: str | None,
    proof_state: str,
) -> dict[str, Any]:
    """Primitive inspirée de native_workstation_composed/connected : distingue projection et consommation effective."""
    return {
        "historical_source": historical_source,
        "capability": capability,
        "producer": producer,
        "consumer": consumer,
        "dependency": dependency,
        "qualification_id": qualification_id,
        "proof_state": proof_state,
        "effectively_consumed": bool(consumer) and proof_state == "PREUVE_EXISTANTE_VALIDE",
    }


def ingest_convergence_summaries(*, p1_sync_dir: pathlib.Path) -> dict[str, Any]:
    """Lit en lecture seule CONVERGENCE_01, CONVERGENCE_02 et CONVERGENCE03.json en préservant leurs limites."""
    out: dict[str, Any] = {
        "schema": "obsidia/p1-convergence-summary/1",
        "p1_sync_present": p1_sync_dir.is_dir(),
        "limitations_preserved": [
            "static_indexing_only",
            "lexical_matches_not_functionally_attested",
            "transversal_chains_not_executed",
            "1434_static_calls_not_1434_attested_functional_relations",
        ],
        "reports": {},
    }
    for key, rel in (
        ("CONVERGENCE_01", "CONVERGENCE_01/00_CONVERGENCE_REPORT.json"),
        ("CONVERGENCE_02", "CONVERGENCE_02/00_CONVERGENCE_REPORT.json"),
        ("CONVERGENCE_03", "REPORTS/CONVERGENCE03.json"),
    ):
        fp = p1_sync_dir / rel
        if fp.is_file():
            data = json.loads(fp.read_text(encoding="utf-8-sig"))
            out["reports"][key] = {
                "present": True,
                "schema": data.get("schema"),
                "status": data.get("status"),
                "metrics": data.get("metrics") or data.get("summary") or {},
            }
        else:
            out["reports"][key] = {"present": False}
    return out
