import json
import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.exhaustive_brody_queues import (
    BRODY_12_QUEUE_NAMES,
    build_12_exhaustive_brody_queues,
    run_12_exhaustive_queues,
)
from obsidia_tooling.harness.maturity_qualification import enqueue_qualification, run_qualification_queue


class Native18Exhaustive12QueuesTests(unittest.TestCase):
    def test_non_pytest_artifact_verifier_and_mirror_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            art = t / "metrics.csv"
            art.write_text("col1,col2\n1,2\n", encoding="utf-8")
            q = t / "q.json"
            reg = t / "reg.json"
            it = enqueue_qualification(
                q,
                qual_id="MET-1",
                scope="Brody",
                command=None,
                cwd=str(t),
                source_sha256="s1",
                verification_mode="recalculation",
                target_artifact=str(art),
            )
            self.assertEqual(it["state"], "TEST_DISPONIBLE_NON_EXECUTE")
            res = run_qualification_queue(queue_path=q, registry_path=reg)
            self.assertEqual(res["executed"], 1)
            self.assertEqual(res["failed"], 0)
            q_data = json.loads(q.read_text(encoding="utf-8"))
            self.assertEqual(q_data["items"]["MET-1"]["state"], "PREUVE_EXISTANTE_VALIDE")

            # Test isolated_mirror_subdirs: script writes next to __file__, active source untouched
            src_root = t / "repo"
            ver_dir = src_root / "proofs" / "verifiers"
            ver_dir.mkdir(parents=True)
            script = ver_dir / "write_local.py"
            script.write_text(
                "import pathlib; pathlib.Path(__file__).with_name('OUT.txt').write_text('ok', encoding='utf-8')",
                encoding="utf-8",
            )
            q2 = t / "q2.json"
            enqueue_qualification(
                q2,
                qual_id="MIRROR-1",
                scope="Brody",
                command=[sys.executable, "-B", "proofs/verifiers/write_local.py"],
                cwd=str(src_root),
                source_sha256="m1",
                isolated_copy=True,
                isolated_mirror_subdirs=["proofs/verifiers"],
            )
            res2 = run_qualification_queue(queue_path=q2, registry_path=reg)
            self.assertEqual(res2["executed"], 1)
            self.assertEqual(res2["failed"], 0)
            self.assertFalse((ver_dir / "OUT.txt").exists())

    def test_12_exhaustive_queues_structure(self) -> None:
        self.assertEqual(len(BRODY_12_QUEUE_NAMES), 12)
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            brody = t / "brody"
            (brody / "tests").mkdir(parents=True)
            (brody / "tests" / "test_a.py").write_text("def test_one(): pass\ndef test_two(): pass\n", encoding="utf-8")
            dl = t / "dl"
            dl.mkdir()
            hr = t / "hr"
            hr.mkdir()
            (hr / "135_MATRICE_CONCORDANCE_BRODY_CUMULATIVE.json").write_text("{}", encoding="utf-8")
            (hr / "136_CARTOGRAPHIE_PROFONDE_BRODY_78_FAMILLES.json").write_text("{}", encoding="utf-8")
            (hr / "137_CAPITALISATION_SCIENTIFIQUE_PROFONDE_BRODY.json").write_text("{}", encoding="utf-8")
            out_q = t / "queues"
            summary = build_12_exhaustive_brody_queues(
                brody_root=brody,
                downloads_root=dl,
                harness_root=hr,
                out_dir=out_q,
            )
            self.assertEqual(summary["queues_count"], 12)
            self.assertEqual(summary["collectable_scenarios_count"], 2)
            self.assertFalse(summary["denominator_complete"])
            run_res = run_12_exhaustive_queues(queue_dir=out_q, registry_path=t / "reg.json", max_seconds_per_queue=10.0)
            self.assertEqual(run_res["llm_calls"], 0)
            self.assertFalse(run_res["auto_repair_allowed"])
