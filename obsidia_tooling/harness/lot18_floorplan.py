"""Moteur LOT18 — Floorplan (cartographie architecturale, hygiène et comparaison Graphify/natif)."""
from __future__ import annotations

import pathlib
import re
from typing import Any

FLOORPLAN_REF = {
    "source": "https://github.com/haydenschmitty/floorplan",
    "commit": "94f81b463b7617e06d873ac71323ce71644c8399",
    "license": "MIT",
}

SECRET_LINE_RE = re.compile(r"(?:api[_-]?key|secret|password|token)\s*=\s*['\"]([A-Za-z0-9_\-]{12,})['\"]", re.IGNORECASE)
ROUTE_RE = re.compile(r"@(?:app|router)\.(get|post|put|delete|patch)\(\s*['\"]([^'\"]+)['\"]")


def build_architecture_floorplan(
    root: pathlib.Path,
    *,
    include_dirs: tuple[str, ...] = ("moteur", "adaptateurs"),
    attested_relations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Cartographie déterministe des composants, routes exposées et hygiène (sans appel LLM)."""
    components: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []
    hygiene_warnings: list[dict[str, Any]] = []

    for rel_dir in include_dirs:
        base = root / rel_dir
        if not base.exists():
            continue
        for p in sorted(base.rglob("*.py")):
            rel = str(p.relative_to(root)).replace("\\", "/")
            text = p.read_text(encoding="utf-8", errors="ignore")
            lines = text.splitlines()
            components.append({"path": rel, "layer": rel_dir, "lines": len(lines)})
            if len(lines) > 500:
                hygiene_warnings.append({"kind": "oversized_file", "path": rel, "lines": len(lines)})
            for idx, line in enumerate(lines, 1):
                rm = ROUTE_RE.search(line)
                if rm:
                    routes.append({
                        "path": rel,
                        "line": idx,
                        "method": rm.group(1).upper(),
                        "route": rm.group(2),
                        "attestation_status": "CANDIDATE_NOT_ATTESTED",
                    })
                sm = SECRET_LINE_RE.search(line)
                if sm and "example" not in line.lower() and "placeholder" not in line.lower():
                    hygiene_warnings.append({"kind": "potential_secret", "path": rel, "line": idx, "masked": sm.group(1)[:3] + "***"})

    attested = list(attested_relations or [])
    return {
        "schema": "lot18/floorplan-map/1",
        "tool_ref": FLOORPLAN_REF,
        "component_count": len(components),
        "route_count": len(routes),
        "hygiene_warning_count": len(hygiene_warnings),
        "structural_nodes": components,
        "candidate_relations": routes,
        "attested_functional_relations": attested,
        "components": components,
        "routes": routes,
        "hygiene_warnings": hygiene_warnings,
        "comparison_vs_graphify": {
            "floorplan_strengths": ["endpoints/UI-to-backend route tracing", "secret/hygiene checks", "plain-language architectural map"],
            "graphify_strengths": ["25+ tree-sitter AST extraction", "community clustering", "god_nodes/multigraph diagnostics"],
            "harness_patrimony_strengths": ["SHA-256 provenance", "CAT01-CAT92 obligations", "ATTESTED_FUNCTIONAL vs CANDIDATE_NOT_ATTESTED"],
        },
        "llm_calls": 0,
    }
