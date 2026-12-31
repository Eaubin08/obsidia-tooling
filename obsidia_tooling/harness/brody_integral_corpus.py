"""Couverture intégrale du corpus Brody : granularité scénarios/MERGE01-02 et dénominateur 10 états (stdlib, 0 LLM)."""
from __future__ import annotations

import ast
import hashlib
import json
import pathlib
import zipfile
from typing import Any

from .capitalisation import _utc_now
from .maturity_qualification import enqueue_qualification
from .pc_fixe_adapter import assess_test_write_safety, compute_qualification_uid


def extract_ast_scenarios(test_file: pathlib.Path, source_root: pathlib.Path) -> list[dict[str, str]]:
    """Extrait les scénarios de test collectables (nodeid pytest) via AST sans exécuter pytest."""
    rel = str(test_file.relative_to(source_root)).replace("\\", "/")
    scenarios: list[dict[str, str]] = []
    try:
        tree = ast.parse(test_file.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return [{"nodeid": rel, "name": test_file.stem}]

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            scenarios.append({"nodeid": f"{rel}::{node.name}", "name": node.name})
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test_"):
                    scenarios.append({"nodeid": f"{rel}::{node.name}::{sub.name}", "name": f"{node.name}.{sub.name}"})
    if not scenarios:
        scenarios.append({"nodeid": rel, "name": test_file.stem})
    return scenarios


def build_scenarios_collectable_queue(
    *,
    sources: list[tuple[str, pathlib.Path, str]],
    out_queue_path: pathlib.Path,
    default_python: str,
    vision_python: str,
    vision_modules: set[str] | None = None,
) -> dict[str, Any]:
    """Construit la file persistante des scénarios individuels collectables (sans plafond arbitraire)."""
    vis_mods = vision_modules or {"PIL", "cv2", "numpy", "fastapi", "pydantic", "httpx", "requests", "yaml", "click", "uvicorn"}
    excl = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", "freeze", "_FREEZE", "F4F_FINAL_RECOVERY"}
    items: dict[str, Any] = {}
    if out_queue_path.exists():
        existing_data = json.loads(out_queue_path.read_text(encoding="utf-8-sig"))
        items = existing_data.get("items", {})
    else:
        existing_data = {"schema": "obsidia/qual-queue/1", "items": items, "missing_proof_obligations": []}

    total_files = 0
    total_scenarios = 0
    executable_scenarios = 0
    blocked_unsafe = 0

    for source_id, root, commit in sources:
        tests_dir = root / "tests"
        if not tests_dir.is_dir():
            continue
        for tf in sorted(tests_dir.rglob("test_*.py")):
            if set(tf.parts) & excl:
                continue
            total_files += 1
            rel = str(tf.relative_to(root)).replace("\\", "/")
            src_sha = hashlib.sha256(tf.read_bytes()).hexdigest()[:16]
            safety = assess_test_write_safety(tf, root)
            unsafe = not safety["safe_for_active_worktree"]
            text = tf.read_text(encoding="utf-8", errors="ignore")
            needs_vision = any(m in text for m in vis_mods)
            py_exe = vision_python if needs_vision else default_python

            for sc in extract_ast_scenarios(tf, root):
                total_scenarios += 1
                nodeid = sc["nodeid"]
                uid = compute_qualification_uid(
                    source_id=source_id,
                    source_commit=commit,
                    scenario=nodeid,
                    source_sha256=src_sha,
                    deps_hash="vision_py311" if needs_vision else "harness_py314",
                    exec_context_hash="scenario_collect_v1",
                )
                qid = f"SCEN-{source_id[:8].upper()}-{uid[:12]}"
                prev = items.get(qid)
                if prev and prev.get("existing_proof"):
                    continue
                if unsafe:
                    blocked_unsafe += 1
                    state = "EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE"
                else:
                    executable_scenarios += 1
                    state = "TEST_DISPONIBLE_NON_EXECUTE"
                items[qid] = {
                    "qual_id": qid,
                    "qual_uid": uid,
                    "scope": "Brody",
                    "source_id": source_id,
                    "command": [py_exe, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", nodeid],
                    "cwd": str(root),
                    "source_sha256": src_sha,
                    "deps_hash": "vision_py311" if needs_vision else "harness_py314",
                    "params_hash": "scenario_collect_v1",
                    "priority": 75 if not unsafe else 15,
                    "authority_required": unsafe,
                    "authority_granted": not unsafe,
                    "missing_dependencies": [],
                    "existing_proof": None,
                    "deferred": False,
                    "isolated_copy": True,
                    "verification_mode": "pytest",
                    "preconditions": ["isolated_copy", "BRODY_MUTATION=FALSE"] + (["UNSAFE_WRITE_BLOCKED"] if unsafe else []),
                    "auto_repair_allowed": False,
                    "state": state,
                }

    existing_data["items"] = items
    out_queue_path.parent.mkdir(parents=True, exist_ok=True)
    out_queue_path.write_text(json.dumps(existing_data, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "queue_path": str(out_queue_path),
        "test_files": total_files,
        "collectable_scenarios": total_scenarios,
        "executable_scenarios": executable_scenarios,
        "blocked_unsafe": blocked_unsafe,
    }


def build_merge_concordance_units(
    *,
    downloads_root: pathlib.Path,
    out_queue_path: pathlib.Path,
) -> dict[str, Any]:
    """Décompose MERGE01 (QUEUE.jsonl) et MERGE02 (PROVENANCE_QUEUE.jsonl) en unités de concordance exploitables."""
    merge01_zip = downloads_root / "MERGE01_FUNCTIONAL_QUEUE.zip"
    merge02_zip = downloads_root / "MERGE02_PROVENANCE_TRIAGE.zip"
    by_status_m1: dict[str, int] = {}
    by_triage_m2: dict[str, int] = {}
    m1_total = 0
    m2_total = 0

    if merge01_zip.is_file():
        with zipfile.ZipFile(merge01_zip) as zf:
            for line in zf.read("QUEUE.jsonl").decode("utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                m1_total += 1
                row = json.loads(line)
                st = str(row.get("status") or "UNKNOWN")
                by_status_m1[st] = by_status_m1.get(st, 0) + 1

    if merge02_zip.is_file():
        with zipfile.ZipFile(merge02_zip) as zf:
            for line in zf.read("PROVENANCE_QUEUE.jsonl").decode("utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                m2_total += 1
                row = json.loads(line)
                st = str(row.get("triage") or row.get("status") or "UNKNOWN")
                by_triage_m2[st] = by_triage_m2.get(st, 0) + 1

    units_created = 0
    for st, cnt in sorted(by_status_m1.items()):
        enqueue_qualification(
            out_queue_path,
            qual_id=f"MERGE01-UNIT-{st}",
            scope="Brody",
            command=None,
            cwd=str(downloads_root),
            source_sha256=hashlib.sha256(f"MERGE01:{st}:{cnt}".encode("utf-8")).hexdigest()[:16],
            deps_hash="merge01_jsonl",
            params_hash=f"count={cnt}",
            origin_machine="PC_FIXE",
            qualification_machine="PC_FIXE",
            priority=88,
            verification_mode="confrontation",
            target_artifact=str(merge01_zip),
            preconditions=[f"merge01_status:{st}", f"rows={cnt}"],
            preserve_existing=True,
        )
        units_created += 1

    for st, cnt in sorted(by_triage_m2.items()):
        enqueue_qualification(
            out_queue_path,
            qual_id=f"MERGE02-UNIT-{st}",
            scope="Brody",
            command=None,
            cwd=str(downloads_root),
            source_sha256=hashlib.sha256(f"MERGE02:{st}:{cnt}".encode("utf-8")).hexdigest()[:16],
            deps_hash="merge02_jsonl",
            params_hash=f"count={cnt}",
            origin_machine="PC_FIXE",
            qualification_machine="PC_FIXE",
            priority=88,
            verification_mode="confrontation",
            target_artifact=str(merge02_zip),
            preconditions=[f"merge02_triage:{st}", f"rows={cnt}"],
            preserve_existing=True,
        )
        units_created += 1

    return {
        "queue_path": str(out_queue_path),
        "merge01_rows": m1_total,
        "merge01_by_status": by_status_m1,
        "merge02_rows": m2_total,
        "merge02_by_triage": by_triage_m2,
        "concordance_units_created": units_created,
    }


def compute_integral_brody_coverage(
    *,
    harness_root: pathlib.Path,
    discovery_path: pathlib.Path,
    scenarios_summary: dict[str, Any],
    merge_summary: dict[str, Any],
) -> dict[str, Any]:
    """Calcule le bilan exhaustif 10 états (découvert, analysé, dédupliqué, raccordé, exécutable, exécuté, qualifié, bloqué, indisponible, non encore analysé)."""
    d133 = json.loads(discovery_path.read_text(encoding="utf-8-sig")) if discovery_path.is_file() else {"sources": []}
    brody_sources = [s for s in d133.get("sources", []) if any(k in s["path"].lower() for k in ("brody", "x138", "f10", "cog", "sens", "merge", "obsidia"))]

    pc_fixe_brody = json.loads((harness_root / "queues" / "PC_FIXE" / "Brody_queue.json").read_text(encoding="utf-8-sig"))
    brody_items = pc_fixe_brody.get("items", {})
    by_state: dict[str, int] = {}
    for it in brody_items.values():
        st = str(it.get("state") or "UNKNOWN")
        by_state[st] = by_state.get(st, 0) + 1

    ex_dir = harness_root / "queues" / "PC_FIXE" / "brody_exhaustive"
    ex_total = 0
    ex_states: dict[str, int] = {}
    if ex_dir.is_dir():
        for qp in sorted(ex_dir.glob("*_queue.json")):
            qdata = json.loads(qp.read_text(encoding="utf-8-sig"))
            for it in qdata.get("items", {}).values():
                ex_total += 1
                st = str(it.get("state") or "UNKNOWN")
                ex_states[st] = ex_states.get(st, 0) + 1

    executed_count = by_state.get("PREUVE_EXISTANTE_VALIDE", 0) + by_state.get("TEST_ECHOUE", 0)
    qualified_count = by_state.get("PREUVE_EXISTANTE_VALIDE", 0)
    executable_count = by_state.get("TEST_DISPONIBLE_NON_EXECUTE", 0) + scenarios_summary.get("executable_scenarios", 0)
    blocked_count = (
        by_state.get("EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE", 0)
        + by_state.get("DEPENDANCE_MANQUANTE", 0)
        + scenarios_summary.get("blocked_unsafe", 0)
    )
    unavailable_count = by_state.get("TEST_ABSENT", 0) + ex_states.get("DEPENDANCE_MANQUANTE", 0)

    return {
        "schema": "obsidia/brody-integral-coverage/1",
        "generated_at": _utc_now(),
        "denominator_complete": False,
        "arbitrary_cap": None,
        "ten_state_summary": {
            "discovered_sources_pc_fixe": len(brody_sources),
            "discovered_test_files": scenarios_summary.get("test_files", 0),
            "discovered_collectable_scenarios": scenarios_summary.get("collectable_scenarios", 0),
            "discovered_merge_rows": merge_summary.get("merge01_rows", 0) + merge_summary.get("merge02_rows", 0),
            "analyzed_queue_items": len(brody_items) + ex_total,
            "deduplicated_merge_units": merge_summary.get("concordance_units_created", 0),
            "wired_items": len(brody_items) + ex_total + scenarios_summary.get("collectable_scenarios", 0),
            "executable_pending": executable_count,
            "executed_in_queues": executed_count,
            "qualified_valid_proofs": qualified_count,
            "blocked_or_authority_or_deps": blocked_count,
            "unavailable_or_missing_sources": unavailable_count,
            "not_yet_analyzed_external_sources": max(0, len(brody_sources) - 2),
        },
        "denominators_by_object_type": {
            "brody_queue_items": len(brody_items),
            "brody_queue_by_state": by_state,
            "exhaustive_12_queues_items": ex_total,
            "exhaustive_12_queues_by_state": ex_states,
            "collectable_scenarios": scenarios_summary,
            "merge_concordance_units": merge_summary,
        },
        "notes": [
            "denominator_complete reste False tant que les 184 autres sources PC_FIXE et les 14 sources manquantes ne sont pas integralement couvertes.",
            "OP32-B, F10_RF et P1 restent proteges et non interrompus.",
        ],
    }
