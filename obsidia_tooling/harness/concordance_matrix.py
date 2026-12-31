"""Moteur générique de matrice de concordance cumulative A0-A8 par capacité et obligation (stdlib, 0 LLM)."""
from __future__ import annotations

import hashlib
import json
from typing import Any

A0_A8_GRID = {
    "A0": "absent",
    "A1": "code_present",
    "A2": "importable",
    "A3": "contractualized",
    "A4": "connected",
    "A5": "accessible",
    "A6": "executed",
    "A7": "consumed",
    "A8": "validated",
}

SEPARATE_MEASUREMENT_AXES = (
    "presence",
    "structural_restitution",
    "wiring",
    "execution",
    "functional_consumption",
    "validation",
)


def build_concordance_entry(
    *,
    entry_id: str,
    source_historique: str,
    capacite: str,
    organe: str,
    moteur: str,
    famille: str,
    dimension: str,
    formule_ou_oracle: str,
    contrat: str,
    producteur: str,
    consommateur: str,
    niveau_a0_a8: str,
    preuve: dict[str, Any] | None,
    obligation_restante: str,
    measurements: dict[str, str],
    historical_only: bool = True,
    constitutive_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construit une ligne de matrice de concordance en séparant preuve historique et démonstration actuelle."""
    if niveau_a0_a8 not in A0_A8_GRID:
        raise ValueError(f"Invalid A0-A8 level: {niveau_a0_a8}")
    norm_meas = {ax: str(measurements.get(ax, "NON_MESURE")) for ax in SEPARATE_MEASUREMENT_AXES}
    return {
        "entry_id": entry_id,
        "source_historique": source_historique,
        "capacite": capacite,
        "organe": organe,
        "moteur": moteur,
        "famille": famille,
        "dimension": dimension,
        "formule_ou_oracle": formule_ou_oracle,
        "contrat": contrat,
        "producteur": producteur,
        "consommateur": consommateur,
        "niveau_A0_A8": niveau_a0_a8,
        "niveau_label": A0_A8_GRID[niveau_a0_a8],
        "preuve": preuve,
        "historical_proof_only": bool(historical_only),
        "measurements": norm_meas,
        "constitutive_metrics": constitutive_metrics or {},
        "obligation_restante": obligation_restante,
    }


def build_concordance_matrix(
    *,
    matrix_id: str,
    scope: str,
    entries: list[dict[str, Any]],
    inventory_sources: dict[str, dict[str, Any]],
    constitutive_preservation: dict[str, Any],
    connected_tooling: list[str],
) -> dict[str, Any]:
    """Agrège la matrice de concordance cumulative sans plafond arbitraire ni clôture artificielle."""
    by_level: dict[str, int] = {k: 0 for k in A0_A8_GRID}
    by_family: dict[str, int] = {}
    by_dimension: dict[str, int] = {}
    missing_sources: list[str] = []

    for name, info in inventory_sources.items():
        if not info.get("present"):
            missing_sources.append(name)

    for e in entries:
        lvl = e["niveau_A0_A8"]
        by_level[lvl] = by_level.get(lvl, 0) + 1
        by_family[e["famille"]] = by_family.get(e["famille"], 0) + 1
        by_dimension[e["dimension"]] = by_dimension.get(e["dimension"], 0) + 1

    payload = {
        "schema": "obsidia/concordance-matrix/1",
        "matrix_id": matrix_id,
        "scope": scope,
        "a0_a8_grid": A0_A8_GRID,
        "measurement_axes": list(SEPARATE_MEASUREMENT_AXES),
        "connected_tooling": connected_tooling,
        "inventory_sources": inventory_sources,
        "missing_sources_explicit": missing_sources,
        "constitutive_preservation": constitutive_preservation,
        "summary": {
            "total_entries": len(entries),
            "by_level_A0_A8": by_level,
            "by_family": by_family,
            "by_dimension": by_dimension,
            "missing_sources_count": len(missing_sources),
            "artificial_closure": False,
        },
        "entries": entries,
    }
    payload["matrix_sha256"] = hashlib.sha256(
        json.dumps(payload["summary"], sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return payload
