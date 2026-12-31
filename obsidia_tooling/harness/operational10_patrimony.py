"""Moteur générique OPERATIONAL-10 : découverte patrimoniale multi-machines, analyse scientifique sans exécution et fusion d'index (stdlib, 0 LLM)."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import subprocess
import time
import zipfile
from typing import Any

from .capitalisation import _utc_now
from .operational09_engine import classify_discovery_source_scope

PRIVATE_PATH_MARKERS = ("private", "secret", "credentials", ".env", ".obsidia_keys", "id_rsa", "token")
EXCLUDED_WALK_DIRS = {".git", ".venv", ".venv_vision_py311", "__pycache__", "node_modules", ".pytest_cache"}

MULTIDIMENSIONAL_DENOMINATOR_AXES = (
    "Patrimoine",
    "Architecture",
    "Capacites",
    "Mathematiques",
    "Scientifique",
    "Fonctionnelle",
    "Combinatoire",
    "Cognitive",
    "Memoire",
    "Qualification",
    "Temporelle",
    "Reunification",
    "Exploitation",
)

ORACLE_VALIDATION_STAGES = (
    "oracle_present",
    "oracle_structurally_valid",
    "oracle_independent",
    "oracle_executed",
    "oracle_consumed",
    "oracle_confronted_to_expectations",
)


def atomic_write_json(path: pathlib.Path, payload: Any) -> None:
    """Écriture atomique JSON UTF-8 sans BOM."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def is_private_or_secret_path(raw_path: str) -> bool:
    low = raw_path.lower()
    return any(m in low for m in PRIVATE_PATH_MARKERS)


def default_machine_roots(machine_id: str, home: pathlib.Path | None = None) -> list[pathlib.Path]:
    """Retourne les racines dynamiques par défaut selon le profil machine sans codage rigide d'un seul répertoire."""
    h = home or pathlib.Path.home()
    candidates = [
        h / "Desktop",
        h / "Downloads",
        h / "Documents",
        h / "obsidia-unified",
        h / "OBSIDIA_PATRIMOINE_BACKUP",
        h / "OBSIDIA_AUDIT_GLOBAL_01",
        h / "source",
    ]
    if machine_id.upper() == "PC_PORTABLE":
        candidates.extend([
            h / "OBSIDIA_HISTORICAL_RECOVERY_MASTER",
            h / "OBSIDIA_M1_M53_RUNTIME_RECOVERY",
            h / "OBSIDIA_UNIFIED",
        ])
    return [c for c in candidates if c.is_dir()]


def classify_shared_owner_breakdown(rel_path: str, scope: str) -> str:
    """Distingue le propriétaire fonctionnel sans assimilation automatique entre chantiers."""
    low = rel_path.lower().replace("\\", "/")
    if "obsidia-gps" in low or "/gps" in low:
        return "GPS_Defense_Aviation"
    if "obsidure" in low:
        return "Obsidure"
    if "education" in low or "/edu" in low or "wp30000" in low:
        return "Education"
    if "world_physique" in low or "world-physique" in low or "brody-wp" in low:
        return "World_Physique"
    if any(k in low for k in ("bridge", "adapter", "connector", "interface", "pont")):
        return "Ponts_et_Interfaces"
    if any(k in low for k in ("shared", "commun", "common", "periphery")):
        return "Organes_Partages"
    return scope


def _sha256_16_file(path: pathlib.Path, max_bytes: int = 8 * 1024 * 1024) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            h = hashlib.sha256()
            with path.open("rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    h.update(chunk)
            return h.hexdigest()[:16]
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def discover_patrimony_sources(
    *,
    machine_id: str,
    roots: list[pathlib.Path],
    registry_path: pathlib.Path,
    seed_discovery_path: pathlib.Path | None = None,
    fingerprint_cache_path: pathlib.Path | None = None,
    batch_size: int | None = None,
    deadline: float | None = None,
    stop_file: pathlib.Path | None = None,
    target_keywords: tuple[str, ...] = ("brody", "obsidia", "f10", "cog", "merge", "x138", "x144", "wp", "edu", "physique", "obsidure", "gps", "rf_"),
) -> dict[str, Any]:
    """Découvre dynamiquement répertoires, worktrees et archives ZIP sans plafond arbitraire ni lecture de secrets."""
    reg: dict[str, Any] = (
        json.loads(registry_path.read_text(encoding="utf-8-sig"))
        if registry_path.is_file()
        else {
            "schema": "obsidia/op10-patrimony-discovery/1",
            "machine_id": machine_id,
            "updated_at": _utc_now(),
            "sources": {},
            "archives": {},
            "total_files_scanned": 0,
            "total_bytes_scanned": 0,
        }
    )
    cache: dict[str, Any] = (
        json.loads(fingerprint_cache_path.read_text(encoding="utf-8-sig"))
        if (fingerprint_cache_path and fingerprint_cache_path.is_file())
        else {"schema": "obsidia/op10-fingerprint-cache/1", "entries": {}}
    )
    cache_entries = cache.setdefault("entries", {})

    candidate_dirs: list[str] = []
    candidate_zips: list[str] = []
    seen_c: set[str] = set()

    def _add_dir(p_str: str) -> None:
        if p_str not in seen_c and not is_private_or_secret_path(p_str):
            seen_c.add(p_str)
            candidate_dirs.append(p_str)

    if seed_discovery_path and seed_discovery_path.is_file():
        seed = json.loads(seed_discovery_path.read_text(encoding="utf-8-sig"))
        for item in seed.get("sources", []):
            if item.get("path"):
                _add_dir(str(item["path"]))

    for root in roots:
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            name_low = entry.name.lower()
            if is_private_or_secret_path(str(entry)):
                continue
            if entry.is_dir() and any(k in name_low for k in target_keywords):
                _add_dir(str(entry))
                # Découverte dynamique des sous-worktrees (ex: brody-wp*-isolated-*, WORKTREES/*)
                for sub in sorted(entry.iterdir()):
                    if sub.is_dir() and not is_private_or_secret_path(str(sub)):
                        sub_low = sub.name.lower()
                        if sub_low == "worktrees" or any(k in sub_low for k in ("brody-wp", "brody-image", "isolated", "checkout", "fixe_", "f10_rf", "merge")):
                            if sub_low == "worktrees":
                                for wt in sorted(sub.iterdir()):
                                    if wt.is_dir():
                                        _add_dir(str(wt))
                            else:
                                _add_dir(str(sub))
            elif entry.is_file() and name_low.endswith(".zip") and any(k in name_low for k in target_keywords):
                zstr = str(entry)
                if zstr not in seen_c:
                    seen_c.add(zstr)
                    candidate_zips.append(zstr)

    processed_now = 0
    reused_now = 0
    errors_now = 0
    current_source = ""
    sources_map = reg.setdefault("sources", {})
    archives_map = reg.setdefault("archives", {})

    for raw_dir in candidate_dirs:
        if (deadline is not None and time.monotonic() >= deadline) or (stop_file and stop_file.exists()):
            break
        if batch_size is not None and processed_now >= batch_size:
            break
        p = pathlib.Path(raw_dir)
        existing = sources_map.get(raw_dir)
        if existing and existing.get("status") in ("ANALYZED", "EXCLUDED_JARVIS_OPENJARVIS_EXCLUDED", "EXCLUDED_PRIVATE_LOCAL_ONLY"):
            reused_now += 1
            continue

        current_source = raw_dir
        scope = classify_discovery_source_scope(raw_dir)
        rec: dict[str, Any] = {
            "path": raw_dir,
            "machine_id": machine_id,
            "scope": scope,
            "partial_snapshot": "partiel" in raw_dir.lower(),
            "discovered_at": _utc_now(),
            "status": "ANALYZED",
            "py_files": 0,
            "test_files": 0,
            "data_files": 0,
            "bytes_total": 0,
            "git_branch": None,
            "git_commit": None,
            "owner_breakdown": {},
            "error": None,
        }
        if scope in ("Private_Local_Only", "Jarvis_OpenJarvis_Excluded"):
            rec["status"] = f"EXCLUDED_{scope.upper()}"
            sources_map[raw_dir] = rec
            processed_now += 1
            continue
        if not p.is_dir():
            rec["status"] = "SOURCE_ABSENT_LOCAL"
            sources_map[raw_dir] = rec
            processed_now += 1
            continue

        try:
            if (p / ".git").exists():
                b_p = subprocess.run(["git", "-C", str(p), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=8)
                c_p = subprocess.run(["git", "-C", str(p), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=8)
                rec["git_branch"] = b_p.stdout.strip() if b_p.returncode == 0 else None
                rec["git_commit"] = c_p.stdout.strip() if c_p.returncode == 0 else None

            owners: dict[str, int] = {}
            files_scanned = 0
            bytes_scanned = 0
            for rdir, dirs, files in os.walk(p, onerror=lambda _e: None):
                dirs[:] = [d for d in dirs if d not in EXCLUDED_WALK_DIRS and not is_private_or_secret_path(d)]
                for fn in files:
                    fp = pathlib.Path(rdir) / fn
                    if is_private_or_secret_path(str(fp)):
                        continue
                    files_scanned += 1
                    try:
                        sz = fp.stat().st_size
                    except OSError:
                        sz = 0
                    bytes_scanned += sz
                    low = fn.lower()
                    if low.endswith(".py"):
                        rec["py_files"] += 1
                        if fn.startswith("test_"):
                            rec["test_files"] += 1
                    elif low.endswith((".json", ".jsonl", ".csv", ".sqlite3", ".db", ".zip", ".md")):
                        rec["data_files"] += 1
                    rel = str(fp.relative_to(p))
                    own = classify_shared_owner_breakdown(rel, scope)
                    owners[own] = owners.get(own, 0) + 1
            rec["bytes_total"] = bytes_scanned
            rec["owner_breakdown"] = owners
            reg["total_files_scanned"] = int(reg.get("total_files_scanned", 0)) + files_scanned
            reg["total_bytes_scanned"] = int(reg.get("total_bytes_scanned", 0)) + bytes_scanned
            cache_entries[raw_dir] = {"machine_id": machine_id, "files": files_scanned, "bytes": bytes_scanned, "ts": _utc_now()}
        except Exception as exc:
            rec["status"] = "ERROR_HANDLED"
            rec["error"] = str(exc)[:300]
            errors_now += 1

        sources_map[raw_dir] = rec
        processed_now += 1
        reg["updated_at"] = _utc_now()
        atomic_write_json(registry_path, reg)
        if fingerprint_cache_path:
            atomic_write_json(fingerprint_cache_path, cache)

    for raw_zip in candidate_zips:
        if (deadline is not None and time.monotonic() >= deadline) or (stop_file and stop_file.exists()):
            break
        if batch_size is not None and processed_now >= batch_size:
            break
        if raw_zip in archives_map:
            reused_now += 1
            continue
        zp = pathlib.Path(raw_zip)
        current_source = raw_zip
        try:
            sz = zp.stat().st_size
            with zipfile.ZipFile(zp) as zf:
                names = [n for n in zf.namelist() if not is_private_or_secret_path(n)]
            archives_map[raw_zip] = {
                "path": raw_zip,
                "machine_id": machine_id,
                "scope": classify_discovery_source_scope(raw_zip),
                "size_bytes": sz,
                "sha256_16": _sha256_16_file(zp),
                "member_count": len(names),
                "sample_members": names[:25],
                "discovered_at": _utc_now(),
                "status": "ARCHIVE_INDEXED",
            }
            reg["total_bytes_scanned"] = int(reg.get("total_bytes_scanned", 0)) + sz
        except Exception as exc:
            archives_map[raw_zip] = {"path": raw_zip, "machine_id": machine_id, "status": "ARCHIVE_ERROR", "error": str(exc)[:200]}
            errors_now += 1
        processed_now += 1
        reg["updated_at"] = _utc_now()
        atomic_write_json(registry_path, reg)

    total_candidates = len(candidate_dirs) + len(candidate_zips)
    done_count = len(sources_map) + len(archives_map)
    return {
        "schema": "obsidia/op10-discovery-run/1",
        "machine_id": machine_id,
        "total_candidates_known": total_candidates,
        "sources_analyzed_cumulative": len(sources_map),
        "archives_indexed_cumulative": len(archives_map),
        "remaining_candidates": max(0, total_candidates - done_count),
        "processed_in_run": processed_now,
        "reused_in_run": reused_now,
        "errors_in_run": errors_now,
        "current_source": current_source,
        "total_files_scanned": reg.get("total_files_scanned", 0),
        "total_bytes_scanned": reg.get("total_bytes_scanned", 0),
    }


def analyze_patrimony_artifacts(
    *,
    discovery_registry_path: pathlib.Path,
    out_analysis_path: pathlib.Path,
    target_artifact_names: tuple[str, ...],
    deadline: float | None = None,
) -> dict[str, Any]:
    """Analyse les artefacts scientifiques (contrats, formules, oracles, expériences) sans lancer de test ni réécrire les sources."""
    reg = json.loads(discovery_registry_path.read_text(encoding="utf-8-sig")) if discovery_registry_path.is_file() else {"sources": {}, "archives": {}}
    found_artifacts: dict[str, list[dict[str, Any]]] = {name: [] for name in target_artifact_names}
    oracle_files_count = 0
    formula_contract_files = 0
    experiment_files_count = 0

    target_low = {n.lower(): n for n in target_artifact_names}

    for src_path, info in reg.get("sources", {}).items():
        if deadline is not None and time.monotonic() >= deadline:
            break
        if info.get("status") != "ANALYZED":
            continue
        sp = pathlib.Path(src_path)
        if not sp.is_dir():
            continue
        for rdir, dirs, files in os.walk(sp, onerror=lambda _e: None):
            dirs[:] = [d for d in dirs if d not in EXCLUDED_WALK_DIRS and not is_private_or_secret_path(d)]
            for fn in files:
                low = fn.lower()
                fp = pathlib.Path(rdir) / fn
                if is_private_or_secret_path(str(fp)):
                    continue
                if low in target_low:
                    canon = target_low[low]
                    found_artifacts[canon].append({
                        "path": str(fp),
                        "machine_id": info.get("machine_id"),
                        "scope": info.get("scope"),
                        "sha256_16": _sha256_16_file(fp),
                        "validation_note": "SHA256_ONLY_NOT_SCIENTIFIC_VALIDATION",
                    })
                if "oracle" in low or "scientific_oracles" in rdir.lower():
                    oracle_files_count += 1
                if "formula" in low or "contract" in low:
                    formula_contract_files += 1
                if any(k in low for k in ("ablation", "checkpoint", "experiment", "scorecard", "ledger", "metrics")):
                    experiment_files_count += 1

    missing_artifacts = [name for name, hits in found_artifacts.items() if not hits]
    summary = {
        "schema": "obsidia/op10-scientific-analysis/1",
        "analyzed_at": _utc_now(),
        "machine_id": reg.get("machine_id"),
        "target_artifacts_found_count": sum(1 for v in found_artifacts.values() if v),
        "target_artifacts_missing": missing_artifacts,
        "found_artifacts": found_artifacts,
        "oracle_files_detected": oracle_files_count,
        "formula_contract_files_detected": formula_contract_files,
        "experiment_artifact_files_detected": experiment_files_count,
        "oracle_stages_model": list(ORACLE_VALIDATION_STAGES),
        "scientific_rule": "SHA256_PRESENCE_IS_NOT_SCIENTIFIC_VALIDATION",
    }
    atomic_write_json(out_analysis_path, summary)
    return summary


def build_multidimensional_denominators(
    *,
    dimensions_values: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Construit les 13 dénominateurs distincts sans jamais fabriquer un pourcentage global unique."""
    out: dict[str, Any] = {"schema": "obsidia/op10-denominators/1", "dimensions": {}}
    for axis in MULTIDIMENSIONAL_DENOMINATOR_AXES:
        entry = dimensions_values.get(axis, {})
        complete = bool(entry.get("denominator_complete", False))
        out["dimensions"][axis] = {
            "measured": entry.get("measured", 0),
            "denominator": entry.get("denominator", "UNKNOWN_DENOMINATOR"),
            "denominator_complete": complete,
            "justification": entry.get("justification", "Inventaire partiel ou multi-machines en cours"),
        }
    return out


def export_patrimony_index(
    *,
    machine_id: str,
    discovery_registry_path: pathlib.Path,
    analysis_path: pathlib.Path | None,
    out_export_path: pathlib.Path,
) -> dict[str, Any]:
    """Exporte un index patrimonial sans secrets ni runtimes pour échange Portable <-> Fixe."""
    reg = json.loads(discovery_registry_path.read_text(encoding="utf-8-sig")) if discovery_registry_path.is_file() else {"sources": {}, "archives": {}}
    ana = json.loads(analysis_path.read_text(encoding="utf-8-sig")) if (analysis_path and analysis_path.is_file()) else {}
    payload = {
        "schema": "obsidia/op10-patrimony-export/1",
        "exported_at": _utc_now(),
        "machine_id": machine_id,
        "sources": reg.get("sources", {}),
        "archives": reg.get("archives", {}),
        "scientific_analysis": ana,
        "secrets_included": False,
    }
    atomic_write_json(out_export_path, payload)
    return {
        "export_path": str(out_export_path),
        "machine_id": machine_id,
        "sources_count": len(payload["sources"]),
        "archives_count": len(payload["archives"]),
    }


def merge_patrimony_indexes(
    *,
    base_merged_path: pathlib.Path,
    incoming_export_path: pathlib.Path,
) -> dict[str, Any]:
    """Fusionne non destructivement les index de deux machines en conservant la provenance machine distincte."""
    merged: dict[str, Any] = (
        json.loads(base_merged_path.read_text(encoding="utf-8-sig"))
        if base_merged_path.is_file()
        else {"schema": "obsidia/op10-patrimony-merged/1", "machines": {}, "entries_by_key": {}, "archives_by_key": {}}
    )
    inc = json.loads(incoming_export_path.read_text(encoding="utf-8-sig"))
    mid = str(inc.get("machine_id") or "UNKNOWN_MACHINE")
    merged["machines"][mid] = {
        "exported_at": inc.get("exported_at"),
        "sources_count": len(inc.get("sources", {})),
        "archives_count": len(inc.get("archives", {})),
    }
    added_sources = 0
    for spath, sinfo in inc.get("sources", {}).items():
        key = f"{mid}::{spath}"
        if key not in merged["entries_by_key"]:
            added_sources += 1
        merged["entries_by_key"][key] = sinfo
    added_archives = 0
    for apath, ainfo in inc.get("archives", {}).items():
        key = f"{mid}::{apath}"
        if key not in merged["archives_by_key"]:
            added_archives += 1
        merged["archives_by_key"][key] = ainfo
    merged["updated_at"] = _utc_now()
    atomic_write_json(base_merged_path, merged)
    return {
        "merged_path": str(base_merged_path),
        "machine_merged": mid,
        "added_sources": added_sources,
        "added_archives": added_archives,
        "total_merged_sources": len(merged["entries_by_key"]),
        "total_merged_archives": len(merged["archives_by_key"]),
    }
