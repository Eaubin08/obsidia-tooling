import pathlib
import sys
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.concordance_matrix import (
    A0_A8_GRID,
    SEPARATE_MEASUREMENT_AXES,
    build_concordance_entry,
    build_concordance_matrix,
)


class Native16ConcordanceMatrixTests(unittest.TestCase):
    def test_a0_a8_matrix_and_missing_sources(self) -> None:
        self.assertEqual(len(A0_A8_GRID), 9)
        self.assertEqual(len(SEPARATE_MEASUREMENT_AXES), 6)
        e_ok = build_concordance_entry(
            entry_id="E1",
            source_historique="F10_RF_REGISTRY.json",
            capacite="Cognition 34 arbres",
            organe="brody/cognition",
            moteur="GMS_21D",
            famille="Cognition",
            dimension="cognitive",
            formule_ou_oracle="GMS_21D",
            contrat="KX108_ONLY",
            producteur="COG05",
            consommateur="periphery/gms",
            niveau_a0_a8="A6",
            preuve={"provenance": "F10_RF_REGISTRY.json", "historical": True},
            obligation_restante="CORROBORATE_CURRENT",
            measurements={"presence": "PRESENT", "execution": "EXECUTE_HISTORIQUE", "validation": "A_CORROBORER"},
            historical_only=True,
            constitutive_metrics={"trees": 34, "balances": 11},
        )
        e_miss = build_concordance_entry(
            entry_id="E2",
            source_historique="RF_MASTER_SOURCE_INDEX.jsonl",
            capacite="Master index",
            organe="MISSING",
            moteur="UNKNOWN",
            famille="Sources_Introuvables",
            dimension="patrimoniale",
            formule_ou_oracle="N/A",
            contrat="NO_FABRICATION",
            producteur="RF_MASTER_SOURCE_INDEX.jsonl",
            consommateur="Harness",
            niveau_a0_a8="A0",
            preuve=None,
            obligation_restante="FOURNIR_SOURCE",
            measurements={"presence": "ABSENT"},
        )
        m = build_concordance_matrix(
            matrix_id="M1",
            scope="Brody",
            entries=[e_ok, e_miss],
            inventory_sources={
                "F10_RF_REGISTRY.json": {"present": True},
                "RF_MASTER_SOURCE_INDEX.jsonl": {"present": False},
            },
            constitutive_preservation={"trees_34": True, "balances_11": True},
            connected_tooling=["Heritage", "Graphify", "RTK"],
        )
        self.assertEqual(m["summary"]["total_entries"], 2)
        self.assertEqual(m["summary"]["by_level_A0_A8"]["A6"], 1)
        self.assertEqual(m["summary"]["by_level_A0_A8"]["A0"], 1)
        self.assertEqual(m["missing_sources_explicit"], ["RF_MASTER_SOURCE_INDEX.jsonl"])
        self.assertFalse(m["summary"]["artificial_closure"])
