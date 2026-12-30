from __future__ import annotations
import hashlib, json
from typing import Any

TRUST_STATES={"TRUST_VERIFIED","TRUST_UNVERIFIED","TRUST_CONFLICT","TRUST_UNAVAILABLE"}

def canonical_hash(value: Any) -> str:
    raw=json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def create_reference(*, mission_id: str, chantier_id: str, agent_id: str, version: str,
                     expected_obligations: list[dict[str,Any]], expected_constraints: list[str],
                     expected_proofs: list[dict[str,Any]], authority: str, provenance: str,
                     authorized_modifications: list[dict[str,Any]], reference_id: str) -> dict[str,Any]:
    body={"schema":"lot08ter/trust-reference/1","reference_id":reference_id,"mission_id":mission_id,
          "chantier_id":chantier_id,"agent_id":agent_id,"version":version,
          "expected_obligations":sorted(expected_obligations,key=lambda x:x.get("obligation_id",x.get("unit_id",""))),
          "expected_constraints":sorted(expected_constraints),"expected_proofs":sorted(expected_proofs,key=lambda x:x.get("proof_id",x.get("unit_id",""))),
          "authority":authority,"provenance":provenance,"authorized_modifications":authorized_modifications}
    body["reference_hash"]=canonical_hash(body)
    return body

def verify_trusted_bundle(bundle: dict[str,Any], reference: dict[str,Any]|None, *, reference_is_independently_controlled: bool) -> dict[str,Any]:
    from .context_core import verify_bundle
    integ=verify_bundle(bundle)
    integrity="INTEGRITY_VALID" if integ.get("valid") else "INTEGRITY_INVALID"
    base={"integrity_state":integrity,"integrity":integ,"trust_state":"TRUST_UNAVAILABLE" if reference is None else "TRUST_UNVERIFIED",
          "execution_authorized":False}
    if not integ.get("valid"): return base
    if reference is None: return base
    if not reference_is_independently_controlled: return {**base,"trust_state":"TRUST_UNVERIFIED","reason":"reference_not_independently_controlled"}
    rh=reference.get("reference_hash"); rb={k:v for k,v in reference.items() if k!="reference_hash"}
    if not rh or canonical_hash(rb)!=rh: return {**base,"trust_state":"TRUST_CONFLICT","reason":"reference_hash_mismatch"}
    if (bundle.get("mission")!=reference.get("mission_id") or bundle.get("chantier")!=reference.get("chantier_id")):
        return {**base,"trust_state":"TRUST_CONFLICT","reason":"scope_mismatch"}
    units=bundle.get("units",[]); uids={u.get("unit_id") for u in units}
    expected=reference.get("expected_obligations",[])+reference.get("expected_proofs",[])
    for item in expected:
        uid=item.get("unit_id")
        if uid not in uids: return {**base,"trust_state":"TRUST_CONFLICT","reason":"expected_item_missing","unit_id":uid}
        if item.get("sha256") and next(u for u in units if u.get("unit_id")==uid).get("sha256")!=item["sha256"]:
            return {**base,"trust_state":"TRUST_CONFLICT","reason":"expected_item_hash_mismatch","unit_id":uid}
    return {**base,"trust_state":"TRUST_VERIFIED","reference_id":reference.get("reference_id"),
            "reference_hash":rh,"execution_authorized":False,
            "authorization_note":"Reference-controlled lab verification; signatures and authority authentication are not implemented."}

def validate_delta(base: dict[str,Any], delta: dict[str,Any], reference: dict[str,Any]|None, *,
                   reference_is_independently_controlled: bool,
                   pinned_reference_id: str|None=None,
                   pinned_reference_hash: str|None=None,
                   consumed_delta_ids: set[str]|None=None) -> dict[str,Any]:
    """Strict laboratory gate. Pinning values must come from outside submitted artifacts."""
    from .context_core import apply_delta, verify_bundle
    if reference is None: return {"accepted":False,"status":"TRUST_UNAVAILABLE","reason":"external_reference_required"}
    if not reference_is_independently_controlled: return {"accepted":False,"status":"TRUST_UNVERIFIED","reason":"reference_not_independent"}
    ref_body={k:v for k,v in reference.items() if k!="reference_hash"}
    actual_ref_hash=canonical_hash(ref_body)
    if reference.get("reference_hash")!=actual_ref_hash:
        return {"accepted":False,"status":"TRUST_CONFLICT","reason":"reference_integrity_invalid"}
    if not pinned_reference_id or not pinned_reference_hash:
        return {"accepted":False,"status":"TRUST_UNAVAILABLE","reason":"external_reference_pin_required"}
    if reference.get("reference_id")!=pinned_reference_id or actual_ref_hash!=pinned_reference_hash:
        return {"accepted":False,"status":"TRUST_CONFLICT","reason":"reference_substitution"}
    if not isinstance(delta,dict) or not delta.get("delta_id"):
        return {"accepted":False,"status":"INTEGRITY_INVALID","reason":"delta_id_required"}
    if consumed_delta_ids is None:
        return {"accepted":False,"status":"TRUST_UNAVAILABLE","reason":"external_consumption_ledger_required"}
    if delta["delta_id"] in consumed_delta_ids:
        return {"accepted":False,"status":"TRUST_CONFLICT","reason":"delta_replay"}
    if delta.get("base_bundle_id")!=base.get("bundle_id") or delta.get("base_sha256")!=base.get("manifest",{}).get("bundle_sha256"):
        return {"accepted":False,"status":"TRUST_CONFLICT","reason":"base_mismatch_or_out_of_order"}
    if delta.get("base_version")!=base.get("version"):
        return {"accepted":False,"status":"TRUST_CONFLICT","reason":"base_version_mismatch"}
    bindings={"mission_id":reference.get("mission_id"),"agent_id":reference.get("agent_id"),"chantier_id":reference.get("chantier_id"),"reference_id":pinned_reference_id,"reference_hash":pinned_reference_hash}
    for key,value in bindings.items():
        if delta.get(key)!=value: return {"accepted":False,"status":"TRUST_CONFLICT","reason":f"delta_{key}_mismatch"}
    allowed=reference.get("authorized_modifications",[])
    changes=delta.get("changes",[]); seen=set()
    for op in changes:
        if not isinstance(op,dict): return {"accepted":False,"status":"INTEGRITY_INVALID","reason":"malformed_operation"}
        uid=op.get("unit_id")
        if not uid or uid in seen: return {"accepted":False,"status":"TRUST_CONFLICT","reason":"duplicate_or_missing_operation_id"}
        seen.add(uid)
        state=op.get("state"); unit=op.get("unit") or {}
        sig={"unit_id":uid,"state":state,"content_hash":unit.get("sha256")}
        if sig not in allowed: return {"accepted":False,"status":"TRUST_CONFLICT","reason":"operation_not_authorized","operation":sig}
        if state in {"REMOVED_FROM_CONTEXT","INVALIDATED"} and any(x.get("unit_id")==uid for x in reference.get("expected_obligations",[])):
            return {"accepted":False,"status":"TRUST_CONFLICT","reason":"required_obligation_removal","unit_id":uid}
    try: rebuilt=apply_delta(base,delta)
    except Exception as e: return {"accepted":False,"status":"INTEGRITY_INVALID","reason":str(e)}
    target=delta.get("expected_target_sha256")
    if not target: return {"accepted":False,"status":"TRUST_UNAVAILABLE","reason":"expected_target_hash_required"}
    if rebuilt.get("manifest",{}).get("bundle_sha256")!=target:
        return {"accepted":False,"status":"TRUST_CONFLICT","reason":"target_mismatch"}
    checked=verify_trusted_bundle(rebuilt,reference,reference_is_independently_controlled=True)
    if checked["integrity_state"]!="INTEGRITY_VALID" or checked["trust_state"]!="TRUST_VERIFIED": return {"accepted":False,**checked}
    return {"accepted":True,"status":"TRUST_VERIFIED","rebuilt":rebuilt,"verification":checked,"delta_id":delta["delta_id"],"consumption_record_required":True}


def apply_delta_persisted(store_path, *, base_bundle_id: str, delta: dict[str,Any], reference: dict[str,Any],
                          pinned_reference_id: str, pinned_reference_hash: str, fault_hook=None) -> dict[str,Any]:
    """Apply and consume a trusted delta in the existing LOT08 atomic store transaction."""
    import datetime, pathlib, uuid
    from .storage import NoWrite, mutate_store
    target=pathlib.Path(store_path)
    def mutate(store):
        registry=store.setdefault("delta_registry",{"version":0,"operations":{},"journal":[]})
        if not isinstance(registry,dict) or not isinstance(registry.get("operations",{}),dict) or not isinstance(registry.get("journal",[]),list):
            return {"accepted":False,"status":"TRUST_CONFLICT","reason":"delta_registry_corrupted"}
        ops=registry.setdefault("operations",{})
        did=delta.get("delta_id")
        if not did: return {"accepted":False,"status":"INTEGRITY_INVALID","reason":"delta_id_required"}
        if did in ops:
            old=ops[did]
            return NoWrite({"accepted":False,"status":"TRUST_CONFLICT","reason":"delta_already_recorded","record":old})
        base=store.get("bundles",{}).get(base_bundle_id)
        if not base: return {"accepted":False,"status":"TRUST_UNAVAILABLE","reason":"base_bundle_not_in_store"}
        consumed={k for k,v in ops.items() if v.get("state")=="COMMITTED"}
        checked=validate_delta(base,delta,reference,reference_is_independently_controlled=True,
            pinned_reference_id=pinned_reference_id,pinned_reference_hash=pinned_reference_hash,
            consumed_delta_ids=consumed)
        stamp=datetime.datetime.now(datetime.timezone.utc).isoformat();opid="DOP-"+uuid.uuid4().hex
        regver=int(registry.get("version",0))+1
        rec={"delta_id":did,"delta_sha256":canonical_hash(delta),"base_id":base_bundle_id,
             "base_sha256":base.get("manifest",{}).get("bundle_sha256"),"target_id":(checked.get("rebuilt") or {}).get("bundle_id"),
             "target_sha256":(checked.get("rebuilt") or {}).get("manifest",{}).get("bundle_sha256"),
             "chantier_id":delta.get("chantier_id"),"mission_id":delta.get("mission_id"),"agent_id":delta.get("agent_id"),
             "reference_id":pinned_reference_id,"reference_sha256":pinned_reference_hash,
             "state":"COMMITTED" if checked.get("accepted") else "REJECTED","operation_id":opid,
             "date":stamp,"result":checked.get("status"),"proof":checked.get("verification",checked.get("reason")),
             "registry_version":regver,"allowed_states":["PENDING","COMMITTED","REJECTED","INTERRUPTED","UNKNOWN","RECONCILIATION_REQUIRED"],
             "transaction_model":"single_atomic_store_commit"}
        if checked.get("accepted"):
            rebuilt=checked["rebuilt"]
            store.setdefault("bundles",{})[rebuilt["bundle_id"]]=rebuilt
        ops[did]=rec;registry["version"]=regver
        registry.setdefault("journal",[]).append({"operation_id":opid,"delta_id":did,"state":rec["state"],"date":stamp,"record_sha256":canonical_hash(rec)})
        return {"accepted":bool(checked.get("accepted")),"status":checked.get("status"),"record":rec,
                "bundle_id":rec.get("target_id"),"verification":checked.get("verification"),"reason":checked.get("reason")}
    _,result=mutate_store(target,mutate,fault_hook=fault_hook)
    return result
