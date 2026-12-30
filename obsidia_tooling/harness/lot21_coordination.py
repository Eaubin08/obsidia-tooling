"""Moteur LOT21 — Coordination opérationnelle Claude / Codex / AGY / A0 (local-first)."""
from __future__ import annotations

import pathlib
from typing import Any

from .storage import canonical_hash, load_store, mutate_store, utc_now

VALID_ENVIRONMENTS = {"claude", "codex", "agy", "a0-deterministic"}
VALID_FAMILIES = {"A0", "A1", "A2", "A3"}


def register_environment_agent(
    store_path: pathlib.Path,
    *,
    agent_id: str,
    environment: str,
    family: str,
    session_id: str,
    machine_id: str,
    workspace_scope: str,
) -> dict[str, Any]:
    if environment not in VALID_ENVIRONMENTS:
        raise ValueError(f"Unsupported environment: {environment}")
    if family not in VALID_FAMILIES:
        raise ValueError(f"Unsupported family: {family}")

    def _update(data: dict[str, Any]) -> dict[str, Any]:
        agents = data.setdefault("agents", {})
        agents[agent_id] = {
            "agent_id": agent_id,
            "environment": environment,
            "family": family,
            "session_id": session_id,
            "machine_id": machine_id,
            "workspace_scope": workspace_scope,
            "requires_llm": family in {"A2", "A3"},
            "registered_at": utc_now(),
        }
        return agents[agent_id]

    return mutate_store(store_path, _update)


def dispatch_coordinated_task(
    store_path: pathlib.Path,
    *,
    task_id: str,
    agent_id: str,
    mission_id: str,
    workspace_scope: str,
    context_digest: str,
) -> dict[str, Any]:
    """Délègue une tâche en empêchant la double exécution et les conflits de périmètre."""
    def _update(data: dict[str, Any]) -> dict[str, Any]:
        agents = data.get("agents", {})
        agent = agents.get(agent_id)
        if not agent:
            return {"dispatched": False, "reason": "agent_not_registered", "task_id": task_id}
        if agent["workspace_scope"] != workspace_scope:
            return {"dispatched": False, "reason": "workspace_isolation_mismatch", "task_id": task_id}
        tasks = data.setdefault("tasks", {})
        existing = tasks.get(task_id)
        if existing and existing.get("status") in {"RUNNING", "COMPLETED"}:
            return {"dispatched": False, "reason": "duplicate_execution_prevented", "task_id": task_id}
        tasks[task_id] = {
            "task_id": task_id,
            "agent_id": agent_id,
            "environment": agent["environment"],
            "family": agent["family"],
            "mission_id": mission_id,
            "workspace_scope": workspace_scope,
            "context_digest": context_digest,
            "status": "RUNNING",
            "dispatched_at": utc_now(),
            "handoff_sha256": canonical_hash({"task_id": task_id, "agent_id": agent_id, "mission_id": mission_id}),
        }
        return {"dispatched": True, "task": tasks[task_id]}

    return mutate_store(store_path, _update)


def complete_and_handoff_task(store_path: pathlib.Path, *, task_id: str, output_artifact: dict[str, Any]) -> dict[str, Any]:
    def _update(data: dict[str, Any]) -> dict[str, Any]:
        tasks = data.setdefault("tasks", {})
        t = tasks.get(task_id)
        if not t:
            raise KeyError(f"Unknown task_id: {task_id}")
        t["status"] = "COMPLETED"
        t["output_artifact"] = output_artifact
        t["completed_at"] = utc_now()
        t["output_sha256"] = canonical_hash(output_artifact)
        return t

    return mutate_store(store_path, _update)


def resume_coordinated_tasks(store_path: pathlib.Path) -> list[dict[str, Any]]:
    data = load_store(store_path)
    return [t for t in data.get("tasks", {}).values() if t.get("status") == "RUNNING"]
