import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.business_runner import check_fractal_phase_admission, run_generic_isolated_audit


class Native10Op05Completeness(unittest.TestCase):
    def test_generic_isolated_audit_and_phase_gates(self) -> None:
        self.assertFalse(check_fractal_phase_admission(phase="P02", operation_nature="REPARATION")["admitted"])
        self.assertTrue(check_fractal_phase_admission(phase="P07", operation_nature="REPARATION")["admitted"])
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            src = t / "src"
            src.mkdir()
            (src / "mod.py").write_text("X = 1\n", encoding="utf-8")
            rep = run_generic_isolated_audit(source_dir=src, lab_dir=t / "lab")
            self.assertTrue(rep["source_untouched"])
            self.assertTrue(rep["faithful_copy"])
            self.assertTrue(rep["p02_repair_blocked_and_deferred"])
            self.assertTrue(rep["p07_repair_allowed"])
            self.assertEqual(rep["llm_calls"], 0)
