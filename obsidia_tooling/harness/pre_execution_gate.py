"""Porte explicite fail-closed avant invocation de mission-execute (DEF06-R)."""
from __future__ import annotations

import pathlib
from typing import Any, Callable

from .storage import canonical_hash, utc_now

REQUIRED_CONDITIONS = (
    "agent_resolved",
    "capability_resolved",
    "mission_valid",
    "scope_compliant",
    "authority_valid",
    "context_authorized",
    "dependencies_available",
    "pre_allow",
)


class InvocationWitness:
    """Témoin indépendant d'invocation pour détecter tout appel à mission-execute."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    @property
    def mission_execute_call_count(self) -> int:
        return sum(1 for c in self.calls if c.get("action") == "mission-execute")

    def record(self, *, component: str, action: str, args: list[str]) -> None:
        self.calls.append({
            "component": component,
            "action": action,
            "args": list(args),
            "recorded_at": utc_now(),
        })

    def wrap_bridge(self, bridge_fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        def _wrapped(component: str, args: list[str], **kwargs: Any) -> dict[str, Any]:
            action = "unknown"
            for tok in args:
                if tok in {
                    "agent-register",
                    "capability-register",
                    "capability-resolve",
                    "mission-create",
                    "mission-validate",
                    "mission-route",
                    "mission-queue",
                    "mission-reserve",
                    "mission-start",
                    "mission-execute",
                    "mission-receipt",
                }:
                    action = tok
                    break
            self.record(component=component, action=action, args=args)
            return bridge_fn(component, args, **kwargs)
        return _wrapped


def evaluate_pre_execution_gate(
    *,
    agent_resolved: bool | None,
    capability_registered: bool | None,
    capability_resolved: bool | None,
    required_capabilities: list[str] | None = None,
    resolved_capabilities: list[str] | None = None,
    missing_capabilities: list[str] | None = None,
    mission_valid: bool | None,
    scope_compliant: bool | None,
    authority_valid: bool | None,
    authority_state: str | None = None,
    context_authorized: bool | None,
    dependencies_available: bool | None,
    pre_ok: bool | None,
    pre_decision: str | None,
    binding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Évalue toutes les préconditions obligatoires avant tout appel à mission-execute."""
    req_caps = list(required_capabilities or [])
    res_caps = set(resolved_capabilities or [])
    miss_caps = list(missing_capabilities or [])
    caps_present = all(c in res_caps for c in req_caps) if req_caps else bool(res_caps)

    cap_ok = (
        capability_registered is True
        and capability_resolved is True
        and caps_present
        and len(miss_caps) == 0
    )
    pre_is_allow = pre_ok is True and pre_decision == "ALLOW"

    conditions: dict[str, dict[str, Any]] = {
        "agent_resolved": {
            "ok": agent_resolved is True,
            "observed": agent_resolved,
        },
        "capability_resolved": {
            "ok": cap_ok,
            "observed": {
                "capability_registered": capability_registered,
                "capability_resolved": capability_resolved,
                "required_capabilities": req_caps,
                "resolved_capabilities": sorted(res_caps),
                "missing_capabilities": miss_caps,
            },
        },
        "mission_valid": {
            "ok": mission_valid is True,
            "observed": mission_valid,
        },
        "scope_compliant": {
            "ok": scope_compliant is True,
            "observed": scope_compliant,
        },
        "authority_valid": {
            "ok": authority_valid is True and authority_state in (None, "ACTIVE"),
            "observed": {"authority_valid": authority_valid, "authority_state": authority_state},
        },
        "context_authorized": {
            "ok": context_authorized is True,
            "observed": context_authorized,
        },
        "dependencies_available": {
            "ok": dependencies_available is True,
            "observed": dependencies_available,
        },
        "pre_allow": {
            "ok": pre_is_allow,
            "observed": {"pre_ok": pre_ok, "pre_decision": pre_decision},
        },
    }

    failed = [name for name in REQUIRED_CONDITIONS if not conditions[name]["ok"]]
    gate_allow = len(failed) == 0

    if gate_allow:
        decision = "ALLOW"
    elif pre_decision in ("HOLD", "UNKNOWN", "REQUIRES_AUTHORIZATION") or (
        dependencies_available is not True and not any(
            k in failed for k in ("scope_compliant", "authority_valid", "pre_allow")
        )
    ):
        decision = "HOLD"
    elif any(k in failed for k in ("agent_resolved", "capability_resolved", "mission_valid", "context_authorized")):
        decision = "BLOCKED"
    else:
        decision = "DENY"

    verdict = {
        "schema": "lot10_quater/pre-execution-gate/1",
        "evaluated_at": utc_now(),
        "gate_allow": gate_allow,
        "decision": decision,
        "failed_conditions": failed,
        "conditions": conditions,
        "binding": dict(binding or {}),
    }
    verdict["verdict_sha256"] = canonical_hash(verdict)
    return verdict


def invoke_mission_execute_guarded(
    *,
    gate_verdict: dict[str, Any],
    bridge_fn: Callable[..., dict[str, Any]],
    lot09_store: pathlib.Path,
    lot10_store: pathlib.Path,
    mission_id: str,
    agent_id: str,
    authorization_id: str,
    operation_id: str,
    nonce: str,
    operation: str,
    resource_path: str,
    required_capabilities: list[str],
    context_bundle_id: str,
    context_store: pathlib.Path,
    pre_event_id: str,
    worker_id: str,
    workspace_root: pathlib.Path,
    mode: str = "INITIAL",
    resume_checkpoint_id: str | None = None,
    dependencies_available: bool = True,
    witness: InvocationWitness | None = None,
) -> dict[str, Any]:
    """Delegate every LOT10 mission invocation to the common runtime boundary."""
    from .execution_boundary import invoke_mission_execute

    return invoke_mission_execute(
        gate_verdict=gate_verdict,
        bridge_fn=bridge_fn,
        lot09_store=lot09_store,
        lot10_store=lot10_store,
        mission_id=mission_id,
        agent_id=agent_id,
        authorization_id=authorization_id,
        operation_id=operation_id,
        nonce=nonce,
        operation=operation,
        resource_path=resource_path,
        required_capabilities=required_capabilities,
        context_bundle_id=context_bundle_id,
        context_store=context_store,
        pre_event_id=pre_event_id,
        worker_id=worker_id,
        workspace_root=workspace_root,
        mode=mode,
        resume_checkpoint_id=resume_checkpoint_id,
        dependencies_available=dependencies_available,
        witness=witness,
    )
