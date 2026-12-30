"""Moteur LOT23 — Synchronisation dynamique des configurations machines (sans identité hôte figée)."""
from __future__ import annotations

import hashlib
import os
import pathlib
import platform
import sys
from typing import Any

EXCLUDED_NAMES = {".env", ".git", ".venv", "__pycache__", ".claude", ".codex", ".gemini", "secrets", "credentials"}


def declare_machine_profile(*, runtime_root: pathlib.Path) -> dict[str, Any]:
    """Déclare dynamiquement la machine courante sans identifiant figé."""
    node = platform.node() or "unknown-host"
    raw_id = f"{node}:{platform.system()}:{platform.machine()}:{sys.version_info.major}.{sys.version_info.minor}"
    machine_id = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:16]
    return {
        "schema": "lot23/machine-profile/1",
        "machine_id": machine_id,
        "hostname": node,
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count() or 1,
        "runtime_root": str(runtime_root),
    }


def _is_link_or_junction(path: pathlib.Path) -> bool:
    is_junction = getattr(os.path, "isjunction", None)
    return path.is_symlink() or (bool(is_junction(path)) if callable(is_junction) else False)


def build_safe_sync_manifest(root: pathlib.Path, *, config_globs: tuple[str, ...] = ("*.json", "*.toml")) -> dict[str, Any]:
    """Construit un manifeste SHA-256 portable en bloquant symlinks, jonctions Windows, secrets et configs globales."""
    entries: dict[str, str] = {}
    excluded: list[str] = []
    blocked_links: list[str] = []
    for pattern in config_globs:
        for p in sorted(root.glob(pattern)):
            if _is_link_or_junction(p):
                blocked_links.append(p.name)
                continue
            if not p.is_file():
                continue
            if any(part.lower() in EXCLUDED_NAMES or "secret" in part.lower() or "token" in part.lower() or part.lower().startswith(".env") for part in p.parts):
                excluded.append(p.name)
                continue
            entries[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return {
        "schema": "lot23/sync-manifest/1",
        "entries": entries,
        "excluded_sensitive": excluded,
        "blocked_links_and_junctions": blocked_links,
    }


def detect_config_drift(*, baseline: dict[str, str], current: dict[str, str]) -> dict[str, Any]:
    added = sorted(set(current) - set(baseline))
    removed = sorted(set(baseline) - set(current))
    changed = sorted(k for k in set(baseline) & set(current) if baseline[k] != current[k])
    return {"drifted": bool(added or removed or changed), "added": added, "removed": removed, "changed": changed}
