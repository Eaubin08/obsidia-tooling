"""Moteur déterministe LOT17 — Ponytail 5.4.0 (YAGNI, anti-duplication, préservation patrimoniale)."""
from __future__ import annotations

import ast
import pathlib
import re
from typing import Any

PONYTAIL_REF = {
    "source": "https://github.com/DietrichGebert/ponytail",
    "version": "5.4.0",
    "commit": "c01848810e995f356b91dfcf5d1d24fa8c5dda67",
    "license": "MIT",
}

PONYTAIL_MARKER_RE = re.compile(r"#\s*(?:ponytail|TODO\(ponytail\))\s*:\s*(.+)", re.IGNORECASE)


def scan_ponytail_debt(root: pathlib.Path, *, extensions: tuple[str, ...] = (".py", ".js", ".ts")) -> dict[str, Any]:
    """Recense les marqueurs explicites `ponytail:` sans modifier les fichiers."""
    markers: list[dict[str, Any]] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix not in extensions:
            continue
        if any(part in {".git", ".venv", "node_modules", "__pycache__", "vendor"} for part in p.parts):
            continue
        try:
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for idx, line in enumerate(lines, 1):
            m = PONYTAIL_MARKER_RE.search(line)
            if m:
                markers.append({"file": str(p.relative_to(root)), "line": idx, "note": m.group(1).strip()})
    return {"schema": "lot17/debt-scan/1", "count": len(markers), "markers": markers, "llm_calls": 0}


def evaluate_yagni_complexity(
    source_code: str,
    *,
    max_lines: int = 300,
    max_function_lines: int = 80,
    protected_names: set[str] | None = None,
    behavior_preserved: bool | None = None,
) -> dict[str, Any]:
    """Analyse AST déterministe : complexité, symboles protégés et exigence de preuve de préservation."""
    protected = protected_names or set()
    tree = ast.parse(source_code)
    lines = source_code.splitlines()
    long_functions: list[dict[str, Any]] = []
    protected_preserved: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            if node.name in protected or node.name.startswith(("oracle_", "invariant_", "cat_")):
                protected_preserved.append(node.name)
                continue
            if span > max_function_lines:
                long_functions.append({"name": node.name, "lines": span, "limit": max_function_lines})

    oversized = len(lines) > max_lines
    return {
        "schema": "lot17/yagni-check/1",
        "total_lines": len(lines),
        "oversized_file": oversized,
        "long_functions": long_functions,
        "protected_preserved": sorted(set(protected_preserved)),
        "behavior_preserved": behavior_preserved,
        "simplification_safe": behavior_preserved is True,
        "reason": "behavior_preservation_verified" if behavior_preserved is True else "functional_preservation_unproven",
        "llm_calls": 0,
    }


def find_existing_capability(query: str, *, registry: list[dict[str, Any]]) -> dict[str, Any]:
    """Empêche la recréation d'une capacité déjà présente dans le registre Harness/Tooling."""
    tokens = {t for t in re.split(r"[^a-z0-9_]+", query.lower()) if len(t) >= 3}
    matches: list[dict[str, Any]] = []
    for item in registry:
        hay = f"{item.get('name', '')} {item.get('description', '')} {' '.join(item.get('tags', []))}".lower()
        score = sum(1 for tok in tokens if tok in hay)
        if score > 0:
            matches.append({"name": item.get("name"), "owner": item.get("owner"), "score": score})
    matches.sort(key=lambda x: (-x["score"], str(x["name"])))
    return {
        "schema": "lot17/reuse-lookup/1",
        "reuse_found": bool(matches),
        "matches": matches[:5],
        "llm_calls": 0,
    }


def verify_behavior_preserved(*, before_outputs: list[Any], after_outputs: list[Any]) -> dict[str, Any]:
    """Sonde comportementale : toute simplification doit préserver exactement les sorties attendues."""
    preserved = before_outputs == after_outputs
    return {
        "schema": "lot17/behavior-probe/1",
        "preserved": preserved,
        "cases_checked": len(before_outputs),
        "verdict": "BEHAVIOR_PRESERVED" if preserved else "REGRESSION_BLOCKED",
        "llm_calls": 0,
    }
