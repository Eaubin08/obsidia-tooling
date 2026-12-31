import json
import pathlib
import sys
import tempfile
import time
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.maturity_qualification import enqueue_qualification
from obsidia_tooling.harness.operational09_engine import run_grouped_pytest_batch
from obsidia_tooling.harness.p1_mutualized_primitives import (
    P1_CAPABILITY_CORRESPONDENCE,
    build_consumption_chain_record,
    classify_and_attach_inventory,
    ingest_convergence_summaries,
    observe_local_sessions_and_runs,
    record_workstation_binding,
)


class Native22P1MutualizedTests(unittest.TestCase):
    def test_p1_primitives_and_grouped_batch(self) -> None:
        self.assertGreaterEqual(len(P1_CAPABILITY_CORRESPONDENCE), 6)
        inv = classify_and_attach_inventory(r"C:\Users\Aubin\Desktop\BRODY_X138_R50_PORTABLE", machine_id="PC_FIXE")
        self.assertEqual(inv["chantier"], "Brody")

        chain = build_consumption_chain_record(
            historical_source="F10",
            capability="GMS_21D",
            producer="brody/cognition",
            consumer="periphery/gms",
            dependency="stdlib",
            qualification_id="Q1",
            proof_state="PREUVE_EXISTANTE_VALIDE",
        )
        self.assertTrue(chain["effectively_consumed"])

        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            b = record_workstation_binding(
                bindings_path=t / "bindings.json",
                binding_id="B1",
                chantier="Brody",
                machine="PC_FIXE",
                environment="py311",
                source_path=str(t),
            )
            self.assertFalse(b["authorization_to_execute"])

            obs = observe_local_sessions_and_runs(logs_dir=t)
            self.assertFalse(obs["secrets_read"])

            conv = ingest_convergence_summaries(p1_sync_dir=t / "missing_p1")
            self.assertFalse(conv["p1_sync_present"])
            self.assertIn("static_indexing_only", conv["limitations_preserved"])

            # Test grouped pytest batch
            (t / "tests").mkdir()
            (t / "tests" / "test_g1.py").write_text("def test_a(): assert True\n", encoding="utf-8")
            (t / "tests" / "test_g2.py").write_text("def test_b(): assert True\n", encoding="utf-8")
            qp = t / "q.json"
            enqueue_qualification(qp, qual_id="G1", scope="Brody", command=[sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/test_g1.py"], cwd=str(t), source_sha256="s1")
            enqueue_qualification(qp, qual_id="G2", scope="Brody", command=[sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/test_g2.py"], cwd=str(t), source_sha256="s2")
            res = run_grouped_pytest_batch(queue_path=qp, journal_jsonl_path=t / "j.jsonl", max_seconds=20.0, batch_size=5)
            self.assertEqual(res["executed"], 2)
            self.assertEqual(res["passed"], 2)
            self.assertEqual(res["process_spawns"], 1)
            self.assertEqual(res["process_spawns_saved"], 1)
