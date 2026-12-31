import pathlib
import sys
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.daily_governance import compute_daily_execution_plan


class Native11DailyGovernance(unittest.TestCase):
    def test_daily_governance_deterministic_and_llm_escalation(self) -> None:
        p02 = compute_daily_execution_plan(chantier_id="CH-1", current_phase="P02")
        self.assertTrue(p02["admitted"])
        self.assertFalse(p02["llm_needed"])
        self.assertIn("PREMATURE_REPAIR_BLOCKED_DEFER_ANOMALIES", p02["constraints"])
        self.assertIn("CLOUD_LLM_DENIED_ON_UNKNOWN_TELEMETRY", p02["constraints"])

        exc = compute_daily_execution_plan(chantier_id="CH-1", current_phase="P07", has_unresolved_exception=True)
        self.assertTrue(exc["llm_needed"])
        self.assertEqual(exc["llm_reason"], "unresolved_exception_beyond_deterministic_A0")
