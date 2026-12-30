import unittest,tempfile,pathlib,datetime,json,hashlib,copy
from obsidia_tooling.harness.agents import runtime as rt, mission_bus as bus, mission_execution as ex
from obsidia_tooling.harness.agents.storage import mutate_store as mutate9
from obsidia_tooling.harness import storage, policy_engine, pre_execution_gate as gate, canonical_runtime as cr
from obsidia_tooling.harness.context import context_core as ctx
class Native03(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.p=pathlib.Path(t.name).resolve()
        self.a=self.p/"auth.json";self.m=self.p/"missions.json";self.c=self.p/"context.json";self.f=self.p/"data.txt";self.f.write_bytes(b"native data")
    def fixture(self,aid="ag-lot11-integrity-verifier",params=None,resource=None,operation=None,mid="M1"):
        operation,caps,_=ex.HANDLERS[aid]; caps=sorted(caps); f=resource or self.f; worker="W-"+mid
        from obsidia_tooling.harness.agents.catalog import native_agent_definition
        definition=native_agent_definition(aid)
        self.assertTrue(rt.agent_register(self.m,definition)["ok"])
        for cap in caps:
            c={k:"" for k in ("nom","version","composant","emplacement","interface","entrees","sorties","dependances","contraintes","autorisations_necessaires","effets_de_bord","besoin_llm","environnement_execution","niveau_qualification","preuves","limites")}
            c.update(capability_id=cap,etat_disponibilite="EXECUTABLE");self.assertTrue(rt.capability_register(self.m,c)["ok"])
        from obsidia_tooling.harness.agents.contracts import MISSION_REQUIRED_FIELDS
        m={k:None for k in MISSION_REQUIRED_FIELDS}
        m.update(mission_id=mid,agent_id=aid,chantier_id="C1",campaign_id="CAMP",run_id="RUN",session_id="S",objectif="Test native",entrees={"resource_path":str(f),"params":params or {}},capacites_autorisees=caps,operations_autorisees=[operation],criteres_acceptation=["native result"],etat="DECLARED")
        self.assertTrue(rt.mission_create(self.m,m)["ok"]);self.assertTrue(rt.mission_validate(self.m,mid)["ok"]);self.assertTrue(rt.mission_queue(self.m,mid)["ok"]);self.assertTrue(rt.mission_reserve(self.m,mid,worker)["ok"]);self.assertTrue(rt.mission_start(self.m,mid,worker)["ok"])
        now=datetime.datetime.now(datetime.timezone.utc)
        auth={"authorization_id":"AUTH-"+mid,"subject_id":aid,"mission_id":mid,"state":"ACTIVE","valid_from":(now-datetime.timedelta(hours=1)).isoformat(),"expires_at":(now+datetime.timedelta(hours=1)).isoformat(),"resources":[],"ressources_autorisees":[str(f)],"operations_autorisees":[operation],"capacites_autorisees":caps,"authentication_state":"VERIFIED"}
        ev=policy_engine.build_security_event(actor="lab",identity_id=aid,chantier_id="C1",mission_id=mid,session_id="S",operation=operation,resource=str(f),authorization_id="AUTH-"+mid,decision="ALLOW",reason="lab")
        storage.mutate_store(self.a,lambda s:(s["authorizations"].update({"AUTH-"+mid:auth}),s["security_events"].append(ev)))
        ctx.register_unit(self.c,unit_type="INSTRUCTION",source="lab",chantier="C1",mission=mid,agent_id=aid,content="test",mandatory=True)
        b=ctx.build_bundle(self.c,chantier="C1",mission=mid,task="Test native",target_model="local",budget_bytes=20000,perimeter={"chantier_id":"C1","mission_id":mid,"agent_id":aid,"explicitly_shared_unit_ids":[]})
        binding=dict(agent_id=aid,mission_id=mid,authorization_id="AUTH-"+mid,operation_id="OP-"+mid,operation=operation,resource_path=str(f),required_capabilities=caps,context_bundle_id=b["bundle_id"],pre_event_id=ev["event_id"])
        g=gate.evaluate_pre_execution_gate(agent_resolved=True,capability_registered=True,capability_resolved=True,required_capabilities=caps,resolved_capabilities=caps,mission_valid=True,scope_compliant=True,authority_valid=True,authority_state="ACTIVE",context_authorized=True,dependencies_available=True,pre_ok=True,pre_decision="ALLOW",binding=binding)
        return dict(**binding,gate_verdict=g,lot09_store=self.m,lot10_store=self.a,context_store=self.c,nonce="N-"+mid,worker_id=worker,workspace_root=self.p)

    def setup_plan(self):
        target=self.p/"obligations.json";storage.mutate_store(target,lambda s:None)
        r1=self.fixture(mid="M1")
        r2=self.fixture("ag-lot12-obligation-verifier",{"obligation_id":"OB-1","object_kind":"engine","roles":["source"]},target,mid="M2")
        storage.mutate_store(self.a,lambda s:s["chantiers"].update({"C1":{"phase":"P01"}}))
        for r in (r1,r2):
            for k in ("workspace_root","lot09_store","lot10_store","context_store"):r.pop(k)
        self.plan={"workflow_id":"WF1","chantier_id":"C1","mandate_allowed_natures":["AUDIT","CAPITALISATION"],"steps":[
            {"id":"register","depends_on":["hash"],"local_phase":"P01","operation_nature":"CAPITALISATION","request":r2},
            {"id":"hash","depends_on":[],"local_phase":"P01","operation_nature":"AUDIT","request":r1}]}
        self.state=self.p/"workflow.json";self.target=target
    def run_wf(self,**kwargs):
        return cr.run_workflow(workspace_root=self.p,state_path=self.state,plan=self.plan,lot09_store=self.m,lot10_store=self.a,context_store=self.c,**kwargs)
    def test_real_chain(self):
        self.setup_plan();o=self.run_wf(create=True);self.assertTrue(o["ok"],o);self.assertEqual(o["invocations_this_run"],2)
        self.assertIn("OB-1",storage.load_store(self.target)["obligations"])
        self.assertTrue(rt.mission_verify(self.m,"M1")["ok"]);self.assertTrue(rt.mission_verify(self.m,"M2")["ok"])
        self.assertEqual(self.run_wf()["invocations_this_run"],0)
    def test_pause_resume(self):
        self.setup_plan();o=self.run_wf(create=True,max_steps=1);self.assertEqual(o["status"],"PAUSED",o)
        self.assertFalse(rt.mission_receipt(self.m,"M2")["ok"])
        o=self.run_wf();self.assertTrue(o["ok"],o);self.assertEqual(o["invocations_this_run"],1)
    def test_phase_refusal(self):
        self.setup_plan();storage.mutate_store(self.a,lambda s:s["chantiers"]["C1"].update(phase="P02"))
        self.plan["steps"][1]["local_phase"]="P02"
        o=self.run_wf(create=True);self.assertEqual(o["status"],"HOLD");self.assertFalse(rt.mission_receipt(self.m,"M1")["ok"])
        self.assertEqual(len(storage.load_store(self.target)["obligations"]),0)
    def test_revocation_blocks_dependency(self):
        self.setup_plan();storage.mutate_store(self.a,lambda s:s["authorizations"]["AUTH-M1"].update(state="REVOKED"))
        o=self.run_wf(create=True);self.assertEqual(o["status"],"HOLD",o);self.assertEqual(o["invocations_this_run"],0)
        self.assertFalse(rt.mission_receipt(self.m,"M2")["ok"]);self.assertEqual(self.run_wf()["invocations_this_run"],0)
    def test_receipt_mutation(self):
        self.setup_plan();self.assertEqual(self.run_wf(create=True,max_steps=1)["status"],"PAUSED")
        mutate9(self.m,lambda s:s["missions"]["M1"]["result"].update(tampered=True))
        o=self.run_wf();self.assertEqual(o["reason"],"receipt_integrity_failed",o);self.assertFalse(rt.mission_receipt(self.m,"M2")["ok"])
    def test_uncertain_never_replay(self):
        self.setup_plan();self.run_wf(create=True,max_steps=0)
        d=json.loads(self.state.read_text(encoding="utf-8"));d["steps"]["hash"]["status"]="CLAIMED_UNCERTAIN";storage.atomic_write_json(self.state,d)
        o=self.run_wf();self.assertEqual(o["reason"],"previous_step_requires_recovery",o);self.assertFalse(rt.mission_receipt(self.m,"M1")["ok"])
    def test_cycle_and_missing_checkpoint(self):
        self.setup_plan();self.assertEqual(self.run_wf()["reason"],"checkpoint_missing")
        self.plan["steps"][1]["depends_on"]=["register"];o=self.run_wf(create=True);self.assertEqual(o["reason"],"cycle_or_unknown_dependency");self.assertFalse(self.state.exists())
    def test_plan_change(self):
        self.setup_plan();self.run_wf(create=True,max_steps=0);self.plan["workflow_id"]="other"
        self.assertEqual(self.run_wf()["reason"],"state_or_plan_mismatch")
    def test_two_processes_same_workflow(self):
        import subprocess,sys,os
        self.setup_plan();self.run_wf(create=True,max_steps=0)
        f=self.p/"request.json";f.write_text(json.dumps(dict(workspace_root=self.p,state_path=self.state,plan=self.plan,lot09_store=self.m,lot10_store=self.a,context_store=self.c),default=str),encoding="utf-8")
        code="import sys,json; from pathlib import Path; from obsidia_tooling.harness.canonical_runtime import run_workflow; print(json.dumps(run_workflow(**json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))))"
        ps=[subprocess.Popen([sys.executable,"-B","-c",code,str(f)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf-8",env=dict(os.environ,PYTHONUTF8="1")) for _ in range(2)]
        results=[]
        for p in ps:
            o,e=p.communicate(timeout=30);self.assertEqual(p.returncode,0,e);results.append(json.loads(o))
        self.assertTrue(all(o["ok"] for o in results),results);self.assertEqual(sum(o["invocations_this_run"] for o in results),2)
        self.assertEqual(len(storage.load_store(self.target)["obligations"]),1)
    def test_cli_pause_and_resume(self):
        import subprocess,sys
        self.setup_plan()
        f=self.p/"workflow_request.json"
        f.write_text(json.dumps(dict(workspace_root=self.p,state_path=self.state,plan=self.plan,lot09_store=self.m,lot10_store=self.a,context_store=self.c),default=str),encoding="utf-8")
        cmd=[sys.executable,"-B","-m","obsidia_tooling.harness.self_exploitation","--request",str(f)]
        a=subprocess.run(cmd+["--create","--max-steps","1"],capture_output=True,encoding="utf-8",timeout=30)
        self.assertEqual(a.returncode,3,a.stderr);self.assertEqual(json.loads(a.stdout)["invocations_this_run"],1)
        b=subprocess.run(cmd,capture_output=True,encoding="utf-8",timeout=30)
        self.assertEqual(b.returncode,0,b.stderr);self.assertEqual(json.loads(b.stdout)["invocations_this_run"],1)
    def test_native_heritage_to_guarded_hash(self):
        # Actual Tooling copy API under a disposable lab, then authorized read of
        # the resulting artifact through the common workflow. No general copy grant.
        from obsidia_tooling import heritage
        for d in ("rt","src","dst"):(self.p/d).mkdir()
        (self.p/"src"/"a.py").write_bytes(b"x = 2\n")
        (self.p/"dst"/"a.py").write_bytes(b"x = 1\n")
        (self.p/"src"/"b.py").write_bytes(b"y = 3\n")
        idx={"schema":"F10_RF_HERITAGE_INDEX_V4","sources":{},"completed_batches":{}}
        snap=heritage.build_runtime_snapshot(root=self.p,runtime_roots=("rt",))
        out=heritage.copy_faithful_batch("src","dst",root=self.p,runtime_roots=("rt",),snapshot=snap,index=idx)
        self.assertEqual(out["refused_overwrite"],1);self.assertEqual(out["copied_py"],1)
        self.assertEqual((self.p/"dst"/"a.py").read_bytes(),b"x = 1\n")
        target=self.p/"dst"/"b.py";self.assertEqual(target.read_bytes(),(self.p/"src"/"b.py").read_bytes())
        self.setup_plan()
        # The existing lab request is bound to the copied artifact, not a relabelled result.
        # Use a second dedicated workspace fixture for the actual guarded check.
        # setup_plan already created two missions; add an independently authorized third one.
        r=self.fixture("ag-a0-security-policy-verifier",resource=target,mid="M3")
        for k in ("workspace_root","lot09_store","lot10_store","context_store"):r.pop(k)
        self.plan["steps"].append({"id":"copied-hash","depends_on":["register"],"local_phase":"P01","operation_nature":"AUDIT","request":r})
        o=self.run_wf(create=True);self.assertTrue(o["ok"],o)
        result=rt.mission_inspect(self.m,"M3")["mission"]["result"]["result"]["integrity"]
        self.assertEqual(result["sha256"],hashlib.sha256(target.read_bytes()).hexdigest())
if __name__=="__main__":unittest.main()
