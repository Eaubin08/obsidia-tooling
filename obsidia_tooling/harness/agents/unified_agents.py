"""Registre et dispatch unifié des agents déterministes A0 du runtime canonique LOT13."""
from __future__ import annotations

import pathlib
from typing import Any

from .lot11_agents import run_agent as run_lot11_agent
from .lot12_agents import run_lot12_agent
from ..lot14_io_optimizer import optimize_io


def run_unified_agent(agent_id: str, *, store_path: pathlib.Path, params: dict[str, Any] | None = None) -> dict[str, Any]:
    if agent_id.startswith("ag-lot11-"):
        return run_lot11_agent(agent_id, store_path=store_path, params=params)
    if agent_id.startswith("ag-lot12-"):
        return run_lot12_agent(agent_id, store_path=store_path, params=params)
    if agent_id == "ag-lot14-io-optimizer":
        p = params or {}
        res = optimize_io(
            raw_text=str(p.get("raw_text", "")),
            returncode=int(p.get("returncode", 0)),
            mode=str(p.get("mode", "E")),
            artifact_kind=str(p.get("artifact_kind", "command_output")),
        )
        return {"ok": res["preservation"]["preserved"], "agent_id": agent_id, "llm_used": False, "result": res}
    return {"ok": False, "agent_id": agent_id, "llm_used": False, "error": "unknown_unified_agent"}
