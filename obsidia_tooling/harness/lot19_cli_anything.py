"""Moteur LOT19 — CLI-Anything (découverte CLI typée, contrats E/S, receipts et autorité LOT10)."""
from __future__ import annotations

import json
import pathlib
import subprocess
from typing import Any, Callable

from .storage import canonical_hash, utc_now

CLI_ANYTHING_REF = {
    "source": "https://github.com/HKUDS/CLI-Anything",
    "commit": "34f519533bc175d2fe287ab8316b0dd99bb9cc43",
    "license": "Apache-2.0",
}


def load_cli_registry(registry_path: pathlib.Path, *, limit: int = 25) -> dict[str, Any]:
    """Découvre les capacités CLI déclarées dans un registre CLI-Anything sans accorder d'autorité."""
    data = json.loads(registry_path.read_text(encoding="utf-8"))
    clis = data.get("clis", [])
    entries = []
    if isinstance(clis, dict):
        for name in sorted(clis)[:limit]:
            item = clis[name] if isinstance(clis[name], dict) else {}
            entries.append({"name": name, "category": item.get("category", "unknown"), "has_json_output": item.get("has_json_output") is True, "authority_granted": False})
    elif isinstance(clis, list):
        for item in sorted((x for x in clis if isinstance(x, dict)), key=lambda x: str(x.get("name", "")))[:limit]:
            entries.append({"name": item.get("name", ""), "category": item.get("category", "unknown"), "has_json_output": item.get("has_json_output") is True, "authority_granted": False})
    return {
        "schema": "lot19/cli-discovery/1",
        "total_available": len(clis) if isinstance(clis, (dict, list)) else 0,
        "sampled": entries,
        "llm_calls": 0,
    }


def execute_typed_cli(
    *,
    capability_id: str,
    command: list[str],
    authority_decision: str,
    cwd: pathlib.Path | None = None,
    timeout_s: int = 15,
    authorized_executor: Callable[..., subprocess.CompletedProcess] | None = None,
) -> dict[str, Any]:
    """Exécute un outil CLI typé uniquement si l'autorité LOT10 est ALLOW (fail-closed sinon)."""
    if authority_decision != "ALLOW" or authorized_executor is None:
        return {
            "schema": "lot19/cli-receipt/1",
            "capability_id": capability_id,
            "executed": False,
            "decision": "DENY" if authority_decision == "DENY" else "BLOCKED",
            "reason": "trusted_executor_required" if authority_decision == "ALLOW" else f"lot10_authority_not_allow:{authority_decision}",
            "exit_code": None,
            "stdout": "",
            "stderr": "",
            "receipt_sha256": canonical_hash({"capability_id": capability_id, "executed": False, "decision": authority_decision}),
            "recorded_at": utc_now(),
        }

    # The host must bind and authorize this exact request. No raw default launcher.
    proc = authorized_executor(capability_id=capability_id, command=list(command), cwd=cwd, timeout_s=timeout_s)
    return {
        "schema": "lot19/cli-receipt/1",
        "capability_id": capability_id,
        "executed": True,
        "decision": "ALLOW",
        "authority_evidence": "EXTERNAL_EXECUTOR_RESPONSIBILITY",
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "receipt_sha256": canonical_hash({"capability_id": capability_id, "command": command, "exit_code": proc.returncode}),
        "recorded_at": utc_now(),
    }


def classify_upstream_cli_hub_failures(failure_ids: list[str]) -> dict[str, Any]:
    """Conserve et classe les échecs upstream CLI-Anything séparément de l'adaptateur natif LOT10."""
    classified = []
    for fid in failure_ids:
        if "matrix_info" in fid:
            kind = "WINDOWS_PATH_SEPARATOR"
        elif "Analytics" in fid or "PreviewBundle" in fid:
            kind = "UPSTREAM_ANALYTICS_OR_HTML_MOCK"
        else:
            kind = "UPSTREAM_OTHER"
        classified.append({"test_id": fid, "classification": kind})
    return {"schema": "lot19/upstream-failures/1", "count": len(classified), "failures": classified}
