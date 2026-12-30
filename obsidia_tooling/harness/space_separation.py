"""Séparation structurelle et mécanique des 7 espaces du runtime canonique LOT13."""
from __future__ import annotations

import pathlib
from typing import Any

from .storage import sha256_bytes

SPACES = (
    "CANONICAL_SOURCE",
    "HISTORICAL_HERITAGE",
    "OPERATIONAL_STATE",
    "EXECUTION_WORKSPACE",
    "QUALIFICATION_WORKSPACE",
    "SEALED_EVIDENCE",
    "EXTERNAL_DEPENDENCY",
)

WRITE_MATRIX: dict[str, dict[str, bool]] = {
    "CANONICAL_SOURCE": {"runtime_exec": False, "qualification_test": False, "explicit_build_only": True},
    "HISTORICAL_HERITAGE": {"runtime_exec": False, "qualification_test": False, "explicit_build_only": False},
    "OPERATIONAL_STATE": {"runtime_exec": True, "qualification_test": False, "explicit_build_only": True},
    "EXECUTION_WORKSPACE": {"runtime_exec": True, "qualification_test": True, "explicit_build_only": True},
    "QUALIFICATION_WORKSPACE": {"runtime_exec": False, "qualification_test": True, "explicit_build_only": True},
    "SEALED_EVIDENCE": {"runtime_exec": False, "qualification_test": False, "explicit_build_only": False},
    "EXTERNAL_DEPENDENCY": {"runtime_exec": False, "qualification_test": False, "explicit_build_only": False},
}


def classify_path_space(root: pathlib.Path, target: pathlib.Path) -> str:
    try:
        rel = target.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return "QUALIFICATION_WORKSPACE" if "tmp" in str(target).lower() else "EXTERNAL_DEPENDENCY"

    if rel.startswith(("moteur/", "adaptateurs/", "agents/", "contrats/", "politiques/")):
        return "CANONICAL_SOURCE"
    if rel.startswith("runtimes/"):
        return "HISTORICAL_HERITAGE"
    if rel.startswith("preuves/"):
        return "OPERATIONAL_STATE"
    if rel.startswith("campaigns/"):
        return "SEALED_EVIDENCE"
    return "CANONICAL_SOURCE"


def check_write_allowed(root: pathlib.Path, target: pathlib.Path, *, actor_role: str) -> dict[str, Any]:
    """Vérifie mécaniquement si une écriture est autorisée selon l'espace et le rôle."""
    space = classify_path_space(root, target)
    rules = WRITE_MATRIX.get(space, {})
    allowed = bool(rules.get(actor_role, False))
    return {
        "allowed": allowed,
        "space": space,
        "actor_role": actor_role,
        "target": str(target),
        "reason": "write_allowed" if allowed else f"write_forbidden_in_{space}_for_{actor_role}",
    }


def snapshot_protected_hashes(root: pathlib.Path) -> dict[str, str]:
    """Calcule les empreintes SHA-256 des espaces protégés (CANONICAL_SOURCE + HISTORICAL_HERITAGE)."""
    hashes: dict[str, str] = {}
    for folder in ("moteur", "adaptateurs", "agents", "contrats", "politiques", "runtimes"):
        base = root / folder
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if "/__pycache__/" in rel or rel.endswith(".pyc"):
                continue
            hashes[rel] = sha256_bytes(p.read_bytes())
    return hashes


def diff_protected_hashes(before: dict[str, str], after: dict[str, str]) -> dict[str, Any]:
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    modified = sorted(k for k in (set(before) & set(after)) if before[k] != after[k])
    return {
        "intact": not (added or removed or modified),
        "checked": len(before),
        "added": added,
        "removed": removed,
        "modified": modified,
    }
