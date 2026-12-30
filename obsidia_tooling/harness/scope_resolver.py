"""Résolution sûre des périmètres et ressources (chemins Windows, liens symboliques, jonctions, UNC, TOCTOU)."""
from __future__ import annotations

import os
import pathlib
import stat
from typing import Any


def _is_unc_or_network(raw: str) -> bool:
    s = raw.strip().replace("/", "\\")
    return s.startswith("\\\\")


def _is_reparse_or_symlink(p: pathlib.Path) -> bool:
    try:
        if p.is_symlink():
            return True
        st = os.lstat(p)
        if hasattr(st, "st_file_attributes"):
            FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
            if bool(st.st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT):
                return True
    except OSError:
        return False
    return False


def resolve_resource_path(raw_path: str, *, base_dir: str | pathlib.Path | None = None) -> dict[str, Any]:
    """Résout un chemin déclaré vers sa cible effective sans se limiter à un préfixe textuel."""
    if not raw_path or not isinstance(raw_path, str):
        return {"ok": False, "reason": "empty_path"}

    is_unc = _is_unc_or_network(raw_path)
    p = pathlib.Path(raw_path)
    if not p.is_absolute() and base_dir is not None and not is_unc:
        p = pathlib.Path(base_dir) / p

    # Détecter si un composant existant du chemin est un lien symbolique ou une jonction Windows
    reparse_components: list[str] = []
    cur = p
    for candidate in [p, *p.parents]:
        if candidate.exists() or candidate.is_symlink():
            if _is_reparse_or_symlink(candidate):
                reparse_components.append(str(candidate))

    try:
        resolved = pathlib.Path(os.path.realpath(p))
    except OSError as exc:
        return {"ok": False, "reason": f"realpath_error:{exc}", "declared": raw_path, "is_unc": is_unc}

    exists = resolved.exists()
    fingerprint = None
    if exists:
        try:
            st = os.stat(resolved)
            fingerprint = {
                "st_dev": st.st_dev,
                "st_ino": st.st_ino,
                "st_size": st.st_size,
                "st_mtime_ns": st.st_mtime_ns,
                "is_dir": stat.S_ISDIR(st.st_mode),
            }
        except OSError:
            fingerprint = None

    return {
        "ok": True,
        "declared": raw_path,
        "normalized_declared": os.path.normcase(os.path.abspath(str(p))) if not is_unc else str(p),
        "effective_target": str(resolved),
        "normcase_target": os.path.normcase(str(resolved)),
        "is_unc": is_unc,
        "has_reparse_or_symlink": len(reparse_components) > 0,
        "reparse_components": reparse_components,
        "exists": exists,
        "fingerprint": fingerprint,
    }


def is_within_allowed_scopes(
    target_info: dict[str, Any],
    allowed_roots: list[str],
    *,
    allow_unc: bool = False,
    allow_symlinks: bool = False,
    excluded_roots: list[str] | None = None,
) -> dict[str, Any]:
    """Vérifie si la cible effective appartient réellement à un des périmètres autorisés."""
    if not target_info.get("ok"):
        return {"allowed": False, "reason": target_info.get("reason", "resolution_failed")}
    if target_info.get("is_unc") and not allow_unc:
        return {"allowed": False, "reason": "unc_network_path_forbidden"}
    if target_info.get("has_reparse_or_symlink") and not allow_symlinks:
        return {
            "allowed": False,
            "reason": "symlink_or_junction_forbidden",
            "reparse_components": target_info.get("reparse_components"),
        }

    eff = pathlib.Path(target_info["effective_target"])
    eff_norm = os.path.normcase(str(eff))

    # Vérifier exclusions d'abord
    for ex in excluded_roots or []:
        ex_res = os.path.normcase(os.path.realpath(ex))
        try:
            pathlib.Path(eff_norm).relative_to(pathlib.Path(ex_res))
            return {"allowed": False, "reason": f"excluded_scope:{ex_res}"}
        except ValueError:
            pass

    for root in allowed_roots:
        root_res = os.path.normcase(os.path.realpath(root))
        try:
            pathlib.Path(eff_norm).relative_to(pathlib.Path(root_res))
            return {"allowed": True, "matched_root": root_res, "effective_target": target_info["effective_target"]}
        except ValueError:
            continue

    return {
        "allowed": False,
        "reason": "outside_allowed_scopes",
        "effective_target": target_info["effective_target"],
    }


def detect_target_change(initial_info: dict[str, Any], raw_path: str, *, base_dir: str | pathlib.Path | None = None) -> dict[str, Any]:
    """Détecte un changement de cible entre la validation PRE et l'exécution (TOCTOU)."""
    current = resolve_resource_path(raw_path, base_dir=base_dir)
    if not current.get("ok"):
        return {"changed": True, "reason": "target_unavailable_after_validation"}
    if current.get("normcase_target") != initial_info.get("normcase_target"):
        return {
            "changed": True,
            "reason": "effective_target_changed",
            "before": initial_info.get("effective_target"),
            "after": current.get("effective_target"),
        }
    if initial_info.get("exists") and not current.get("exists"):
        return {"changed": True, "reason": "target_disappeared_after_validation"}
    f1 = initial_info.get("fingerprint")
    f2 = current.get("fingerprint")
    if f1 and f2 and (f1.get("st_ino") != f2.get("st_ino") or f1.get("st_dev") != f2.get("st_dev")):
        return {"changed": True, "reason": "inode_or_device_changed"}
    return {"changed": False, "reason": "stable", "effective_target": current.get("effective_target")}
