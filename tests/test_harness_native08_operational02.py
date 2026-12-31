import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.campaign_ledger import run_timed_campaign
from obsidia_tooling.harness.cli_probe import classify_failure, probe_cli
from obsidia_tooling.harness.consumption_probe import ConsumptionProbe
from obsidia_tooling.harness.push_guard import ZERO_SHA, evaluate_ref_update, run_lab_guard_qualification


class Native08Operational02(unittest.TestCase):
    def test_autonomous_generic_primitives(self) -> None:
        self.assertEqual(
            evaluate_ref_update(local_ref="r", local_sha="a" * 40, remote_ref="refs/heads/main", remote_sha=ZERO_SHA, fast_forward=None)["decision"],
            "DENY",
        )
        self.assertEqual(classify_failure("Could not determine home directory", ""), "ENV_HOME_RESOLUTION")
        self.assertFalse(probe_cli(["definitely-not-a-cli-xyz"])["detected"])
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp)
            st = run_timed_campaign(
                camp_dir=p / "c",
                duration_seconds=0.2,
                tick_seconds=0.05,
                max_disk_bytes=1_000_000,
                missions=[("m1", lambda ctx: {"ok": True})],
                progress=None,
            )
            self.assertEqual(st["status"], "COMPLETED")
            self.assertGreaterEqual(st["passed"], 1)
            g = run_lab_guard_qualification(p / "g")
            self.assertTrue(g["ok"])

        pr = ConsumptionProbe([REPO / "obsidia_tooling"])
        pr.start()
        try:
            _ = evaluate_ref_update(local_ref="r", local_sha="a" * 40, remote_ref="refs/heads/dev", remote_sha=ZERO_SHA, fast_forward=True)
        finally:
            pr.stop()
        self.assertGreaterEqual(sum(pr.report()["module_call_counts"].values()), 1)
