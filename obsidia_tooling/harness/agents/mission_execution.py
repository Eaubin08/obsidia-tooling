"""Actual guarded A0 dispatch, using the existing LOT09 bus and native A0 handlers."""
from __future__ import annotations
import pathlib, json, uuid, datetime
from typing import Any
from .storage import load_store, mutate_store, canonical_hash, NoWrite
from ..execution_permit import consume_execution_permit
from ..policy_engine import evaluate_permission
from ..storage import load_store as load_authority
from ..scope_resolver import resolve_resource_path
from .unified_agents import run_unified_agent

# This table is an execution allowlist, not a grant of authority.
HANDLERS = {
    "ag-lot11-integrity-verifier": ("lecture_fichier", {"CAP-FS-READ"}, set()),
    "ag-lot12-phase-controller": ("lecture_fichier", {"CAP-FS-READ"}, {"global_phase","local_phase","operation_nature","mandate_allowed_natures"}),
    "ag-lot12-completeness-controller": ("lecture_fichier", {"CAP-FS-READ"}, set()),
    "ag-lot12-obligation-verifier": ("ecriture_fichier", {"CAP-FS-WRITE"}, {"obligation_id","object_kind","roles","category_id","physical_sha256","state","expected_consumer"}),
    "ag-lot14-io-optimizer": ("lecture_fichier", {"CAP-FS-READ"}, {"returncode","artifact_kind","mode"}),
    "ag-a0-security-policy-verifier": ("lecture_fichier", {"CAP-LOT10-POLICY-EVAL","CAP-PYTHON-SHA256"}, set()),
}
def validate_dispatch(mission, *,operation,resource_path,required_capabilities):
    aid=mission.get("agent_id"); spec=HANDLERS.get(aid)
    if not spec:return "native_handler_not_qualified"
    expected,caps,keys=spec
    if operation!=expected or set(required_capabilities)!=caps or set(mission.get("capacites_autorisees",[]))!=caps:
        return "handler_operation_or_capability_mismatch"
    i=mission.get("entrees")
    if not isinstance(i,dict) or set(i)-{"resource_path","params"} or not isinstance(i.get("params",{}),dict):
        return "invalid_native_input"
    p=i.get("params",{})
    if set(p)-keys:return "unexpected_native_parameter"
    if aid=="ag-lot14-io-optimizer" and p.get("mode","A") not in {"A","B","E","F"}:return "external_filter_not_authorized_by_read_capability"
    try:
        if not isinstance(i.get("resource_path"),str) or pathlib.Path(i["resource_path"]).resolve()!=pathlib.Path(resource_path).resolve():
            return "resource_binding_mismatch"
        info=resolve_resource_path(i["resource_path"])
        if not info.get("ok") or not info.get("exists") or info.get("is_unc") or info.get("has_reparse_or_symlink"):
            return "resource_unavailable_or_link"
        target=pathlib.Path(info["effective_target"])
        if not target.is_file() or target.stat().st_size>64*1024*1024:return "resource_not_bounded_regular_file"
        if aid in {"ag-lot12-completeness-controller","ag-lot12-obligation-verifier"}:
            if json.loads(target.read_text(encoding="utf-8")).get("schema")!="lot10/security-store/1":
                return "resource_wrong_store_schema"
        if aid=="ag-lot12-phase-controller" and not {"global_phase","local_phase","operation_nature"}.issubset(p):
            return "missing_phase_parameters"
        if aid=="ag-lot12-obligation-verifier" and not {"obligation_id","object_kind","roles"}.issubset(p):
            return "missing_obligation_parameters"
    except (OSError,ValueError,TypeError,AttributeError):return "invalid_native_resource"
    return None

def _dispatch(m, claim):
    aid=m["agent_id"]; target=pathlib.Path(claim["resource_path"]); p=dict(m["entrees"].get("params",{}))
    if aid=="ag-a0-security-policy-verifier":
        auth=load_authority(pathlib.Path(claim["lot10_store"]))["authorizations"][claim["authorization_id"]]
        decisions=[evaluate_permission(operation=claim["operation"],authorization=auth,resource_path=str(target),capability=c) for c in claim["required_capabilities"]]
        h=run_unified_agent("ag-lot11-integrity-verifier",store_path=target,params={"target_file":str(target)})
        return {"ok":all(x["decision"]=="ALLOW" for x in decisions) and h["ok"],"agent_id":aid,"llm_used":False,"result":{"policy":decisions,"integrity":h["result"],"authority_conferred":"NONE"}}
    if aid=="ag-lot11-integrity-verifier": p={"target_file":str(target)}
    if aid=="ag-lot14-io-optimizer": p={**p,"raw_text":target.read_bytes().decode("utf-8",errors="strict"),"mode":p.get("mode","A")}
    return run_unified_agent(aid,store_path=target,params=p)

def _live_authority(claim,m):
    st=load_authority(pathlib.Path(claim["lot10_store"]))
    a=st.get("authorizations",{}).get(claim["authorization_id"],{})
    return a.get("subject_id")==m["agent_id"] and a.get("mission_id") in (None,"",m["mission_id"]) and all(
        evaluate_permission(operation=claim["operation"],authorization=a,resource_path=claim["resource_path"],capability=c).get("decision")=="ALLOW" for c in claim["required_capabilities"])

def mission_execute(store_path,mission_id,worker_id,*,execution_permit=None,execution_claim=None,**_ignored):
    """Only invoked by the canonical boundary; a durable claim prevents a second execution even after a crash."""
    from . import runtime as rt
    store_path=pathlib.Path(store_path)
    ok,reason=consume_execution_permit(execution_permit,store_path=str(store_path.resolve()),mission_id=mission_id,worker_id=worker_id)
    if not ok:return {"ok":False,"invoked":False,"error":reason}
    c=execution_claim
    if not isinstance(c,dict):return {"ok":False,"invoked":False,"error":"execution_claim_missing"}
    def claim(st):
        m=st.get("missions",{}).get(mission_id)
        if not m or m.get("etat")!="RUNNING" or m.get("owner_worker")!=worker_id:
            return NoWrite({"ok":False,"error":"mission_not_running_for_worker"})
        if m.get("native_execution_claim") or m.get("operations_done"):
            return NoWrite({"ok":False,"error":"execution_already_claimed_or_uncertain"})
        if canonical_hash(m)!=c["mission_sha256"] or m["agent_id"]!=c["agent_id"]:
            return NoWrite({"ok":False,"error":"mission_changed_after_gate"})
        a=st.get("agents",{}).get(m["agent_id"],{}).get("definition",{})
        if a.get("identite",{}).get("famille")!="A0" or a.get("modele",{}).get("llm_requis") is not False:
            return NoWrite({"ok":False,"error":"not_deterministic_A0"})
        if not all(st.get("capabilities",{}).get(x,{}).get("etat_disponibilite") in {"EXECUTABLE","QUALIFIED"} and x in a.get("capacites",{}).get("capacites_autorisees",[]) for x in c["required_capabilities"]):
            return NoWrite({"ok":False,"error":"capability_changed_after_gate"})
        err=validate_dispatch(m,operation=c["operation"],resource_path=c["resource_path"],required_capabilities=c["required_capabilities"])
        if err:return NoWrite({"ok":False,"error":err})
        if pathlib.Path(c["resource_path"]).resolve() in {store_path.resolve(),pathlib.Path(c["lot10_store"]).resolve(),pathlib.Path(c["context_store"]).resolve()}:
            return NoWrite({"ok":False,"error":"control_store_is_not_business_resource"})
        if not _live_authority(c,m):return NoWrite({"ok":False,"error":"live_authority_refused"})
        m["native_execution_claim"]={"state":"CLAIMED_UNCERTAIN","mission_sha256":c["mission_sha256"],"worker":worker_id,"at":rt.now_iso()}
        return {"ok":True,"mission":m}
    _, claimed=mutate_store(store_path,claim)
    if not claimed.get("ok"):return {**claimed,"invoked":False}
    m=claimed["mission"]; invoked=False
    try:
        if not _live_authority(c,m): raise RuntimeError("authority_changed_after_claim")
        err=validate_dispatch(m,operation=c["operation"],resource_path=c["resource_path"],required_capabilities=c["required_capabilities"])
        if err:raise RuntimeError(err)
        invoked=True
        output=_dispatch(m,c)
    except Exception as exc:
        output={"ok":False,"error":type(exc).__name__,"detail":str(exc)}
    proof_body={"mission_id":mission_id,"agent_id":m["agent_id"],"claim_sha256":canonical_hash(c),"bundle_sha256":c["context_sha256"],"output":output}
    proof=canonical_hash(proof_body)
    def finish(st):
        mm=st["missions"][mission_id]
        if mm.get("etat")!="RUNNING" or mm.get("owner_worker")!=worker_id or mm.get("native_execution_claim",{}).get("state")!="CLAIMED_UNCERTAIN":
            return NoWrite({"ok":False,"error":"uncertain_state_after_dispatch","invoked":invoked})
        mm["result"]=output; mm["proof_body"]=proof_body; mm["proof_sha256"]=proof
        mm["native_execution_claim"]["state"]="COMPLETED" if output.get("ok") is True else "HOLD_UNCERTAIN"
        if output.get("ok") is not True:
            rt._transition(st,mm,"HOLD","native_handler_refused_or_uncertain")
            return {"ok":False,"invoked":invoked,"etat":"HOLD","result":output}
        rid="RCP-"+mission_id+"-"+uuid.uuid4().hex[:8]
        receipt={"schema":"lot09/receipt/1","receipt_id":rid,"mission_id":mission_id,"agent_id":m["agent_id"],"chantier_id":m["chantier_id"],"run_id":m["run_id"],"bundle_id":c["context_bundle_id"],"proof_sha256":proof,"created_at":rt.now_iso()}
        mm["receipt_id"]=rid; mm.setdefault("operations_done",[]).append("OP-"+mission_id+"-1");st.setdefault("receipts",{})[rid]=receipt
        rt._transition(st,mm,"COMPLETED","native_effect_result_and_receipt")
        if worker_id in st.get("workers",{}):st["workers"][worker_id]["status"]="IDLE"
        return {"ok":True,"invoked":True,"etat":"COMPLETED","receipt":receipt,"result":output,"llm_used":False}
    _, result=mutate_store(store_path,finish)
    return result

def mission_verify(store_path,mission_id):
    st=load_store(store_path); m=st.get("missions",{}).get(mission_id,{})
    r=st.get("receipts",{}).get(m.get("receipt_id"),{}); b=m.get("proof_body")
    valid=bool(m.get("etat")=="COMPLETED" and isinstance(b,dict) and b.get("output")==m.get("result") and b.get("mission_id")==mission_id and r.get("mission_id")==mission_id and r.get("agent_id")==m.get("agent_id") and canonical_hash(b)==m.get("proof_sha256")==r.get("proof_sha256"))
    return {"ok":valid,"mission_id":mission_id,"etat":m.get("etat"),"has_receipt":bool(r),"proof_match":valid}
