"""Anti-rejeu persistant, atomique et concurrent-safe pour LOT10 TER (DEF07)."""
from __future__ import annotations

import json
import pathlib
from typing import Any

from .contracts import effective_authority_state
from .crypto_trust import verify_trust_bundle
from .storage import (
    atomic_write_json,
    canonical_hash,
    default_store,
    load_store,
    store_lock,
    utc_now,
)


def is_single_use_authorization(authorization: dict[str, Any] | None) -> bool:
    """Distingue explicitement une autorisation à usage unique d'une autorisation réutilisable."""
    if not isinstance(authorization, dict):
        return False
    if authorization.get("usage_mode") == "SINGLE_USE":
        return True
    if authorization.get("single_use") is True:
        return True
    conds = authorization.get("conditions") or {}
    return conds.get("single_use") is True


def init_anti_replay_store(store_path: pathlib.Path) -> dict[str, Any]:
    """Initialise un registre anti-rejeu persistant s'il n'existe pas encore."""
    with store_lock(store_path):
        if store_path.exists():
            st = load_store(store_path)
            st.setdefault("consumed_nonces", {})
            st.setdefault("consumed_authorizations", {})
            st.setdefault("executed_operations", {})
            atomic_write_json(store_path, st)
            return {"ok": True, "initialized": False, "version": st.get("version", 0)}
        st = default_store()
        st["consumed_authorizations"] = {}
        st["executed_operations"] = {}
        atomic_write_json(store_path, st)
        return {"ok": True, "initialized": True, "version": st["version"]}


def consume_once(
    store_path: pathlib.Path,
    *,
    nonce: str,
    authorization_id: str | None = None,
    operation_id: str | None = None,
    actor: str = "unknown",
    trust_reference: dict[str, Any] | None = None,
    pinned_reference_hash: str | None = None,
    reference_is_external: bool = True,
    document: Any = None,
    effect_path: pathlib.Path | None = None,
    effect_payload: dict[str, Any] | None = None,
    require_existing_store: bool = True,
    simulate_interrupt_before_commit: bool = False,
    simulate_interrupt_after_commit: bool = False,
) -> dict[str, Any]:
    """Consomme un nonce / une autorisation à usage unique de manière atomique et durable (fail-closed)."""
    if not nonce or not isinstance(nonce, str):
        return {
            "ok": False,
            "decision": "DENY",
            "reason": "invalid_nonce",
            "effect_committed": False,
        }

    with store_lock(store_path):
        if require_existing_store and not store_path.exists():
            return {
                "ok": False,
                "decision": "DENY",
                "reason": "registry_missing",
                "effect_committed": False,
            }

        try:
            store = load_store(store_path)
        except Exception as exc:
            return {
                "ok": False,
                "decision": "DENY",
                "reason": "registry_corrupted",
                "detail": str(exc),
                "effect_committed": False,
            }

        consumed_nonces = store.setdefault("consumed_nonces", {})
        consumed_auths = store.setdefault("consumed_authorizations", {})
        executed_ops = store.setdefault("executed_operations", {})

        # 1. Vérification autorité si fournie
        auth = None
        if authorization_id:
            auth = (store.get("authorizations") or {}).get(authorization_id)
            if not auth:
                return {
                    "ok": False,
                    "decision": "DENY",
                    "reason": "authorization_not_found",
                    "effect_committed": False,
                }
            eff = effective_authority_state(auth)
            if eff != "ACTIVE":
                return {
                    "ok": False,
                    "decision": "DENY",
                    "reason": f"authorization_{eff.lower()}",
                    "effect_committed": False,
                }
            if is_single_use_authorization(auth) and authorization_id in consumed_auths:
                return {
                    "ok": False,
                    "decision": "DENY",
                    "reason": "single_use_authorization_already_consumed",
                    "first_seen": consumed_auths[authorization_id],
                    "effect_committed": False,
                }

        # 2. Vérification référence de confiance si fournie
        if trust_reference is not None or pinned_reference_hash is not None:
            tb = verify_trust_bundle(
                document=document if document is not None else {"nonce": nonce},
                reference=trust_reference,
                pinned_reference_hash=pinned_reference_hash,
                reference_is_external=reference_is_external,
                nonce=nonce,
                consumed_nonces=set(consumed_nonces.keys()),
            )
            if tb.get("trust_state") == "TRUST_CONFLICT" or tb.get("integrity_state") == "INTEGRITY_INVALID":
                return {
                    "ok": False,
                    "decision": "DENY",
                    "reason": tb.get("reason", "trust_conflict"),
                    "trust": tb,
                    "effect_committed": False,
                }

        # 3. Vérification anti-rejeu nonce & idempotence opération
        if nonce in consumed_nonces:
            return {
                "ok": False,
                "decision": "DENY",
                "reason": "replay_detected",
                "nonce": nonce,
                "first_seen": consumed_nonces[nonce],
                "effect_committed": False,
            }

        if operation_id and operation_id in executed_ops:
            return {
                "ok": False,
                "decision": "DENY",
                "reason": "operation_already_executed",
                "operation_id": operation_id,
                "first_seen": executed_ops[operation_id],
                "effect_committed": False,
            }

        # 4. Simulation d'interruption AVANT validation durable
        if simulate_interrupt_before_commit:
            raise RuntimeError("simulated_interrupt_before_commit")

        # 5. Validation durable atomique du registre + effet coopératif
        ts = utc_now()
        consumed_nonces[nonce] = {
            "consumed_at": ts,
            "actor": actor,
            "authorization_id": authorization_id,
            "operation_id": operation_id,
        }
        if auth is not None and is_single_use_authorization(auth):
            consumed_auths[authorization_id] = {
                "consumed_at": ts,
                "nonce": nonce,
                "actor": actor,
            }
        if operation_id:
            executed_ops[operation_id] = {
                "executed_at": ts,
                "nonce": nonce,
                "actor": actor,
            }

        store["version"] = int(store.get("version", 0)) + 1
        store["updated_at"] = ts
        atomic_write_json(store_path, store)

        effect_committed = False
        if effect_path is not None:
            existing_effects: list[dict[str, Any]] = []
            if effect_path.exists():
                try:
                    raw = json.loads(effect_path.read_text(encoding="utf-8"))
                    if isinstance(raw, list):
                        existing_effects = raw
                except Exception:
                    existing_effects = []
            entry = {
                "nonce": nonce,
                "authorization_id": authorization_id,
                "operation_id": operation_id,
                "actor": actor,
                "committed_at": ts,
                "payload": effect_payload or {},
                "effect_sha256": canonical_hash({"nonce": nonce, "operation_id": operation_id, "ts": ts}),
            }
            existing_effects.append(entry)
            atomic_write_json(effect_path, existing_effects)
            effect_committed = True

        # 6. Simulation d'interruption APRÈS validation durable
        if simulate_interrupt_after_commit:
            raise RuntimeError("simulated_interrupt_after_commit")

        return {
            "ok": True,
            "decision": "ALLOW",
            "reason": "consumed_once",
            "nonce": nonce,
            "authorization_id": authorization_id,
            "authorization_usage_mode": "SINGLE_USE" if is_single_use_authorization(auth) else ("REUSABLE" if auth else "NONE"),
            "operation_id": operation_id,
            "consumed_at": ts,
            "store_version": store["version"],
            "effect_committed": effect_committed,
        }
