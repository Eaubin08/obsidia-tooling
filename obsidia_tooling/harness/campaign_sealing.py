"""Scellement ordonné et vérification des campagnes LOT10 QUATER (DEF08)."""
from __future__ import annotations

import pathlib
from typing import Any

from .storage import atomic_write_json, sha256_bytes, utc_now

MANIFEST_FILENAME = "campaign_manifest_sha256.json"


def seal_campaign_directory(
    camp_dir: pathlib.Path,
    *,
    campaign_id: str,
    final_state: str,
    summary_payload: dict[str, Any],
    checkpoint_payload: dict[str, Any],
    extra_results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Exécute la séquence de clôture 1..9 sans aucune réécriture post-scellement."""
    camp_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = camp_dir / MANIFEST_FILENAME
    if manifest_path.exists():
        raise RuntimeError(f"campaign_already_sealed:{camp_dir}")

    # 3. Écriture des résultats définitifs
    for filename, payload in (extra_results or {}).items():
        atomic_write_json(camp_dir / filename, payload)
    summary_path = camp_dir / "campaign_summary.json"
    atomic_write_json(summary_path, summary_payload)

    # 4. Écriture du checkpoint final (dernière écriture de checkpoint.json)
    cp_path = camp_dir / "checkpoint.json"
    atomic_write_json(cp_path, checkpoint_payload)

    # 5. Écriture du receipt final
    receipt_path = camp_dir / "receipt.json"
    receipt_payload = {
        "schema": "lot10_quater/campaign-receipt/1",
        "campaign_id": campaign_id,
        "final_state": final_state,
        "sealed_at": utc_now(),
        "checks": summary_payload.get("checks", 0),
        "passed": summary_payload.get("passed", 0),
        "failed": summary_payload.get("failed", 0),
        "skipped": summary_payload.get("skipped", 0),
        "checkpoint_sha256": sha256_bytes(cp_path.read_bytes()),
        "summary_sha256": sha256_bytes(summary_path.read_bytes()),
    }
    atomic_write_json(receipt_path, receipt_payload)

    # 6 & 7. Fermeture des écritures et calcul des empreintes SHA-256 binaires
    sealed_files: dict[str, str] = {}
    for f in sorted(camp_dir.glob("*.json")):
        if f.name == MANIFEST_FILENAME:
            continue
        sealed_files[f.name] = sha256_bytes(f.read_bytes())

    manifest_payload = {
        "schema": "lot10_quater/campaign-manifest/1",
        "campaign_id": campaign_id,
        "sealed_at": utc_now(),
        "final_state": final_state,
        "hash_method": "raw_binary_sha256",
        "files": sealed_files,
    }

    # 8. Écriture atomique du manifeste
    atomic_write_json(manifest_path, manifest_payload)

    # 9. Vérification finale du manifeste
    verification = verify_campaign_manifest(camp_dir)
    return {
        "sealed": verification["ok"],
        "manifest_path": str(manifest_path),
        "receipt_path": str(receipt_path),
        "checkpoint_path": str(cp_path),
        "verification": verification,
    }


def verify_campaign_manifest(camp_dir: pathlib.Path) -> dict[str, Any]:
    """Vérifie l'intégrité binaire d'une campagne scellée."""
    import json

    manifest_path = camp_dir / MANIFEST_FILENAME
    if not manifest_path.exists():
        return {"ok": False, "reason": "manifest_missing", "checked": 0, "mismatches": ["manifest_missing"]}

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return {"ok": False, "reason": "invalid_manifest_structure", "checked": 0, "mismatches": ["invalid_manifest_structure"]}

    if MANIFEST_FILENAME in files:
        return {"ok": False, "reason": "manifest_self_referential", "checked": len(files), "mismatches": [MANIFEST_FILENAME]}

    mismatches: list[dict[str, Any]] = []
    for rel, expected in files.items():
        p = camp_dir / rel
        if not p.exists():
            mismatches.append({"file": rel, "reason": "missing"})
        else:
            actual = sha256_bytes(p.read_bytes())
            if actual != expected:
                mismatches.append({"file": rel, "reason": "hash_mismatch", "expected": expected, "actual": actual})

    required_sealed = ("checkpoint.json", "receipt.json", "campaign_summary.json")
    for req in required_sealed:
        if req not in files:
            mismatches.append({"file": req, "reason": "not_covered_by_manifest"})

    return {
        "ok": len(mismatches) == 0,
        "campaign_id": data.get("campaign_id"),
        "checked": len(files),
        "mismatches": mismatches,
    }
