"""Moteur LOT24 — Contrat versionné pour l'interface Rust (périmètre isolé, sans muter l'UI active)."""
from __future__ import annotations

from typing import Any

from .storage import canonical_hash, utc_now

RUST_UI_CONTRACT_VERSION = "lot24/rust-ui-contract/1"
REQUIRED_SECTIONS = (
    "chantiers",
    "missions",
    "agents",
    "sessions",
    "machines",
    "resources",
    "progression",
    "logs",
    "checkpoints",
    "results",
    "authorizations",
    "incidents",
)


def build_rust_ui_snapshot(state: dict[str, Any]) -> dict[str, Any]:
    """Expose uniquement les données réellement présentes dans un contrat JSON versionné."""
    payload: dict[str, Any] = {
        "schema": RUST_UI_CONTRACT_VERSION,
        "generated_at": utc_now(),
        "read_only": True,
    }
    for sec in REQUIRED_SECTIONS:
        payload[sec] = state.get(sec, [] if sec != "resources" and sec != "progression" else {})
    payload["contract_sha256"] = canonical_hash({k: payload[k] for k in REQUIRED_SECTIONS})
    return payload
