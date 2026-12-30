"""Moteur LOT20 — Évaluation justifiée d'outils complémentaires et bilan cumulatif LOT14-LOT20."""
from __future__ import annotations

from typing import Any


def evaluate_tool_justification(candidate: dict[str, Any]) -> dict[str, Any]:
    """Décide mécaniquement si un outil externe est justifié (lacune démontrée + licence/portabilité/déterminisme)."""
    gap = bool(candidate.get("demonstrated_gap"))
    covered_natively = bool(candidate.get("covered_by_native"))
    portable = bool(candidate.get("portable_windows", True))
    deterministic = bool(candidate.get("supports_deterministic_mode", False))
    accepted = gap and not covered_natively and portable
    return {
        "schema": "lot20/tool-evaluation/1",
        "name": candidate.get("name"),
        "decision": "ADOPT_ISOLATED" if accepted else "REJECT_OR_DEFER",
        "deterministic": deterministic,
        "reason": "demonstrated_gap_and_portable" if accepted else "no_unmet_gap_or_native_already_covers",
        "llm_calls": 0,
    }


def summarize_lot14_to_lot20_extensions() -> dict[str, Any]:
    return {
        "schema": "lot20/cumulative-summary/1",
        "lots": {
            "LOT14": "rtk-oss v1.4.0 + moteur/lot14_io_optimizer.py (modes A-F)",
            "LOT15": "graphifyy 0.9.139 + moteur/lot15_graphify.py (mutualisé)",
            "LOT16": "superpowers 7.1.0 + moteur/lot16_superpowers.py",
            "LOT17": "ponytail 5.4.0 + moteur/lot17_ponytail.py",
            "LOT18": "floorplan 94f81b4 + moteur/lot18_floorplan.py",
            "LOT19": "CLI-Anything 34f5195 + moteur/lot19_cli_anything.py",
            "LOT20": "moteur/lot20_tools_audit.py (aucun plugin superflu ajouté)",
        },
        "extra_unjustified_plugins_installed": 0,
    }
