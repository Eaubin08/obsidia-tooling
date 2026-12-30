import pathlib
import sys
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.lot15_graphify import compute_graph_metrics


class Native05Graphify(unittest.TestCase):
    def test_metrics_and_cycle(self) -> None:
        m = compute_graph_metrics(
            {"A": {"node_id": "A"}, "B": {"node_id": "B"}},
            [
                {"source": "A", "target": "B", "attestation_status": "ATTESTED_FUNCTIONAL"},
                {"source": "B", "target": "A", "attestation_status": "CANDIDATE_NOT_ATTESTED"},
            ],
        )
        self.assertTrue(m["has_directed_cycle"])
        self.assertEqual(m["attested_edges_count"], 1)
        self.assertEqual(m["candidate_edges_count"], 1)
