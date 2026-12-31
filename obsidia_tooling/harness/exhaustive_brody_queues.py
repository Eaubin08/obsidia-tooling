"""Constructeur générique des 12 files persistantes typées par nature d'objet et orchestrateur déterministe (stdlib, 0 LLM)."""
from __future__ import annotations

import ast
import hashlib
import json
import pathlib
import sys
import zipfile
from typing import Any

from .deep_heritage_discovery import (
    CONTRACT_OWNERS,
    COGNITION_30_FAMILIES,
    LINGUISTIQUE_28_FAMILIES,
    SENS_20_FAMILIES,
    TRANSVERSAL_ORGANS,
)
from .maturity_qualification import enqueue_qualification, run_qualification_queue
from .pc_fixe_adapter import PRESERVED_F10_OP32_QUEUES, compute_qualification_uid

BRODY_12_QUEUE_NAMES = (
    "01_Patrimoine_historique",
    "02_Concordance_reunification",
    "03_Capacites_natives",
    "04_Relations_producteurs_consommateurs",
    "05_Contrats_formules_math",
    "06_Oracles_independants",
    "07_Metriques_scientifiques",
    "08_Experiences_historiques",
    "09_Ablations_cognitives",
    "10_Memoire_continuite",
    "11_Regressions_historiques",
    "12_Maturite_multidimensionnelle",
)


def _sha16_path(p: pathlib.Path) -> str:
    if p.is_dir():
        return hashlib.sha256(str(p).encode("utf-8")).hexdigest()[:16]
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def count_collectable_scenarios(test_file: pathlib.Path) -> int:
    """Décompte les scénarios de test collectables via AST (def test_*) sans exécuter pytest."""
    try:
        tree = ast.parse(test_file.read_text(encoding="utf-8", errors="ignore"))
        count = sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
        )
        return max(1, count)
    except SyntaxError:
        return 1


def _enqueue_artifact_item(
    q_path: pathlib.Path,
    *,
    qual_id: str,
    cwd: pathlib.Path,
    artifact_path: pathlib.Path | None,
    verification_mode: str,
    priority: int = 85,
    authority_required: bool = False,
    authority_granted: bool = True,
    missing_label: str | None = None,
    preconditions: list[str] | None = None,
    deps_hash: str = "stdlib_verifier",
) -> None:
    if artifact_path is not None and artifact_path.exists():
        sha16 = _sha16_path(artifact_path)
        uid = compute_qualification_uid(
            source_id="brody_exhaustive",
            source_commit="3b4975bc",
            scenario=qual_id,
            source_sha256=sha16,
            deps_hash=deps_hash,
            exec_context_hash="pc_fixe_exhaustive_v1",
        )
        enqueue_qualification(
            q_path,
            qual_id=qual_id,
            qual_uid=uid,
            scope="Brody",
            command=None,
            cwd=str(cwd),
            source_sha256=sha16,
            deps_hash=deps_hash,
            params_hash=verification_mode,
            origin_machine="PC_FIXE",
            qualification_machine="PC_FIXE",
            priority=priority,
            authority_required=authority_required,
            authority_granted=authority_granted,
            verification_mode=verification_mode,
            target_artifact=str(artifact_path),
            isolated_copy=True,
            preconditions=preconditions or [f"verification_mode:{verification_mode}"],
            preserve_existing=True,
        )
    else:
        enqueue_qualification(
            q_path,
            qual_id=qual_id,
            scope="Brody",
            command=None,
            cwd=str(cwd),
            source_sha256="missing_source",
            deps_hash=deps_hash,
            params_hash=verification_mode,
            origin_machine="PC_FIXE",
            qualification_machine="PC_FIXE",
            priority=5,
            missing_dependencies=[missing_label or f"MISSING_SOURCE:{qual_id}"],
            verification_mode=verification_mode,
            preconditions=["RECOVER_FROM_PORTABLE_OR_GITHUB", "NO_RECONSTRUCTION"],
            preserve_existing=True,
        )


def build_12_exhaustive_brody_queues(
    *,
    brody_root: pathlib.Path,
    downloads_root: pathlib.Path,
    harness_root: pathlib.Path,
    out_dir: pathlib.Path,
    runtime_python: str | None = None,
) -> dict[str, Any]:
    """Construit ou complète (sans reset) les 12 files typées par nature d'objet et calcule le dénominateur."""
    out_dir.mkdir(parents=True, exist_ok=True)
    py_exe = runtime_python or sys.executable
    qpaths = {name: out_dir / f"{name}_queue.json" for name in BRODY_12_QUEUE_NAMES}

    # 1. Patrimoine historique (F10_RF, MERGE01 25578 paires, MERGE02 12544 lignes, COG05, MERGE03, RF_*.jsonl manquants)
    for fname in ("F10_RF_HERITAGE_INDEX.json", "F10_RF_REGISTRY.json", *PRESERVED_F10_OP32_QUEUES):
        p = brody_root / fname
        is_active = fname in PRESERVED_F10_OP32_QUEUES
        _enqueue_artifact_item(
            qpaths["01_Patrimoine_historique"],
            qual_id=f"PAT-{fname.replace('.', '_')}",
            cwd=brody_root,
            artifact_path=p if p.exists() else None,
            verification_mode="integrity_sha256",
            priority=90 if not is_active else 10,
            authority_required=is_active,
            authority_granted=not is_active,
            missing_label=f"MISSING_FROM_PORTABLE_OR_GITHUB:{fname}",
            preconditions=["PRESERVE_OP32B_F10RF"] if is_active else ["integrity_sha256"],
        )
    for zname in ("MERGE01_FUNCTIONAL_QUEUE.zip", "MERGE02_PROVENANCE_TRIAGE.zip", "COG05_CONCORDANCE_COMPLETE_20261215_190413_742541.zip", "MERGE03_01_CANONICAL_SENS_SOURCES_20261215_233550_683593.zip"):
        zp = downloads_root / zname
        _enqueue_artifact_item(
            qpaths["01_Patrimoine_historique"],
            qual_id=f"PAT-{zname.split('.')[0]}",
            cwd=downloads_root,
            artifact_path=zp if zp.exists() else None,
            verification_mode="integrity_sha256",
            priority=88,
            missing_label=f"MISSING_FROM_PORTABLE_OR_GITHUB:{zname}",
        )
    for rf_missing in ("RF_MASTER_SOURCE_INDEX.jsonl", "RF_AST_CAPABILITIES.jsonl", "RF_CURRENT_RUNTIME_MAPPING.jsonl", "RF_ARCHIVE_INDEX.jsonl", "RF_MILESTONE_CANDIDATES.jsonl", "RF_SCAN_LIMITS.jsonl"):
        _enqueue_artifact_item(
            qpaths["01_Patrimoine_historique"],
            qual_id=f"PAT-MISSING-{rf_missing.replace('.', '_')}",
            cwd=brody_root,
            artifact_path=None,
            verification_mode="integrity_sha256",
            missing_label=f"RECOVER_FROM_PORTABLE_OR_GITHUB:{rf_missing}",
        )

    # 2. Concordance et réunification fonctionnelle
    conc_matrix = harness_root / "135_MATRICE_CONCORDANCE_BRODY_CUMULATIVE.json"
    _enqueue_artifact_item(
        qpaths["02_Concordance_reunification"],
        qual_id="CONC-MATRICE-A0-A8-CUMULATIVE",
        cwd=harness_root,
        artifact_path=conc_matrix if conc_matrix.exists() else None,
        verification_mode="confrontation",
        priority=95,
    )

    # 3. Capacités natives (78 familles + 25 organes + décomposition scénarios AST)
    for axis, fams in (("SENS", SENS_20_FAMILIES), ("Cognition", COGNITION_30_FAMILIES), ("Linguistique", LINGUISTIQUE_28_FAMILIES)):
        for fid, fname in fams:
            _enqueue_artifact_item(
                qpaths["03_Capacites_natives"],
                qual_id=f"CAP-{axis}-{fid}",
                cwd=harness_root,
                artifact_path=harness_root / "136_CARTOGRAPHIE_PROFONDE_BRODY_78_FAMILLES.json",
                verification_mode="confrontation",
                priority=85,
                preconditions=[f"family:{fid}_{fname}"],
            )
    for org in TRANSVERSAL_ORGANS:
        _enqueue_artifact_item(
            qpaths["03_Capacites_natives"],
            qual_id=f"CAP-ORGAN-{org['id']}",
            cwd=harness_root,
            artifact_path=harness_root / "136_CARTOGRAPHIE_PROFONDE_BRODY_78_FAMILLES.json",
            verification_mode="consumption_probe",
            priority=84,
            preconditions=[f"conditional_activation:{org['conditional_activation']}"],
        )

    # Décomposition en scénarios collectables des tests Brody
    excl = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache", "freeze", "_FREEZE", "F4F_FINAL_RECOVERY"}
    total_test_files = 0
    total_collectable_scenarios = 0
    if (brody_root / "tests").is_dir():
        for tf in (brody_root / "tests").rglob("test_*.py"):
            if set(tf.parts) & excl:
                continue
            total_test_files += 1
            total_collectable_scenarios += count_collectable_scenarios(tf)

    # 4. Relations producteurs/consommateurs (MERGE01 25,578 paires + UCR25/Pipeline)
    _enqueue_artifact_item(
        qpaths["04_Relations_producteurs_consommateurs"],
        qual_id="REL-MERGE01-25578-PAIRS",
        cwd=downloads_root,
        artifact_path=downloads_root / "MERGE01_FUNCTIONAL_QUEUE.zip" if (downloads_root / "MERGE01_FUNCTIONAL_QUEUE.zip").exists() else None,
        verification_mode="confrontation",
        priority=90,
    )
    _enqueue_artifact_item(
        qpaths["04_Relations_producteurs_consommateurs"],
        qual_id="REL-MERGE02-12544-PROVENANCE",
        cwd=downloads_root,
        artifact_path=downloads_root / "MERGE02_PROVENANCE_TRIAGE.zip" if (downloads_root / "MERGE02_PROVENANCE_TRIAGE.zip").exists() else None,
        verification_mode="confrontation",
        priority=90,
    )

    # 5. Contrats et formules mathématiques
    for c in CONTRACT_OWNERS:
        _enqueue_artifact_item(
            qpaths["05_Contrats_formules_math"],
            qual_id=f"CTR-{c['contract_id']}",
            cwd=harness_root,
            artifact_path=harness_root / "137_CAPITALISATION_SCIENTIFIQUE_PROFONDE_BRODY.json",
            verification_mode="confrontation",
            priority=92,
            preconditions=[f"owner:{c['owner_symbol']}"],
        )
    for m_rel in (
        "brody/math/scientific_cross_index.json",
        "periphery/obsidure_math_memory_readonly/MATH_MEMORY_INDEX.json",
        "data/fixe_heritage/divergent/f10x29/x138-ucr25-integration-canonique/exact_canonical_copy/brody/adapters/method_registries/FORMULAS_CONTRACTS.jsonl",
    ):
        mp = brody_root / m_rel
        _enqueue_artifact_item(
            qpaths["05_Contrats_formules_math"],
            qual_id=f"CTR-FILE-{mp.stem}",
            cwd=brody_root,
            artifact_path=mp if mp.exists() else None,
            verification_mode="recalculation",
            priority=90,
        )

    # 6. Oracles indépendants (x53..x111 + verify_all.py isolé via isolated_mirror_subdirs)
    oracles_dir = brody_root / "data" / "scientific_oracles"
    if oracles_dir.is_dir():
        for sub in sorted(oracles_dir.iterdir()):
            if sub.is_dir():
                _enqueue_artifact_item(
                    qpaths["06_Oracles_independants"],
                    qual_id=f"ORA-DIR-{sub.name}",
                    cwd=brody_root,
                    artifact_path=sub,
                    verification_mode="independent_qualification",
                    priority=88,
                )
    verify_all = brody_root / "proofs" / "verifiers" / "verify_all.py"
    if verify_all.is_file():
        v_sha = _sha16_path(verify_all)
        enqueue_qualification(
            qpaths["06_Oracles_independants"],
            qual_id="ORA-NATIVE-verify_all-ISOLATED-MIRROR",
            qual_uid=compute_qualification_uid(
                source_id="brody_exhaustive",
                source_commit="3b4975bc",
                scenario="proofs/verifiers/verify_all.py",
                source_sha256=v_sha,
                deps_hash="stdlib",
                exec_context_hash="isolated_mirror_v1",
            ),
            scope="Brody",
            command=[py_exe, "-B", "proofs/verifiers/verify_all.py"],
            cwd=str(brody_root),
            source_sha256=v_sha,
            deps_hash="stdlib",
            params_hash="isolated_mirror_v1",
            origin_machine="PC_FIXE",
            qualification_machine="PC_FIXE",
            priority=95,
            isolated_copy=True,
            isolated_mirror_subdirs=["proofs/verifiers"],
            verification_mode="native_execution",
            target_artifact=str(verify_all),
            preconditions=["isolated_mirror_subdirs:proofs/verifiers", "BRODY_MUTATION=FALSE"],
            preserve_existing=True,
        )

    # 7. Métriques scientifiques (CSV/JSON recalculation + MISSING sans reconstruction)
    sci_json = harness_root / "137_CAPITALISATION_SCIENTIFIQUE_PROFONDE_BRODY.json"
    if sci_json.is_file():
        sci_data = json.loads(sci_json.read_text(encoding="utf-8"))
        for fname, info in sci_data.get("scientific_sources", {}).items():
            p = (brody_root / info["path"]) if (info.get("status") == "PRESENT" and info.get("path")) else None
            _enqueue_artifact_item(
                qpaths["07_Metriques_scientifiques"],
                qual_id=f"MET-{fname.replace('.', '_')}",
                cwd=brody_root,
                artifact_path=p,
                verification_mode="recalculation",
                priority=87,
                missing_label=f"RECOVER_FROM_PORTABLE_OR_GITHUB:{fname}",
            )

    # 8. Expériences historiques
    for exp_rel in ("data/scientific_oracles/x88/X88_MANIFEST.json", "data/scientific_oracles/x110/X110_MANIFEST.json", "data/scientific_oracles/x88/F10_X88_REPORT.md", "data/scientific_oracles/x110/F10_X110_REPORT.md"):
        ep = brody_root / exp_rel
        _enqueue_artifact_item(
            qpaths["08_Experiences_historiques"],
            qual_id=f"EXP-{ep.stem}",
            cwd=brody_root,
            artifact_path=ep if ep.exists() else None,
            verification_mode="reproduction",
            priority=86,
        )

    # 9. Ablations cognitives
    abl_csv = brody_root / "data" / "scientific_oracles" / "x110" / "X110_ABLATIONS.csv"
    _enqueue_artifact_item(
        qpaths["09_Ablations_cognitives"],
        qual_id="ABL-X110-ABLATIONS-CSV",
        cwd=brody_root,
        artifact_path=abl_csv if abl_csv.exists() else None,
        verification_mode="recalculation",
        priority=89,
    )

    # 10. Mémoire et continuité
    for m_name, m_path in (
        ("MEM-F10-RF-MATRIX", brody_root / "F10_RF_CUMULATIVE_FUNCTIONAL_MATRIX.json"),
        ("MEM-X110-PROVENANCE", brody_root / "data/scientific_oracles/x110/X110_METHOD_PROVENANCE.csv"),
        ("MEM-LEARNING-LEDGER-MISSING", None),
    ):
        _enqueue_artifact_item(
            qpaths["10_Memoire_continuite"],
            qual_id=m_name,
            cwd=brody_root,
            artifact_path=m_path if (m_path is not None and m_path.exists()) else None,
            verification_mode="confrontation",
            priority=85,
            missing_label="RECOVER_FROM_PORTABLE_OR_GITHUB:LEARNING_LEDGER.jsonl",
        )

    # 11. Régressions historiques
    for r_id, r_path in (
        ("REG-X110-REGRESSIONS", brody_root / "data/scientific_oracles/x110/X110_REGRESSIONS.csv"),
        ("REG-F10-RF-DIVERGENCES", brody_root / "F10_RF_HISTORICAL_DIVERGENCES.json"),
        ("REG-AUDIT-21-ROUTES", brody_root / "audit/legacy_root/audit_regression_report.json"),
    ):
        _enqueue_artifact_item(
            qpaths["11_Regressions_historiques"],
            qual_id=r_id,
            cwd=brody_root,
            artifact_path=r_path if r_path.exists() else None,
            verification_mode="recalculation",
            priority=90,
        )

    # 12. Maturité multidimensionnelle
    _enqueue_artifact_item(
        qpaths["12_Maturite_multidimensionnelle"],
        qual_id="MAT-CONCORDANCE-AND-78-FAMILIES",
        cwd=harness_root,
        artifact_path=harness_root / "136_CARTOGRAPHIE_PROFONDE_BRODY_78_FAMILLES.json",
        verification_mode="confrontation",
        priority=95,
    )

    for qp in qpaths.values():
        if not qp.exists():
            qp.write_text(json.dumps({"schema": "obsidia/qual-queue/1", "items": {}, "missing_proof_obligations": []}, indent=2), encoding="utf-8")

    queue_counts = {
        name: len(json.loads(qp.read_text(encoding="utf-8")).get("items", {}))
        for name, qp in qpaths.items()
    }
    return {
        "schema": "obsidia/brody-12-exhaustive-queues/1",
        "queue_dir": str(out_dir),
        "queues_count": len(qpaths),
        "items_per_queue": queue_counts,
        "total_typed_items": sum(queue_counts.values()),
        "test_files_count": total_test_files,
        "collectable_scenarios_count": total_collectable_scenarios,
        "denominator_complete": False,
        "denominator_note": "Incomplet tant que les sources manquantes (RF_*.jsonl, LEARNING_LEDGER.jsonl, OBSIDIA_ALL_FAMILIES_METRICS.csv, etc.) n'ont pas été récupérées.",
    }


def run_12_exhaustive_queues(
    *,
    queue_dir: pathlib.Path,
    registry_path: pathlib.Path,
    public_preuves_root: pathlib.Path | None = None,
    max_seconds_per_queue: float = 120.0,
    target_branch: str = "integration/capitalisation-scientifique",
) -> dict[str, Any]:
    """Enchaîne déterministement les 12 files indépendantes avec reprise et capitalisation."""
    results: dict[str, Any] = {}
    shared_idx = queue_dir / "shared_proofs_index.json"
    for name in BRODY_12_QUEUE_NAMES:
        qp = queue_dir / f"{name}_queue.json"
        if not qp.exists():
            continue
        results[name] = run_qualification_queue(
            queue_path=qp,
            registry_path=registry_path,
            max_seconds=max_seconds_per_queue,
            public_preuves_root=public_preuves_root,
            target_branch=target_branch,
            chantier_id="Brody",
            shared_proofs_index_path=shared_idx,
            active_worktree_guard=True,
        )
    return {
        "schema": "obsidia/brody-12-exhaustive-run/1",
        "queues": results,
        "llm_calls": 0,
        "auto_repair_allowed": False,
    }
