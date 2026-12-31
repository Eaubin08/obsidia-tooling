import json
import pathlib
import sys
import tempfile
import unittest
import zipfile

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.brody_integral_corpus import (
    build_merge_concordance_units,
    build_scenarios_collectable_queue,
    extract_ast_scenarios,
)
from obsidia_tooling.harness.maturity_qualification import enqueue_qualification
from obsidia_tooling.harness.operational08_resolution import reactivate_resolved_qualifications


class Native20IntegralCorpusTests(unittest.TestCase):
    def test_ast_scenario_extraction_and_merge_units(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            src = t / "brody"
            (src / "tests").mkdir(parents=True)
            tf = src / "tests" / "test_sample.py"
            tf.write_text(
                "def test_one():\n    assert True\nclass TestGroup:\n    def test_two(self):\n        assert True\n",
                encoding="utf-8",
            )
            scens = extract_ast_scenarios(tf, src)
            self.assertEqual([s["nodeid"] for s in scens], ["tests/test_sample.py::test_one", "tests/test_sample.py::TestGroup::test_two"])

            sq = t / "scen_q.json"
            s_res = build_scenarios_collectable_queue(
                sources=[("BRODY_TEST", src, "abc123")],
                out_queue_path=sq,
                default_python=sys.executable,
                vision_python=sys.executable,
            )
            self.assertEqual(s_res["collectable_scenarios"], 2)
            self.assertEqual(s_res["executable_scenarios"], 2)

            dl = t / "dl"
            dl.mkdir()
            with zipfile.ZipFile(dl / "MERGE01_FUNCTIONAL_QUEUE.zip", "w") as zf:
                zf.writestr("QUEUE.jsonl", json.dumps({"path": "a.py", "status": "NO_PATH_MATCH"}) + "\n")
            with zipfile.ZipFile(dl / "MERGE02_PROVENANCE_TRIAGE.zip", "w") as zf:
                zf.writestr("PROVENANCE_QUEUE.jsonl", json.dumps({"path": "a.py", "triage": "BODY_NOT_EXPORTED"}) + "\n")

            mq = t / "merge_q.json"
            m_res = build_merge_concordance_units(downloads_root=dl, out_queue_path=mq)
            self.assertEqual(m_res["merge01_rows"], 1)
            self.assertEqual(m_res["merge02_rows"], 1)
            self.assertEqual(m_res["concordance_units_created"], 2)

    def test_op08_requalify_four_stages_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            qp = t / "q.json"
            enqueue_qualification(
                qp,
                qual_id="Q1",
                scope="Brody",
                command=["py", "-m", "pytest", "t.py"],
                cwd=str(t),
                source_sha256="s1",
                missing_dependencies=["python_pkg:PIL"],
            )
            r1 = reactivate_resolved_qualifications(queue_path=qp, available_modules={"PIL"}, target_python="py311.exe")
            self.assertEqual(r1["reactivated"], 1)
            self.assertEqual(r1["pending_execution"], 1)
            r2 = reactivate_resolved_qualifications(queue_path=qp, available_modules={"PIL"}, target_python="py311.exe")
            self.assertEqual(r2["reactivated"], 0)
            self.assertEqual(r2["pending_execution"], 1)
