"""Intégrité (SHA-256), authenticité de laboratoire (Ed25519 éphémère & HMAC-SHA256), et références de confiance."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import pathlib
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .storage import canonical_hash, canonical_json, utc_now


def compute_integrity(document: Any, expected_sha256: str) -> dict[str, Any]:
    actual = canonical_hash(document)
    valid = hmac.compare_digest(actual, expected_sha256 or "")
    return {
        "integrity_state": "INTEGRITY_VALID" if valid else "INTEGRITY_INVALID",
        "actual_sha256": actual,
        "expected_sha256": expected_sha256,
        "note": "SHA-256 vérifie l'intégrité par rapport à une référence, jamais l'authenticité de l'émetteur.",
    }


def generate_ephemeral_ed25519_keypair() -> tuple[Ed25519PrivateKey, str]:
    """Génère une paire Ed25519 éphémère de laboratoire en mémoire. La clé privée n'est jamais journalisée."""
    priv = Ed25519PrivateKey.generate()
    pub_bytes = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    pub_b64 = base64.b64encode(pub_bytes).decode("ascii")
    return priv, pub_b64


def sign_ed25519_lab(priv: Ed25519PrivateKey, payload: dict[str, Any]) -> str:
    msg = canonical_json(payload).encode("utf-8")
    sig = priv.sign(msg)
    return base64.b64encode(sig).decode("ascii")


def verify_ed25519_lab(pub_b64: str, payload: dict[str, Any], sig_b64: str) -> dict[str, Any]:
    try:
        pub_bytes = base64.b64decode(pub_b64.encode("ascii"), validate=True)
        pub = Ed25519PublicKey.from_public_bytes(pub_bytes)
        sig = base64.b64decode(sig_b64.encode("ascii"), validate=True)
        pub.verify(sig, canonical_json(payload).encode("utf-8"))
        return {
            "authenticity_state": "AUTHENTICITY_VERIFIED",
            "mechanism": "ed25519_ephemeral_lab",
            "production_grade": False,
        }
    except (ValueError, InvalidSignature, Exception):
        return {
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "mechanism": "ed25519_ephemeral_lab",
            "production_grade": False,
        }


def sign_hmac_lab(shared_secret: bytes, payload: dict[str, Any]) -> str:
    msg = canonical_json(payload).encode("utf-8")
    return hmac.new(shared_secret, msg, hashlib.sha256).hexdigest()


def verify_hmac_lab(shared_secret: bytes, payload: dict[str, Any], tag_hex: str) -> dict[str, Any]:
    expected = sign_hmac_lab(shared_secret, payload)
    ok = hmac.compare_digest(expected, tag_hex or "")
    return {
        "authenticity_state": "AUTHENTICITY_VERIFIED" if ok else "AUTHENTICITY_UNVERIFIED",
        "mechanism": "hmac_sha256_shared_secret_lab",
        "is_asymmetric_signature": False,
        "proves_user_consent": False,
        "production_grade": False,
    }


def create_trust_reference(
    *,
    reference_id: str,
    issuer_id: str,
    subject_id: str,
    expected_sha256: str,
    auth_mode: str,
    public_key_b64: str | None = None,
    source_document_self_generated: bool = False,
) -> dict[str, Any]:
    if source_document_self_generated:
        raise ValueError("trust_reference_cannot_be_generated_from_submitted_document")
    body = {
        "schema": "lot10/trust-reference/1",
        "reference_id": reference_id,
        "issuer_id": issuer_id,
        "subject_id": subject_id,
        "expected_sha256": expected_sha256,
        "auth_mode": auth_mode,
        "public_key_b64": public_key_b64,
        "created_at": utc_now(),
        "revoked": False,
    }
    body["reference_hash"] = canonical_hash(body)
    return body


def verify_trust_bundle(
    *,
    document: Any,
    reference: dict[str, Any] | None,
    pinned_reference_hash: str | None,
    reference_is_external: bool,
    signature_b64: str | None = None,
    hmac_tag: str | None = None,
    hmac_secret: bytes | None = None,
    nonce: str | None = None,
    consumed_nonces: set[str] | None = None,
) -> dict[str, Any]:
    if reference is None:
        return {
            "integrity_state": "UNKNOWN",
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "trust_state": "TRUST_UNAVAILABLE",
            "reason": "reference_missing",
        }
    if not reference_is_external:
        return {
            "integrity_state": "UNKNOWN",
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "trust_state": "TRUST_CONFLICT",
            "reason": "self_referential_trust_reference_rejected",
        }
    if reference.get("revoked"):
        return {
            "integrity_state": "UNKNOWN",
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "trust_state": "TRUST_CONFLICT",
            "reason": "trust_reference_revoked",
        }

    ref_body = {k: v for k, v in reference.items() if k != "reference_hash"}
    actual_ref_hash = canonical_hash(ref_body)
    if reference.get("reference_hash") != actual_ref_hash:
        return {
            "integrity_state": "INTEGRITY_INVALID",
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "trust_state": "TRUST_CONFLICT",
            "reason": "reference_hash_tampered",
        }
    if not pinned_reference_hash or not hmac.compare_digest(actual_ref_hash, pinned_reference_hash):
        return {
            "integrity_state": "INTEGRITY_INVALID",
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "trust_state": "TRUST_CONFLICT",
            "reason": "pinned_reference_mismatch_or_substitution",
        }

    if nonce and consumed_nonces is not None and nonce in consumed_nonces:
        return {
            "integrity_state": "INTEGRITY_VALID",
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "trust_state": "TRUST_CONFLICT",
            "reason": "replay_detected",
        }

    integ = compute_integrity(document, reference.get("expected_sha256", ""))
    if integ["integrity_state"] != "INTEGRITY_VALID":
        return {
            "integrity_state": "INTEGRITY_INVALID",
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "trust_state": "TRUST_CONFLICT",
            "reason": "document_modified_or_hash_mismatch",
            "integrity": integ,
        }

    mode = reference.get("auth_mode")
    if mode == "sha256_only":
        return {
            "integrity_state": "INTEGRITY_VALID",
            "authenticity_state": "AUTHENTICITY_UNVERIFIED",
            "trust_state": "TRUST_UNAVAILABLE",
            "reason": "sha256_only_does_not_authenticate_issuer",
            "integrity": integ,
        }
    if mode == "ed25519_lab":
        if not signature_b64 or not reference.get("public_key_b64"):
            return {
                "integrity_state": "INTEGRITY_VALID",
                "authenticity_state": "AUTHENTICITY_UNVERIFIED",
                "trust_state": "TRUST_CONFLICT",
                "reason": "missing_ed25519_signature_or_pubkey",
            }
        auth = verify_ed25519_lab(reference["public_key_b64"], document if isinstance(document, dict) else {"value": document}, signature_b64)
        if auth["authenticity_state"] != "AUTHENTICITY_VERIFIED":
            return {
                "integrity_state": "INTEGRITY_VALID",
                "authenticity_state": "AUTHENTICITY_UNVERIFIED",
                "trust_state": "TRUST_CONFLICT",
                "reason": "invalid_ed25519_signature",
            }
        return {
            "integrity_state": "INTEGRITY_VALID",
            "authenticity_state": "AUTHENTICITY_VERIFIED",
            "trust_state": "TRUST_VERIFIED",
            "reason": "verified_ed25519_lab",
            "auth": auth,
        }
    if mode == "hmac_lab":
        if not hmac_tag or hmac_secret is None:
            return {
                "integrity_state": "INTEGRITY_VALID",
                "authenticity_state": "AUTHENTICITY_UNVERIFIED",
                "trust_state": "TRUST_CONFLICT",
                "reason": "missing_hmac_tag_or_secret",
            }
        auth = verify_hmac_lab(hmac_secret, document if isinstance(document, dict) else {"value": document}, hmac_tag)
        if auth["authenticity_state"] != "AUTHENTICITY_VERIFIED":
            return {
                "integrity_state": "INTEGRITY_VALID",
                "authenticity_state": "AUTHENTICITY_UNVERIFIED",
                "trust_state": "TRUST_CONFLICT",
                "reason": "invalid_hmac_tag",
            }
        return {
            "integrity_state": "INTEGRITY_VALID",
            "authenticity_state": "AUTHENTICITY_VERIFIED",
            "trust_state": "TRUST_VERIFIED",
            "reason": "verified_hmac_lab_shared_secret",
            "auth": auth,
        }
    return {
        "integrity_state": "INTEGRITY_VALID",
        "authenticity_state": "AUTHENTICITY_UNVERIFIED",
        "trust_state": "UNKNOWN",
        "reason": f"unknown_auth_mode:{mode}",
    }
