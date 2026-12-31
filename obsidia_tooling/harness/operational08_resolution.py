"""Moteur générique HARNESS OPERATIONAL-08 : résolution autonome contrôlée et requalification incrémentale (stdlib, 0 LLM)."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
from typing import Any

from .capitalisation import _utc_now
from .maturity_qualification import run_qualification_queue
from .pc_fixe_adapter import IMPORT_TO_PIP_PACKAGE, parse_requirements_constraints

ATTESTED_PYPI_PACKAGES: dict[str, dict[str, str]] = {
    "PIL": {"pip": "pillow", "py_compat": "3.11-3.14", "license": "HPND", "disk_mb": "15"},
    "cv2": {"pip": "opencv-python-headless", "py_compat": "3.11-3.13", "license": "Apache-2.0", "disk_mb": "90"},
    "numpy": {"pip": "numpy", "py_compat": "3.11-3.14", "license": "BSD-3-Clause", "disk_mb": "40"},
    "torch": {"pip": "torch", "py_compat": "3.11-3.13", "license": "BSD-3-Clause", "disk_mb": "800"},
    "fastapi": {"pip": "fastapi", "py_compat": "3.11-3.14", "license": "MIT", "disk_mb": "5"},
    "pydantic": {"pip": "pydantic", "py_compat": "3.11-3.14", "license": "MIT", "disk_mb": "10"},
    "httpx": {"pip": "httpx", "py_compat": "3.11-3.14", "license": "BSD-3-Clause", "disk_mb": "5"},
    "requests": {"pip": "requests", "py_compat": "3.11-3.14", "license": "Apache-2.0", "disk_mb": "3"},
    "yaml": {"pip": "pyyaml", "py_compat": "3.11-3.14", "license": "MIT", "disk_mb": "2"},
    "click": {"pip": "click", "py_compat": "3.11-3.14", "license": "BSD-3-Clause", "disk_mb": "2"},
    "pytest_asyncio": {"pip": "pytest-asyncio", "py_compat": "3.11-3.14", "license": "Apache-2.0", "disk_mb": "2"},
    "uvicorn": {"pip": "uvicorn[standard]", "py_compat": "3.11-3.14", "license": "BSD-3-Clause", "disk_mb": "8"},
}

FORBIDDEN_ENV_MARKERS = ("jarvis", "openjarvis")


def normalize_portable_path(raw_path: str, *, home_dir: pathlib.Path | None = None) -> str:
    """Normalise les chemins Windows/POSIX et remplace les anciens préfixes C:\\Users\\User\\."""
    home = str(home_dir or pathlib.Path.home()).replace("\\", "/")
    norm = raw_path.replace("\\", "/")
    for legacy_prefix in ("C:/Users/User", "C:/Users/Aubin"):
        if norm.lower().startswith(legacy_prefix.lower()):
            norm = home + norm[len(legacy_prefix):]
            break
    return norm


def deduplicate_anomalies(
    *,
    machine_triages: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Déduplique les anomalies inter-machines en conservant chaque provenance et variante historique."""
    groups: dict[str, dict[str, Any]] = {}
    total_raw = 0
    for machine_id, triage in machine_triages.items():
        for bucket, items in triage.get("triage_queues", {}).items():
            for it in items:
                total_raw += 1
                qid = str(it.get("qual_id") or "")
                cause = str(it.get("cause") or "cause_indeterminee")
                scope = str(it.get("scope") or "Unknown")
                key = f"{cause}:{scope}:{qid}"
                g = groups.setdefault(
                    key,
                    {
                        "canonical_key": key,
                        "cause": cause,
                        "scope": scope,
                        "qual_id": qid,
                        "triage_bucket": bucket,
                        "machines": [],
                        "variants": [],
                    },
                )
                if machine_id not in g["machines"]:
                    g["machines"].append(machine_id)
                g["variants"].append({"machine": machine_id, "state": it.get("state"), "evidence": it.get("evidence")})

    return {
        "schema": "obsidia/op08-deduplicated-anomalies/1",
        "total_raw_anomalies": total_raw,
        "distinct_canonical_groups": len(groups),
        "groups": list(groups.values()),
    }


def _is_local_module(mod_name: str, source_roots: list[pathlib.Path]) -> str | None:
    """Vérifie si un import manquant correspond à un module local du repo (scripts/, apps/, tools/, etc.)."""
    for root in source_roots:
        if not root.is_dir():
            continue
        for sub in ("", "scripts", "apps", "tools", "periphery", "brody", "scripts/gates", "scripts/kernel"):
            cand_dir = root / sub if sub else root
            if (cand_dir / f"{mod_name}.py").is_file() or (cand_dir / mod_name).is_dir():
                return str((cand_dir / f"{mod_name}.py") if (cand_dir / f"{mod_name}.py").is_file() else (cand_dir / mod_name))
    return None


def analyze_and_group_dependencies(
    *,
    queues_dirs: dict[str, pathlib.Path],
    requirements_files: list[pathlib.Path],
    source_roots: list[pathlib.Path],
) -> dict[str, Any]:
    """Regroupe les dépendances manquantes par bibliothèque, compatibilité, chantier, machine et provenance."""
    constraints = parse_requirements_constraints(requirements_files)
    grouped: dict[str, dict[str, Any]] = {}
    local_module_resolutions: dict[str, dict[str, Any]] = {}
    missing_sources: list[str] = []

    for machine_id, qdir in queues_dirs.items():
        if not qdir.is_dir():
            continue
        for qp in sorted(qdir.glob("*_queue.json")):
            data = json.loads(qp.read_text(encoding="utf-8-sig"))
            for it in data.get("items", {}).values():
                scope = str(it.get("scope") or qp.stem.replace("_queue", ""))
                qid = str(it.get("qual_id") or "")
                for dep in it.get("missing_dependencies") or []:
                    if dep.startswith("SOURCE_INTROUVABLE:") or dep.startswith("SCIENTIFIC_SOURCE_MISSING:") or dep.startswith("MISSING_SOURCE:"):
                        if dep not in missing_sources:
                            missing_sources.append(dep)
                        continue
                    if not dep.startswith("python_pkg:"):
                        continue
                    mod = dep.split(":", 1)[1]
                    local_hit = _is_local_module(mod, source_roots)
                    if local_hit and mod not in ATTESTED_PYPI_PACKAGES:
                        entry = local_module_resolutions.setdefault(
                            mod,
                            {"module": mod, "resolved_local_path": local_hit, "scopes": [], "blocked_count": 0},
                        )
                        if scope not in entry["scopes"]:
                            entry["scopes"].append(scope)
                        entry["blocked_count"] += 1
                        continue

                    meta = ATTESTED_PYPI_PACKAGES.get(mod)
                    pip_name = meta["pip"] if meta else IMPORT_TO_PIP_PACKAGE.get(mod, mod)
                    spec = constraints.get(pip_name.lower(), pip_name)
                    g = grouped.setdefault(
                        mod,
                        {
                            "library": mod,
                            "pip_package": pip_name,
                            "version_spec": spec,
                            "python_compatibility": meta["py_compat"] if meta else "UNKNOWN",
                            "target_venv": ".venv_vision_py311" if mod in ("PIL", "cv2", "numpy", "torch", "fastapi", "pydantic", "httpx", "uvicorn") else "UNRESOLVED_PROVENANCE",
                            "attested_pypi": meta is not None,
                            "license": meta["license"] if meta else "UNKNOWN",
                            "estimated_disk_mb": int(meta["disk_mb"]) if meta else 0,
                            "chantiers": [],
                            "machines": [],
                            "blocked_qualifications": [],
                        },
                    )
                    if scope not in g["chantiers"]:
                        g["chantiers"].append(scope)
                    if machine_id not in g["machines"]:
                        g["machines"].append(machine_id)
                    g["blocked_qualifications"].append(qid)

    for g in grouped.values():
        g["blocked_count"] = len(g["blocked_qualifications"])
        g["blocked_qualifications"] = g["blocked_qualifications"][:20]

    return {
        "schema": "obsidia/op08-dependency-groups/1",
        "attested_pypi_groups": {k: v for k, v in grouped.items() if v["attested_pypi"]},
        "unattested_or_uncertain": {k: v for k, v in grouped.items() if not v["attested_pypi"]},
        "local_module_resolutions": local_module_resolutions,
        "missing_sources_count": len(missing_sources),
        "missing_sources": missing_sources,
    }


def install_controlled_venv(
    *,
    python_cmd: list[str],
    venv_path: pathlib.Path,
    packages: list[str],
    include_pytest: bool = True,
) -> dict[str, Any]:
    """Crée un environnement virtuel isolé dédié et installe uniquement des paquets PyPI attestés (0 pip global)."""
    venv_str = str(venv_path).lower()
    if any(m in venv_str for m in FORBIDDEN_ENV_MARKERS):
        raise ValueError(f"Refusing forbidden environment path: {venv_path}")

    t0 = time.monotonic()
    created = False
    venv_py = venv_path / "Scripts" / "python.exe"
    if not venv_py.exists():
        proc_create = subprocess.run([*python_cmd, "-m", "venv", str(venv_path)], capture_output=True, text=True)
        if proc_create.returncode != 0:
            return {"ok": False, "stage": "venv_create", "stderr": proc_create.stderr[-600:]}
        created = True

    install_list = list(packages)
    if include_pytest and "pytest" not in install_list:
        install_list.insert(0, "pytest>=8.0.0")

    proc_inst = subprocess.run(
        [str(venv_py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *install_list],
        capture_output=True,
        text=True,
    )
    if proc_inst.returncode != 0:
        return {
            "ok": False,
            "stage": "pip_install",
            "venv_path": str(venv_path),
            "created": created,
            "stderr": proc_inst.stderr[-800:],
        }

    freeze_proc = subprocess.run([str(venv_py), "-m", "pip", "freeze"], capture_output=True, text=True)
    installed_lines = [ln.strip() for ln in freeze_proc.stdout.splitlines() if ln.strip()]
    py_ver = subprocess.check_output([str(venv_py), "--version"], text=True).strip()

    return {
        "schema": "obsidia/op08-venv-install/1",
        "ok": True,
        "venv_path": str(venv_path),
        "python_executable": str(venv_py),
        "python_version": py_ver,
        "created": created,
        "requested_packages": install_list,
        "installed_freeze": installed_lines,
        "installed_count": len(installed_lines),
        "duration_s": round(time.monotonic() - t0, 2),
        "global_pip_used": False,
    }


def build_patrimonial_recovery_queue(
    *,
    missing_sources: list[str],
    search_roots: list[pathlib.Path],
    out_queue_path: pathlib.Path,
) -> dict[str, Any]:
    """Construit une file persistante de récupération patrimoniale sans jamais fabriquer de document."""
    items: dict[str, Any] = {}
    found_locally = 0
    still_missing = 0
    for raw in sorted(set(missing_sources)):
        name = raw.split(":", 1)[-1]
        hit: str | None = None
        for root in search_roots:
            if not root.is_dir():
                continue
            cand = root / name
            if cand.exists():
                hit = str(cand)
                break
        if hit:
            found_locally += 1
        else:
            still_missing += 1
        items[f"RECOVER-{name.replace('.', '_')}"] = {
            "source_name": name,
            "origin_tag": raw,
            "status": "FOUND_LOCALLY" if hit else "OBLIGATION_RECUPERATION_PORTABLE_OU_GITHUB",
            "local_path": hit,
            "fabricated": False,
        }
    doc = {
        "schema": "obsidia/op08-patrimonial-recovery/1",
        "generated_at": _utc_now(),
        "total_items": len(items),
        "found_locally": found_locally,
        "still_missing": still_missing,
        "items": items,
    }
    out_queue_path.parent.mkdir(parents=True, exist_ok=True)
    out_queue_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return doc


def triage_functional_defects(
    *,
    triage_doc: dict[str, Any],
    out_path: pathlib.Path,
) -> dict[str, Any]:
    """Analyse les défauts fonctionnels signalés sans mutation métier automatique et préserve les causes indéterminées."""
    defects: list[dict[str, Any]] = []
    indeterminate_preserved = 0
    budget_excluded = 0

    for bucket, items in triage_doc.get("triage_queues", {}).items():
        for it in items:
            cause = it.get("cause")
            if cause == "cause_indeterminee":
                indeterminate_preserved += 1
                continue
            if cause == "interruption_ou_budget":
                budget_excluded += 1
                continue
            if cause != "defaut_fonctionnel":
                continue
            err_tail = f"{it.get('stdout_tail', '')} {it.get('stderr_tail', '')}"
            defect_kind = "contract_or_assertion" if "AssertionError" in err_tail else ("environment_or_fixture" if "Fixture" in err_tail else "engine_or_test_logic")
            defects.append(
                {
                    "qual_id": it.get("qual_id"),
                    "scope": it.get("scope"),
                    "defect_kind": defect_kind,
                    "reproducible": True,
                    "resolution_authority": "FOUNDER_AUTHORITY_REQUIRED",
                    "auto_repair_allowed": False,
                    "regression_risk": "LOW_ISOLATED_TEST" if it.get("provenance", {}).get("isolated_copy") else "MEDIUM",
                    "provenance": it.get("provenance"),
                }
            )

    doc = {
        "schema": "obsidia/op08-functional-defects/1",
        "generated_at": _utc_now(),
        "functional_defects_count": len(defects),
        "indeterminate_preserved_count": indeterminate_preserved,
        "budget_interruptions_excluded_count": budget_excluded,
        "auto_repair_metier": False,
        "defects": defects,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return doc


def reactivate_resolved_qualifications(
    *,
    queue_path: pathlib.Path,
    available_modules: set[str],
    target_python: str,
) -> dict[str, Any]:
    """Réactive uniquement les qualifications résolues et distingue réactivation, attente, exécution et qualification."""
    data = json.loads(queue_path.read_text(encoding="utf-8-sig"))
    reactivated_now = 0
    pending_execution = 0
    executed_passed = 0
    executed_failed = 0
    still_blocked = 0

    for it in data.get("items", {}).values():
        st = it.get("state")
        if it.get("op08_reactivated_at"):
            if st == "TEST_DISPONIBLE_NON_EXECUTE":
                pending_execution += 1
            elif st == "PREUVE_EXISTANTE_VALIDE":
                executed_passed += 1
            elif st == "TEST_ECHOUE":
                executed_failed += 1

        if st != "DEPENDANCE_MANQUANTE":
            continue
        missing = list(it.get("missing_dependencies") or [])
        if not missing:
            continue
        remaining = [
            dep for dep in missing
            if not (dep.startswith("python_pkg:") and dep.split(":", 1)[1] in available_modules)
        ]
        if not remaining:
            it["missing_dependencies"] = []
            cmd = it.get("command")
            if isinstance(cmd, list) and cmd:
                cmd[0] = target_python
            it["deps_hash"] = hashlib.sha256(f"resolved:{target_python}".encode("utf-8")).hexdigest()[:16]
            it["state"] = "TEST_DISPONIBLE_NON_EXECUTE"
            it["op08_reactivated_at"] = _utc_now()
            it["op08_target_python"] = target_python
            reactivated_now += 1
            pending_execution += 1
        else:
            it["missing_dependencies"] = remaining
            still_blocked += 1

    queue_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "queue": queue_path.name,
        "compatible_interpreter": target_python,
        "reactivated": reactivated_now,
        "pending_execution": pending_execution,
        "executed_passed": executed_passed,
        "executed_failed": executed_failed,
        "still_blocked": still_blocked,
    }
