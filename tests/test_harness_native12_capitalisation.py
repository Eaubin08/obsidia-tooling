import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.capitalisation import (
    INITIAL_CHANTIERS,
    prepare_preuves_publication,
    record_capitalisation_checkpoint,
    verify_contract_coherence,
)


class Native12Capitalisation(unittest.TestCase):
    def test_capitalisation_delta_privacy_and_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            reg = t / "cap_registry.json"
            e0 = record_capitalisation_checkpoint(
                reg,
                chantier_id="P1",
                branch="integration/harness-lots01-14",
                commit="37269e9",
                phase="P08",
                objective="Qualification OPERATIONAL-06",
                capabilities_added_or_connected=["daily_governance"],
                engines_and_organs=["harness_operational.py"],
                demonstrated_results=[{"name": "op06", "evidence_level": "QUALIFICATION", "detail": "142/142 PASS"}],
                unmet_objectives=["Freeze effectif"],
                failures_and_limits=["Télémétrie fournisseur UNKNOWN"],
                remaining_obligations=["OBL-LOT26-FREEZE"],
                architectural_changes=["Point d'entrée quotidien daily"],
                metrics={"checks_passed": 142, "llm_calls": 0},
                attested_relations=[{"producer": "daily_governance", "consumer": "harness_operational"}],
                proof_refs=[{"path": "111_MANIFEST_CUMULATIF_OP06_SHA256.json", "sha256": "abc", "evidence_level": "QUALIFICATION"}],
            )
            self.assertEqual(e0["delta_from_previous"]["new_capabilities"], ["daily_governance"])

            # Refus de push vers main via push_guard
            denied = prepare_preuves_publication(entry=e0, public_preuves_root=t / "pub", target_branch="main")
            self.assertFalse(denied["published"])
            self.assertEqual(denied["decision"], "DENY")

            # Publication autorisée sur branche dédiée
            pub = prepare_preuves_publication(entry=e0, public_preuves_root=t / "pub", target_branch="integration/capitalisation-scientifique")
            self.assertTrue(pub["published"])
            self.assertEqual(pub["scope"], "PUBLIC")

            # Élément sensible bloqué du public et routé vers privé
            e_priv = record_capitalisation_checkpoint(
                reg,
                chantier_id="Brody",
                branch="lab",
                commit="abc",
                phase="P03",
                objective="Audit secret_token=xyz1234567890",
                capabilities_added_or_connected=[],
                engines_and_organs=[],
                demonstrated_results=[],
                unmet_objectives=[],
                failures_and_limits=[],
                remaining_obligations=[],
                architectural_changes=[],
                metrics={"status": "UNKNOWN"},
                attested_relations=[],
                proof_refs=[],
                visibility="PUBLIC",
            )
            blocked = prepare_preuves_publication(entry=e_priv, public_preuves_root=t / "pub", private_preuves_root=None)
            self.assertFalse(blocked["published"])
            routed = prepare_preuves_publication(entry=e_priv, public_preuves_root=t / "pub", private_preuves_root=t / "priv")
            self.assertTrue(routed["published"])
            self.assertEqual(routed["scope"], "PRIVATE")
            self.assertEqual(len(INITIAL_CHANTIERS), 5)

    def test_contract_file_exists_and_valid(self) -> None:
        c = REPO / "schemas" / "CONTRAT_CAPITALISATION_V1.json"
        self.assertTrue(c.exists())
        res = verify_contract_coherence(c, c)
        self.assertTrue(res["coherent"])
