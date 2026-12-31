import json
import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.maturity_qualification import enqueue_qualification, run_qualification_queue
from obsidia_tooling.harness.pc_fixe_adapter import (
    COMMON_LOGICAL_SCOPES,
    classify_test_scopes,
    compute_qualification_uid,
    inspect_common_source,
    inspect_gps_scope,
)


class Native15PcFixeAdapterTests(unittest.TestCase):
    def test_shared_qualification_uid_reuses_proof_across_chantiers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            q_brody = t / "Brody_queue.json"
            q_wp = t / "World_Physique_queue.json"
            reg = t / "cap.json"
            idx = t / "shared_proofs_index.json"
            uid = compute_qualification_uid(
                source_id="common_ref",
                source_commit="b0671e8a",
                scenario="tests/test_shared.py",
                source_sha256="abc123",
                deps_hash="pytest",
                exec_context_hash="ctx1",
            )
            enqueue_qualification(
                q_brody,
                qual_id="BRODY-SHARED-001",
                qual_uid=uid,
                scope="Brody",
                command=[sys.executable, "-c", "print('SHARED_OK')"],
                cwd=str(t),
                source_sha256="abc123",
                deps_hash="pytest",
                origin_machine="PC_FIXE",
                qualification_machine="PC_FIXE",
            )
            enqueue_qualification(
                q_wp,
                qual_id="WP-SHARED-001",
                qual_uid=uid,
                scope="World_Physique",
                command=[sys.executable, "-c", "print('SHOULD_NOT_RUN')"],
                cwd=str(t),
                source_sha256="abc123",
                deps_hash="pytest",
                origin_machine="PC_FIXE",
                qualification_machine="PC_FIXE",
            )
            r1 = run_qualification_queue(queue_path=q_brody, registry_path=reg, shared_proofs_index_path=idx)
            self.assertEqual(r1["executed"], 1)
            r2 = run_qualification_queue(queue_path=q_wp, registry_path=reg, shared_proofs_index_path=idx)
            self.assertEqual(r2["executed"], 0)
            self.assertEqual(r2["reused"], 1)
            wp_data = json.loads(q_wp.read_text(encoding="utf-8"))
            self.assertEqual(wp_data["items"]["WP-SHARED-001"]["existing_proof"]["shared_proof_ref"], uid)

    def test_preserve_existing_does_not_overwrite_proof(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            q = t / "q.json"
            reg = t / "cap.json"
            enqueue_qualification(
                q,
                qual_id="Q1",
                scope="Education",
                command=[sys.executable, "-c", "print('OK')"],
                cwd=str(t),
                source_sha256="s1",
            )
            run_qualification_queue(queue_path=q, registry_path=reg)
            enqueue_qualification(
                q,
                qual_id="Q1",
                scope="Education",
                command=[sys.executable, "-c", "print('OK')"],
                cwd=str(t),
                source_sha256="s1",
                preserve_existing=True,
            )
            data = json.loads(q.read_text(encoding="utf-8"))
            self.assertEqual(data["items"]["Q1"]["state"], "PREUVE_EXISTANTE_VALIDE")

    def test_inspect_common_source_and_gps_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            src = t / "common"
            (src / "tests").mkdir(parents=True)
            (src / "tests" / "test_brody_bridge.py").write_text("import json\n", encoding="utf-8")
            (src / "tests" / "test_sealed_exam.py").write_text("import json\n", encoding="utf-8")
            (src / "WP100_EVIDENCE").mkdir()
            (src / "WP100_EVIDENCE_SEALED").mkdir()
            inv = inspect_common_source(src)
            self.assertEqual(inv["logical_scopes"], list(COMMON_LOGICAL_SCOPES))
            self.assertEqual(inv["counts"]["real_tests"], 1)
            self.assertEqual(inv["counts"]["sealed_exams"], 2)
            self.assertEqual(classify_test_scopes("test_brody_bridge.py"), ["Brody"])

            gps = t / "gps"
            (gps / "tests").mkdir(parents=True)
            (gps / "tests" / "test_gps.py").write_text("import json\n", encoding="utf-8")
            (gps / "evidence-pipeline" / "public_domain_bridge").mkdir(parents=True)
            (gps / "evidence-pipeline" / "public_domain_bridge" / "gps_x108_gate.py").write_text("", encoding="utf-8")
            (gps / "evidence-pipeline" / "public_domain_bridge" / "gps_public_claim_guard_v0.py").write_text("", encoding="utf-8")
            (gps / "schemas").mkdir()
            (gps / "schemas" / "gps_physical_observation.schema.json").write_text("{}", encoding="utf-8")
            ginv = inspect_gps_scope(gps)
            self.assertTrue(ginv["connections_confirmed"])
            self.assertFalse(ginv["campaigns_executed"])
