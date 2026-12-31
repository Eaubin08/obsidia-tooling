"""Transformation déterministe des résultats de campagnes existants en connaissances exploitables (0 LLM)."""
from __future__ import annotations

import json
import pathlib
from typing import Any

from .capitalisation import _canonical_hash, _utc_now, record_capitalisation_checkpoint

FAILURE_CAUSES = (
    "defaut_fonctionnel",
    "dependance_manquante",
    "environnement_incompatible",
    "source_historique_indisponible",
    "incompatibilite_versions",
    "erreur_chemin_ou_configuration",
    "defaut_harness",
    "interruption_ou_budget",
    "cause_indeterminee",
)

TRIAGE_BUCKETS = (
    "analysable_immediatement",
    "qualification_a_corroborer",
    "dependance_a_resoudre",
    "intervention_autorite",
    "intervention_llm_eventuelle",
)


def classify_failure_item(item: dict[str, Any]) -> dict[str, Any]:
    """Classe déterministement un échec ou blocage sans inventer de cause."""
    state = str(item.get("state") or "UNKNOWN")
    proof = item.get("existing_proof") or {}
    rc = proof.get("returncode")
    out = str(proof.get("stdout_tail") or "")
    err = str(proof.get("stderr_tail") or "")
    combined = f"{out}\n{err}"
    missing_deps = list(item.get("missing_dependencies") or [])

    cause = "cause_indeterminee"
    evidence = "preuve_insuffisante_ou_traceback_tronque"
    triage_bucket = "qualification_a_corroborer"

    if state == "EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE":
        cause = "interruption_ou_budget"
        evidence = "autorite_requise_non_accordee_protection_run_actif"
        triage_bucket = "intervention_autorite"
    elif state == "DEPENDANCE_MANQUANTE" or missing_deps:
        cause = "dependance_manquante"
        evidence = f"missing_dependencies={missing_deps}"
        triage_bucket = "dependance_a_resoudre"
    elif "No module named" in combined or "ModuleNotFoundError" in combined or "ImportError" in combined:
        cause = "dependance_manquante"
        evidence = "erreur_import_observee_dans_sortie"
        triage_bucket = "dependance_a_resoudre"
    elif "FileNotFoundError" in combined or "No such file or directory" in combined:
        cause = "source_historique_indisponible"
        evidence = "fichier_absent_observe_dans_sortie"
        triage_bucket = "dependance_a_resoudre"
    elif rc == 5 or "no tests ran" in combined:
        cause = "erreur_chemin_ou_configuration"
        evidence = "pytest_rc_5_no_tests_ran"
        triage_bucket = "analysable_immediatement"
    elif "SyntaxError" in combined:
        cause = "incompatibilite_versions"
        evidence = "syntax_error_observee"
        triage_bucket = "analysable_immediatement"
    elif "MemoryError" in combined or "TimeoutExpired" in combined:
        cause = "interruption_ou_budget"
        evidence = "depassement_memoire_ou_temps"
        triage_bucket = "analysable_immediatement"
    elif rc == 1 and "FAILED " in combined:
        cause = "defaut_fonctionnel"
        evidence = "assertion_ou_test_failed_rc_1"
        triage_bucket = "analysable_immediatement"
    elif rc == 2 and "error during collection" in combined:
        cause = "cause_indeterminee"
        evidence = "pytest_rc_2_collection_error_traceback_non_capture_dans_tail_400"
        triage_bucket = "qualification_a_corroborer"

    return {
        "qual_id": item.get("qual_id"),
        "scope": item.get("scope"),
        "state": state,
        "cause": cause,
        "evidence": evidence,
        "triage_bucket": triage_bucket,
        "provenance": {
            "cwd": item.get("cwd"),
            "source_sha256": item.get("source_sha256"),
            "isolated_copy": bool(item.get("isolated_copy")),
            "returncode": rc,
            "executed_at": proof.get("executed_at"),
            "raw_stdout_sha256": proof.get("raw_stdout_sha256"),
        },
        "stdout_tail": out[-240:],
        "stderr_tail": err[-240:],
    }


def analyze_existing_results(
    *,
    queues_dir: pathlib.Path,
    campaign_report_path: pathlib.Path | None = None,
    registry_path: pathlib.Path | None = None,
    machine_id: str = "PC_PORTABLE",
) -> dict[str, Any]:
    """Analyse déterministe complète des files, campagnes et checkpoints existants (0 LLM)."""
    queue_files = sorted(queues_dir.glob("*_queue.json"))
    per_chantier: dict[str, dict[str, Any]] = {}
    all_failures: list[dict[str, Any]] = []
    grouped_causes: dict[str, list[str]] = {c: [] for c in FAILURE_CAUSES}
    triage_queues: dict[str, list[dict[str, Any]]] = {b: [] for b in TRIAGE_BUCKETS}

    campaign_cycles: list[dict[str, Any]] = []
    if campaign_report_path and campaign_report_path.exists():
        campaign_cycles = json.loads(campaign_report_path.read_text(encoding="utf-8-sig"))

    cycles_by_scope: dict[str, dict[str, int]] = {}
    for cy in campaign_cycles:
        sc = str(cy.get("chantier") or "UNKNOWN")
        res = cy.get("result") or {}
        agg = cycles_by_scope.setdefault(sc, {"passages": 0, "executed": 0, "reused": 0, "failed": 0})
        agg["passages"] += 1
        agg["executed"] += int(res.get("executed") or 0)
        agg["reused"] += int(res.get("reused") or 0)
        agg["failed"] += int(res.get("failed") or 0)

    registry_data: dict[str, Any] = {}
    if registry_path and registry_path.exists():
        registry_data = json.loads(registry_path.read_text(encoding="utf-8-sig"))

    pc_fixe_obligations: list[dict[str, Any]] = []

    for qf in queue_files:
        data = json.loads(qf.read_text(encoding="utf-8-sig"))
        items = list((data.get("items") or {}).values())
        scope = qf.stem.replace("_queue", "")
        counts = {"passed": 0, "failed": 0, "blocked": 0, "pending": 0}
        scope_causes: dict[str, int] = {}

        for it in items:
            st = str(it.get("state") or "UNKNOWN")
            if st == "PREUVE_EXISTANTE_VALIDE":
                counts["passed"] += 1
            elif st == "TEST_ECHOUE":
                counts["failed"] += 1
                cl = classify_failure_item(it)
                all_failures.append(cl)
                grouped_causes[cl["cause"]].append(cl["qual_id"])
                scope_causes[cl["cause"]] = scope_causes.get(cl["cause"], 0) + 1
                triage_queues[cl["triage_bucket"]].append(
                    {
                        "qual_id": cl["qual_id"],
                        "scope": cl["scope"],
                        "cause": cl["cause"],
                        "evidence": cl["evidence"],
                        "auto_repair_allowed": False,
                    }
                )
            elif st in ("DEPENDANCE_MANQUANTE", "EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE", "QUALIFICATION_DIFFERE", "TEST_ABSENT"):
                counts["blocked"] += 1
                cl = classify_failure_item(it)
                all_failures.append(cl)
                grouped_causes[cl["cause"]].append(cl["qual_id"])
                scope_causes[cl["cause"]] = scope_causes.get(cl["cause"], 0) + 1
                triage_queues[cl["triage_bucket"]].append(
                    {
                        "qual_id": cl["qual_id"],
                        "scope": cl["scope"],
                        "cause": cl["cause"],
                        "evidence": cl["evidence"],
                        "auto_repair_allowed": False,
                    }
                )
                if any("PC_FIXE" in str(dep) for dep in (it.get("missing_dependencies") or [])):
                    pc_fixe_obligations.append(
                        {
                            "qual_id": it.get("qual_id"),
                            "scope": scope,
                            "missing_dependencies": it.get("missing_dependencies"),
                            "origin_machine": "PC_FIXE",
                            "portable_status": st,
                        }
                    )
            else:
                counts["pending"] += 1

        checkpoints = (registry_data.get("chantiers") or {}).get(scope, {}).get("checkpoints", [])
        cy_stats = cycles_by_scope.get(scope, {"passages": 0, "executed": 0, "reused": 0, "failed": 0})
        per_chantier[scope] = {
            "total_distinct_qualifications": len(items),
            "passed_valid_proofs": counts["passed"],
            "failed": counts["failed"],
            "blocked_or_deferred": counts["blocked"],
            "pending": counts["pending"],
            "campaign_passages": cy_stats["passages"],
            "campaign_executed_events": cy_stats["executed"],
            "campaign_repeated_reuses": cy_stats["reused"],
            "checkpoint_count": len(checkpoints),
            "failure_causes_breakdown": scope_causes,
            "queue_exhausted_not_full_qualification": True,
            "machine_provenance": machine_id,
        }

    report = {
        "schema": "obsidia/results-knowledge-analysis/1",
        "generated_at": _utc_now(),
        "machine_provenance": machine_id,
        "llm_calls": 0,
        "auto_repair_allowed": False,
        "campaign_summary": {
            "total_passages": len(campaign_cycles),
            "total_executed_events": sum(v["executed"] for v in cycles_by_scope.values()),
            "total_repeated_reuses": sum(v["reused"] for v in cycles_by_scope.values()),
            "total_failed_signals": sum(v["failed"] for v in cycles_by_scope.values()),
        },
        "per_chantier": per_chantier,
        "grouped_by_cause_counts": {k: len(v) for k, v in grouped_causes.items()},
        "grouped_by_cause": grouped_causes,
        "individual_failures": all_failures,
        "triage_counts": {k: len(v) for k, v in triage_queues.items()},
        "triage_queues": triage_queues,
        "pc_fixe_continuity": pc_fixe_obligations,
    }
    report["report_sha256"] = _canonical_hash(report)
    return report
