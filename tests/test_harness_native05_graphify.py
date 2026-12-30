import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.lot15_graphify import build_patrimonial_graph, compute_graph_metrics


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

    def test_build_patrimonial_graph_autonomous(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "moteur").mkdir()
            (root / "moteur" / "alpha.py").write_text("def run():\n    return 1\n", encoding="utf-8")
            (root / "pack").mkdir()
            (root / "pack" / "beta.py").write_text("from moteur.alpha import run\n", encoding="utf-8")
            g = build_patrimonial_graph(
                root=root,
                source_rel="pack",
                runtime_roots=("moteur",),
                attested_edges=[{"source": "mod:pack/beta.py", "target": "mod:moteur/alpha.py", "relation": "CALLS"}],
            )
            self.assertEqual(g["schema"], "lot15/patrimonial-graph/1")
            self.assertEqual(g["llm_calls"], 0)
            self.assertGreaterEqual(g["node_count"], 2)
            self.assertEqual(g["metrics"]["attested_edges_count"], 1)
            self.assertEqual(len(g["graph_signature_sha256"]), 64)
