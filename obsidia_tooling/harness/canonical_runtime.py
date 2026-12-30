"""Native03: persistent orchestration of already authorized local A0 missions.

No automatic authority, PRE, phase transition or recovery grant. Trusted local
control stores are a prerequisite; this module is not an OS security boundary.
"""
from __future__ import annotations
import copy, json
from pathlib import Path
from .storage import atomic_write_json, canonical_hash, load_store, store_lock, utc_now
from .lot12_scheduler import check_operation_admission
from .agents import mission_bus, runtime
from .agents.mission_execution import HANDLERS

SCHEMA="tooling/native03/workflow/1"
REQUEST_KEYS={"gate_verdict","mission_id","agent_id","authorization_id","operation_id","nonce","operation","resource_path","required_capabilities","context_bundle_id","pre_event_id","worker_id","mode","resume_checkpoint_id","dependencies_available"}
NATURES={
    "ag-lot11-integrity-verifier":{"AUDIT","QUALIFICATION","INVENTAIRE","COMPARAISON"},
    "ag-lot12-phase-controller":{"AUDIT","QUALIFICATION"},
    "ag-lot12-completeness-controller":{"AUDIT","QUALIFICATION","INVENTAIRE"},
    "ag-lot12-obligation-verifier":{"INVENTAIRE","CAPITALISATION"},
    "ag-lot14-io-optimizer":{"EXPLOITATION","QUALIFICATION","AUDIT"},
    "ag-a0-security-policy-verifier":{"AUDIT","QUALIFICATION"},
}
def _path(root,value,exists=True):
    p=Path(value)
    if not p.is_absolute():p=root/p
    # Reject redirections before resolving.
    for q in (p,*p.parents):
        if q.is_symlink() or (hasattr(q,"is_junction") and q.is_junction()):
            raise ValueError("linked_path")
    p=p.resolve(strict=exists)
    if not p.is_relative_to(root):raise ValueError("path_outside_workspace")
    return p

def _plan(root,plan,stores,state):
    if not isinstance(plan,dict) or set(plan)!={"workflow_id","chantier_id","mandate_allowed_natures","steps"}:raise ValueError("invalid_plan")
    if not all(isinstance(plan[k],str) and plan[k] for k in ("workflow_id","chantier_id")):raise ValueError("invalid_identity")
    mandate=plan["mandate_allowed_natures"]
    if not isinstance(mandate,list) or not mandate or not all(isinstance(x,str) for x in mandate):raise ValueError("invalid_mandate")
    if not isinstance(plan["steps"],list) or not plan["steps"]:raise ValueError("empty_plan")
    steps={}; seen_m=set(); seen_n=set(); seen_o=set()
    for step in plan["steps"]:
        if set(step)!={"id","depends_on","local_phase","operation_nature","request"}:raise ValueError("invalid_step")
        sid=step["id"]; r=step["request"]
        if not isinstance(sid,str) or not sid or sid in steps:raise ValueError("duplicate_step")
        if not isinstance(step["depends_on"],list) or not all(isinstance(x,str) for x in step["depends_on"]):raise ValueError("invalid_dependencies")
        if not isinstance(r,dict) or set(r)-REQUEST_KEYS or not (REQUEST_KEYS-{"mode","resume_checkpoint_id","dependencies_available"}).issubset(r):raise ValueError("invalid_request")
        if r["agent_id"] not in HANDLERS or step["operation_nature"] not in NATURES[r["agent_id"]]:raise ValueError("handler_nature_incompatible")
        for field,seen in (("mission_id",seen_m),("nonce",seen_n),("operation_id",seen_o)):
            v=r[field]
            if not isinstance(v,str) or not v or v in seen:raise ValueError("duplicate_or_invalid_"+field)
            seen.add(v)
        r["resource_path"]=str(_path(root,r["resource_path"]))
        target=Path(r["resource_path"])
        if not target.is_file() or target in {*stores.values(),state,state.with_suffix(state.suffix+".lock")}:raise ValueError("invalid_business_resource")
        steps[sid]=step
    order=[]; remaining=dict(steps)
    while remaining:
        ready=[k for k,s in remaining.items() if set(s["depends_on"]).issubset(order)]
        if not ready:raise ValueError("cycle_or_unknown_dependency")
        for k in ready:order.append(k);del remaining[k]
    return steps,order

def _receipt(store,request):
    mid=request["mission_id"]
    if not runtime.mission_verify(store,mid).get("ok"):return None
    r=runtime.mission_receipt(store,mid).get("receipt")
    if not r or r.get("agent_id")!=request["agent_id"] or r.get("bundle_id")!=request["context_bundle_id"]:return None
    return r

def run_workflow(*,workspace_root,state_path,plan,lot09_store,lot10_store,context_store,max_steps=None,create=False):
    """Run a bounded DAG; creation must be requested, replays never redispatch a step.

    HOLD/UNCERTAIN requires separate diagnosis and a new authorized plan, not
    deleting checkpoints. max_steps is a cooperative pause between missions.
    """
    try:
        root=Path(workspace_root).resolve(strict=True)
        state=_path(root,state_path,False)
        if not state.parent.is_dir():raise ValueError("state_parent_missing")
        _path(root,state.with_suffix(state.suffix+".lock"),False)
        stores={k:_path(root,v) for k,v in (("lot09_store",lot09_store),("lot10_store",lot10_store),("context_store",context_store))}
        if len(set(stores.values()))!=3 or state in stores.values() or state.with_suffix(state.suffix+".lock") in stores.values():raise ValueError("state_collision")
        if max_steps is not None and (type(max_steps) is not int or max_steps<0):raise ValueError("invalid_budget")
        plan=copy.deepcopy(plan);steps,order=_plan(root,plan,stores,state)
        digest=canonical_hash({"plan":plan,"stores":{k:str(v) for k,v in stores.items()},"workspace":str(root)})
        with store_lock(state):
            if state.exists():
                s=json.loads(state.read_text(encoding="utf-8"))
                if s.get("schema")!=SCHEMA or s.get("plan_sha256")!=digest or set(s.get("steps",{}))!=set(steps) or s.get("order")!=order:raise ValueError("state_or_plan_mismatch")
            elif create:
                s={"schema":SCHEMA,"workflow_id":plan["workflow_id"],"plan_sha256":digest,"order":order,"steps":{k:{"status":"PENDING"} for k in order}}
                atomic_write_json(state,s)
            else:raise ValueError("checkpoint_missing")
            n=0
            def result(status,reason=None):
                return {"ok":status=="COMPLETED","status":status,"reason":reason,"steps":copy.deepcopy(s["steps"]),"invocations_this_run":n,"authority_conferred":"NONE","llm_calls":0,"plan_sha256":digest}
            # Verify all existing proofs before allowing further work, even after closure.
            for k in order:
                x=s["steps"][k];status=x.get("status")
                if status=="COMPLETED":
                    if any(s["steps"][dep].get("status")!="COMPLETED" for dep in steps[k]["depends_on"]):return result("HOLD","dependency_receipt_missing")
                    r=_receipt(stores["lot09_store"],steps[k]["request"])
                    if not r or canonical_hash(r)!=x.get("receipt_sha256"):return result("HOLD","receipt_integrity_failed")
                elif status in ("CLAIMED_UNCERTAIN","HOLD","HOLD_UNCERTAIN"):return result("HOLD","previous_step_requires_recovery")
                elif status!="PENDING":return result("HOLD","invalid_step_state")
            for k in order:
                x=s["steps"][k]; step=steps[k];r=step["request"]
                if x["status"]=="COMPLETED":continue
                if max_steps is not None and n>=max_steps:return result("PAUSED","step_budget")
                if any(s["steps"][dep]["status"]!="COMPLETED" for dep in step["depends_on"]):return result("HOLD","unmet_dependency")
                phase=load_store(stores["lot10_store"]).get("chantiers",{}).get(plan["chantier_id"],{}).get("phase")
                m=runtime.mission_inspect(stores["lot09_store"],r["mission_id"])
                mission=m.get("mission",{})
                if mission.get("chantier_id")!=plan["chantier_id"]:return result("HOLD","mission_chantier_mismatch")
                adm=check_operation_admission(global_phase=phase,local_phase=step["local_phase"],operation_nature=step["operation_nature"],mandate_allowed_natures=plan["mandate_allowed_natures"])
                if not adm.get("admitted"):return result("HOLD",adm["reason"])
                x.update(status="CLAIMED_UNCERTAIN",claimed_at=utc_now(),phase=phase)
                atomic_write_json(state,s)
                try:
                    out=mission_bus.execute_authorized(workspace_root=root,**stores,**r)
                    n+=int(out.get("invoked") is True)
                    receipt=_receipt(stores["lot09_store"],r) if out.get("ok") is True and out.get("invoked") is True else None
                    if receipt and receipt==out.get("data",{}).get("receipt"):
                        x.update(status="COMPLETED",receipt_sha256=canonical_hash(receipt),receipt_id=receipt["receipt_id"],completed_at=utc_now())
                    else:x.update(status="HOLD_UNCERTAIN" if out.get("invoked") else "HOLD",reason=out.get("reason") or out.get("data",{}).get("error") or "no_verified_receipt")
                except Exception as exc:
                    x.update(status="HOLD_UNCERTAIN",reason=type(exc).__name__)
                atomic_write_json(state,s)
                if x["status"]!="COMPLETED":return result("HOLD",x["reason"])
            return result("COMPLETED")
    except (OSError,ValueError,TypeError,KeyError,AttributeError,TimeoutError) as exc:
        return {"ok":False,"status":"HOLD","reason":str(exc),"authority_conferred":"NONE"}
