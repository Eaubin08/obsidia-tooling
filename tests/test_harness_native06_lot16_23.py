import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.lot16_superpowers import verify_completion_evidence, verify_tdd_cycle
from obsidia_tooling.harness.lot17_ponytail import evaluate_yagni_complexity, verify_behavior_preserved
from obsidia_tooling.harness.lot18_floorplan import build_architecture_floorplan
from obsidia_tooling.harness.lot20_tools_audit import evaluate_tool_justification
from obsidia_tooling.harness.lot22_quota_router import select_execution_tier
from obsidia_tooling.harness.lot23_machine_sync import build_safe_sync_manifest, declare_machine_profile


class Native06Lot16To23(unittest.TestCase):
    def test_autonomous_lot16_to_23_capabilities(self) -> None:
        self.assertTrue(
            verify_tdd_cycle(
                red_exit_code=1,
                green_exit_code=0,
                red_command="pytest",
                green_command="pytest",
                red_observed_output="FAILED 1",
                green_observed_output="1 passed",
            )["passed"]
        )
        self.assertFalse(verify_tdd_cycle(red_exit_code=1, green_exit_code=0, red_command="pytest", green_command="pytest")["passed"])
        self.assertTrue(verify_completion_evidence(command="pytest", exit_code=0, passed_count=1, failed_count=0)["passed"])
        self.assertFalse(evaluate_yagni_complexity("def oracle_a():\n    return 1\n")["simplification_safe"])
        self.assertTrue(evaluate_yagni_complexity("def oracle_a():\n    return 1\n", behavior_preserved=True)["simplification_safe"])
        self.assertTrue(verify_behavior_preserved(before_outputs=[1], after_outputs=[1])["preserved"])
        self.assertEqual(evaluate_tool_justification({"name": "x", "demonstrated_gap": False, "license_spdx": "MIT"})["decision"], "REJECT_OR_DEFER")
        self.assertEqual(select_execution_tier(deterministic_available=False, native_specialized_available=False, local_model_available=False, remaining_quota_pct=None)["decision"], "HOLD_UNKNOWN_TELEMETRY")
        self.assertEqual(select_execution_tier(deterministic_available=False, native_specialized_available=False, local_model_available=False, remaining_quota_pct=7.0)["decision"], "HOLD_RESERVE_8PCT")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "moteur").mkdir()
            (root / "moteur" / "a.py").write_text("x = 1\n", encoding="utf-8")
            (root / "cfg.json").write_text("{}", encoding="utf-8")
            self.assertEqual(build_architecture_floorplan(root)["component_count"], 1)
            self.assertEqual(len(declare_machine_profile(runtime_root=root)["machine_id"]), 16)
            self.assertIn("cfg.json", build_safe_sync_manifest(root)["entries"])
