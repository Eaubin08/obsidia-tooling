"""In-process bridge replaces the historical cross-package subprocess for qualified A0 missions."""
from __future__ import annotations
import pathlib,time
from . import runtime
from .. import execution_boundary

def _bridge(key,args,*,workspace_root=None,execution_permit=None,execution_claim=None):
    t=time.perf_counter(); result={"ok":False,"invoked":False,"error":"unsupported_bridge_call"}
    try:
        if key=="LOT09_BIS" and len(args) in (5,7) and args[0]=="--store":
            store=pathlib.Path(args[1]); cmd=args[2]
            if cmd=="agent-inspect" and args[3]=="--id" and len(args)==5:result=runtime.agent_inspect(store,args[4])
            elif cmd=="capability-resolve" and args[3]=="--agent-id" and len(args)==5:result=runtime.capability_resolve(store,args[4])
            elif cmd=="mission-inspect" and args[3]=="--id" and len(args)==5:result=runtime.mission_inspect(store,args[4])
            elif cmd=="mission-resume" and args[3]=="--id" and args[5]=="--worker" and len(args)==7:result=runtime.mission_resume(store,args[4],args[6])
            elif cmd=="mission-execute" and args[3]=="--id" and args[5]=="--worker" and len(args)==7:
                result=runtime.mission_execute(store,args[4],args[6],execution_permit=execution_permit,execution_claim=execution_claim)
    except Exception as exc:result={"ok":False,"invoked":False,"error":type(exc).__name__,"detail":str(exc)}
    return {"schema":"tooling/native02/in-process-bridge/1","component":key,"ok":result.get("ok") is True,"data":result,"returncode":0 if result.get("ok") else 2,"duration_ms":(time.perf_counter()-t)*1000,"process_started":False,"invoked":result.get("invoked") is True,"status":"NOMINAL" if result.get("ok") else "REFUSED_OR_HOLD"}

def execute_authorized(*,workspace_root,**request):
    """No externally supplied bridge; the caller must already hold valid PRE and authority."""
    if "bridge_fn" in request:raise ValueError("external bridge forbidden")
    # Explicit, distinct state files. A caller must supply trusted storage; not an OS sandbox.
    root=pathlib.Path(workspace_root).resolve(strict=True)
    for k in ("lot09_store","lot10_store","context_store"):
        p=pathlib.Path(request[k]).resolve(strict=True)
        if not p.is_relative_to(root):return {"ok":False,"invoked":False,"reason":"control_store_outside_workspace"}
        request[k]=p
    if len({request[k] for k in ("lot09_store","lot10_store","context_store")})!=3:return {"ok":False,"invoked":False,"reason":"control_stores_not_distinct"}
    return execution_boundary.invoke_mission_execute(bridge_fn=_bridge,workspace_root=root,**request)
