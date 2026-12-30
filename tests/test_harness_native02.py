import unittest,tempfile,pathlib,datetime,json,hashlib,copy
from obsidia_tooling.harness.agents import runtime as rt, mission_bus as bus, mission_execution as ex
from obsidia_tooling.harness.agents.storage import mutate_store as mutate9
from obsidia_tooling.harness import storage, policy_engine, pre_execution_gate as gate
from obsidia_tooling.harness.context import context_core as ctx
class Native02(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.p=pathlib.Path(t.name).resolve()
        self.a=self.p/"auth.json";self.m=self.p/"missions.json";self.c=self.p/"context.json";self.f=self.p/"data.txt";self.f.write_bytes(b"native data")
    def fixture(self,aid="ag-lot11-integrity-verifier",params=None,resource=None,operation=None):
        operation,caps,_=ex.HANDLERS[aid]; caps=sorted(caps); f=resource or self.f; mid="M1"; worker="W1"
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
        auth={"authorization_id":"AUTH","subject_id":aid,"mission_id":mid,"state":"ACTIVE","valid_from":(now-datetime.timedelta(hours=1)).isoformat(),"expires_at":(now+datetime.timedelta(hours=1)).isoformat(),"resources":[],"ressources_autorisees":[str(f)],"operations_autorisees":[operation],"capacites_autorisees":caps,"authentication_state":"VERIFIED"}
        ev=policy_engine.build_security_event(actor="lab",identity_id=aid,chantier_id="C1",mission_id=mid,session_id="S",operation=operation,resource=str(f),authorization_id="AUTH",decision="ALLOW",reason="lab")
        storage.mutate_store(self.a,lambda s:(s["authorizations"].update({"AUTH":auth}),s["security_events"].append(ev)))
        ctx.register_unit(self.c,unit_type="INSTRUCTION",source="lab",chantier="C1",mission=mid,agent_id=aid,content="test",mandatory=True)
        b=ctx.build_bundle(self.c,chantier="C1",mission=mid,task="Test native",target_model="local",budget_bytes=20000,perimeter={"chantier_id":"C1","mission_id":mid,"agent_id":aid,"explicitly_shared_unit_ids":[]})
        binding=dict(agent_id=aid,mission_id=mid,authorization_id="AUTH",operation_id="OP1",operation=operation,resource_path=str(f),required_capabilities=caps,context_bundle_id=b["bundle_id"],pre_event_id=ev["event_id"])
        g=gate.evaluate_pre_execution_gate(agent_resolved=True,capability_registered=True,capability_resolved=True,required_capabilities=caps,resolved_capabilities=caps,mission_valid=True,scope_compliant=True,authority_valid=True,authority_state="ACTIVE",context_authorized=True,dependencies_available=True,pre_ok=True,pre_decision="ALLOW",binding=binding)
        return dict(**binding,gate_verdict=g,lot09_store=self.m,lot10_store=self.a,context_store=self.c,nonce="N1",worker_id=worker,workspace_root=self.p)
    def run_bus(self,r):return bus.execute_authorized(**r)
    def test_hash_and_receipt(self):
        r=self.fixture();out=self.run_bus(r);self.assertTrue(out["ok"],out)
        self.assertEqual(out["data"]["result"]["result"]["sha256"],hashlib.sha256(self.f.read_bytes()).hexdigest())
        self.assertTrue(out["invoked"]);self.assertFalse(out["process_started"]);self.assertTrue(rt.mission_verify(self.m,"M1")["ok"])
        self.assertFalse(self.run_bus(r)["invoked"])
        mutate9(self.m,lambda s:s["missions"]["M1"]["result"].update({"tampered":True}))
        self.assertFalse(rt.mission_verify(self.m,"M1")["ok"])
    def test_direct_refused(self):
        self.fixture();self.assertFalse(rt.mission_execute(self.m,"M1","W1")["invoked"])
    def test_capability_missing(self):
        r=self.fixture();mutate9(self.m,lambda s:s["capabilities"].clear());o=self.run_bus(r);self.assertFalse(o["invoked"]);self.assertFalse(o["ok"])
        self.assertFalse(rt.mission_receipt(self.m,"M1")["ok"])
    def test_phase_refusal(self):
        r=self.fixture("ag-lot12-phase-controller",{"global_phase":"P02","local_phase":"P02","operation_nature":"REPARATION"})
        o=self.run_bus(r);self.assertTrue(o["invoked"],o);self.assertFalse(o["ok"]);self.assertEqual(o["data"]["etat"],"HOLD");self.assertFalse(rt.mission_receipt(self.m,"M1")["ok"])
    def test_obligation_effect(self):
        target=self.p/"obligations.json";storage.mutate_store(target,lambda s:None)
        r=self.fixture("ag-lot12-obligation-verifier",{"obligation_id":"OB-1","object_kind":"engine","roles":["source"]},target)
        o=self.run_bus(r);self.assertTrue(o["ok"],o);self.assertIn("OB-1",storage.load_store(target)["obligations"])
        self.assertFalse(self.run_bus(r)["invoked"]);self.assertEqual(len(storage.load_store(target)["obligations"]),1)
    def test_security_policy(self):
        r=self.fixture("ag-a0-security-policy-verifier");o=self.run_bus(r);self.assertTrue(o["ok"],o);self.assertTrue(o["data"]["result"]["result"]["integrity"]["exists"])
    def test_wrong_resource(self):
        r=self.fixture();mutate9(self.m,lambda s:s["missions"]["M1"]["entrees"].update(resource_path=str(self.a)));o=self.run_bus(r);self.assertFalse(o["invoked"])
    def test_revoked_authority(self):
        r=self.fixture();storage.mutate_store(self.a,lambda s:s["authorizations"]["AUTH"].update(state="REVOKED"));self.assertFalse(self.run_bus(r)["invoked"])
    def test_raw_io(self):
        r=self.fixture("ag-lot14-io-optimizer");o=self.run_bus(r);self.assertTrue(o["ok"],o);self.assertEqual(o["data"]["result"]["result"]["output_text"],"native data")
    def test_two_processes_one_effect(self):
        import subprocess,sys,os
        target=self.p/"obligations.json";storage.mutate_store(target,lambda s:None)
        r=self.fixture("ag-lot12-obligation-verifier",{"obligation_id":"OB-1","object_kind":"engine","roles":["source"]},target)
        file=self.p/"request.json";file.write_text(json.dumps(r,default=str),encoding="utf-8")
        code="import json,sys; from pathlib import Path; from obsidia_tooling.harness.agents.mission_bus import execute_authorized; r=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')); print(json.dumps(execute_authorized(**r)))"
        ps=[subprocess.Popen([sys.executable,"-B","-c",code,str(file)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf-8",env=dict(os.environ,PYTHONUTF8="1")) for _ in range(2)]
        results=[]
        for proc in ps:
            o,e=proc.communicate(timeout=30);self.assertEqual(proc.returncode,0,e);results.append(json.loads(o))
        self.assertEqual(sum(x.get("invoked") is True for x in results),1,results)
        self.assertEqual(sum(x.get("ok") is True for x in results),1,results)
        self.assertEqual(len(storage.load_store(target)["obligations"]),1)
        self.assertTrue(rt.mission_verify(self.m,"M1")["ok"])
    def test_completeness(self):
        target=self.p/"obligations.json";storage.mutate_store(target,lambda s:None)
        r=self.fixture("ag-lot12-completeness-controller",resource=target);o=self.run_bus(r);self.assertTrue(o["ok"],o)
if __name__=="__main__":unittest.main()
