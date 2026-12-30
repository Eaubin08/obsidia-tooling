"""Portable native fixtures: no real account, no network, no KX108 authority."""
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from obsidia_tooling.harness import (
    auditors, lot10_securite, lot19_cli_anything as cli, lot21_coordination as coord,
    lot24_rust_contract as rust, lot25_monitoring as mon, lot26_global_freeze as freeze,
    storage,
)

class Native07(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.store = self.root / "state.json"

    def test_explicit_secret_audit_redaction(self):
        p = self.root / "fixture.txt"
        token = "ghp_" + "A" * 27
        p.write_text("EXAMPLE " + token, encoding="utf-8")
        self.assertEqual(auditors.run_secret_audit()["files_scanned_count"], 0)
        out = auditors.run_secret_audit([str(p)])
        self.assertEqual(out["incidents_count"], 1)
        self.assertNotIn(token, json.dumps(out))
        self.assertNotIn(token, auditors.redact_text_for_report(token))

    def test_config_probe_off(self):
        with patch.object(auditors, "_run_version") as run:
            out = auditors.run_native_config_audit(home=self.root)
            run.assert_not_called()
        self.assertEqual(out["tools"]["codex"]["version_observed"], "NOT_OBSERVED")
        self.assertFalse(out["configs_modified"])

    def test_guard_unpinned_no_process(self):
        p = self.root / "guard.py"
        p.write_text("raise SystemExit(2)", encoding="utf-8")
        with patch.object(auditors.subprocess, "run") as run:
            self.assertFalse(auditors.run_git_guard_audit()["ok"])
            self.assertFalse(auditors.run_git_guard_audit(p)["ok"])
            run.assert_not_called()

    def test_guard_pinned_lab_process(self):
        p = self.root / "fixture_guard.py"
        p.write_text("import sys\nsys.stdin.read()\nraise SystemExit(2)\n", encoding="utf-8")
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        out = auditors.run_git_guard_audit(p, expected_sha256=digest)
        self.assertEqual(out["cases_count"], 11)
        self.assertEqual(out["blocked_count"], 11)
        self.assertFalse(out["original_modified"])
        self.assertEqual(out["real_push_executed"], "UNVERIFIED")

    def test_lot10_explicit_store_and_native_cli(self):
        from obsidia_tooling.harness import lot10_securite as sec
        def invoke(*args):
            p = subprocess.run([sys.executable, "-B", "-m", sec.__name__, "--store", str(self.store), *args],
                               capture_output=True, text=True, encoding="utf-8")
            return p.returncode, json.loads(p.stdout)
        rc, data = invoke("anti-replay-init")
        self.assertEqual(rc, 0, data)
        rc, data = invoke("registry-verify")
        self.assertEqual(rc, 0, data)
        self.assertTrue(data["ok"])
        self.assertTrue(self.store.is_file())
        rc, data = invoke("qualification-run")
        self.assertNotEqual(rc, 0)
        self.assertEqual(data["error"], "external_qualification_runner_required")

    def test_cli_registry_without_authority(self):
        p = self.root / "registry.json"
        p.write_text(json.dumps({"clis": {"echo": {"category":"lab"}}}),encoding="utf-8")
        out = cli.load_cli_registry(p)
        self.assertFalse(out["sampled"][0]["authority_granted"])
        self.assertFalse(out["sampled"][0]["has_json_output"])
        self.assertEqual(cli.classify_upstream_cli_hub_failures(["x"])["count"], 1)

    def test_cli_no_string_authority(self):
        cmd = [sys.executable, "-c", "print(1)"]
        with patch.object(cli.subprocess, "run") as run:
            for decision in ("DENY", "HOLD", "ALLOW"):
                r = cli.execute_typed_cli(capability_id="lab", command=cmd, authority_decision=decision)
                self.assertFalse(r["executed"])
            run.assert_not_called()

    def test_cli_explicit_lab_executor(self):
        cmd = [sys.executable, "-B", "-c", "print('lab')"]
        def fixture_executor(*, capability_id, command, cwd, timeout_s):
            self.assertEqual(capability_id, "lab")
            self.assertEqual(command, cmd)
            self.assertEqual(cwd, self.root)
            return subprocess.run(command, cwd=cwd, timeout=timeout_s, capture_output=True, text=True)
        r = cli.execute_typed_cli(capability_id="lab", command=cmd, authority_decision="ALLOW",
                                  cwd=self.root, authorized_executor=fixture_executor)
        self.assertTrue(r["executed"])
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["stdout"].strip(), "lab")
        self.assertEqual(r["authority_evidence"], "EXTERNAL_EXECUTOR_RESPONSIBILITY")

    def test_coordination_scope_duplicate_persistence(self):
        coord.register_environment_agent(self.store, agent_id="a", environment="codex", family="A0",
                                         session_id="s",machine_id="m",workspace_scope="w")
        kw = dict(task_id="t",agent_id="a",mission_id="m",context_digest="d")
        self.assertFalse(coord.dispatch_coordinated_task(self.store, workspace_scope="other", **kw)["dispatched"])
        self.assertTrue(coord.dispatch_coordinated_task(self.store,workspace_scope="w",**kw)["dispatched"])
        self.assertFalse(coord.dispatch_coordinated_task(self.store,workspace_scope="w",**kw)["dispatched"])
        self.assertEqual(len(coord.resume_coordinated_tasks(self.store)),1)
        coord.complete_and_handoff_task(self.store,task_id="t",output_artifact={"ok":True})
        self.assertEqual(coord.resume_coordinated_tasks(self.store),[])
        self.assertFalse(coord.dispatch_coordinated_task(self.store,workspace_scope="w",**kw)["dispatched"])

    def test_rust_read_only_projection(self):
        state={"missions":[{"id":"M"}]}
        r=rust.build_rust_ui_snapshot(state)
        self.assertTrue(r["read_only"])
        self.assertTrue(all(k in r for k in rust.REQUIRED_SECTIONS))
        self.assertEqual(r["contract_sha256"],storage.canonical_hash({k:r[k] for k in rust.REQUIRED_SECTIONS}))
        self.assertEqual(state,{"missions":[{"id":"M"}]})

    def test_monitoring_states_and_no_notification_send(self):
        self.assertEqual(mon.evaluate_mission_health(self.store,mission_id="x")["health"],"UNKNOWN")
        mon.record_heartbeat(self.store,mission_id="m",state="RUNNING",progress_pct=10,pid_alive=True)
        self.assertEqual(mon.evaluate_mission_health(self.store,mission_id="m",now_epoch=time.time()+100)["health"],"STALE_SIGNAL_UNCONFIRMED")
        mon.record_heartbeat(self.store,mission_id="m",state="STOPPED",progress_pct=10,pid_alive=False)
        self.assertEqual(mon.evaluate_mission_health(self.store,mission_id="m")["health"],"CONFIRMED_STOPPED")
        self.assertGreater(mon.observe_disk_usage(self.root)["total_bytes"],0)
        self.assertEqual(mon.build_github_notification_payload(mission_id="m",status="PASS",summary="lab",workflow="ci.yml")["workflow"],"ci.yml")

    def test_freeze_requires_complete_and_never_grants_authority(self):
        kwargs=dict(runtime_root=self.root, residual_limitations=[], tooling_remote_sha="lab")
        complete={"checks":1,"passed":1,"fail":0}
        for a,b,verdict in ((complete,complete,"LOT26_READY_FOR_FOUNDER_FREEZE_DECISION"),
            ({"checks":2,"passed":1,"fail":0},complete,"LOT26_CORRECTIONS_REQUIRED"),
            (complete,{"checks":1,"passed":1,"fail":0,"skip":1},"LOT26_CORRECTIONS_REQUIRED")):
            d=freeze.build_freeze_decision_dossier(lot01_to_15_checks=a,lot16_to_25_checks=b,**kwargs)
            self.assertEqual(d["author_qualification_verdict"],verdict)
            self.assertEqual(d["effective_freeze_status"],"PENDING_FOUNDER_AUTHORITY")
            self.assertEqual(d["governance"]["RELEASE"],"HOLD")

if __name__ == "__main__":
    unittest.main()
