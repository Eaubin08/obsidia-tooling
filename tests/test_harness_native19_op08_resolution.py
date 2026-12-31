import json
import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.maturity_qualification import enqueue_qualification
from obsidia_tooling.harness.operational08_resolution import (
    build_patrimonial_recovery_queue,
    deduplicate_anomalies,
    normalize_portable_path,
    reactivate_resolved_qualifications,
    triage_functional_defects,
)


class Native19Op08ResolutionTests(unittest.TestCase):
    def test_dedup_normalize_recovery_and_reactivation(self) -> None:
        self.assertIn("Desktop/BRODY", normalize_portable_path(r"C:\Users\User\Desktop\BRODY", home_dir=pathlib.Path(r"C:\Users\Aubin")))

        dedup = deduplicate_anomalies(
            machine_triages={
                "PC_PORTABLE": {"triage_queues": {"analysable_immediatement": [{"qual_id": "Q1", "scope": "Brody", "cause": "defaut_fonctionnel", "state": "TEST_ECHOUE"}]}},
                "PC_FIXE": {"triage_queues": {"analysable_immediatement": [{"qual_id": "Q1", "scope": "Brody", "cause": "defaut_fonctionnel", "state": "TEST_ECHOUE"}]}},
            }
        )
        self.assertEqual(dedup["total_raw_anomalies"], 2)
        self.assertEqual(dedup["distinct_canonical_groups"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            rec = build_patrimonial_recovery_queue(
                missing_sources=["SOURCE_INTROUVABLE:RF_MASTER_SOURCE_INDEX.jsonl"],
                search_roots=[t],
                out_queue_path=t / "rec.json",
            )
            self.assertEqual(rec["still_missing"], 1)

            defects = triage_functional_defects(
                triage_doc={
                    "triage_queues": {
                        "a": [{"qual_id": "D1", "scope": "Brody", "cause": "defaut_fonctionnel", "stdout_tail": "AssertionError"}],
                        "b": [{"qual_id": "I1", "scope": "Brody", "cause": "cause_indeterminee"}],
                        "c": [{"qual_id": "B1", "scope": "Brody", "cause": "interruption_ou_budget"}],
                    }
                },
                out_path=t / "defects.json",
            )
            self.assertEqual(defects["functional_defects_count"], 1)
            self.assertEqual(defects["indeterminate_preserved_count"], 1)
            self.assertEqual(defects["budget_interruptions_excluded_count"], 1)
            self.assertFalse(defects["auto_repair_metier"])

            qp = t / "Brody_queue.json"
            enqueue_qualification(
                qp,
                qual_id="Q-PIL",
                scope="Brody",
                command=["python", "-m", "pytest", "test_x.py"],
                cwd=str(t),
                source_sha256="s1",
                missing_dependencies=["python_pkg:PIL"],
            )
            react = reactivate_resolved_qualifications(queue_path=qp, available_modules={"PIL"}, target_python="py311.exe")
            self.assertEqual(react["reactivated"], 1)
            q_data = json.loads(qp.read_text(encoding="utf-8-sig"))
            self.assertEqual(q_data["items"]["Q-PIL"]["state"], "TEST_DISPONIBLE_NON_EXECUTE")
            self.assertEqual(q_data["items"]["Q-PIL"]["command"][0], "py311.exe")
