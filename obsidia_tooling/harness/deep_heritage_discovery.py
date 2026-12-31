"""Découverte fonctionnelle et capitalisation scientifique profonde (78 familles, organes, contrats, oracles, ablations — stdlib, 0 LLM)."""
from __future__ import annotations

import hashlib
import pathlib
from typing import Any

FUNCTIONAL_CLASSIFICATIONS = (
    "HISTORICAL_FOUND",
    "SOURCE_PENDING",
    "EXACT_MATCH",
    "MOVED",
    "CURRENT_ENRICHED",
    "HISTORICAL_ENRICHED",
    "PARTIAL",
    "MISSING",
    "DECLARED_ONLY",
    "DUPLICATE",
    "CONFLICT",
    "UNRESOLVED",
)

SENS_20_FAMILIES = (
    ("S01", "Acquisition"),
    ("S02", "Segmentation"),
    ("S03", "Sens lexical"),
    ("S04", "Sens composé"),
    ("S05", "Sens contextuel"),
    ("S06", "Sens relationnel"),
    ("S07", "Sens implicite"),
    ("S08", "Désambiguïsation"),
    ("S09", "Intention"),
    ("S10", "Référents"),
    ("S11", "Polarité"),
    ("S12", "Modalité"),
    ("S13", "Temporalité"),
    ("S14", "Spatialité"),
    ("S15", "Causalité"),
    ("S16", "Symbolisme"),
    ("S17", "Cohérence"),
    ("S18", "Contradiction"),
    ("S19", "Incertitude"),
    ("S20", "SENS final"),
)

COGNITION_30_FAMILIES = (
    ("C01", "MicroCore"),
    ("C02", "Précognition"),
    ("C03", "Pré-raisonnement"),
    ("C04", "Pré-réponse"),
    ("C05", "Pré-action"),
    ("C06", "Balance Engine"),
    ("C07", "Nuages de points"),
    ("C08", "Sélection 21D"),
    ("C09", "Vecteurs d'activation"),
    ("C10", "Arbres dominants"),
    ("C11", "LTCU+"),
    ("C12", "Hexaflux"),
    ("C13", "Réflexes"),
    ("C14", "OS Reverse"),
    ("C15", "Réciproques"),
    ("C16", "Changements d'angle"),
    ("C17", "Projection"),
    ("C18", "Distinction projection/prédiction"),
    ("C19", "Friction"),
    ("C20", "AVDR"),
    ("C21", "Composition"),
    ("C22", "Raisonnement"),
    ("C23", "Méthodes"),
    ("C24", "Métacognition"),
    ("C25", "Continuité"),
    ("C26", "Contradiction cognitive"),
    ("C27", "Qualification"),
    ("C28", "Sélection"),
    ("C29", "Consolidation"),
    ("C30", "Restitution cognitive"),
)

LINGUISTIQUE_28_FAMILIES = (
    ("L01", "Alphabet et signes"),
    ("L02", "Normalisation"),
    ("L03", "Tokenisation native"),
    ("L04", "Lexique FR"),
    ("L05", "Lexique EN"),
    ("L06", "Morphologie"),
    ("L07", "Conjugaison"),
    ("L08", "Accords"),
    ("L09", "Catégories grammaticales"),
    ("L10", "Syntaxe FR"),
    ("L11", "Syntaxe EN"),
    ("L12", "Structures de phrases"),
    ("L13", "Expressions composées"),
    ("L14", "Relations syntaxiques"),
    ("L15", "Référents linguistiques"),
    ("L16", "Correction native"),
    ("L17", "Négation"),
    ("L18", "Interrogation"),
    ("L19", "Condition"),
    ("L20", "Temporalité grammaticale"),
    ("L21", "Sémantique grammaticale"),
    ("L22", "Dialogue"),
    ("L23", "Expression"),
    ("L24", "Communication"),
    ("L25", "Structure de réponse"),
    ("L26", "Restitution FR/EN"),
    ("L27", "Cohérence de réponse"),
    ("L28", "Frontières de connaissance"),
)

TRANSVERSAL_ORGANS = (
    {"id": "ORG-MICROCORE", "name": "MicroCore", "conditional_activation": False},
    {"id": "ORG-BALANCE", "name": "BrodyBalanceEngine", "conditional_activation": False},
    {"id": "ORG-21D", "name": "BrodyPointCloud21DSelector", "conditional_activation": False},
    {"id": "ORG-ACTVEC", "name": "Activation Vector", "conditional_activation": False},
    {"id": "ORG-TREES34", "name": "Dominant Trees (34 arbres)", "conditional_activation": False},
    {"id": "ORG-LTCU", "name": "LTCU+", "conditional_activation": True},
    {"id": "ORG-HEXAFLUX", "name": "Hexaflux", "conditional_activation": True},
    {"id": "ORG-HALO", "name": "Final Sense Halo", "conditional_activation": False},
    {"id": "ORG-MEMZUM", "name": "MEMZUM", "conditional_activation": True},
    {"id": "ORG-ARS-ARD", "name": "ARS/ARD", "conditional_activation": True},
    {"id": "ORG-SRL", "name": "SRL", "conditional_activation": True},
    {"id": "ORG-AVDR", "name": "AVDR", "conditional_activation": True},
    {"id": "ORG-MCR", "name": "Method Contract Registry", "conditional_activation": False},
    {"id": "ORG-MEMORY-8", "name": "Mémoire (native, fractale, multidimensionnelle, procédurielle, temporelle, sémantique, session, intersession)", "conditional_activation": False},
    {"id": "ORG-SWARM", "name": "Swarm", "conditional_activation": True},
    {"id": "ORG-WORLD-IMAGE", "name": "WORLD IMAGE", "conditional_activation": True},
    {"id": "ORG-PWS", "name": "PWS", "conditional_activation": True},
    {"id": "ORG-PCMC", "name": "PCMC", "conditional_activation": True},
    {"id": "ORG-SIRENE", "name": "SIRENE", "conditional_activation": True},
    {"id": "ORG-SCF", "name": "SCF", "conditional_activation": True},
    {"id": "ORG-SHYNTH", "name": "SHYNTH", "conditional_activation": True},
    {"id": "ORG-ADELE", "name": "ADeLe", "conditional_activation": True},
    {"id": "ORG-SIGMA", "name": "Sigma", "conditional_activation": False},
    {"id": "ORG-OS0-OS4", "name": "OS0 à OS4", "conditional_activation": True},
    {"id": "ORG-INTERFACES", "name": "Interfaces KX108, Obsidure, Universal World Graph et World Physique", "conditional_activation": False},
)

COGNITIVE_CHAIN_STAGES = (
    {"stage": 1, "name": "Entrée linguistique", "conditional": False},
    {"stage": 2, "name": "SENS", "conditional": False},
    {"stage": 3, "name": "Contexte", "conditional": False},
    {"stage": 4, "name": "MicroCore", "conditional": False},
    {"stage": 5, "name": "Sélection multidimensionnelle (21D)", "conditional": False},
    {"stage": 6, "name": "Arbres dominants (34 arbres)", "conditional": False},
    {"stage": 7, "name": "Méthodes (GM01-GM06 / MCR)", "conditional": False},
    {"stage": 8, "name": "Raisonnement et composition", "conditional": False},
    {"stage": 9, "name": "Mémoire", "conditional": False},
    {"stage": 10, "name": "Réciproques", "conditional": True},
    {"stage": 11, "name": "Projection et friction", "conditional": True},
    {"stage": 12, "name": "Consolidation", "conditional": True},
    {"stage": 13, "name": "Réalisation native", "conditional": False},
    {"stage": 14, "name": "Restitution FR/EN", "conditional": False},
    {"stage": 15, "name": "Continuité intersession", "conditional": True},
)

CONTRACT_OWNERS = (
    {"contract_id": "FORMULA-BALANCE-ENGINE", "owner_symbol": "BrodyBalanceEngine.compute_balances", "file_hint": "balance"},
    {"contract_id": "LING-DECIPHER-FRAME", "owner_symbol": "structural_deciphering.py", "file_hint": "structural_deciphering.py"},
    {"contract_id": "LING-PROJECT-FLOWS", "owner_symbol": "language_flow_projection.py", "file_hint": "language_flow_projection.py"},
    {"contract_id": "LING-PARSE-UTTERANCE", "owner_symbol": "french_grammar.py", "file_hint": "french_grammar.py"},
    {"contract_id": "LING-REALIZE-RELATION", "owner_symbol": "native_realization.py", "file_hint": "native_realization.py"},
    {"contract_id": "LING-CORRECTION-ADVISORY", "owner_symbol": "native_grammar_correction.py", "file_hint": "native_grammar_correction.py"},
    {"contract_id": "FORMULA-LYAPUNOV-GOVERNANCE", "owner_symbol": "governance_evaluator.py", "file_hint": "governance_evaluator.py"},
    {"contract_id": "GM01-GM06", "owner_symbol": "GM01_REUSE..GM06_TRANSFER", "file_hint": "method"},
    {"contract_id": "FORMULA-NON-DECISION", "owner_symbol": "KX108_ONLY / BRODY_SOVEREIGNTY=NONE", "file_hint": "non_sovereignty"},
)

PRIORITY_SCIENTIFIC_FILES = (
    "OBSIDIA_ALL_FAMILIES_METRICS.csv",
    "OBSIDIA_F10_X1_TO_LATEST_FULL_HISTORY.csv",
    "F10_X1_LATEST_CAPABILITIES.csv",
    "X88_MILLION_METRICS.csv",
    "X88_MILLION_CHECKPOINTS.csv",
    "F10_X88_REPORT.md",
    "X88_MANIFEST.json",
    "F10_X110_REPORT.md",
    "X110_MANIFEST.json",
    "X110_ORACLE_MANIFEST.json",
    "X110_ABLATIONS.csv",
    "X110_METHOD_PROVENANCE.csv",
    "X110_DELAYED_RELOAD.csv",
    "X110_DIVERSITY_METRICS.csv",
    "X110_RELATIONAL_METRICS.csv",
    "X110_REGRESSIONS.csv",
    "X110_TEACHER_LEVELS.csv",
    "LEARNING_LEDGER.jsonl",
    "CHECKPOINT.json",
    "INDEPENDENT_EXAMS.json",
    "TRANSFORMATION_SCORECARD.json",
    "MASSIVE_NATIVE_BUILD_ACTUAL_REPORT.json",
    "FINAL_REPORT.md",
    "FORMULAS_CONTRACTS.jsonl",
    "MATH_MEMORY_INDEX.json",
    "arbres_34.canon.json",
    "scientific_cross_index.json",
    "scientific_cross_bridge.py",
    "relations_matrix",
    "x19_evaluate.py",
    "x21_metrics.py",
    "x21_evaluate_v3.py",
    "x21_forge_final_v3.py",
    "x21_hold_contracts_v1.py",
    "generate_x29_suite.py",
    "cross_oracle.py",
    "cross_roles_v2.py",
)

ABLATION_CAUSAL_AXES = (
    "organe_importable",
    "organe_execute",
    "modification_payload",
    "modification_graphe_relations",
    "modification_raisonnement",
    "modification_reponse_visible",
    "modification_memoire",
    "modification_decision_selection",
    "contribution_utile",
    "contribution_redondante",
    "contradiction_ou_regression_induite",
)

ORACLE_SIX_LAYERS = (
    "oracle_construit_avant_execution",
    "resultat_produit_par_moteur",
    "projection_observee",
    "comparateur_independant",
    "mesures",
    "consommation_cognitive_effective",
)


def _sha256_16(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def build_capability_entry(
    *,
    functionality_id: str,
    historical_name: str,
    functional_axis: str,
    functional_family: str,
    milestone_origin: str,
    milestone_evolutions: list[str],
    historical_source: str,
    historical_symbol: str,
    historical_sha256: str | None,
    ast_fingerprint: str | None,
    current_source: str | None,
    current_symbol: str | None,
    producer: str,
    consumers: list[str],
    dependencies: list[str],
    input_contract: str,
    output_contract: str,
    implementation_status: str,
    activation_status: str,
    validation_status: str,
    historical_evidence: str | None,
    required_work: str,
    hold_reason: str | None = None,
) -> dict[str, Any]:
    if implementation_status not in FUNCTIONAL_CLASSIFICATIONS:
        raise ValueError(f"Unknown classification: {implementation_status}")
    return {
        "functionality_id": functionality_id,
        "historical_name": historical_name,
        "functional_axis": functional_axis,
        "functional_family": functional_family,
        "milestone_origin": milestone_origin,
        "milestone_evolutions": milestone_evolutions,
        "historical_source": historical_source,
        "historical_symbol": historical_symbol,
        "historical_sha256": historical_sha256,
        "ast_fingerprint": ast_fingerprint,
        "current_source": current_source,
        "current_symbol": current_symbol,
        "producer": producer,
        "consumers": consumers,
        "dependencies": dependencies,
        "input_contract": input_contract,
        "output_contract": output_contract,
        "implementation_status": implementation_status,
        "activation_status": activation_status,
        "validation_status": validation_status,
        "historical_evidence": historical_evidence,
        "required_work": required_work,
        "hold_reason": hold_reason,
        "functionally_wired": bool(consumers) and implementation_status in ("EXACT_MATCH", "MOVED", "CURRENT_ENRICHED", "HISTORICAL_ENRICHED"),
    }


def _find_first_match(root: pathlib.Path, filename: str) -> pathlib.Path | None:
    excl = {".git", ".venv", "__pycache__", "node_modules"}
    for p in root.rglob(filename):
        if not (set(p.parts) & excl):
            return p
    return None


def discover_brody_deep_heritage(
    *,
    brody_root: pathlib.Path,
    downloads_root: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Découvre en lecture seule le patrimoine profond 78 familles, organes, contrats, chaînes et sources scientifiques."""
    # 1. Cartographie des 78 familles (grille historique non plafonnante)
    capabilities: list[dict[str, Any]] = []
    for axis, fam_list, default_org, default_origin in (
        ("SENS", SENS_20_FAMILIES, "app/semantic/lattice + brody/linguistic", "F10/SENS03"),
        ("Cognition", COGNITION_30_FAMILIES, "brody/cognition", "COG01-COG08"),
        ("Linguistique", LINGUISTIQUE_28_FAMILIES, "brody/linguistic", "X01-X99/F10"),
    ):
        for fid, fname in fam_list:
            capabilities.append(
                build_capability_entry(
                    functionality_id=f"{axis.upper()}-{fid}",
                    historical_name=fname,
                    functional_axis=axis,
                    functional_family=f"{fid} {fname}",
                    milestone_origin=default_origin,
                    milestone_evolutions=["X100-X117", "X118-X138", "X139-X144", "F10_RF", "OP32-B"],
                    historical_source=f"{default_origin}:{fname}",
                    historical_symbol=fid,
                    historical_sha256=None,
                    ast_fingerprint=None,
                    current_source=default_org if (brody_root / default_org.split()[0]).exists() else None,
                    current_symbol=fid,
                    producer=default_org,
                    consumers=["BrodyConversationalPipeline.process_turn"] if axis in ("SENS", "Cognition", "Linguistique") else [],
                    dependencies=["KX108_ONLY"],
                    input_contract="UtteranceFrame",
                    output_contract="GovernedResponse",
                    implementation_status="HISTORICAL_FOUND" if (brody_root / default_org.split()[0]).exists() else "SOURCE_PENDING",
                    activation_status="CONDITIONAL_OR_ACTIVE",
                    validation_status="HISTORICAL_PROOF_REUSABLE_NEEDS_HARNESS_CORROBORATION",
                    historical_evidence="F10_RF_CUMULATIVE_FUNCTIONAL_MATRIX.json",
                    required_work="CORROBORATE_END_TO_END_WITHOUT_MUTATION",
                )
            )

    # 2. Sources scientifiques prioritaires (sans reconstruction si absente)
    scientific_sources: dict[str, dict[str, Any]] = {}
    for target in PRIORITY_SCIENTIFIC_FILES:
        hit = _find_first_match(brody_root, target)
        if hit is None and downloads_root is not None and (downloads_root / target).exists():
            hit = downloads_root / target
        if hit is not None:
            scientific_sources[target] = {
                "status": "PRESENT",
                "path": str(hit.relative_to(brody_root)) if brody_root in hit.parents else str(hit),
                "sha256_16": _sha256_16(hit) if hit.is_file() else None,
            }
        else:
            scientific_sources[target] = {"status": "MISSING", "path": None, "sha256_16": None}

    # 3. Propriétaires de contrats authentiques
    contracts_status: list[dict[str, Any]] = []
    for c in CONTRACT_OWNERS:
        hint = c["file_hint"]
        hit = _find_first_match(brody_root, hint) if hint.endswith(".py") else None
        contracts_status.append(
            {
                "contract_id": c["contract_id"],
                "owner_symbol": c["owner_symbol"],
                "file_found": str(hit.relative_to(brody_root)) if hit else None,
                "status": "PRESENT_VERIFY_RUNTIME" if hit else "HISTORICAL_FOUND_VERIFY_SYMBOL",
            }
        )

    # 4. Raccordements UCR25 et BrodyConversationalPipeline.process_turn()
    pipeline_hits = [
        str(p.relative_to(brody_root)).replace("\\", "/")
        for p in sorted(brody_root.rglob("*.py"))
        if ".git" not in p.parts and "freeze" not in str(p).lower() and ("conversational_pipeline" in p.name.lower() or "ucr25" in p.name.lower())
    ][:20]

    # 5. Historique MERGE00-MERGE10
    merge_history = {
        f"MERGE{i:02d}": {
            "stage": label,
            "archive_or_deliverable_present": any(
                downloads_root is not None and any(downloads_root.glob(f"MERGE{i:02d}*"))
                for _ in [0]
            ),
        }
        for i, label in enumerate((
            "corpus",
            "extraction fonctionnelle",
            "évolution historique",
            "concordance",
            "réconciliation",
            "implantation",
            "réparation",
            "activation runtime",
            "relations et UWG",
            "validation",
            "Freeze",
        ))
    }

    present_sci = sum(1 for v in scientific_sources.values() if v["status"] == "PRESENT")
    missing_sci = [k for k, v in scientific_sources.items() if v["status"] == "MISSING"]

    return {
        "schema": "obsidia/brody-deep-heritage/1",
        "brody_root": str(brody_root),
        "families_78_count": len(capabilities),
        "families_is_ceiling": False,
        "transversal_organs_count": len(TRANSVERSAL_ORGANS),
        "transversal_organs": TRANSVERSAL_ORGANS,
        "cognitive_chain_stages": COGNITIVE_CHAIN_STAGES,
        "pipeline_and_ucr25_matches": pipeline_hits,
        "contracts_status": contracts_status,
        "merge_history_00_10": merge_history,
        "scientific_sources_present_count": present_sci,
        "scientific_sources_missing": missing_sci,
        "scientific_sources": scientific_sources,
        "ablation_protocol": {
            "variants": ["BASE", "A", "B", "AB"],
            "causal_axes": list(ABLATION_CAUSAL_AXES),
            "historical_distinction": {"payload_modified": "12/14", "visible_response_modified": "2/14"},
        },
        "oracle_six_layers": list(ORACLE_SIX_LAYERS),
        "cross_coverage_grid": {
            "historical_qual_families": 18,
            "composable_x21_families": 9,
            "individual_cells": 108,
            "cross_cells": 18,
            "total_cells_not_upper_bound": 126,
            "topology_reconstructed": False,
        },
        "capabilities_78": capabilities,
    }
