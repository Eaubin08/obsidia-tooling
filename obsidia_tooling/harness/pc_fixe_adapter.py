"""Adaptateur PC_FIXE : inventaire structuré de la source commune, GPS séparé, dépendances et exclusions (0 LLM)."""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
from typing import Any

COMMON_LOGICAL_SCOPES = ("Brody", "Education", "World_Physique")

SEALED_MARKERS = ("SEALED", "EXAM_SCORECARD", "SEALED_PREDICTIONS", "blind_manifest", "blind_input")
QUARANTINE_MARKERS = (
    "historical_heritage",
    "freeze_engines",
    "SOURCES_HISTORIQUES",
    "quarantine",
    "legacy_root",
    "HISTORIQUES_GIT",
)
HISTORICAL_RESULT_MARKERS = (
    "_EVIDENCE",
    "_MASTER_REPORT",
    "_EVIDENCE_MANIFEST",
    "_CHECKPOINT",
    "_SCORECARD",
    "education_preuves",
)


def compute_qualification_uid(
    *,
    source_id: str,
    source_commit: str,
    scenario: str,
    source_sha256: str,
    deps_hash: str,
    exec_context_hash: str,
) -> str:
    """Identité stable d'une qualification indépendante du chantier qui la référence."""
    payload = json.dumps(
        {
            "source_id": source_id,
            "source_commit": source_commit,
            "scenario": scenario,
            "source_sha256": source_sha256,
            "deps_hash": deps_hash,
            "exec_context_hash": exec_context_hash,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _git_info(repo_dir: pathlib.Path) -> dict[str, str | None]:
    if not (repo_dir / ".git").exists():
        return {"branch": None, "commit": None}
    try:
        branch = subprocess.check_output(
            ["git", "-C", str(repo_dir), "rev-parse", "--abbrev-ref", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        commit = subprocess.check_output(
            ["git", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return {"branch": branch, "commit": commit}
    except Exception:
        return {"branch": None, "commit": None}


def _collect_third_party_imports(py_file: pathlib.Path, source_root: pathlib.Path) -> list[str]:
    stdlib = getattr(sys, "stdlib_module_names", frozenset())
    mods: set[str] = set()
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    mods.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
    except SyntaxError:
        return []
    out: list[str] = []
    for m in sorted(mods):
        if m in stdlib:
            continue
        if (source_root / m).exists() or (source_root / f"{m}.py").exists():
            continue
        if (py_file.parent / m).exists() or (py_file.parent / f"{m}.py").exists():
            continue
        out.append(m)
    return out


def _is_module_available(mod_name: str, python_exe: str | None = None) -> bool:
    if python_exe is None or pathlib.Path(python_exe).resolve() == pathlib.Path(sys.executable).resolve():
        return importlib.util.find_spec(mod_name) is not None
    proc = subprocess.run(
        [python_exe, "-c", f"import importlib.util, sys; sys.exit(0 if importlib.util.find_spec({mod_name!r}) else 1)"],
        capture_output=True,
    )
    return proc.returncode == 0


def classify_test_scopes(test_name: str) -> list[str]:
    """Détermine les périmètres logiques concernés par un test de la source commune."""
    n = test_name.lower()
    scopes: list[str] = []
    if "brody" in n or "openjarvis" in n:
        scopes.append("Brody")
    if "education" in n or "school" in n or "lesson" in n or "_e" in n:
        scopes.append("Education")
    if "wp" in n or "physic" in n or "world" in n or "avdr" in n or "scene" in n or "image" in n:
        scopes.append("World_Physique")
    if not scopes:
        scopes = list(COMMON_LOGICAL_SCOPES)
    return scopes


def inspect_common_source(
    source_root: pathlib.Path,
    *,
    runtime_python: str | None = None,
) -> dict[str, Any]:
    """Inventorie en lecture seule la source physique commune sans modifier son worktree ni ses permissions."""
    git_meta = _git_info(source_root)
    inaccessible_paths: list[dict[str, str]] = []

    def _on_err(exc: OSError) -> None:
        inaccessible_paths.append({"path": str(exc.filename or ""), "error": str(exc)})

    for _root, _dirs, _files in os.walk(source_root, onerror=_on_err):
        if ".git" in _root:
            _dirs[:] = []

    tests_dir = source_root / "tests"
    real_tests: list[dict[str, Any]] = []
    contracts: list[str] = []
    engines: list[str] = []
    experiments: list[str] = []
    historical_results: list[str] = []
    sealed_exams: list[str] = []
    quarantine_items: list[str] = []
    required_pkgs: set[str] = set()

    if tests_dir.is_dir():
        for tf in sorted(tests_dir.rglob("test_*.py")):
            rel = str(tf.relative_to(source_root)).replace("\\", "/")
            if any(q in rel for q in QUARANTINE_MARKERS):
                quarantine_items.append(rel)
                continue
            if any(s.lower() in rel.lower() for s in SEALED_MARKERS):
                sealed_exams.append(rel)
                continue
            imports = _collect_third_party_imports(tf, source_root)
            required_pkgs.update(imports)
            real_tests.append(
                {
                    "rel_path": rel,
                    "scopes": classify_test_scopes(tf.name),
                    "third_party_imports": imports,
                }
            )

    for entry in sorted(source_root.iterdir()):
        name = entry.name
        if name in (".git", ".pytest_cache", "__pycache__"):
            continue
        upper = name.upper()
        if any(m in upper for m in ("SEALED", "EXAM_SCORECARD", "SEALED_PREDICTIONS")):
            sealed_exams.append(name)
        elif any(m in upper for m in ("EVIDENCE", "MASTER_REPORT", "EVIDENCE_MANIFEST", "EDUCATION_PREUVES")):
            historical_results.append(name)
        elif "CONTRACT" in upper:
            contracts.append(name)
        elif "ENGINE" in upper or name == "brody_world_physique":
            engines.append(name)
        elif "EXPERIMENT" in upper or name == "education_bancs":
            experiments.append(name)

    for qm in ("brody_world_physique/historical_heritage",):
        if (source_root / qm).exists():
            quarantine_items.append(qm)

    pkg_status = {pkg: _is_module_available(pkg, runtime_python) for pkg in sorted(required_pkgs)}

    return {
        "schema": "obsidia/pc-fixe-common-source/1",
        "source_path": str(source_root),
        "git": git_meta,
        "logical_scopes": list(COMMON_LOGICAL_SCOPES),
        "counts": {
            "real_tests": len(real_tests),
            "contracts": len(contracts),
            "engines": len(engines),
            "experiments": len(experiments),
            "historical_results": len(historical_results),
            "sealed_exams": len(sealed_exams),
            "quarantine_items": len(quarantine_items),
            "inaccessible_paths": len(inaccessible_paths),
        },
        "package_availability": pkg_status,
        "real_tests": real_tests,
        "contracts_sample": contracts[:30],
        "engines": engines[:30],
        "experiments": experiments[:30],
        "historical_results_count": len(historical_results),
        "sealed_exams": sealed_exams,
        "quarantine_items": quarantine_items,
        "inaccessible_paths": inaccessible_paths,
        "permissions_modified": False,
    }


def inspect_gps_scope(gps_root: pathlib.Path, *, runtime_python: str | None = None) -> dict[str, Any]:
    """Inventorie séparément le périmètre GPS et ses raccordements, sans exécuter ses campagnes."""
    git_meta = _git_info(gps_root)
    tests: list[dict[str, Any]] = []
    if (gps_root / "tests").is_dir():
        for tf in sorted((gps_root / "tests").rglob("test_*.py")):
            rel = str(tf.relative_to(gps_root)).replace("\\", "/")
            imports = _collect_third_party_imports(tf, gps_root)
            tests.append({"rel_path": rel, "third_party_imports": imports})

    connections = {
        "evidence_pipeline": (gps_root / "evidence-pipeline").is_dir(),
        "gps_x108_gate": (gps_root / "evidence-pipeline" / "public_domain_bridge" / "gps_x108_gate.py").is_file(),
        "gps_public_claim_guard": (gps_root / "evidence-pipeline" / "public_domain_bridge" / "gps_public_claim_guard_v0.py").is_file(),
        "observation_schema": (gps_root / "schemas" / "gps_physical_observation.schema.json").is_file(),
    }
    sealed_or_blind = [
        str(p.relative_to(gps_root)).replace("\\", "/")
        for p in sorted(gps_root.rglob("*"))
        if p.is_file() and ".git" not in p.parts and any(m in p.name.lower() for m in ("blind", "sealed", "label_leak"))
    ]
    all_pkgs = sorted({pkg for t in tests for pkg in t["third_party_imports"]})
    pkg_status = {pkg: _is_module_available(pkg, runtime_python) for pkg in all_pkgs}

    return {
        "schema": "obsidia/pc-fixe-gps-inventory/1",
        "scope": "GPS_Defense_Aviation",
        "source_path": str(gps_root),
        "git": git_meta,
        "connections": connections,
        "connections_confirmed": all(connections.values()),
        "tests": tests,
        "package_availability": pkg_status,
        "sealed_or_blind_artifacts": sealed_or_blind,
        "campaigns_executed": False,
    }


def build_pc_fixe_inventory(
    *,
    discovery_path: pathlib.Path,
    common_source_root: pathlib.Path,
    gps_root: pathlib.Path,
    runtime_python: str,
) -> dict[str, Any]:
    """Construit l'inventaire complet PC_FIXE en exploitant le registre de découverte existant."""
    discovery = json.loads(discovery_path.read_text(encoding="utf-8"))
    forbidden_venvs = [
        s["python_environment"]
        for s in discovery.get("sources", [])
        if s.get("python_environment") and ("jarvis" in s["python_environment"].lower())
    ]
    common_inv = inspect_common_source(common_source_root, runtime_python=runtime_python)
    gps_inv = inspect_gps_scope(gps_root, runtime_python=runtime_python)

    return {
        "schema": "obsidia/pc-fixe-inventory/1",
        "machine": discovery.get("machine", "PC_FIXE"),
        "discovery_source": discovery_path.name,
        "discovery_directories_scanned": discovery.get("directories_scanned"),
        "discovery_sources_count": len(discovery.get("sources", [])),
        "runtime_interpreter": {
            "python_executable": runtime_python,
            "global_pip_allowed": False,
            "forbidden_external_envs": forbidden_venvs,
        },
        "common_physical_source": common_inv,
        "gps_separate_inventory": gps_inv,
        "constraints": {
            "KX108_MUTATION": False,
            "BRODY_MUTATION": False,
            "OTHER_RUNS_INTERRUPTED": False,
            "AUTO_REPAIR_ALLOWED": False,
            "RELEASE": "HOLD",
        },
    }


IMPORT_TO_PIP_PACKAGE = {
    "PIL": "pillow",
    "cv2": "opencv-python-headless",
    "numpy": "numpy",
    "torch": "torch",
    "yaml": "pyyaml",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn[standard]",
    "pydantic": "pydantic",
    "httpx": "httpx",
    "requests": "requests",
    "click": "click",
    "pytest_asyncio": "pytest-asyncio",
}

PRESERVED_F10_OP32_QUEUES = (
    "F10_RF_ISOLATED_ENGINES_QUEUE.json",
    "F10_RF_NATIVE_FORGE_750_QUEUE.json",
    "F10_RF_OP28_114_QUEUE.json",
    "F10_RF_OP29_96_QUEUE.json",
    "F10_RF_OP32_QUEUE.json",
    "F10_RF_RESIDUAL_STRUCTURAL_QUEUE.json",
    "F10_RF_ISSUES_REGISTER.json",
)

BRODY_HOLD_FOUNDER_ITEMS = (
    "ISS_500K_THRESHOLD",
    "ISS_UCR_21_PINS",
    "ISS_X144_LINKS",
    "ISS_SCI_REGISTRY_38_39",
    "ISS_CANON_PIN",
    "DOUBLE_SEALS_PY",
    "SCF_OBAN_CONTINUUM_PATTERN_TOK_DORMANT",
    "OP32_B_ACTIVE_WORK",
    "F10_RF_ACTIVE_WORK",
)


def assess_test_write_safety(py_file: pathlib.Path, source_root: pathlib.Path) -> dict[str, Any]:
    """Détecte les risques d'écriture hors cwd/TEMP (chemins absolus, __file__, sqlite, rmtree) sur worktree actif."""
    text = py_file.read_text(encoding="utf-8", errors="ignore")
    risks: list[str] = []
    has_write_op = any(
        tok in text
        for tok in (".write_text(", ".write_bytes(", "shutil.rmtree(", "shutil.copy", "os.remove(", "os.unlink(", "sqlite3.connect(")
    )
    if not has_write_op and 'open(' in text:
        if any(m in text for m in ('"w"', "'w'", '"a"', "'a'", '"wb"', "'wb'", '"ab"', "'ab'")):
            has_write_op = True

    if has_write_op:
        if "__file__" in text:
            risks.append("file_relative_write_risk")
        if any(p in text for p in ("C:\\", "C:/", "D:\\", "D:/", "Path.home()", "expanduser(")):
            risks.append("absolute_or_home_write_risk")
        if "sqlite3.connect(" in text and ":memory:" not in text and "tmp_path" not in text and "TemporaryDirectory" not in text:
            risks.append("sqlite_persistent_write_risk")
        if "shutil.rmtree(" in text and "tmp_path" not in text and "TemporaryDirectory" not in text:
            risks.append("unscoped_rmtree_risk")

    return {
        "safe_for_active_worktree": len(risks) == 0,
        "risks": risks,
    }


def parse_requirements_constraints(requirements_files: list[pathlib.Path]) -> dict[str, str]:
    """Extrait les contraintes de versions réelles depuis requirements*.txt."""
    constraints: dict[str, str] = {}
    for req_file in requirements_files:
        if not req_file.is_file():
            continue
        for raw in req_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("-r "):
                continue
            for sep in (">=", "==", "<=", "~=", "!="):
                if sep in line:
                    pkg = line.split(sep, 1)[0].split("[", 1)[0].strip().lower()
                    constraints[pkg] = line
                    break
            else:
                constraints[line.lower()] = line
    return constraints


def build_controlled_dependency_plan(
    *,
    requirements_files: list[pathlib.Path],
    missing_imports: list[str],
    isolated_venv_rel: str = ".venv_vision_pc_fixe",
) -> dict[str, Any]:
    """Prépare un plan de résolution contrôlée des dépendances manquantes en environnement isolé."""
    constraints = parse_requirements_constraints(requirements_files)
    packages: list[dict[str, Any]] = []
    for imp in sorted(set(missing_imports)):
        pip_name = IMPORT_TO_PIP_PACKAGE.get(imp, imp.lower())
        spec = constraints.get(pip_name.lower(), pip_name)
        packages.append(
            {
                "import_name": imp,
                "pip_package": pip_name,
                "version_spec": spec,
                "source": "requirements_constraint" if pip_name.lower() in constraints else "ast_import_detected",
            }
        )
    return {
        "schema": "obsidia/controlled-deps-plan/1",
        "global_pip_allowed": False,
        "borrow_jarvis_or_openjarvis_allowed": False,
        "target_isolated_venv": isolated_venv_rel,
        "packages_to_resolve": packages,
        "status": "PLAN_READY_NO_GLOBAL_INSTALL",
    }


def inspect_brody_heritage(
    brody_root: pathlib.Path,
    *,
    runtime_python: str | None = None,
) -> dict[str, Any]:
    """Inventorie en lecture seule BRODY_X138_R50_PORTABLE (tests, oracles, preuves historiques, F10_RF/OP32-B)."""
    git_meta = _git_info(brody_root)
    excl_dirs = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", "freeze", "_FREEZE", "F4F_FINAL_RECOVERY"}
    search_roots = ["tests", "periphery", "combinatorial_coverage_layer", "apps", "proofs"]
    discovered_tests: list[dict[str, Any]] = []
    seen_rel: set[str] = set()
    required_pkgs: set[str] = set()

    for sub in search_roots:
        sroot = brody_root / sub
        if not sroot.is_dir():
            continue
        for tf in sorted(sroot.rglob("test_*.py")):
            if set(tf.parts) & excl_dirs:
                continue
            rel = str(tf.relative_to(brody_root)).replace("\\", "/")
            if rel in seen_rel:
                continue
            seen_rel.add(rel)
            imports = _collect_third_party_imports(tf, brody_root)
            required_pkgs.update(imports)
            safety = assess_test_write_safety(tf, brody_root)
            discovered_tests.append(
                {
                    "rel_path": rel,
                    "third_party_imports": imports,
                    "safe_for_active_worktree": safety["safe_for_active_worktree"],
                    "write_risks": safety["risks"],
                }
            )

    oracles_dir = brody_root / "data" / "scientific_oracles"
    oracle_files_count = sum(1 for p in oracles_dir.rglob("*") if p.is_file()) if oracles_dir.is_dir() else 0

    preserved_queues = {
        qname: (brody_root / qname).is_file() for qname in PRESERVED_F10_OP32_QUEUES
    }
    historical_proof_artifacts = {}
    for rel_art in (
        "F10_RF_POST_QUALIFICATION_CHECKPOINT.json",
        "F10_RF_CUMULATIVE_FUNCTIONAL_MATRIX.json",
        "audit/legacy_root/audit_regression_report.json",
    ):
        p = brody_root / rel_art
        if p.is_file():
            historical_proof_artifacts[rel_art] = hashlib.sha256(p.read_bytes()).hexdigest()

    native_verifiers = [
        rel for rel in ("proofs/verifiers/verify_all.py", "run_lyapunov.py", "benchmarks/run_benchmark.py")
        if (brody_root / rel).is_file()
    ]

    pkg_status = {pkg: _is_module_available(pkg, runtime_python) for pkg in sorted(required_pkgs)}
    missing_pkgs = [p for p, ok in pkg_status.items() if not ok]
    deps_plan = build_controlled_dependency_plan(
        requirements_files=[brody_root / "requirements.txt", brody_root / "requirements-dev.txt"],
        missing_imports=missing_pkgs,
    )

    return {
        "schema": "obsidia/pc-fixe-brody-heritage/1",
        "source_path": str(brody_root),
        "git": git_meta,
        "counts": {
            "real_tests": len(discovered_tests),
            "safe_tests": sum(1 for t in discovered_tests if t["safe_for_active_worktree"]),
            "unsafe_write_blocked": sum(1 for t in discovered_tests if not t["safe_for_active_worktree"]),
            "scientific_oracle_files": oracle_files_count,
            "native_verifiers": len(native_verifiers),
            "preserved_f10_op32_queues": sum(1 for v in preserved_queues.values() if v),
            "historical_proof_artifacts": len(historical_proof_artifacts),
        },
        "package_availability": pkg_status,
        "controlled_dependency_plan": deps_plan,
        "native_verifiers": native_verifiers,
        "preserved_queues": preserved_queues,
        "historical_proof_artifacts": historical_proof_artifacts,
        "hold_founder_items": list(BRODY_HOLD_FOUNDER_ITEMS),
        "real_tests": discovered_tests,
    }
