import json
import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.maturity_qualification import enqueue_qualification
from obsidia_tooling.harness.results_knowledge import (
    FAILURE_CAUSES,
    TRIAGE_BUCKETS,
    analyze_existing_results,
    classify_failure_item,
)


class Native14ResultsKnowledge(unittest.TestCase):
    def test_taxonomy_and_deterministic_classification(self) -> None:
        self.assertEqual(len(FAILURE_CAUSES), 9)
        self.assertEqual(len(TRIAGE_BUCKETS), 5)

        c_rc5 = classify_failure_item({"qual_id": "X1", "scope": "Brody", "state": "TEST_ECHOUE", "existing_proof": {"returncode": 5, "stdout_tail": "no tests ran"}})
        self.assertEqual(c_rc5["cause"], "erreur_chemin_ou_configuration")
        self.assertEqual(c_rc5["triage_bucket"], "analysable_immediatement")

        c_rc2 = classify_failure_item({"qual_id": "X2", "scope": "Education", "state": "TEST_ECHOUE", "existing_proof": {"returncode": 2, "stdout_tail": "Interrupted: 1 error during collection"}})
        self.assertEqual(c_rc2["cause"], "cause_indeterminee")
        self.assertEqual(c_rc2["triage_bucket"], "qualification_a_corroborer")

        c_rc1 = classify_failure_item({"qual_id": "X3", "scope": "Universal_World_Graph", "state": "TEST_ECHOUE", "existing_proof": {"returncode": 1, "stdout_tail": "FAILED tests/test_x.py::test_a"}})
        self.assertEqual(c_rc1["cause"], "defaut_fonctionnel")

    def test_analyze_existing_results_preserves_provenance_and_triage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            qdir = t / "queues"
            qdir.mkdir()
            q_edu = qdir / "Education_queue.json"
            enqueue_qualification(
                q_edu,
                qual_id="EDU-FAIL-1",
                scope="Education",
                command=["python", "-c", "pass"],
                cwd=str(t),
                source_sha256="s1",
            )
            data = json.loads(q_edu.read_text(encoding="utf-8"))
            data["items"]["EDU-FAIL-1"]["state"] = "TEST_ECHOUE"
            data["items"]["EDU-FAIL-1"]["existing_proof"] = {"returncode": 1, "stdout_tail": "FAILED t::x"}
            q_edu.write_text(json.dumps(data), encoding="utf-8")

            enqueue_qualification(
                q_edu,
                qual_id="EDU-PC-FIXE",
                scope="Education",
                command=None,
                cwd=None,
                source_sha256="s2",
                missing_dependencies=["PC_FIXE_EDUCATION_PRINCIPAL"],
            )

            rep = analyze_existing_results(queues_dir=qdir, machine_id="PC_PORTABLE")
            self.assertEqual(rep["llm_calls"], 0)
            self.assertFalse(rep["auto_repair_allowed"])
            self.assertEqual(rep["per_chantier"]["Education"]["total_distinct_qualifications"], 2)
            self.assertEqual(rep["per_chantier"]["Education"]["failed"], 1)
            self.assertEqual(rep["per_chantier"]["Education"]["blocked_or_deferred"], 1)
            self.assertEqual(len(rep["pc_fixe_continuity"]), 1)
