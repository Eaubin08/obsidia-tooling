"""Moteur déterministe LOT16 — Superpowers 7.1.0 (workflows reproductibles sans LLM)."""
from __future__ import annotations

import datetime
import hashlib
import json
import pathlib
from typing import Any

SUPERPOWERS_REF = {
    "source": "https://github.com/obra/superpowers",
    "version": "7.1.0",
    "commit": "522986dabe61efd8bee711a6ffe30df679cf6195",
    "license": "MIT",
}

SKILL_WORKFLOW_CONTRACT: dict[str, dict[str, Any]] = {
    "brainstorming": {"stage": "design", "requires_llm": False, "deterministic_gate": "problem_structuring_record"},
    "writing-plans": {"stage": "plan", "requires_llm": False, "deterministic_gate": "persistent_plan_state"},
    "using-git-worktrees": {"stage": "isolate", "requires_llm": False, "deterministic_gate": "worktree_isolation_spec"},
    "test-driven-development": {"stage": "implement", "requires_llm": False, "deterministic_gate": "verify_tdd_cycle"},
    "systematic-debugging": {"stage": "debug", "requires_llm": False, "deterministic_gate": "validate_debugging_record"},
    "verification-before-completion": {"stage": "verify", "requires_llm": False, "deterministic_gate": "verify_completion_evidence"},
    "requesting-code-review": {"stage": "review", "requires_llm": False, "deterministic_gate": "review_checklist"},
    "receiving-code-review": {"stage": "review", "requires_llm": False, "deterministic_gate": "technical_verification"},
    "executing-plans": {"stage": "execute", "requires_llm": False, "deterministic_gate": "advance_plan_step"},
    "subagent-driven-development": {"stage": "delegate", "requires_llm": False, "deterministic_gate": "lot09_lot10_boundary"},
    "dispatching-parallel-agents": {"stage": "delegate", "requires_llm": False, "deterministic_gate": "independent_task_partition"},
    "finishing-a-development-branch": {"stage": "close", "requires_llm": False, "deterministic_gate": "branch_integration_check"},
    "writing-skills": {"stage": "meta", "requires_llm": False, "deterministic_gate": "skill_frontmatter_check"},
    "using-superpowers": {"stage": "bootstrap", "requires_llm": False, "deterministic_gate": "skill_discovery"},
    "diagnosing-superpowers": {"stage": "diagnose", "requires_llm": False, "deterministic_gate": "session_trace_audit"},
}


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def verify_tdd_cycle(
    *,
    red_exit_code: int,
    green_exit_code: int,
    red_command: str,
    green_command: str,
    red_observed_output: str = "",
    green_observed_output: str = "",
) -> dict[str, Any]:
    """Distingue déclaration TDD et observation réelle RED (échec) -> GREEN (succès)."""
    red_ok = isinstance(red_exit_code, int) and red_exit_code != 0 and bool(red_command.strip()) and bool(red_observed_output.strip())
    green_ok = isinstance(green_exit_code, int) and green_exit_code == 0 and bool(green_command.strip()) and bool(green_observed_output.strip())
    passed = red_ok and green_ok
    return {
        "gate": "tdd_red_green",
        "passed": passed,
        "evidence_mode": "OBSERVED_EXECUTION" if passed else "DECLARATION_ONLY_OR_INCOMPLETE",
        "red_observed": red_ok,
        "green_observed": green_ok,
        "reason": "tdd_cycle_verified" if passed else "missing_observed_red_or_green_evidence",
        "llm_calls": 0,
    }


def validate_debugging_record(record: dict[str, Any]) -> dict[str, Any]:
    """Contrôle le protocole systematic-debugging (reproduction, cause racine, hypothèse unique, vérification)."""
    required = ("reproduction_cmd", "root_cause", "single_hypothesis", "verification_exit_code")
    missing = [k for k in required if not record.get(k) and record.get(k) != 0]
    verified = not missing and record.get("verification_exit_code") == 0
    return {
        "gate": "systematic_debugging",
        "passed": verified,
        "missing_fields": missing,
        "reason": "debugging_protocol_complete" if verified else "incomplete_or_unverified_debugging",
        "llm_calls": 0,
    }


def verify_completion_evidence(*, command: str, exit_code: int, passed_count: int, failed_count: int) -> dict[str, Any]:
    """Empêche toute déclaration de clôture sans preuve d'exécution fraîche et sans zéro échec."""
    ok = bool(command.strip()) and exit_code == 0 and passed_count > 0 and failed_count == 0
    return {
        "gate": "verification_before_completion",
        "passed": ok,
        "verdict": "VERIFIED_COMPLETE" if ok else "BLOCKED_UNVERIFIED",
        "command": command,
        "exit_code": exit_code,
        "passed_count": passed_count,
        "failed_count": failed_count,
        "llm_calls": 0,
    }


def create_plan_state(plan_path: pathlib.Path, *, plan_id: str, goal: str, steps: list[str]) -> dict[str, Any]:
    """Persiste un plan d'exécution par étapes, reprenable sans LLM."""
    if not steps:
        raise ValueError("steps must not be empty")
    state = {
        "schema": "lot16/plan-state/1",
        "plan_id": plan_id,
        "goal": goal,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "steps": [{"index": i, "title": s, "status": "PENDING", "evidence": None} for i, s in enumerate(steps)],
        "current_index": 0,
        "completed": False,
        "llm_calls": 0,
    }
    state["plan_sha256"] = _canonical_hash({"plan_id": plan_id, "steps": steps})
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return state


def advance_plan_step(plan_path: pathlib.Path, *, step_index: int, evidence: dict[str, Any]) -> dict[str, Any]:
    """Fait avancer une étape du plan après preuve de vérification (fail-closed si step_index invalide)."""
    state = json.loads(plan_path.read_text(encoding="utf-8"))
    if step_index < 0 or step_index >= len(state["steps"]):
        raise IndexError(f"Invalid step_index: {step_index}")
    if not evidence or evidence.get("exit_code", 1) != 0:
        raise ValueError("Step cannot complete without passing verification evidence (exit_code == 0)")
    state["steps"][step_index]["status"] = "DONE"
    state["steps"][step_index]["evidence"] = evidence
    state["updated_at"] = _utc_now()
    next_pending = next((s["index"] for s in state["steps"] if s["status"] != "DONE"), None)
    state["current_index"] = next_pending if next_pending is not None else len(state["steps"])
    state["completed"] = next_pending is None
    plan_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return state


def resume_plan_state(plan_path: pathlib.Path) -> dict[str, Any]:
    """Charge l'état persistant d'un plan pour reprise exacte à l'étape courante."""
    state = json.loads(plan_path.read_text(encoding="utf-8"))
    remaining = [s for s in state["steps"] if s["status"] != "DONE"]
    return {
        "plan_id": state["plan_id"],
        "completed": state["completed"],
        "next_step": remaining[0] if remaining else None,
        "remaining_count": len(remaining),
        "llm_calls": 0,
    }


def plan_worktree_isolation(*, repo_root: pathlib.Path, branch_name: str, base_branch: str = "main") -> dict[str, Any]:
    """Produit le contrat déterministe d'isolation par git worktree (sans modifier le worktree courant)."""
    safe_name = "".join(c if c.isalnum() or c in ("-", "_", "/") else "-" for c in branch_name).strip("-")
    worktree_dir = repo_root / ".worktrees" / safe_name.replace("/", "__")
    return {
        "schema": "lot16/worktree-spec/1",
        "branch": safe_name,
        "base_branch": base_branch,
        "worktree_path": str(worktree_dir),
        "command": ["git", "-C", str(repo_root), "worktree", "add", "-b", safe_name, str(worktree_dir), base_branch],
        "llm_calls": 0,
    }
