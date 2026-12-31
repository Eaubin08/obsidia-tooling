"""Transport portable, synchronisation incrémentale et reprise sur interruption (stdlib uniquement)."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
from typing import Any

EXCLUDED_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules", "campaigns", "campaigns_op02", "vendor"}
FORBIDDEN_PATH_PARTS = {".claude", ".codex", ".gemini", ".agy", ".antigravity", ".env", "secrets", "credentials"}


def _is_link_or_junction(path: pathlib.Path) -> bool:
    is_j = getattr(os.path, "isjunction", None)
    return path.is_symlink() or (bool(is_j(path)) if callable(is_j) else False)


def _is_sensitive_or_excluded(rel_parts: tuple[str, ...]) -> bool:
    low = [p.lower() for p in rel_parts]
    if any(p in EXCLUDED_DIRS or p in FORBIDDEN_PATH_PARTS for p in low):
        return True
    return any("secret" in p or "token" in p or p.startswith(".env") for p in low)


def _safe_resolve_under(base: pathlib.Path, rel: str) -> pathlib.Path:
    base_res = base.resolve()
    target = (base_res / rel).resolve()
    if not target.is_relative_to(base_res):
        raise PermissionError(f"path_escape_refused:{rel}")
    return target


def export_portable_bundle(
    *,
    source_root: pathlib.Path,
    bundle_dir: pathlib.Path,
    include_dirs: tuple[str, ...] = ("moteur", "adaptateurs", "tests"),
    include_files: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Construit une distribution portable vérifiée par SHA-256 sans secrets, .venv ni chemins figés."""
    bundle_dir.mkdir(parents=True, exist_ok=True)
    payload_dir = bundle_dir / "payload"
    payload_dir.mkdir(parents=True, exist_ok=True)

    manifest_entries: dict[str, str] = {}
    excluded: list[str] = []

    def _copy_file(p: pathlib.Path, rel: str) -> None:
        if _is_link_or_junction(p) or _is_sensitive_or_excluded(pathlib.Path(rel).parts):
            excluded.append(rel)
            return
        dst = _safe_resolve_under(payload_dir, rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst)
        manifest_entries[rel] = hashlib.sha256(dst.read_bytes()).hexdigest()

    for dname in include_dirs:
        d = source_root / dname
        if not d.exists() or _is_link_or_junction(d):
            continue
        for p in sorted(d.rglob("*")):
            if p.is_file():
                rel = str(p.relative_to(source_root)).replace("\\", "/")
                _copy_file(p, rel)

    for fname in include_files:
        p = source_root / fname
        if p.exists() and p.is_file():
            _copy_file(p, fname.replace("\\", "/"))

    man = {
        "schema": "obsidia-tooling/portable-bundle/1",
        "entry_count": len(manifest_entries),
        "excluded_count": len(excluded),
        "excluded_sample": excluded[:20],
        "entries": manifest_entries,
    }
    (bundle_dir / "bundle_manifest_sha256.json").write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")
    return man


def restore_bundle_incremental(
    *,
    bundle_dir: pathlib.Path,
    target_root: pathlib.Path,
    max_files_this_pass: int | None = None,
    preserve_divergent: bool = True,
) -> dict[str, Any]:
    """Restitue un bundle vers target_root de façon incrémentale et reprenable après interruption."""
    man = json.loads((bundle_dir / "bundle_manifest_sha256.json").read_text(encoding="utf-8"))
    entries: dict[str, str] = man["entries"]
    payload_dir = bundle_dir / "payload"
    target_root.mkdir(parents=True, exist_ok=True)

    copied = 0
    skipped_already_valid = 0
    divergent_preserved: list[str] = []
    interrupted = False

    for rel in sorted(entries):
        if _is_sensitive_or_excluded(pathlib.Path(rel).parts):
            raise PermissionError(f"forbidden_rel_path:{rel}")
        src = _safe_resolve_under(payload_dir, rel)
        dst = _safe_resolve_under(target_root, rel)
        expected_sha = entries[rel]

        if dst.exists():
            cur_sha = hashlib.sha256(dst.read_bytes()).hexdigest()
            if cur_sha == expected_sha:
                skipped_already_valid += 1
                continue
            if preserve_divergent:
                div = dst.with_name(dst.name + ".divergent_orig")
                if not div.exists():
                    shutil.copy2(dst, div)
                divergent_preserved.append(rel)

        if max_files_this_pass is not None and copied >= max_files_this_pass:
            interrupted = True
            break

        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1

    # Vérification finale SHA-256
    verified = 0
    missing_or_mismatch: list[str] = []
    for rel, expected_sha in entries.items():
        dst = _safe_resolve_under(target_root, rel)
        if not dst.exists():
            missing_or_mismatch.append(rel)
        elif hashlib.sha256(dst.read_bytes()).hexdigest() != expected_sha:
            missing_or_mismatch.append(rel)
        else:
            verified += 1

    return {
        "schema": "obsidia-tooling/restore-report/1",
        "complete": (not interrupted) and len(missing_or_mismatch) == 0,
        "interrupted": interrupted,
        "copied": copied,
        "skipped_already_valid": skipped_already_valid,
        "verified": verified,
        "total_expected": len(entries),
        "missing_or_mismatch": missing_or_mismatch,
        "divergent_preserved": divergent_preserved,
    }
