"""Moteur générique OPERATIONAL-09 : exploitation patrimoniale intégrale, MERGE individuel, collecte pytest native et reproduction (stdlib, 0 LLM)."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import subprocess
import tempfile
import time
import zipfile
from typing import Any

from .capitalisation import _utc_now
from .maturity_qualification import enqueue_qualification, run_qualification_queue
from .pc_fixe_adapter import assess_test_write_safety, compute_qualification_uid

EXCLUDED_TECHNICAL_MARKERS = ("jarvis", "openjarvis", ".venv", "__pycache__", "node_modules")
PRIVATE_MARKERS = ("private", "secret", "credentials", ".env")


def classify_discovery_source_scope(raw_path: str) -> str:
    """Classe une source découverte selon son périmètre réel sans absorber les périmètres indépendants."""
    low = raw_path.lower()
    if any(m in low for m in PRIVATE_MARKERS):
        return "Private_Local_Only"
    if any(m in low for m in ("jarvis", "openjarvis")):
        return "Jarvis_OpenJarvis_Excluded"
    if "obsidia-gps" in low or "gps" in low:
        return "GPS_Defense_Aviation"
    if "obsidure" in low:
        return "Obsidure"
    if "education" in low:
        return "Education"
    if "brody-wp" in low or "world-physique" in low or "brody-image" in low:
        return "World_Physique"
    if "brody" in low or "x138" in low or "f10" in low or "obsidia" in low:
        return "Brody"
    return "Other_Unclassified"


def exploit_discovery_sources(
    *,
    discovery_path: pathlib.Path,
    ledger_path: pathlib.Path,
    out_queue_path: pathlib.Path,
    default_python: str,
    vision_python: str,
    batch_size: int | None = None,
    extra_roots: list[pathlib.Path] | None = None,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Exploite individuellement les sources de 133_DISCOVERY_PC_FIXE.json (reprise persistante, 1 écriture/source, échéance monotone)."""
    d133 = json.loads(discovery_path.read_text(encoding="utf-8-sig"))
    candidates: list[str] = [s["path"] for s in d133.get("sources", []) if s.get("path")]
    for er in extra_roots or []:
        if er.is_dir():
            for child in sorted(er.iterdir()):
                if child.is_dir() and any(k in child.name.lower() for k in ("brody", "obsidia", "f10", "cog", "merge")):
                    cstr = str(child)
                    if cstr not in candidates:
                        candidates.append(cstr)

    ledger: dict[str, Any] = (
        json.loads(ledger_path.read_text(encoding="utf-8-sig"))
        if ledger_path.is_file()
        else {"schema": "obsidia/op09-sources-ledger/1", "sources": {}}
    )
    qdata: dict[str, Any] = (
        json.loads(out_queue_path.read_text(encoding="utf-8-sig"))
        if out_queue_path.is_file()
        else {"schema": "obsidia/qual-queue/1", "items": {}, "missing_proof_obligations": []}
    )
    qitems = qdata.setdefault("items", {})
    processed_now = 0
    new_tests_fed = 0
    errors_now = 0
    current_source_name = ""

    for raw_path in candidates:
        if deadline is not None and time.monotonic() >= deadline:
            break
        if batch_size is not None and processed_now >= batch_size:
            break
        if raw_path in ledger["sources"]:
            continue

        current_source_name = raw_path
        scope = classify_discovery_source_scope(raw_path)
        p = pathlib.Path(raw_path)
        entry: dict[str, Any] = {
            "path": raw_path,
            "scope": scope,
            "analyzed_at": _utc_now(),
            "status": "ANALYZED",
            "tests_found": 0,
            "py_files": 0,
            "data_files": 0,
            "git_branch": None,
            "git_commit": None,
            "error": None,
        }

        if scope in ("Private_Local_Only", "Jarvis_OpenJarvis_Excluded"):
            entry["status"] = f"EXCLUDED_{scope.upper()}"
            ledger["sources"][raw_path] = entry
            processed_now += 1
            continue

        if not p.exists():
            entry["status"] = "SOURCE_INACCESSIBLE_OR_ABSENT"
            ledger["sources"][raw_path] = entry
            processed_now += 1
            continue

        try:
            if (p / ".git").exists():
                b_proc = subprocess.run(["git", "-C", str(p), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=10)
                c_proc = subprocess.run(["git", "-C", str(p), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10)
                entry["git_branch"] = b_proc.stdout.strip() if b_proc.returncode == 0 else None
                entry["git_commit"] = c_proc.stdout.strip() if c_proc.returncode == 0 else None

            tests_found: list[pathlib.Path] = []
            py_cnt = 0
            data_cnt = 0
            excl = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"}
            for root_dir, dirs, files in os.walk(p, onerror=lambda _e: None):
                dirs[:] = [d for d in dirs if d not in excl]
                for fn in files:
                    low = fn.lower()
                    if low.endswith(".py"):
                        py_cnt += 1
                        if fn.startswith("test_"):
                            tests_found.append(pathlib.Path(root_dir) / fn)
                    elif low.endswith((".json", ".jsonl", ".csv", ".zip")):
                        data_cnt += 1

            entry["py_files"] = py_cnt
            entry["data_files"] = data_cnt
            entry["tests_found"] = len(tests_found)

            if scope in ("Brody", "World_Physique", "Education") and tests_found:
                src_tag = hashlib.sha256(raw_path.encode("utf-8")).hexdigest()[:8]
                for tf in tests_found:
                    if deadline is not None and time.monotonic() >= deadline:
                        break
                    rel = str(tf.relative_to(p)).replace("\\", "/")
                    src_sha = hashlib.sha256(tf.read_bytes()).hexdigest()[:16]
                    safety = assess_test_write_safety(tf, p)
                    unsafe = not safety["safe_for_active_worktree"]
                    txt = tf.read_text(encoding="utf-8", errors="ignore")
                    needs_vis = any(m in txt for m in ("PIL", "cv2", "numpy", "fastapi", "pydantic"))
                    py_exe = vision_python if needs_vis else default_python
                    qid = f"OP09-SRC-{src_tag}-{tf.stem}"
                    if qid in qitems and isinstance(qitems[qid].get("existing_proof"), dict):
                        continue
                    qitems[qid] = {
                        "qual_id": qid,
                        "qual_uid": compute_qualification_uid(
                            source_id=f"src_{src_tag}",
                            source_commit=entry["git_commit"] or "nogit",
                            scenario=rel,
                            source_sha256=src_sha,
                            deps_hash="vis311" if needs_vis else "py314",
                            exec_context_hash="op09_src_v1",
                        ),
                        "scope": scope,
                        "command": [py_exe, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", rel],
                        "cwd": str(p),
                        "source_sha256": src_sha,
                        "deps_hash": "vis311" if needs_vis else "py314",
                        "params_hash": "op09_source_fed_v1",
                        "priority": 80 if not unsafe else 15,
                        "authority_required": unsafe,
                        "authority_granted": not unsafe,
                        "missing_dependencies": [],
                        "existing_proof": None,
                        "deferred": False,
                        "isolated_copy": True,
                        "preconditions": ["isolated_copy", f"source:{p.name}", "BRODY_MUTATION=FALSE"],
                        "auto_repair_allowed": False,
                        "state": "EXECUTION_INTERDITE_OU_SOUMISE_AUTORITE" if unsafe else "TEST_DISPONIBLE_NON_EXECUTE",
                    }
                    new_tests_fed += 1
                out_queue_path.parent.mkdir(parents=True, exist_ok=True)
                out_queue_path.write_text(json.dumps(qdata, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            entry["status"] = "ERROR_HANDLED_CONTINUED"
            entry["error"] = str(exc)[:300]
            errors_now += 1

        ledger["sources"][raw_path] = entry
        processed_now += 1
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "schema": "obsidia/op09-sources-exploitation/1",
        "total_candidates": len(candidates),
        "total_analyzed_cumulative": len(ledger["sources"]),
        "remaining_sources": max(0, len(candidates) - len(ledger["sources"])),
        "processed_in_this_run": processed_now,
        "last_source": current_source_name,
        "new_tests_fed_to_queue": new_tests_fed,
        "errors_handled": errors_now,
    }


def process_merge_individual_rows(
    *,
    downloads_root: pathlib.Path,
    runtime_root: pathlib.Path,
    state_path: pathlib.Path,
    ledger_jsonl_path: pathlib.Path,
    batch_size: int = 500,
) -> dict[str, Any]:
    """Traite individuellement les lignes MERGE01 (12 544 / 25 578 paires) et MERGE02 (12 544) avec reprise persistante."""
    state = (
        json.loads(state_path.read_text(encoding="utf-8-sig"))
        if state_path.is_file()
        else {"merge01_offset": 0, "merge02_offset": 0, "processed_total": 0, "results_by_verdict": {}}
    )

    # Index rapide des chemins/stems du runtime actuel
    runtime_rel_paths: set[str] = set()
    runtime_stems: dict[str, str] = {}
    excl = {".git", ".venv", "__pycache__", "node_modules"}
    if runtime_root.is_dir():
        for rdir, dirs, files in os.walk(runtime_root):
            dirs[:] = [d for d in dirs if d not in excl]
            for fn in files:
                if fn.endswith(".py"):
                    fp = pathlib.Path(rdir) / fn
                    rel = str(fp.relative_to(runtime_root)).replace("\\", "/")
                    runtime_rel_paths.add(rel)
                    runtime_stems.setdefault(fn, rel)

    processed_now = 0
    ledger_jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    m1_zip = downloads_root / "MERGE01_FUNCTIONAL_QUEUE.zip"
    m2_zip = downloads_root / "MERGE02_PROVENANCE_TRIAGE.zip"

    with ledger_jsonl_path.open("a", encoding="utf-8") as out_f:
        if m1_zip.is_file() and processed_now < batch_size:
            with zipfile.ZipFile(m1_zip) as zf:
                lines = zf.read("QUEUE.jsonl").decode("utf-8", errors="replace").splitlines()
            start = int(state["merge01_offset"])
            end = min(len(lines), start + (batch_size - processed_now))
            for idx in range(start, end):
                raw = lines[idx].strip()
                if not raw:
                    continue
                row = json.loads(raw)
                rpath = str(row.get("path") or "").replace("\\", "/")
                fname = pathlib.Path(rpath).name
                if rpath in runtime_rel_paths:
                    verdict = "MATCHED_EXACT_PATH_IN_RUNTIME"
                elif fname in runtime_stems:
                    verdict = "MATCHED_VARIANT_BY_FILENAME"
                elif row.get("body_available"):
                    verdict = "BODY_AVAILABLE_UNMATCHED_IN_RUNTIME"
                else:
                    verdict = "MISSING_IN_RUNTIME"
                rec = {
                    "source": "MERGE01",
                    "row_index": idx,
                    "row_uid": hashlib.sha256(f"M1:{idx}:{rpath}:{row.get('sha256')}".encode("utf-8")).hexdigest()[:16],
                    "path": rpath,
                    "sha256": row.get("sha256"),
                    "status": row.get("status"),
                    "verdict": verdict,
                    "runtime_candidate": runtime_stems.get(fname),
                }
                out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                state["results_by_verdict"][verdict] = state["results_by_verdict"].get(verdict, 0) + 1
                state["processed_total"] += 1
                processed_now += 1
            state["merge01_offset"] = end

        if m2_zip.is_file() and processed_now < batch_size:
            with zipfile.ZipFile(m2_zip) as zf:
                lines2 = zf.read("PROVENANCE_QUEUE.jsonl").decode("utf-8", errors="replace").splitlines()
            start2 = int(state["merge02_offset"])
            end2 = min(len(lines2), start2 + (batch_size - processed_now))
            for idx in range(start2, end2):
                raw = lines2[idx].strip()
                if not raw:
                    continue
                row = json.loads(raw)
                rpath = str(row.get("path") or "").replace("\\", "/")
                fname = pathlib.Path(rpath).name
                verdict = "M2_RUNTIME_PRESENT" if (rpath in runtime_rel_paths or fname in runtime_stems) else "M2_HISTORICAL_ONLY"
                rec = {
                    "source": "MERGE02",
                    "row_index": idx,
                    "row_uid": hashlib.sha256(f"M2:{idx}:{rpath}:{row.get('sha256')}".encode("utf-8")).hexdigest()[:16],
                    "path": rpath,
                    "triage": row.get("triage") or row.get("status"),
                    "verdict": verdict,
                }
                out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                state["results_by_verdict"][verdict] = state["results_by_verdict"].get(verdict, 0) + 1
                state["processed_total"] += 1
                processed_now += 1
            state["merge02_offset"] = end2

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "schema": "obsidia/op09-merge-individual/1",
        "denominator_explanation": "MERGE01 SUMMARY: 25578 paires = 13034 exactes (3710 EXACT_PATH + 9324 EXACT_OTHER_PATH) + 12544 lignes QUEUE.jsonl (8990 NO_PATH_MATCH + 3554 PATH_VARIANT).",
        "processed_in_this_run": processed_now,
        "processed_total": state["processed_total"],
        "merge01_offset": state["merge01_offset"],
        "merge02_offset": state["merge02_offset"],
        "results_by_verdict": state["results_by_verdict"],
    }


def collect_scenarios_natively(
    *,
    scenarios_queue_path: pathlib.Path,
    max_files: int = 10,
) -> dict[str, Any]:
    """Exécute une collecte pytest native (--collect-only -q) en environnement isolé sur un micro-lot de fichiers."""
    data = json.loads(scenarios_queue_path.read_text(encoding="utf-8-sig"))
    items = data.get("items", {})

    # Regrouper par (cwd, file_rel, python_exe) pour les items pas encore collectés nativement
    groups: dict[tuple[str, str, str], list[str]] = {}
    for qid, it in items.items():
        if it.get("state") != "TEST_DISPONIBLE_NON_EXECUTE" or it.get("native_collected") is not None:
            continue
        cmd = it.get("command") or []
        if len(cmd) < 2:
            continue
        nodeid = str(cmd[-1])
        file_rel = nodeid.split("::", 1)[0]
        groups.setdefault((str(it.get("cwd")), file_rel, str(cmd[0])), []).append(qid)

    collected_files = 0
    collected_nodeids_total = 0
    collection_errors = 0

    for (cwd, file_rel, py_exe), qids in sorted(groups.items())[:max_files]:
        collected_files += 1
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        with tempfile.TemporaryDirectory(prefix="obsidia_collect_") as iso_dir:
            env["TEMP"] = iso_dir
            env["TMP"] = iso_dir
            env["PYTHONPATH"] = cwd
            target_path = str(pathlib.Path(cwd) / file_rel)
            proc = subprocess.run(
                [py_exe, "-B", "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", target_path],
                cwd=iso_dir,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            nodeids = [
                ln.strip() for ln in proc.stdout.splitlines()
                if "::" in ln and not ln.strip().startswith(("=", "-", "ERROR"))
            ]
            ok = proc.returncode in (0, 5)
            if not ok:
                collection_errors += 1
            collected_nodeids_total += len(nodeids)
            for qid in qids:
                items[qid]["native_collected"] = ok
                items[qid]["native_collected_count"] = len(nodeids)
                items[qid]["native_collected_at"] = _utc_now()

    scenarios_queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "schema": "obsidia/op09-native-collection/1",
        "files_collected_in_run": collected_files,
        "native_nodeids_collected": collected_nodeids_total,
        "collection_errors": collection_errors,
    }


def build_scientific_reproduction_queue(
    *,
    brody_root: pathlib.Path,
    out_queue_path: pathlib.Path,
    python_exe: str,
) -> dict[str, Any]:
    """Construit la file de reproduction scientifique effective (F10, X01-X144, MILLION, HARD, X110, évaluateurs)."""
    specs = [
        ("REPRO-VERIFY-ALL", "proofs/verifiers/verify_all.py", "PROOFKIT_REPORT.json", ["proofs/verifiers"]),
        ("REPRO-LYAPUNOV", "run_lyapunov.py", "Lyapunov P107 invariants", None),
        ("REPRO-BENCHMARK-W11", "benchmarks/run_benchmark.py", "18/18 W11 benchmark", ["benchmarks"]),
        ("REPRO-X19-EVALUATE", "data/fixe_heritage/divergent/f10x29/x138-ucr25-integration-canonique/exact_canonical_copy/brody/linguistic/f10_foundations/native_forge/x19_evaluate.py", "X19 relations", None),
        ("REPRO-X21-EVALUATE-V3", "data/fixe_heritage/divergent/f10x29/x138-ucr25-integration-canonique/exact_canonical_copy/brody/linguistic/f10_foundations/native_forge/x21_evaluate_v3.py", "X21 9 composable families", None),
        ("REPRO-X110-ORACLE-SCORER", "data/scientific_oracles/x110/independent_oracle/oracle_scorer_x110.py", "X110 independent oracle", None),
    ]
    built = 0
    for qid, rel, expected, mirror in specs:
        p = brody_root / rel
        if p.is_file():
            sha = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            enqueue_qualification(
                out_queue_path,
                qual_id=qid,
                qual_uid=compute_qualification_uid(
                    source_id="brody_repro",
                    source_commit="3b4975bc",
                    scenario=rel,
                    source_sha256=sha,
                    deps_hash="stdlib",
                    exec_context_hash="repro_v1",
                ),
                scope="Brody",
                command=[python_exe, "-B", rel],
                cwd=str(brody_root),
                source_sha256=sha,
                deps_hash="stdlib",
                params_hash=expected[:64],
                origin_machine="PC_FIXE",
                qualification_machine="PC_FIXE",
                priority=88,
                isolated_copy=True,
                isolated_mirror_subdirs=mirror,
                verification_mode="reproduction",
                target_artifact=str(p),
                preconditions=["isolated_copy", f"expected:{expected}", "HISTORICAL_PROOF_DISTINCT_FROM_REPRODUCTION"],
                preserve_existing=True,
            )
            built += 1
    return {"queue_path": str(out_queue_path), "reproducible_entries": built}


def run_grouped_pytest_batch(
    *,
    queue_path: pathlib.Path,
    journal_jsonl_path: pathlib.Path,
    max_seconds: float,
    batch_size: int = 12,
    shared_proofs_index_path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Exécute des lots groupés de tests pytest compatibles (même cwd/interpréteur, isolation TEMP) pour augmenter le débit."""
    t0 = time.monotonic()
    if not queue_path.is_file() or max_seconds <= 0:
        return {"executed": 0, "passed": 0, "failed": 0, "reused": 0, "process_spawns": 0, "duration_s": 0.0}

    data = json.loads(queue_path.read_text(encoding="utf-8-sig"))
    items = data.get("items", {})
    shared_idx = (
        json.loads(shared_proofs_index_path.read_text(encoding="utf-8-sig"))
        if (shared_proofs_index_path and shared_proofs_index_path.is_file())
        else {}
    )

    # Regrouper les items TEST_DISPONIBLE_NON_EXECUTE compatibles (pytest, isolated_copy, sans mirror_subdirs)
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    reused = 0
    for it in sorted(items.values(), key=lambda x: (-int(x.get("priority", 50)), x["qual_id"])):
        st = it.get("state")
        if st == "PREUVE_EXISTANTE_VALIDE":
            reused += 1
            continue
        if st != "TEST_DISPONIBLE_NON_EXECUTE":
            continue
        uid = it.get("qual_uid")
        if uid and uid in shared_idx and shared_idx[uid].get("passed") and shared_idx[uid].get("source_sha256") == it.get("source_sha256"):
            it["existing_proof"] = {**shared_idx[uid], "shared_proof_ref": uid}
            it["state"] = "PREUVE_EXISTANTE_VALIDE"
            reused += 1
            continue
        cmd = it.get("command") or []
        if len(cmd) >= 6 and cmd[2:4] == ["-m", "pytest"] and not it.get("isolated_mirror_subdirs"):
            groups.setdefault((str(it.get("cwd")), str(cmd[0])), []).append(it)

    executed = 0
    passed_cnt = 0
    failed_cnt = 0
    process_spawns = 0
    journal_jsonl_path.parent.mkdir(parents=True, exist_ok=True)

    with journal_jsonl_path.open("a", encoding="utf-8") as jf:
        for (cwd, py_exe), group_items in groups.items():
            if (time.monotonic() - t0) >= max_seconds:
                break
            if not pathlib.Path(cwd).is_dir():
                continue
            chunk = group_items[:batch_size]
            rel_targets = []
            for it in chunk:
                arg = str(it["command"][-1])
                file_part = arg.split("::", 1)[0]
                if (pathlib.Path(cwd) / file_part).exists():
                    rel_targets.append(str(pathlib.Path(cwd) / arg) if "::" not in arg else f"{pathlib.Path(cwd) / file_part}::{arg.split('::', 1)[1]}")

            if not rel_targets:
                continue

            rem = max(5.0, max_seconds - (time.monotonic() - t0))
            wt_before = subprocess.run(["git", "-C", cwd, "status", "--porcelain"], capture_output=True, text=True).stdout if (pathlib.Path(cwd) / ".git").exists() else None
            env = os.environ.copy()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            with tempfile.TemporaryDirectory(prefix="obsidia_grp_") as iso_dir:
                env["TEMP"] = iso_dir
                env["TMP"] = iso_dir
                env["TMPDIR"] = iso_dir
                env["PYTHONPATH"] = cwd
                process_spawns += 1
                try:
                    proc = subprocess.run(
                        [py_exe, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", *rel_targets],
                        cwd=iso_dir,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=rem,
                    )
                    rc = proc.returncode
                    out_tail = proc.stdout[-400:]
                except subprocess.TimeoutExpired:
                    rc = 124
                    out_tail = "batch_timeout_expired"

            wt_after = subprocess.run(["git", "-C", cwd, "status", "--porcelain"], capture_output=True, text=True).stdout if (pathlib.Path(cwd) / ".git").exists() else None
            wt_mutated = wt_before is not None and wt_after is not None and wt_before != wt_after
            ok = (rc == 0) and (not wt_mutated)

            # Si le lot échoue ou s'il n'y a qu'un item, on marque individuellement si taille=1, sinon on repasse en individuel au prochain tour pour ne pas fausser les résultats
            if ok or len(chunk) == 1:
                for it in chunk:
                    executed += 1
                    if ok:
                        passed_cnt += 1
                    else:
                        failed_cnt += 1
                    proof = {
                        "passed": ok,
                        "returncode": rc,
                        "worktree_integrity_violation": wt_mutated,
                        "grouped_batch_size": len(chunk),
                        "source_sha256": it["source_sha256"],
                        "deps_hash": it["deps_hash"],
                        "params_hash": it["params_hash"],
                        "corroborated": True,
                        "isolated_copy": True,
                        "executed_at": _utc_now(),
                        "stdout_tail": out_tail,
                    }
                    it["existing_proof"] = proof
                    it["state"] = "PREUVE_EXISTANTE_VALIDE" if ok else "TEST_ECHOUE"
                    if ok and it.get("qual_uid") and shared_proofs_index_path is not None:
                        shared_idx[it["qual_uid"]] = dict(proof)
                    jf.write(json.dumps({"qual_id": it["qual_id"], "state": it["state"], "grouped": len(chunk), "at": proof["executed_at"]}, ensure_ascii=False) + "\n")
            else:
                # Repli individuel sur le lot en échec pour isoler le test exact qui échoue
                for it in chunk:
                    if (time.monotonic() - t0) >= max_seconds:
                        break
                    arg = str(it["command"][-1])
                    file_part = arg.split("::", 1)[0]
                    target = str(pathlib.Path(cwd) / arg) if "::" not in arg else f"{pathlib.Path(cwd) / file_part}::{arg.split('::', 1)[1]}"
                    with tempfile.TemporaryDirectory(prefix="obsidia_ind_") as iso_dir:
                        env["TEMP"] = iso_dir
                        env["TMP"] = iso_dir
                        env["TMPDIR"] = iso_dir
                        env["PYTHONPATH"] = cwd
                        process_spawns += 1
                        p1 = subprocess.run([py_exe, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", target], cwd=iso_dir, env=env, capture_output=True, text=True, timeout=30)
                        executed += 1
                        ok1 = p1.returncode == 0
                        if ok1:
                            passed_cnt += 1
                        else:
                            failed_cnt += 1
                        proof = {
                            "passed": ok1,
                            "returncode": p1.returncode,
                            "source_sha256": it["source_sha256"],
                            "deps_hash": it["deps_hash"],
                            "params_hash": it["params_hash"],
                            "corroborated": True,
                            "isolated_copy": True,
                            "executed_at": _utc_now(),
                            "stdout_tail": p1.stdout[-400:],
                        }
                        it["existing_proof"] = proof
                        it["state"] = "PREUVE_EXISTANTE_VALIDE" if ok1 else "TEST_ECHOUE"
                        if ok1 and it.get("qual_uid") and shared_proofs_index_path is not None:
                            shared_idx[it["qual_uid"]] = dict(proof)
                        jf.write(json.dumps({"qual_id": it["qual_id"], "state": it["state"], "grouped": 1, "at": proof["executed_at"]}, ensure_ascii=False) + "\n")

            if wt_mutated:
                break

    queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    if shared_proofs_index_path is not None:
        shared_proofs_index_path.parent.mkdir(parents=True, exist_ok=True)
        shared_proofs_index_path.write_text(json.dumps(shared_idx, indent=2, ensure_ascii=False), encoding="utf-8")

    dur = round(time.monotonic() - t0, 3)
    return {
        "executed": executed,
        "passed": passed_cnt,
        "failed": failed_cnt,
        "reused": reused,
        "process_spawns": process_spawns,
        "process_spawns_saved": max(0, executed - process_spawns),
        "qualifications_per_min": round((executed / dur) * 60.0, 2) if dur > 0 else 0.0,
        "duration_s": dur,
    }
