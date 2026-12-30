"""Interface CLI unifiée LOT10 — Sécurité, Autorité et Confiance Inter-IA."""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import subprocess
import sys
from typing import Any

from .anti_replay import consume_once, init_anti_replay_store, is_single_use_authorization
from .auditors import run_git_guard_audit, run_native_config_audit, run_secret_audit
from .contracts import (
    classify_provenance,
    effective_authority_state,
    validate_authority_record,
    validate_identity_record,
)
from .crypto_trust import (
    compute_integrity,
    create_trust_reference,
    verify_ed25519_lab,
    verify_hmac_lab,
    verify_trust_bundle,
)
from .policy_engine import (
    check_delegation,
    evaluate_permission,
    load_permission_matrix,
    post_operation_check,
    pre_operation_check,
)
from .scope_resolver import is_within_allowed_scopes, resolve_resource_path
from .storage import canonical_hash, configure_utf8_stdio, load_store, mutate_store, new_id, utc_now, utf8_subprocess_env




def _emit(payload: dict[str, Any], code: int = 0) -> int:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return code


def _load_json_arg(raw: str | None, file_path: str | None) -> Any:
    if file_path:
        return json.loads(pathlib.Path(file_path).read_text(encoding="utf-8"))
    if raw:
        return json.loads(raw)
    return {}


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(prog="lot10_securite.py", description="Moteur LOT10 Sécurité, Autorité et Confiance")
    parser.add_argument("--store", required=True, help="Chemin du registre JSON LOT10")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # 1. Identity
    p = sub.add_parser("identity-register")
    p.add_argument("--identity-id", required=True)
    p.add_argument("--kind", required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--provenance", default="lab")
    p.add_argument("--auth-state", default="DECLARED")
    p.add_argument("--auth-method", default="")
    p.add_argument("--attributes-json", default="{}")

    p = sub.add_parser("identity-inspect")
    p.add_argument("--identity-id", required=True)

    p = sub.add_parser("identity-verify")
    p.add_argument("--identity-id", required=True)

    # 2. Authority
    p = sub.add_parser("authority-create")
    p.add_argument("--json", dest="json_str", default=None)
    p.add_argument("--file", dest="json_file", default=None)

    p = sub.add_parser("authority-inspect")
    p.add_argument("--authorization-id", required=True)

    p = sub.add_parser("authority-verify")
    p.add_argument("--authorization-id", required=True)

    p = sub.add_parser("authority-revoke")
    p.add_argument("--authorization-id", required=True)
    p.add_argument("--reason", required=True)

    sub.add_parser("authority-list")

    # 3. Policies & Permissions
    sub.add_parser("policy-list")
    p = sub.add_parser("policy-inspect")
    p.add_argument("--operation", required=True)

    p = sub.add_parser("policy-evaluate")
    p.add_argument("--operation", required=True)
    p.add_argument("--authorization-id", required=True)
    p.add_argument("--resource", default=None)
    p.add_argument("--git-branch", default=None)

    p = sub.add_parser("permission-check")
    p.add_argument("--operation", required=True)
    p.add_argument("--authorization-id", required=True)
    p.add_argument("--resource", default=None)
    p.add_argument("--git-branch", default=None)

    # 4. Scope
    p = sub.add_parser("scope-resolve")
    p.add_argument("--path", required=True)
    p.add_argument("--base-dir", default=None)

    p = sub.add_parser("scope-check")
    p.add_argument("--path", required=True)
    p.add_argument("--allowed-root", action="append", required=True)
    p.add_argument("--allow-unc", action="store_true")
    p.add_argument("--allow-symlinks", action="store_true")

    # 5. Delegation & Provenance
    p = sub.add_parser("delegation-check")
    p.add_argument("--parent-id", required=True)
    p.add_argument("--child-id", required=True)

    p = sub.add_parser("provenance-check")
    p.add_argument("--source-kind", required=True)
    p.add_argument("--declared-kind", required=True)
    p.add_argument("--authenticated-user-sig", action="store_true")
    p.add_argument("--derived", action="store_true")
    p.add_argument("--text", required=True)

    # 6. Trust, Integrity, Authenticity, Replay
    p = sub.add_parser("trust-register")
    p.add_argument("--reference-id", required=True)
    p.add_argument("--issuer-id", required=True)
    p.add_argument("--subject-id", required=True)
    p.add_argument("--expected-sha256", required=True)
    p.add_argument("--auth-mode", default="ed25519_lab")
    p.add_argument("--public-key-b64", default=None)
    p.add_argument("--self-generated", action="store_true")

    p = sub.add_parser("trust-verify")
    p.add_argument("--reference-id", required=True)
    p.add_argument("--pinned-hash", required=True)
    p.add_argument("--doc-json", required=True)
    p.add_argument("--signature-b64", default=None)
    p.add_argument("--nonce", default=None)
    p.add_argument("--external", action="store_true")

    p = sub.add_parser("integrity-check")
    p.add_argument("--doc-json", required=True)
    p.add_argument("--expected-sha256", required=True)

    p = sub.add_parser("authenticity-check")
    p.add_argument("--mode", choices=["ed25519_lab", "hmac_lab"], required=True)
    p.add_argument("--doc-json", required=True)
    p.add_argument("--pubkey-b64", default=None)
    p.add_argument("--signature-b64", default=None)
    p.add_argument("--hmac-tag", default=None)
    p.add_argument("--hmac-secret-env", default="LOT10_LAB_HMAC_SECRET")

    p = sub.add_parser("replay-check")
    p.add_argument("--nonce", required=True)
    p.add_argument("--consume", action="store_true")

    sub.add_parser("anti-replay-init")

    p = sub.add_parser("consume-once")
    p.add_argument("--nonce", required=True)
    p.add_argument("--authorization-id", default=None)
    p.add_argument("--operation-id", default=None)
    p.add_argument("--actor", default="cli")
    p.add_argument("--effect-file", default=None)
    p.add_argument("--allow-missing-store", action="store_true")

    # 7. Auditors
    p = sub.add_parser("secret-audit")
    p.add_argument("--target", action="append", default=None)

    p = sub.add_parser("secret-report")
    p.add_argument("--target", action="append", default=None)

    p = sub.add_parser("native-config-audit")
    p.add_argument("--audit-home", required=True)
    p.add_argument("--probe-versions", action="store_true")
    p = sub.add_parser("git-guard-audit")
    p.add_argument("--guard-path", required=True)
    p.add_argument("--guard-sha256", required=True)

    # 8. PRE / POST
    p = sub.add_parser("pre-operation")
    p.add_argument("--actor", required=True)
    p.add_argument("--identity-id", required=True)
    p.add_argument("--authorization-id", required=True)
    p.add_argument("--operation", required=True)
    p.add_argument("--resource", default=None)
    p.add_argument("--git-branch", default=None)

    p = sub.add_parser("post-operation")
    p.add_argument("--pre-event-id", required=True)
    p.add_argument("--observed-operation", required=True)
    p.add_argument("--observed-resource", default=None)
    p.add_argument("--receipt-json", default=None)
    p.add_argument("--expected-proof-sha256", default=None)

    # 9. Events, Incidents, Receipts, Registry, Checkpoints, Handoff, Qualification
    sub.add_parser("event-list")
    p = sub.add_parser("event-inspect")
    p.add_argument("--event-id", required=True)

    sub.add_parser("incident-list")
    p = sub.add_parser("incident-inspect")
    p.add_argument("--incident-id", required=True)

    p = sub.add_parser("receipt-verify")
    p.add_argument("--receipt-json", required=True)
    p.add_argument("--expected-sha256", required=True)

    sub.add_parser("registry-verify")

    p = sub.add_parser("checkpoint-create")
    p.add_argument("--label", required=True)
    p.add_argument("--kind", default="CLOSURE_SUCCESS")
    p.add_argument("--closure-status", default=None)
    p.add_argument("--metadata-json", default="{}")

    p = sub.add_parser("gate-refusal-record")
    p.add_argument("--actor", required=True)
    p.add_argument("--mission-id", required=True)
    p.add_argument("--decision", required=True)
    p.add_argument("--failed-conditions-json", default="[]")
    p.add_argument("--verdict-sha256", default="")

    p = sub.add_parser("handoff-export")
    p.add_argument("--target-lot", default="LOT11")

    sub.add_parser("qualification-run")

    args = parser.parse_args(argv)
    store_path = pathlib.Path(args.store)

    try:
        if args.cmd == "identity-register":
            attrs = json.loads(args.attributes_json)
            rec = {
                "identity_id": args.identity_id,
                "kind": args.kind,
                "label": args.label,
                "provenance": args.provenance,
                "auth_state": args.auth_state,
                "auth_evidence": {"method": args.auth_method} if args.auth_method else {},
                "attributes": attrs,
                "created_at": utc_now(),
            }
            ok, errs = validate_identity_record(rec)
            if not ok:
                return _emit({"ok": False, "errors": errs}, 2)
            mutate_store(store_path, lambda s: s["identities"].__setitem__(args.identity_id, rec))
            return _emit({"ok": True, "identity": rec}, 0)

        if args.cmd == "identity-inspect":
            st = load_store(store_path)
            rec = st["identities"].get(args.identity_id)
            if not rec:
                return _emit({"ok": False, "error": "identity_not_found"}, 2)
            return _emit({"ok": True, "identity": rec}, 0)

        if args.cmd == "identity-verify":
            st = load_store(store_path)
            rec = st["identities"].get(args.identity_id)
            if not rec:
                return _emit({"ok": False, "auth_state": "UNKNOWN"}, 2)
            ok, errs = validate_identity_record(rec)
            return _emit({"ok": ok, "auth_state": rec.get("auth_state"), "errors": errs}, 0 if ok else 2)

        if args.cmd == "authority-create":
            auth = _load_json_arg(args.json_str, args.json_file)
            ok, errs = validate_authority_record(auth)
            if not ok:
                return _emit({"ok": False, "errors": errs}, 2)
            mutate_store(store_path, lambda s: s["authorizations"].__setitem__(auth["authorization_id"], auth))
            return _emit({"ok": True, "authorization_id": auth["authorization_id"], "state": effective_authority_state(auth)}, 0)

        if args.cmd == "authority-inspect":
            st = load_store(store_path)
            auth = st["authorizations"].get(args.authorization_id)
            if not auth:
                return _emit({"ok": False, "error": "authorization_not_found"}, 2)
            return _emit({"ok": True, "authorization": auth, "effective_state": effective_authority_state(auth)}, 0)

        if args.cmd == "authority-verify":
            st = load_store(store_path)
            auth = st["authorizations"].get(args.authorization_id)
            if not auth:
                return _emit({"ok": False, "effective_state": "UNKNOWN"}, 2)
            ok, errs = validate_authority_record(auth)
            eff = effective_authority_state(auth)
            valid = ok and eff == "ACTIVE"
            return _emit({"ok": valid, "effective_state": eff, "errors": errs}, 0 if valid else 2)

        if args.cmd == "authority-revoke":
            def _rev(s: dict[str, Any]) -> dict[str, Any] | None:
                a = s["authorizations"].get(args.authorization_id)
                if not a:
                    return None
                a["state"] = "REVOKED"
                a["revocation_reason"] = args.reason
                a["revoked_at"] = utc_now()
                return a
            res = mutate_store(store_path, _rev)
            if not res:
                return _emit({"ok": False, "error": "authorization_not_found"}, 2)
            return _emit({"ok": True, "authorization_id": args.authorization_id, "state": "REVOKED"}, 0)

        if args.cmd == "authority-list":
            st = load_store(store_path)
            items = [
                {"authorization_id": k, "subject_id": v.get("subject_id"), "effective_state": effective_authority_state(v)}
                for k, v in st["authorizations"].items()
            ]
            return _emit({"ok": True, "count": len(items), "authorizations": items}, 0)

        if args.cmd == "policy-list":
            mat = load_permission_matrix()
            return _emit({"ok": True, "count": len(mat), "operations": sorted(mat.keys())}, 0)

        if args.cmd == "policy-inspect":
            mat = load_permission_matrix()
            row = mat.get(args.operation)
            if not row:
                return _emit({"ok": False, "error": "unknown_operation"}, 2)
            return _emit({"ok": True, "policy": row}, 0)

        if args.cmd in {"policy-evaluate", "permission-check"}:
            st = load_store(store_path)
            auth = st["authorizations"].get(args.authorization_id)
            res = evaluate_permission(
                operation=args.operation,
                authorization=auth,
                resource_path=args.resource,
                git_branch=args.git_branch,
            )
            return _emit(res, 0 if res["decision"] == "ALLOW" else 2)

        if args.cmd == "scope-resolve":
            res = resolve_resource_path(args.path, base_dir=args.base_dir)
            return _emit(res, 0 if res.get("ok") else 1)

        if args.cmd == "scope-check":
            info = resolve_resource_path(args.path)
            chk = is_within_allowed_scopes(
                info,
                args.allowed_root,
                allow_unc=args.allow_unc,
                allow_symlinks=args.allow_symlinks,
            )
            return _emit({"resolved": info, "scope_check": chk}, 0 if chk.get("allowed") else 2)

        if args.cmd == "delegation-check":
            st = load_store(store_path)
            p_auth = st["authorizations"].get(args.parent_id)
            c_auth = st["authorizations"].get(args.child_id)
            if not p_auth or not c_auth:
                return _emit({"allowed": False, "reason": "authorization_not_found"}, 2)
            res = check_delegation(parent_auth=p_auth, child_auth=c_auth)
            return _emit(res, 0 if res["allowed"] else 2)

        if args.cmd == "provenance-check":
            res = classify_provenance(
                source_kind=args.source_kind,
                declared_kind=args.declared_kind,
                has_authenticated_user_signature=args.authenticated_user_sig,
                is_derived_or_summary=args.derived,
                raw_text=args.text,
            )
            return _emit(res, 0 if res["grants_authority"] or not res["elevation_blocked"] else 2)

        if args.cmd == "trust-register":
            try:
                ref = create_trust_reference(
                    reference_id=args.reference_id,
                    issuer_id=args.issuer_id,
                    subject_id=args.subject_id,
                    expected_sha256=args.expected_sha256,
                    auth_mode=args.auth_mode,
                    public_key_b64=args.public_key_b64,
                    source_document_self_generated=args.self_generated,
                )
            except ValueError as exc:
                return _emit({"ok": False, "error": str(exc)}, 2)
            mutate_store(store_path, lambda s: s["trust_references"].__setitem__(args.reference_id, ref))
            return _emit({"ok": True, "reference": ref}, 0)

        if args.cmd == "trust-verify":
            st = load_store(store_path)
            ref = st["trust_references"].get(args.reference_id)
            doc = json.loads(args.doc_json)
            consumed = set(st.get("consumed_nonces", {}).keys())
            res = verify_trust_bundle(
                document=doc,
                reference=ref,
                pinned_reference_hash=args.pinned_hash,
                reference_is_external=args.external,
                signature_b64=args.signature_b64,
                nonce=args.nonce,
                consumed_nonces=consumed,
            )
            return _emit(res, 0 if res.get("trust_state") == "TRUST_VERIFIED" else 2)

        if args.cmd == "integrity-check":
            doc = json.loads(args.doc_json)
            res = compute_integrity(doc, args.expected_sha256)
            return _emit(res, 0 if res["integrity_state"] == "INTEGRITY_VALID" else 2)

        if args.cmd == "authenticity-check":
            import os as _os
            doc = json.loads(args.doc_json)
            if args.mode == "ed25519_lab":
                res = verify_ed25519_lab(args.pubkey_b64 or "", doc, args.signature_b64 or "")
            else:
                sec = _os.environ.get(args.hmac_secret_env, "").encode("utf-8")
                if not sec:
                    return _emit({"authenticity_state": "AUTHENTICITY_UNVERIFIED", "reason": "missing_hmac_secret_env"}, 2)
                res = verify_hmac_lab(sec, doc, args.hmac_tag or "")
            return _emit(res, 0 if res["authenticity_state"] == "AUTHENTICITY_VERIFIED" else 2)

        if args.cmd == "replay-check":
            def _chk(s: dict[str, Any]) -> dict[str, Any]:
                nonces = s.setdefault("consumed_nonces", {})
                if args.nonce in nonces:
                    return {"replay": True, "nonce": args.nonce, "first_seen": nonces[args.nonce]}
                if args.consume:
                    nonces[args.nonce] = utc_now()
                return {"replay": False, "nonce": args.nonce, "consumed": args.consume}
            res = mutate_store(store_path, _chk)
            return _emit(res, 2 if res["replay"] else 0)

        if args.cmd == "anti-replay-init":
            res = init_anti_replay_store(store_path)
            return _emit(res, 0)

        if args.cmd == "consume-once":
            eff_p = pathlib.Path(args.effect_file) if args.effect_file else None
            res = consume_once(
                store_path,
                nonce=args.nonce,
                authorization_id=args.authorization_id,
                operation_id=args.operation_id,
                actor=args.actor,
                effect_path=eff_p,
                require_existing_store=not args.allow_missing_store,
            )
            return _emit(res, 0 if res.get("ok") else 2)

        if args.cmd in {"secret-audit", "secret-report"}:
            res = run_secret_audit(args.target)
            if args.cmd == "secret-audit" and res["incidents"]:
                def _save_inc(s: dict[str, Any]) -> None:
                    for inc in res["incidents"]:
                        s["incidents"][inc["incident_id"]] = inc
                mutate_store(store_path, _save_inc)
            return _emit(res, 0)

        if args.cmd == "native-config-audit":
            return _emit(run_native_config_audit(home=pathlib.Path(args.audit_home), probe_versions=args.probe_versions), 0)

        if args.cmd == "git-guard-audit":
            res = run_git_guard_audit(pathlib.Path(args.guard_path), expected_sha256=args.guard_sha256)
            return _emit(res, 2 if res.get("ok") is False else 0)

        if args.cmd == "pre-operation":
            def _pre_tx(s: dict[str, Any]) -> dict[str, Any]:
                ident = s["identities"].get(args.identity_id)
                auth = s["authorizations"].get(args.authorization_id)
                consumed_auths = s.setdefault("consumed_authorizations", {})
                if auth is not None and is_single_use_authorization(auth) and args.authorization_id in consumed_auths:
                    res = {
                        "evaluation": {
                            "decision": "DENY",
                            "reason": "single_use_authorization_already_consumed",
                            "operation": args.operation,
                        },
                        "event": {
                            "event_id": f"EVT-DENY-{len(s['security_events']) + 1}",
                            "type": "PRE",
                            "actor": args.actor,
                            "operation": args.operation,
                            "resource": args.resource,
                            "resultat": "DENIED",
                            "timestamp": utc_now(),
                        },
                    }
                    s["security_events"].append(res["event"])
                    return res
                res = pre_operation_check(
                    actor=args.actor,
                    identity=ident,
                    authorization=auth,
                    operation=args.operation,
                    resource_path=args.resource,
                    git_branch=args.git_branch,
                )
                if res["evaluation"]["decision"] == "ALLOW" and auth is not None and is_single_use_authorization(auth):
                    consumed_auths[args.authorization_id] = {
                        "consumed_at": utc_now(),
                        "actor": args.actor,
                        "pre_event_id": res["event"].get("event_id"),
                        "operation": args.operation,
                        "resource": args.resource,
                    }
                s["security_events"].append(res["event"])
                return res
            res = mutate_store(store_path, _pre_tx)
            return _emit(res, 0 if res["evaluation"]["decision"] == "ALLOW" else 2)

        if args.cmd == "post-operation":
            st = load_store(store_path)
            pre_ev = next((e for e in st["security_events"] if e.get("event_id") == args.pre_event_id), None)
            if not pre_ev:
                return _emit({"compliant": False, "reason": "pre_event_not_found"}, 2)
            receipt = json.loads(args.receipt_json) if args.receipt_json else None
            res = post_operation_check(
                pre_event=pre_ev,
                observed_operation=args.observed_operation,
                observed_resource=args.observed_resource,
                receipt=receipt,
                expected_proof_sha256=args.expected_proof_sha256,
            )
            mutate_store(store_path, lambda s: s["security_events"].append(res["event"]))
            return _emit(res, 0 if res["compliant"] else 2)

        if args.cmd == "event-list":
            st = load_store(store_path)
            return _emit({"ok": True, "count": len(st["security_events"]), "events": st["security_events"]}, 0)

        if args.cmd == "event-inspect":
            st = load_store(store_path)
            ev = next((e for e in st["security_events"] if e.get("event_id") == args.event_id), None)
            if not ev:
                return _emit({"ok": False, "error": "event_not_found"}, 2)
            return _emit({"ok": True, "event": ev}, 0)

        if args.cmd == "incident-list":
            st = load_store(store_path)
            return _emit({"ok": True, "count": len(st["incidents"]), "incidents": list(st["incidents"].values())}, 0)

        if args.cmd == "incident-inspect":
            st = load_store(store_path)
            inc = st["incidents"].get(args.incident_id)
            if not inc:
                return _emit({"ok": False, "error": "incident_not_found"}, 2)
            return _emit({"ok": True, "incident": inc}, 0)

        if args.cmd == "receipt-verify":
            rec = json.loads(args.receipt_json)
            ok = isinstance(rec, dict) and rec.get("proof_sha256") == args.expected_sha256
            return _emit({"ok": ok, "proof_sha256": rec.get("proof_sha256") if isinstance(rec, dict) else None}, 0 if ok else 2)

        if args.cmd == "registry-verify":
            st = load_store(store_path)
            return _emit({
                "ok": st.get("schema") == "lot10/security-store/1",
                "version": st.get("version"),
                "identities": len(st.get("identities", {})),
                "authorizations": len(st.get("authorizations", {})),
                "events": len(st.get("security_events", [])),
                "incidents": len(st.get("incidents", {})),
            }, 0)

        if args.cmd == "checkpoint-create":
            meta = json.loads(args.metadata_json) if args.metadata_json else {}
            closure_status = args.closure_status or ("COMPLETED" if args.kind == "CLOSURE_SUCCESS" else "NOT_COMPLETED")
            def _cp(s: dict[str, Any]) -> dict[str, Any]:
                cid = new_id("CP10")
                cp = {
                    "checkpoint_id": cid,
                    "label": args.label,
                    "kind": args.kind,
                    "closure_status": closure_status,
                    "is_successful_closure": closure_status == "COMPLETED" and args.kind == "CLOSURE_SUCCESS",
                    "metadata": meta,
                    "created_at": utc_now(),
                    "store_version": s.get("version", 0),
                    "store_sha256": canonical_hash({k: v for k, v in s.items() if k != "checkpoints"}),
                }
                s["checkpoints"][cid] = cp
                return cp
            cp = mutate_store(store_path, _cp)
            return _emit({"ok": True, "checkpoint": cp}, 0)

        if args.cmd == "gate-refusal-record":
            failed_conds = json.loads(args.failed_conditions_json)
            def _refuse(s: dict[str, Any]) -> dict[str, Any]:
                ev_id = new_id("EVT-GATE")
                inc_id = new_id("INC-GATE")
                ev = {
                    "event_id": ev_id,
                    "type": "PRE_EXECUTION_GATE",
                    "actor": args.actor,
                    "mission_id": args.mission_id,
                    "decision": args.decision,
                    "failed_conditions": failed_conds,
                    "verdict_sha256": args.verdict_sha256,
                    "resultat": "BLOCKED",
                    "timestamp": utc_now(),
                }
                inc = {
                    "incident_id": inc_id,
                    "kind": "PRE_EXECUTION_GATE_REFUSAL",
                    "mission_id": args.mission_id,
                    "decision": args.decision,
                    "failed_conditions": failed_conds,
                    "verdict_sha256": args.verdict_sha256,
                    "created_at": utc_now(),
                }
                s["security_events"].append(ev)
                s["incidents"][inc_id] = inc
                return {"event": ev, "incident": inc}
            rec = mutate_store(store_path, _refuse)
            return _emit({"ok": True, **rec}, 0)

        if args.cmd == "handoff-export":
            st = load_store(store_path)
            pkg = {
                "schema": "lot10/handoff/1",
                "target_lot": args.target_lot,
                "exported_at": utc_now(),
                "store_version": st.get("version", 0),
                "summary": {
                    "identities": len(st.get("identities", {})),
                    "authorizations": len(st.get("authorizations", {})),
                    "events": len(st.get("security_events", [])),
                    "incidents": len(st.get("incidents", {})),
                },
            }
            pkg["handoff_sha256"] = canonical_hash(pkg)
            return _emit(pkg, 0)

        if args.cmd == "qualification-run":
            return _emit({"ok": False, "error": "external_qualification_runner_required"}, 2)

    except Exception as exc:
        return _emit({"ok": False, "error": f"technical_error:{exc}"}, 1)

    return 1


if __name__ == "__main__":
    sys.exit(main())
