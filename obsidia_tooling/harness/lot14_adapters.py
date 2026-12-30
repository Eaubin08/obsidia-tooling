"""Adaptateurs LOT14 pour le runtime local, Claude Code, Codex et AGY (sans modifier les configs globales)."""
from __future__ import annotations

import pathlib
from typing import Any

from .lot14_io_optimizer import optimize_io

SUPPORTED_CLIENTS = ("canonical_local", "deterministic_a0", "claude_code", "codex", "agy")


def handle_client_io_request(
    *,
    client: str,
    raw_text: str,
    returncode: int = 0,
    mode: str = "E",
    artifact_kind: str = "command_output",
    rtk_bin: pathlib.Path | None = None,
    rtk_sha256: str | None = None,
) -> dict[str, Any]:
    if client not in SUPPORTED_CLIENTS:
        return {"ok": False, "error": f"unsupported_client:{client}"}
    res = optimize_io(
        raw_text=raw_text,
        returncode=returncode,
        mode=mode,
        artifact_kind=artifact_kind,
        rtk_bin=rtk_bin,
        rtk_sha256=rtk_sha256,
    )
    return {"ok": True, "client": client, "global_config_modified": False, "result": res}
