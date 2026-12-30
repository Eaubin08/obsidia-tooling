import tempfile, unittest, pathlib, hashlib, subprocess, shutil, json
from obsidia_tooling import harness as h
from obsidia_tooling.harness import storage, policy_engine, lot12_scheduler as sched, lot12_obligations as obl, campaign_sealing as seal, lot11_resources as res, scope_resolver as scope
from obsidia_tooling.harness.context import context_core as ctx
from obsidia_tooling.harness.agents import contracts as ag
class Native(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.p=pathlib.Path(self.tmp.name)
    def test_reference(self):
        self.assertTrue(h.referentiel.socle()[0]); self.assertTrue(h.referentiel.erreurs({"type":"integer"},"bad"))
    def test_git_patrimony(self):
        self.assertIsNotNone(h.git.classify("test_example.py"))
        f=self.p/"a.txt"; f.write_bytes(b"abc"); r=h.patrimony.Registry(self.p/"registry.json"); r.register(f); r.save()
        self.assertEqual(len(h.patrimony.Registry(self.p/"registry.json").data["objects"]),1)
        if shutil.which("git"):
            subprocess.run(["git","init","-q",str(self.p)],check=True)
            self.assertTrue(h.git.inventory(self.p,query_remote=False)["complete"])
    def test_project_persistence_routing(self):
        p=self.p/"project.json"; s=h.projects.Store(p)
        s.mutate("create","lab",lambda d:h.projects.chantier_create(d,"CH-01","Lab","Test"))
        self.assertIn("CH-01",s.read()["chantiers"])
        f=self.p/"instruction.txt"; f.write_text("Preserve sources.",encoding="utf-8")
        ps=h.persistence.Store(self.p/"persistence.json",p)
        i=h.persistence.instruction_register(ps,"CH-01","PRINCIPALE",str(f),"lab","local")
        self.assertEqual(h.persistence.instruction_register(ps,"CH-01","PRINCIPALE",str(f),"lab","local")["id"],i["id"])
        self.assertIn("CH-01",ps.registry()["chantiers"])
        self.assertEqual(h.persistence.instruction_text(ps,i),"Preserve sources.")
        rt=h.routing.Store(self.p/"routing.json",p,persistance=ps.path)
        self.assertEqual(rt.read()["schema"],h.routing.SCHEMA)
        h.routing.provider_register(rt,"local","Local","none","DECLARED")
        self.assertIn("local",rt.read()["providers"])
        self.assertEqual(h.telemetry.freshness(h.telemetry.observation("local","quota","UNKNOWN","lab",None,"unknown"),{})["freshness"],"UNKNOWN")
    def test_storage_policy(self):
        p=self.p/"store.json"; storage.mutate_store(p,lambda s:s.update({"x":1}))
        self.assertEqual(storage.load_store(p)["x"],1)
        self.assertGreater(len(policy_engine.load_permission_matrix()),10)
        self.assertNotEqual(storage.sha256_bytes(b"\x80"),storage.sha256_bytes(b"\x81"))
    def test_scheduler(self):
        self.assertTrue(sched.check_operation_admission(global_phase="P02",local_phase="P02",operation_nature="REUNIFICATION")["admitted"])
        self.assertFalse(sched.check_operation_admission(global_phase="P02",local_phase="P02",operation_nature="REPARATION")["admitted"])
        self.assertFalse(sched.check_operation_admission(global_phase="P02",local_phase="P09",operation_nature="EDUCATION")["admitted"])
    def test_obligations(self):
        p=self.p/"ob.json"; obl.register_obligation(p,obligation_id="OB-01",object_kind="engine",roles=["source"])
        self.assertFalse(obl.evaluate_closure_completeness(storage.load_store(p))["closure_allowed"])
        self.assertEqual(len(obl.SCIENTIFIC_CATEGORIES_92),92)
    def test_resources(self):
        p=self.p/"store.json"; kw=dict(chantier_id="CH-01",mission_id="M1",agent_id="A1")
        a=res.reserve_resources(p,**kw); self.assertTrue(a["ok"]); self.assertFalse(res.reserve_resources(p,**kw)["ok"])
        self.assertTrue(res.release_resources(p,reservation_id="RES-M1")["ok"])
    def test_seal(self):
        p=self.p/"campaign"; r=seal.seal_campaign_directory(p,campaign_id="LAB",final_state="PASS",summary_payload={"checks":1,"passed":1},checkpoint_payload={"state":"PASS"})
        self.assertTrue(r["sealed"]); (p/"checkpoint.json").write_text("{}",encoding="utf-8")
        self.assertFalse(seal.verify_campaign_manifest(p)["ok"])
    def test_context(self):
        p=self.p/"context.json"
        ctx.register_unit(p,unit_type="INSTRUCTION",source="lab",chantier="CH-01",mission="M1",content="Preserve sources",mandatory=True)
        b=ctx.build_bundle(p,chantier="CH-01",mission="M1",task="test",target_model="local",budget_bytes=20000)
        self.assertTrue(ctx.verify_bundle(b)["valid"])
        b["chantier"]="C2"; self.assertFalse(ctx.verify_bundle(b)["valid"])
    def test_agent_contract(self):
        self.assertFalse(ag.validate_agent_definition({})[0])
    def test_raw_io(self):
        from obsidia_tooling.harness import lot14_io_optimizer as io
        s="ERROR proof\nreceipt 42"; a=io.optimize_io(raw_text=s,returncode=2,mode="A")
        self.assertEqual(a["output_text"],s); self.assertEqual(a["returncode"],2)
    def test_permit(self):
        from obsidia_tooling.harness import execution_permit as e
        kw=dict(store_path=str(self.p/"store"),mission_id="M",worker_id="W")
        self.assertFalse(e.consume_execution_permit(None,**kw)[0])
        permit=e._issue_execution_permit(**kw)
        self.assertTrue(e.consume_execution_permit(permit,**kw)[0])
        self.assertFalse(e.consume_execution_permit(permit,**kw)[0])
    def test_crypto_optional(self):
        try: from obsidia_tooling.harness import crypto_trust as c
        except ModuleNotFoundError as e:
            if e.name=="cryptography": self.skipTest("optional cryptography absent")
            raise
        priv,pub=c.generate_ephemeral_ed25519_keypair(); payload={"x":1}; tag=c.sign_ed25519_lab(priv,payload)
        self.assertEqual(c.verify_ed25519_lab(pub,payload,tag)["authenticity_state"],"AUTHENTICITY_VERIFIED")
        self.assertEqual(c.verify_ed25519_lab(pub,{"x":2},tag)["authenticity_state"],"AUTHENTICITY_UNVERIFIED")
if __name__=="__main__": unittest.main()
