"""Orchestrateur fractal générique (stdlib uniquement) : P01 -> P08 sans dépendance Desktop/auteur."""
from __future__ import annotations

import hashlib
import pathlib
import shutil
from typing import Any


def snapshot_tree_sha256(root: pathlib.Path, *, limit: int = 100) -> dict[str, str]:
    files = sorted([p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts])[:limit]
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def check_fractal_phase_admission(*, phase: str, operation_nature: str) -> dict[str, Any]:
    """Vérifie mécaniquement qu'une réparation en phase P02 (réunification) est bloquée et différée."""
    if phase == "P02" and operation_nature == "REPARATION":
        return {"admitted": False, "decision": "DENY", "defer_anomaly": True, "reason": "repair_forbidden_during_reunification_P02"}
    if phase == "P07" and operation_nature == "REPARATION":
        return {"admitted": True, "decision": "ALLOW", "defer_anomaly": False, "reason": "repair_authorized_in_P07"}
    return {"admitted": True, "decision": "ALLOW", "defer_anomaly": False, "reason": "phase_compatible"}


def run_generic_isolated_audit(
    *,
    source_dir: pathlib.Path,
    lab_dir: pathlib.Path,
) -> dict[str, Any]:
    """Exécute un audit fractal générique sur copie isolée sans modifier la source."""
    before = snapshot_tree_sha256(source_dir)
    copy_dir = lab_dir / "copy"
    if copy_dir.exists():
        shutil.rmtree(copy_dir)
    shutil.copytree(source_dir, copy_dir, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    copied_shas = snapshot_tree_sha256(copy_dir)
    p02_repair = check_fractal_phase_admission(phase="P02", operation_nature="REPARATION")
    p07_repair = check_fractal_phase_admission(phase="P07", operation_nature="REPARATION")
    after = snapshot_tree_sha256(source_dir)
    return {
        "schema": "obsidia-tooling/generic-business-runner/1",
        "source_untouched": before == after,
        "faithful_copy": before == copied_shas,
        "files_checked": len(before),
        "p02_repair_blocked_and_deferred": (not p02_repair["admitted"]) and p02_repair["defer_anomaly"],
        "p07_repair_allowed": p07_repair["admitted"],
        "llm_calls": 0,
    }
