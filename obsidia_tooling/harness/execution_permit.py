"""One-use in-process permit consumed by the LOT09 subprocess bridge."""
from __future__ import annotations

import dataclasses
import hashlib
import hmac
import secrets
from typing import Any

_PROCESS_SECRET = secrets.token_bytes(32)
_CONSUMED: set[str] = set()


@dataclasses.dataclass(frozen=True)
class ExecutionPermit:
    token_id: str
    store_path: str
    mission_id: str
    worker_id: str
    mac: str


def _mac(token_id: str, store_path: str, mission_id: str, worker_id: str) -> str:
    raw = "\0".join((token_id, store_path, mission_id, worker_id)).encode("utf-8")
    return hmac.new(_PROCESS_SECRET, raw, hashlib.sha256).hexdigest()


def _issue_execution_permit(*, store_path: str, mission_id: str, worker_id: str) -> ExecutionPermit:
    token_id = secrets.token_hex(16)
    return ExecutionPermit(
        token_id=token_id,
        store_path=store_path,
        mission_id=mission_id,
        worker_id=worker_id,
        mac=_mac(token_id, store_path, mission_id, worker_id),
    )


def consume_execution_permit(
    permit: Any,
    *,
    store_path: str,
    mission_id: str,
    worker_id: str,
) -> tuple[bool, str]:
    if not isinstance(permit, ExecutionPermit):
        return False, "execution_permit_missing_or_invalid"
    if (permit.store_path, permit.mission_id, permit.worker_id) != (store_path, mission_id, worker_id):
        return False, "execution_permit_binding_mismatch"
    expected = _mac(permit.token_id, permit.store_path, permit.mission_id, permit.worker_id)
    if not hmac.compare_digest(expected, permit.mac):
        return False, "execution_permit_integrity_invalid"
    if permit.token_id in _CONSUMED:
        return False, "execution_permit_already_consumed"
    _CONSUMED.add(permit.token_id)
    return True, "execution_permit_consumed"
