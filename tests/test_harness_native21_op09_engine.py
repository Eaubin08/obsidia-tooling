import json
import pathlib
import sys
import tempfile
import unittest
import zipfile

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.operational09_engine import (
    classify_discovery_source_scope,
    exploit_discovery_sources,
    process_merge_individual_rows,
)


class Native21Op09EngineTests(unittest.TestCase):
    def test_scope_classification_and_source_exploitation_resume(self) -> None:
        self.assertEqual(classify_discovery_source_scope(r"C:\Users\Aubin\Desktop\BRODY_R2M_PRIVATE_LABELS"), "Private_Local_Only")
        self.assertEqual(classify_discovery_source_scope(r"C:\Users\Aubin\Desktop\obsidia-gps-c41"), "GPS_Defense_Aviation")
        self.assertEqual(classify_discovery_source_scope(r"C:\Users\Aubin\Desktop\BRODY_X138_R50_PORTABLE"), "Brody")

        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            s1 = t / "brody_s1"
            s2 = t / "brody_s2"
            (s1 / "tests").mkdir(parents=True)
            (s1 / "tests" / "test_one.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
            (s2 / "tests").mkdir(parents=True)
            (s2 / "tests" / "test_two.py").write_text("def test_ok2(): assert True\n", encoding="utf-8")

            disc = t / "133.json"
            disc.write_text(json.dumps({"sources": [{"path": str(s1)}, {"path": str(s2)}, {"path": str(t / "missing_src")}]}), encoding="utf-8")
            led = t / "ledger.json"
            oq = t / "oq.json"

            r1 = exploit_discovery_sources(
                discovery_path=disc,
                ledger_path=led,
                out_queue_path=oq,
                default_python=sys.executable,
                vision_python=sys.executable,
                batch_size=1,
            )
            self.assertEqual(r1["processed_in_this_run"], 1)
            self.assertEqual(r1["remaining_sources"], 2)
            self.assertEqual(r1["new_tests_fed_to_queue"], 1)

            r2 = exploit_discovery_sources(
                discovery_path=disc,
                ledger_path=led,
                out_queue_path=oq,
                default_python=sys.executable,
                vision_python=sys.executable,
                batch_size=5,
            )
            self.assertEqual(r2["processed_in_this_run"], 2)
            self.assertEqual(r2["remaining_sources"], 0)

    def test_merge_individual_rows_resume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            dl = t / "dl"
            dl.mkdir()
            with zipfile.ZipFile(dl / "MERGE01_FUNCTIONAL_QUEUE.zip", "w") as zf:
                zf.writestr(
                    "QUEUE.jsonl",
                    "\n".join([
                        json.dumps({"path": "brody/a.py", "sha256": "111", "status": "NO_PATH_MATCH", "body_available": True}),
                        json.dumps({"path": "brody/b.py", "sha256": "222", "status": "PATH_VARIANT", "body_available": False}),
                    ]) + "\n",
                )
            rt = t / "rt"
            (rt / "brody").mkdir(parents=True)
            (rt / "brody" / "a.py").write_text("", encoding="utf-8")

            st = t / "state.json"
            lj = t / "ledger.jsonl"
            m1 = process_merge_individual_rows(downloads_root=dl, runtime_root=rt, state_path=st, ledger_jsonl_path=lj, batch_size=1)
            self.assertEqual(m1["processed_in_this_run"], 1)
            self.assertEqual(m1["merge01_offset"], 1)
            m2 = process_merge_individual_rows(downloads_root=dl, runtime_root=rt, state_path=st, ledger_jsonl_path=lj, batch_size=5)
            self.assertEqual(m2["processed_in_this_run"], 1)
            self.assertEqual(m2["processed_total"], 2)
