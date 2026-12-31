import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.deep_heritage_discovery import (
    COGNITION_30_FAMILIES,
    CONTRACT_OWNERS,
    FUNCTIONAL_CLASSIFICATIONS,
    LINGUISTIQUE_28_FAMILIES,
    SENS_20_FAMILIES,
    discover_brody_deep_heritage,
)


class Native17DeepHeritageTests(unittest.TestCase):
    def test_78_families_and_missing_sources_not_reconstructed(self) -> None:
        self.assertEqual(len(SENS_20_FAMILIES), 20)
        self.assertEqual(len(COGNITION_30_FAMILIES), 30)
        self.assertEqual(len(LINGUISTIQUE_28_FAMILIES), 28)
        self.assertEqual(len(FUNCTIONAL_CLASSIFICATIONS), 12)
        self.assertEqual(len(CONTRACT_OWNERS), 9)
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            (t / "brody" / "cognition").mkdir(parents=True)
            (t / "brody" / "linguistic").mkdir(parents=True)
            res = discover_brody_deep_heritage(brody_root=t)
            self.assertEqual(res["families_78_count"], 78)
            self.assertFalse(res["families_is_ceiling"])
            self.assertEqual(res["scientific_sources_present_count"], 0)
            self.assertIn("X88_MILLION_METRICS.csv", res["scientific_sources_missing"])
            self.assertFalse(res["cross_coverage_grid"]["topology_reconstructed"])
