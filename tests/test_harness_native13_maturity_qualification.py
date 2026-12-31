import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.maturity_qualification import (
    INITIAL_SCOPES,
    MATURITY_DIMENSIONS,
    build_maturity_contract,
    enqueue_qualification,
    evaluate_object_maturity,
    generate_architectural_map_md,
    run_qualification_queue,
    summarize_maturity_profiles,
)


class Native13MaturityQualification(unittest.TestCase):
    def test_contract_dimensions_and_unknown_denominator(self) -> None:
        c = build_maturity_contract()
        self.assertEqual(len(INITIAL_SCOPES), 8)
        self.assertEqual(len(MATURITY_DIMENSIONS), 12)
        self.assertTrue(c["rules"]["never_auto_repair_during_audit_or_qualification"])
        prof = evaluate_object_maturity(
            object_id="obj-1",
            scope="P1",
            engine="harness",
            organ="orchestrator",
            family="governance",
            dimension_levels={"patrimoniale": "QUALIFIE", "operationnelle": "EXPLOITE_REELLEMENT"},
            denominator_known=False,
        )
        self.assertEqual(prof["global_score"], "UNKNOWN_DENOMINATOR")
        summ = summarize_maturity_profiles([prof])
        self.assertEqual(summ["total_objects"], 1)

    def test_queue_executes_reuses_and_continues_when_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            q = t / "queue.json"
            reg = t / "cap.json"
            enqueue_qualification(
                q,
                qual_id="Q-RUN",
                scope="Obsidia_Tooling",
                command=[sys.executable, "-c", "print('QUAL_OK')"],
                cwd=str(t),
                source_sha256="s1",
                priority=90,
            )
            enqueue_qualification(
                q,
                qual_id="Q-BLOCKED-AUTH",
                scope="Brody",
                command=[sys.executable, "-c", "print('NEVER')"],
                cwd=str(t),
                source_sha256="s2",
                priority=100,
                authority_required=True,
                authority_granted=False,
            )
            r1 = run_qualification_queue(queue_path=q, registry_path=reg, public_preuves_root=t / "pub")
            self.assertEqual(r1["executed"], 1)
            self.assertEqual(len(r1["blocked_or_missing"]), 1)
            self.assertFalse(r1["auto_repair_allowed"])
            self.assertEqual(r1["llm_calls"], 0)
            self.assertTrue(r1["publication"]["published"])

            # 2e passe : Q-RUN réutilise la preuve existante valide sans re-exécuter
            r2 = run_qualification_queue(queue_path=q, registry_path=reg)
            self.assertEqual(r2["executed"], 0)
            self.assertEqual(r2["reused"], 1)
            md = generate_architectural_map_md(
                summary={"total_objects": 1, "by_scope": {"P1": 1}, "by_engine": {"h": 1}, "by_organ": {"o": 1}, "by_family": {"f": 1}},
                missing_obligations=r1["blocked_or_missing"],
            )
            self.assertIn("Q-BLOCKED-AUTH", md)

    def test_queue_writes_per_chantier_not_p1_and_supports_isolated_copy(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            src = t / "edu_src"
            src.mkdir()
            (src / "marker.txt").write_text("orig", encoding="utf-8")
            q_edu = t / "Education_queue.json"
            q_uwg = t / "Universal_World_Graph_queue.json"
            reg = t / "cap.json"
            pub = t / "pub"
            enqueue_qualification(
                q_edu,
                qual_id="EDU-ISO-1",
                scope="Education",
                command=[sys.executable, "-c", "import pathlib; pathlib.Path('marker.txt').write_text('mutated'); print('EDU_OK')"],
                cwd=str(src),
                source_sha256="edu1",
                isolated_copy=True,
            )
            enqueue_qualification(
                q_uwg,
                qual_id="UWG-1",
                scope="Universal_World_Graph",
                command=[sys.executable, "-c", "print('UWG_OK')"],
                cwd=str(t),
                source_sha256="uwg1",
            )
            re = run_qualification_queue(queue_path=q_edu, registry_path=reg, public_preuves_root=pub)
            ru = run_qualification_queue(queue_path=q_uwg, registry_path=reg, public_preuves_root=pub)
            self.assertEqual(re["executed"], 1)
            self.assertEqual(ru["executed"], 1)
            self.assertEqual(re["chantiers_updated"], ["Education"])
            self.assertEqual(ru["chantiers_updated"], ["Universal_World_Graph"])
            # Source originale intacte grâce à isolated_copy=True
            self.assertEqual((src / "marker.txt").read_text(encoding="utf-8"), "orig")
            # Le registre ne doit contenir aucun checkpoint Education/UWG sous P1
            reg_data = json.loads(reg.read_text(encoding="utf-8"))
            self.assertEqual(reg_data["chantiers"].get("P1", {}).get("checkpoints", []), [])
            self.assertEqual(len(reg_data["chantiers"]["Education"]["checkpoints"]), 1)
            self.assertEqual(len(reg_data["chantiers"]["Universal_World_Graph"]["checkpoints"]), 1)
            self.assertTrue((pub / "capitalisation" / "Education" / "checkpoints_cumulatifs.json").exists())
            self.assertTrue((pub / "capitalisation" / "Universal_World_Graph" / "checkpoints_cumulatifs.json").exists())
