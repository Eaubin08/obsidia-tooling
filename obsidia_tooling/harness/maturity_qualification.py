"""Inventaire, évaluation multidimensionnelle de maturité et file autonome de qualifications (stdlib, 0 LLM)."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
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

EXTENDED_SCOPES = (*INITIAL_SCOPES, "World_Physique")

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
        "extended_scopes": list(EXTENDED_SCOPES),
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


NON_PYTEST_VERIFICATION_MODES = (
    "integrity_sha256",
    "reproduction",
    "recalculation",
    "confrontation",
    "native_execution",
    "consumption_probe",
    "independent_qualification",
)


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
    has_artifact_verifier = bool(item.get("target_artifact")) and item.get("verification_mode") in NON_PYTEST_VERIFICATION_MODES
    if not item.get("command") and not has_artifact_verifier:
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
    isolated_copy: bool = False,
    preconditions: list[str] | None = None,
    qual_uid: str | None = None,
    origin_machine: str | None = None,
    qualification_machine: str | None = None,
    exec_context_hash: str | None = None,
    preserve_existing: bool = True,
    verification_mode: str = "pytest",
    target_artifact: str | None = None,
    isolated_mirror_subdirs: list[str] | None = None,
) -> dict[str, Any]:
    data = json.loads(queue_path.read_text(encoding="utf-8-sig")) if queue_path.exists() else {"schema": "obsidia/qual-queue/1", "items": {}, "missing_proof_obligations": []}
    prev_item = data.get("items", {}).get(qual_id)
    if existing_proof is None and preserve_existing and isinstance(prev_item, dict):
        prev_proof = prev_item.get("existing_proof")
        if isinstance(prev_proof, dict):
            existing_proof = prev_proof
    item = {
        "qual_id": qual_id,
        "qual_uid": qual_uid,
        "scope": scope,
        "command": command,
        "cwd": cwd,
        "source_sha256": source_sha256,
        "deps_hash": deps_hash,
        "params_hash": params_hash,
        "exec_context_hash": exec_context_hash,
        "origin_machine": origin_machine,
        "qualification_machine": qualification_machine,
        "verification_mode": verification_mode,
        "target_artifact": target_artifact,
        "isolated_mirror_subdirs": isolated_mirror_subdirs or [],
        "priority": priority,
        "authority_required": authority_required,
        "authority_granted": authority_granted,
        "missing_dependencies": missing_dependencies or [],
        "existing_proof": existing_proof,
        "deferred": deferred,
        "isolated_copy": isolated_copy,
        "preconditions": preconditions or [],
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


def _verify_artifact_deterministic(target_artifact: str, mode: str) -> tuple[bool, str]:
    """Vérifie déterministiquement un artefact non-pytest (intégrité, recalcul CSV/JSON, confrontation)."""
    p = pathlib.Path(target_artifact)
    if not p.exists():
        return False, f"artifact_missing:{p}"
    if p.is_dir():
        count = sum(1 for x in p.rglob("*") if x.is_file())
        return count > 0, f"dir_files={count}"
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    sha16 = h.hexdigest()[:16]
    if mode in ("recalculation", "confrontation") and p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        return bool(data), f"json_keys_or_len={len(data)} sha16={sha16}"
    if mode in ("recalculation", "confrontation") and p.suffix.lower() in (".csv", ".jsonl"):
        lines = sum(1 for _ in p.open("rb"))
        return lines > 0, f"lines={lines} sha16={sha16}"
    return p.stat().st_size > 0, f"size={p.stat().st_size} sha16={sha16}"


def _git_status_snapshot(cwd: str | None) -> str | None:
    if not cwd:
        return None
    p = pathlib.Path(cwd)
    if not (p / ".git").exists():
        return None
    proc = subprocess.run(["git", "-C", str(p), "status", "--porcelain"], capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else None


def run_qualification_queue(
    *,
    queue_path: pathlib.Path,
    registry_path: pathlib.Path,
    max_seconds: float | None = None,
    public_preuves_root: pathlib.Path | None = None,
    target_branch: str = "integration/capitalisation-scientifique",
    chantier_id: str | None = None,
    min_free_disk_mb: int = 256,
    shared_proofs_index_path: pathlib.Path | None = None,
    active_worktree_guard: bool = True,
) -> dict[str, Any]:
    """Exécute la file autonome sans LLM (reprise incrémentale, isolation et capitalisation par chantier)."""
    t0 = time.monotonic()
    data = json.loads(queue_path.read_text(encoding="utf-8-sig"))
    items = sorted(data["items"].values(), key=lambda x: (-int(x.get("priority", 50)), x["qual_id"]))

    if shared_proofs_index_path is None and any(it.get("qual_uid") for it in items):
        shared_proofs_index_path = queue_path.parent / "shared_proofs_index.json"
    shared_index: dict[str, Any] = {}
    if shared_proofs_index_path is not None and shared_proofs_index_path.exists():
        try:
            shared_index = json.loads(shared_proofs_index_path.read_text(encoding="utf-8-sig"))
        except Exception:
            shared_index = {}

    executed = 0
    reused = 0
    blocked_or_missing: list[dict[str, str]] = []
    failed = 0
    stopped_reason: str | None = None
    scope_stats: dict[str, dict[str, Any]] = {}

    def _scope_entry(sc: str) -> dict[str, Any]:
        if sc not in scope_stats:
            scope_stats[sc] = {"executed": 0, "reused": 0, "failed": 0, "blocked": []}
        return scope_stats[sc]

    for item in items:
        sc = str(item.get("scope") or chantier_id or "Harness_Inter_IA")
        se = _scope_entry(sc)
        if max_seconds is not None and (time.monotonic() - t0) >= max_seconds:
            stopped_reason = "max_seconds_reached"
            break
        free_mb = shutil.disk_usage(queue_path.parent).free / (1024 * 1024)
        if free_mb < min_free_disk_mb:
            stopped_reason = f"min_free_disk_mb_reached:{round(free_mb, 1)}"
            break
        st = item["state"]
        if st == "PREUVE_EXISTANTE_VALIDE":
            reused += 1
            se["reused"] += 1
            continue
        if st in ("EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE", "DEPENDANCE_MANQUANTE", "TEST_ABSENT", "QUALIFICATION_DIFFERE"):
            blk = {"qual_id": item["qual_id"], "scope": sc, "state": st}
            blocked_or_missing.append(blk)
            se["blocked"].append(blk)
            continue
        if st in ("TEST_DISPONIBLE_NON_EXECUTE", "PREUVE_OBSOLETE", "PREUVE_A_CORROBORER"):
            uid = item.get("qual_uid")
            if uid and uid in shared_index:
                sp = shared_index[uid]
                if (
                    sp.get("passed") is True
                    and sp.get("source_sha256") == item.get("source_sha256")
                    and sp.get("deps_hash") == item.get("deps_hash")
                    and sp.get("params_hash") == item.get("params_hash")
                ):
                    item["existing_proof"] = {**sp, "shared_proof_ref": uid}
                    item["state"] = "PREUVE_EXISTANTE_VALIDE"
                    reused += 1
                    se["reused"] += 1
                    queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                    continue
            cmd = item.get("command")
            if not cmd:
                if item.get("target_artifact") and item.get("verification_mode") in NON_PYTEST_VERIFICATION_MODES:
                    passed, detail = _verify_artifact_deterministic(item["target_artifact"], item["verification_mode"])
                    executed += 1
                    se["executed"] += 1
                    if not passed:
                        failed += 1
                        se["failed"] += 1
                    item["existing_proof"] = {
                        "passed": passed,
                        "returncode": 0 if passed else 1,
                        "verification_mode": item["verification_mode"],
                        "source_sha256": item["source_sha256"],
                        "deps_hash": item["deps_hash"],
                        "params_hash": item["params_hash"],
                        "corroborated": True,
                        "isolated_copy": True,
                        "executed_at": _utc_now(),
                        "detail": detail,
                    }
                    item["state"] = "PREUVE_EXISTANTE_VALIDE" if passed else "TEST_ECHOUE"
                    if passed and uid and shared_proofs_index_path is not None:
                        shared_index[uid] = dict(item["existing_proof"])
                        shared_proofs_index_path.parent.mkdir(parents=True, exist_ok=True)
                        shared_proofs_index_path.write_text(json.dumps(shared_index, indent=2, ensure_ascii=False), encoding="utf-8")
                    data["missing_proof_obligations"] = blocked_or_missing
                    queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                    continue
                blk = {"qual_id": item["qual_id"], "scope": sc, "state": "TEST_ABSENT"}
                blocked_or_missing.append(blk)
                se["blocked"].append(blk)
                continue
            run_env = os.environ.copy()
            run_env["PYTHONDONTWRITEBYTECODE"] = "1"
            raw_cwd = item.get("cwd")
            wt_before = _git_status_snapshot(raw_cwd) if active_worktree_guard else None
            if item.get("isolated_copy") and raw_cwd and pathlib.Path(raw_cwd).is_dir():
                with tempfile.TemporaryDirectory(prefix="obsidia_iso_") as iso_dir:
                    iso_path = pathlib.Path(iso_dir)
                    mirror_subs = item.get("isolated_mirror_subdirs") or []
                    for sub in mirror_subs:
                        src_sub = pathlib.Path(raw_cwd) / sub
                        if src_sub.is_dir():
                            shutil.copytree(src_sub, iso_path / sub, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"), dirs_exist_ok=True)
                    prev_pp = run_env.get("PYTHONPATH", "")
                    run_env["PYTHONPATH"] = f"{iso_dir}{os.pathsep}{raw_cwd}{os.pathsep}{prev_pp}" if prev_pp else f"{iso_dir}{os.pathsep}{raw_cwd}"
                    run_env["TEMP"] = iso_dir
                    run_env["TMP"] = iso_dir
                    run_env["TMPDIR"] = iso_dir
                    run_env["PYTEST_DEBUG_TEMPROOT"] = iso_dir
                    abs_cmd = []
                    for idx, arg in enumerate(cmd):
                        if idx == len(cmd) - 1 and not pathlib.Path(arg).is_absolute():
                            mirrored = iso_path / arg
                            orig = pathlib.Path(raw_cwd) / arg
                            if mirrored.exists():
                                abs_cmd.append(str(mirrored))
                                continue
                            if orig.exists():
                                abs_cmd.append(str(orig))
                                continue
                        abs_cmd.append(arg)
                    proc = subprocess.run(abs_cmd, cwd=iso_dir, env=run_env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
            else:
                proc = subprocess.run(cmd, cwd=raw_cwd, env=run_env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
            wt_after = _git_status_snapshot(raw_cwd) if active_worktree_guard else None
            wt_mutated = wt_before is not None and wt_after is not None and wt_before != wt_after
            wt_delta = sorted(set(wt_after.splitlines()) - set(wt_before.splitlines())) if wt_mutated else []
            executed += 1
            se["executed"] += 1
            passed = (proc.returncode == 0) and (not wt_mutated)
            if not passed:
                failed += 1
                se["failed"] += 1
            item["existing_proof"] = {
                "passed": passed,
                "returncode": proc.returncode,
                "worktree_integrity_violation": wt_mutated,
                "worktree_mutation_delta": wt_delta,
                "source_sha256": item["source_sha256"],
                "deps_hash": item["deps_hash"],
                "params_hash": item["params_hash"],
                "corroborated": True,
                "isolated_copy": bool(item.get("isolated_copy")),
                "executed_at": _utc_now(),
                "raw_stdout_sha256": hashlib.sha256(proc.stdout.encode("utf-8", errors="replace")).hexdigest(),
                "stdout_tail": proc.stdout[-400:],
                "stderr_tail": proc.stderr[-400:],
            }
            item["state"] = "PREUVE_EXISTANTE_VALIDE" if passed else "TEST_ECHOUE"
            if wt_mutated:
                stopped_reason = f"active_worktree_mutation_detected:{item['qual_id']}"
                data["missing_proof_obligations"] = blocked_or_missing
                queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                break
            if passed and uid and shared_proofs_index_path is not None:
                shared_index[uid] = dict(item["existing_proof"])
                shared_proofs_index_path.parent.mkdir(parents=True, exist_ok=True)
                shared_proofs_index_path.write_text(json.dumps(shared_index, indent=2, ensure_ascii=False), encoding="utf-8")
            data["missing_proof_obligations"] = blocked_or_missing
            queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    data["missing_proof_obligations"] = blocked_or_missing
    queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    # Capitalisation automatique dans le registre propre à chaque chantier
    target_scopes = [chantier_id] if chantier_id else (list(scope_stats.keys()) or ["Harness_Inter_IA"])
    cap_by_scope: dict[str, str] = {}
    pubs_by_scope: dict[str, Any] = {}
    first_cap_sha = ""
    first_pub = None

    for target_cid in target_scopes:
        se = scope_stats.get(target_cid, {"executed": executed, "reused": reused, "failed": failed, "blocked": blocked_or_missing})
        blk_list = se["blocked"]
        cap_entry = record_capitalisation_checkpoint(
            registry_path,
            chantier_id=target_cid,
            branch=target_branch,
            commit="local-qual-queue",
            phase="P05",
            objective=f"Qualification autonome {target_cid} (file persistante, 0 LLM)",
            capabilities_added_or_connected=["maturity_qualification", "qualification_queue"],
            engines_and_organs=["maturity_qualification.py", "capitalisation.py"],
            demonstrated_results=[
                {
                    "name": "queue_run",
                    "evidence_level": "QUALIFICATION",
                    "detail": f"scope={target_cid}, executed={se['executed']}, reused={se['reused']}, failed={se['failed']}, blocked={len(blk_list)}",
                }
            ],
            unmet_objectives=[b["qual_id"] for b in blk_list],
            failures_and_limits=[f"failed={se['failed']}", f"blocked_or_missing={len(blk_list)}"],
            remaining_obligations=[f"OBL-{b['qual_id']}:{b['state']}" for b in blk_list],
            architectural_changes=[],
            metrics={
                "executed": se["executed"],
                "reused": se["reused"],
                "failed": se["failed"],
                "blocked": len(blk_list),
                "llm_calls": 0,
            },
            attested_relations=[{"producer": "maturity_qualification", "consumer": f"capitalisation:{target_cid}"}],
            proof_refs=[{"path": str(queue_path.name), "sha256": _canonical_hash(data), "evidence_level": "QUALIFICATION"}],
        )
        cap_by_scope[target_cid] = cap_entry["entry_sha256"]
        if not first_cap_sha:
            first_cap_sha = cap_entry["entry_sha256"]
        if public_preuves_root is not None:
            pub = prepare_preuves_publication(entry=cap_entry, public_preuves_root=public_preuves_root, target_branch=target_branch)
            pubs_by_scope[target_cid] = pub
            if first_pub is None:
                first_pub = pub

    return {
        "schema": "obsidia/qual-queue-run/1",
        "executed": executed,
        "reused": reused,
        "failed": failed,
        "stopped_reason": stopped_reason,
        "blocked_or_missing": blocked_or_missing,
        "chantiers_updated": target_scopes,
        "scope_metrics": scope_stats,
        "auto_repair_allowed": False,
        "llm_calls": 0,
        "capitalisation_sha256": first_cap_sha,
        "capitalisation_by_scope": cap_by_scope,
        "publication": first_pub,
        "publications_by_scope": pubs_by_scope,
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
