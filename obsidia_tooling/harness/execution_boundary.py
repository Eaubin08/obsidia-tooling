"""Common fail-closed boundary for every LOT10 -> LOT09 mission execution."""
from __future__ import annotations

import pathlib
import json
import sys
import importlib.util
from typing import Any, Callable

from .anti_replay import consume_once
from .contracts import effective_authority_state
from .execution_permit import _issue_execution_permit
from .storage import canonical_hash, load_store, utc_now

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


def _resource_is_authorized(resource_path: str, authority: dict[str, Any]) -> bool:
    target = pathlib.Path(resource_path).resolve()
    allowed = authority.get("ressources_autorisees") or []
    for raw in allowed:
        try:
            base = pathlib.Path(str(raw)).expanduser().resolve()
            if target == base or target.is_relative_to(base):
                return True
        except (OSError, RuntimeError, ValueError):
            continue
    return False


def _verify_context(context_store: pathlib.Path, *, bundle_id: str, mission_id: str, agent_id: str, workspace_root: pathlib.Path) -> tuple[bool, str]:
    try:
        state = json.loads(context_store.read_text(encoding="utf-8"))
    except Exception:
        return False, "context_store_unavailable_or_invalid"
    bundle = (state.get("bundles") or {}).get(bundle_id) if isinstance(state, dict) else None
    from .context import context_core as verifier
    if not isinstance(bundle, dict) or verifier is None or not callable(getattr(verifier, "verify_bundle", None)):
        return False, "context_bundle_or_verifier_unavailable"
    try:
        result = verifier.verify_bundle(bundle)
    except Exception:
        return False, "context_bundle_verification_error"
    if result.get("valid") is not True or bundle.get("mission") != mission_id:
        return False, "context_bundle_invalid_or_wrong_mission"
    units = bundle.get("units")
    if not isinstance(units, list) or not units or any(
        unit.get("agent_id") != agent_id or unit.get("mission_id", unit.get("mission")) != mission_id
        for unit in units if isinstance(unit, dict)
    ):
        return False, "context_bundle_units_not_bound_to_agent_and_mission"
    if any(not isinstance(unit, dict) for unit in units):
        return False, "context_bundle_unit_invalid"
    if bundle.get("perimeter", {}).get("agent_id") not in (None, agent_id):
        return False, "context_bundle_agent_mismatch"
    return True, "context_bundle_verified"


def _blocked(status: str, reason: str, **extra: Any) -> dict[str, Any]:
    return {
        "ok": False,
        "invoked": False,
        "status": status,
        "reason": reason,
        "returncode": None,
        "process_started": False,
        "data": None,
        "boundary": {"decision": "DENY", "reason": reason, **extra},
    }


def _gate_is_intact(verdict: dict[str, Any]) -> tuple[bool, str]:
    if not isinstance(verdict, dict):
        return False, "gate_verdict_missing"
    digest = verdict.get("verdict_sha256")
    body = {k: v for k, v in verdict.items() if k != "verdict_sha256"}
    if not isinstance(digest, str) or canonical_hash(body) != digest:
        return False, "gate_verdict_integrity_invalid"
    if verdict.get("gate_allow") is not True or verdict.get("decision") != "ALLOW":
        return False, "pre_execution_gate_not_allow"
    if verdict.get("failed_conditions") != []:
        return False, "gate_failed_conditions_present"
    conditions = verdict.get("conditions")
    if not isinstance(conditions, dict) or any(
        not isinstance(conditions.get(name), dict) or conditions[name].get("ok") is not True
        for name in REQUIRED_CONDITIONS
    ):
        return False, "gate_required_condition_missing_or_false"
    return True, "gate_allow_verified"


def _binding_is_intact(verdict: dict[str, Any], request: dict[str, Any]) -> tuple[bool, str]:
    binding = verdict.get("binding")
    required = (
        "agent_id",
        "mission_id",
        "authorization_id",
        "operation_id",
        "operation",
        "resource_path",
        "required_capabilities",
        "context_bundle_id",
        "pre_event_id",
    )
    if not isinstance(binding, dict):
        return False, "gate_binding_missing"
    for key in required:
        if binding.get(key) != request.get(key):
            return False, f"gate_binding_mismatch:{key}"
    if not binding.get("context_bundle_id"):
        return False, "context_bundle_reference_missing"
    return True, "gate_binding_verified"


def _lot09_data(result: dict[str, Any]) -> dict[str, Any] | None:
    data = result.get("data") if isinstance(result, dict) else None
    return data if isinstance(data, dict) else None


def _mission_inspect(
    bridge_fn: Callable[..., dict[str, Any]],
    *,
    lot09_store: pathlib.Path,
    mission_id: str,
    workspace_root: pathlib.Path,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    result = bridge_fn(
        "LOT09_BIS",
        ["--store", str(lot09_store), "mission-inspect", "--id", mission_id],
        workspace_root=workspace_root,
    )
    data = _lot09_data(result)
    mission = data.get("mission") if data and data.get("ok") is True else None
    return (mission if isinstance(mission, dict) else None), result


def invoke_mission_execute(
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
    witness: Any = None,
) -> dict[str, Any]:
    """Resolve live state, consume replay authority, then cross the sole process boundary."""
    valid, reason = _gate_is_intact(gate_verdict)
    if not valid:
        return _blocked("BLOCKED_BY_EXECUTION_BOUNDARY", reason)
    request = {
        "agent_id": agent_id,
        "mission_id": mission_id,
        "authorization_id": authorization_id,
        "operation_id": operation_id,
        "operation": operation,
        "resource_path": str(pathlib.Path(resource_path).resolve()),
        "required_capabilities": sorted(required_capabilities),
        "context_bundle_id": context_bundle_id,
        "pre_event_id": pre_event_id,
    }
    valid, reason = _binding_is_intact(gate_verdict, request)
    if not valid:
        return _blocked("BLOCKED_BY_EXECUTION_BOUNDARY", reason)
    if dependencies_available is not True:
        return _blocked("HOLD_DEPENDENCY_UNAVAILABLE", "dependencies_unavailable")
    if not nonce or not operation_id:
        return _blocked("BLOCKED_BY_EXECUTION_BOUNDARY", "nonce_or_operation_id_missing")

    try:
        lot10_state = load_store(lot10_store)
    except Exception:
        return _blocked("HOLD_AUTHORITY_STATE_UNKNOWN", "lot10_store_unavailable_or_corrupt")
    authority = (lot10_state.get("authorizations") or {}).get(authorization_id)
    if not isinstance(authority, dict):
        return _blocked("DENIED_AUTHORITY", "authorization_not_found")
    if effective_authority_state(authority) != "ACTIVE":
        return _blocked("DENIED_AUTHORITY", "authorization_not_active")
    if authority.get("subject_id") != agent_id:
        return _blocked("DENIED_AUTHORITY", "authorization_subject_mismatch")
    if authority.get("mission_id") not in (None, "", mission_id):
        return _blocked("DENIED_AUTHORITY", "authorization_mission_mismatch")
    if operation not in (authority.get("operations_autorisees") or []):
        return _blocked("DENIED_AUTHORITY", "operation_not_authorized")
    if not set(required_capabilities).issubset(set(authority.get("capacites_autorisees") or [])):
        return _blocked("DENIED_AUTHORITY", "capability_not_authorized")
    from .policy_engine import evaluate_permission
    if not required_capabilities:
        return _blocked("DENIED_AUTHORITY", "required_capabilities_empty")
    for capability in required_capabilities:
        verdict = evaluate_permission(operation=operation, authorization=authority, resource_path=resource_path, capability=capability)
        if verdict.get("decision") != "ALLOW":
            return _blocked("DENIED_AUTHORITY", "live_policy_refused", policy_verdict=verdict)
    if not _resource_is_authorized(resource_path, authority):
        return _blocked("DENIED_AUTHORITY", "resource_outside_authority_scope")
    pre_event = next((e for e in lot10_state.get("security_events", []) if e.get("event_id") == pre_event_id), None)
    if not isinstance(pre_event, dict) or not (
        pre_event.get("decision") == "ALLOW"
        and pre_event.get("resultat") == "ALLOWED"
        and pre_event.get("autorisation") == authorization_id
        and pre_event.get("identite") == agent_id
        and pre_event.get("mission") == mission_id
        and pre_event.get("operation") == operation
        and pathlib.Path(str(pre_event.get("ressource", ""))).resolve() == pathlib.Path(resource_path).resolve()
    ):
        return _blocked("DENIED_PRE", "matching_allow_pre_event_required")
    context_ok, context_reason = _verify_context(
        context_store,
        bundle_id=context_bundle_id,
        mission_id=mission_id,
        agent_id=agent_id,
        workspace_root=workspace_root,
    )
    if not context_ok:
        return _blocked("HOLD_CONTEXT_UNKNOWN", context_reason)

    # Resolve the current LOT09 agent/capabilities and mission state immediately before authorization.
    agent_result = bridge_fn(
        "LOT09_BIS",
        ["--store", str(lot09_store), "agent-inspect", "--id", agent_id],
        workspace_root=workspace_root,
    )
    agent_data = _lot09_data(agent_result)
    live_agent = agent_data.get("definition") if agent_data else None
    if not agent_result.get("ok") or not isinstance(live_agent, dict) or agent_data.get("agent_id") != agent_id:
        return _blocked("BLOCKED_AGENT", "live_agent_resolution_failed")
    cap_result = bridge_fn(
        "LOT09_BIS",
        ["--store", str(lot09_store), "capability-resolve", "--agent-id", agent_id],
        workspace_root=workspace_root,
    )
    cap_data = _lot09_data(cap_result)
    resolved = {
        x.get("capability_id") for x in (cap_data or {}).get("resolved", []) if isinstance(x, dict)
    }
    if not cap_result.get("ok") or not set(required_capabilities).issubset(resolved):
        return _blocked("BLOCKED_CAPABILITY", "live_capability_resolution_failed")
    mission, inspect_result = _mission_inspect(
        bridge_fn,
        lot09_store=lot09_store,
        mission_id=mission_id,
        workspace_root=workspace_root,
    )
    if mission is None:
        return _blocked("HOLD_MISSION_STATE_UNKNOWN", "mission_inspection_failed")
    if mission.get("agent_id") != agent_id:
        return _blocked("DENIED_MISSION", "mission_agent_mismatch")
    mission_caps = set(mission.get("capacites_autorisees") or [])
    if not set(required_capabilities).issubset(mission_caps):
        return _blocked("DENIED_MISSION", "mission_capability_binding_mismatch")
    if operation not in (mission.get("operations_autorisees") or []):
        return _blocked("DENIED_MISSION", "mission_operation_binding_mismatch")

    from .agents.mission_execution import validate_dispatch
    dispatch_error = validate_dispatch(mission, operation=operation, resource_path=resource_path, required_capabilities=required_capabilities)
    if dispatch_error:
        return _blocked("DENIED_DISPATCH", dispatch_error)
    try:
        bundle = json.loads(context_store.read_text(encoding="utf-8"))["bundles"][context_bundle_id]
        if bundle.get("chantier") != mission.get("chantier_id") or bundle.get("task") != mission.get("objectif"):
            return _blocked("HOLD_CONTEXT_UNKNOWN", "context_chantier_or_task_mismatch")
        from .context.context_core import verify_bundle
        if not verify_bundle(bundle).get("valid"):
            return _blocked("HOLD_CONTEXT_UNKNOWN", "context_changed")
    except Exception:
        return _blocked("HOLD_CONTEXT_UNKNOWN", "context_changed")
    state = mission.get("etat")
    resume_result: dict[str, Any] | None = None
    if mode == "INITIAL":
        if state != "RUNNING":
            return _blocked("BLOCKED_MISSION_STATE", f"initial_execution_requires_running:{state}", mission_state=state)
    elif mode == "AUTHORIZED_RESUME":
        if state not in {"PAUSED", "INTERRUPTED", "RESERVED"} or not resume_checkpoint_id:
            return _blocked("HOLD_RESUME_STATE", f"resume_not_authorized_from:{state}", mission_state=state)
        try:
            state_now = load_store(lot10_store)
        except Exception:
            return _blocked("HOLD_RESUME_STATE", "resume_checkpoint_store_unavailable")
        checkpoint = (state_now.get("checkpoints") or {}).get(resume_checkpoint_id)
        metadata = checkpoint.get("metadata") if isinstance(checkpoint, dict) else None
        if not isinstance(metadata, dict) or not (
            checkpoint.get("kind") == "RECOVERY"
            and checkpoint.get("closure_status") == "NOT_COMPLETED"
            and metadata.get("mission_id") == mission_id
            and metadata.get("resume_authorized") is True
            and metadata.get("effect_state") == "NO_EFFECT"
        ):
            return _blocked("HOLD_RESUME_STATE", "resume_checkpoint_does_not_prove_no_effect")
    else:
        return _blocked("HOLD_RESUME_STATE", "unknown_execution_mode")

    # Existing anti-replay contract commits the nonce/operation atomically before any business process starts.
    single_use_consumed = (lot10_state.get("consumed_authorizations") or {}).get(authorization_id)
    is_single_use = authority.get("usage_mode") == "SINGLE_USE" or authority.get("single_use") is True or (authority.get("conditions") or {}).get("single_use") is True
    if is_single_use:
        if not isinstance(single_use_consumed, dict) or single_use_consumed.get("pre_event_id") != pre_event_id:
            return _blocked("BLOCKED_REPLAY_OR_AUTHORITY", "single_use_pre_event_not_bound")
        consume_authorization_id = None
    else:
        consume_authorization_id = authorization_id
    consume = consume_once(
        lot10_store,
        nonce=nonce,
        authorization_id=consume_authorization_id,
        operation_id=operation_id,
        actor=agent_id,
        require_existing_store=True,
    )
    if not consume.get("ok"):
        return _blocked("BLOCKED_REPLAY_OR_AUTHORITY", consume.get("reason", "anti_replay_denied"), anti_replay=consume)

    if mode == "AUTHORIZED_RESUME":
        resume_result = bridge_fn(
            "LOT09_BIS",
            ["--store", str(lot09_store), "mission-resume", "--id", mission_id, "--worker", worker_id],
            workspace_root=workspace_root,
        )
        if not resume_result.get("ok"):
            return _blocked("HOLD_RESUME_STATE", "lot09_mission_resume_failed", resume_result=resume_result)
        mission, inspect_result = _mission_inspect(
            bridge_fn,
            lot09_store=lot09_store,
            mission_id=mission_id,
            workspace_root=workspace_root,
        )
        if mission is None or mission.get("etat") != "RUNNING":
            return _blocked("HOLD_RESUME_STATE", "resumed_mission_not_running")

    store_key = str(lot09_store.resolve())
    permit = _issue_execution_permit(store_path=store_key, mission_id=mission_id, worker_id=worker_id)
    args = ["--store", str(lot09_store), "mission-execute", "--id", mission_id, "--worker", worker_id]
    fn = witness.wrap_bridge(bridge_fn) if witness is not None else bridge_fn
    result = fn(
        "LOT09_BIS",
        args,
        workspace_root=workspace_root,
        execution_permit=permit,
        execution_claim={"mission_sha256": canonical_hash(mission), "operation": operation,
                         "resource_path": str(pathlib.Path(resource_path).resolve()),
                         "required_capabilities": sorted(required_capabilities),
                         "context_bundle_id": context_bundle_id,
                         "context_sha256": bundle["manifest"]["bundle_sha256"],
                         "authorization_id": authorization_id, "lot10_store": str(lot10_store.resolve()),
                         "context_store": str(context_store.resolve()), "agent_id": agent_id},
    )
    return {
        **result,
        "invoked": result.get("invoked") is True,
        "boundary": {
            "decision": "ALLOW",
            "mode": mode,
            "mission_state_before": state,
            "nonce_consumption": consume,
            "mission_inspect": inspect_result.get("data"),
            "resume": resume_result,
            "authorized_at": utc_now(),
        },
    }
