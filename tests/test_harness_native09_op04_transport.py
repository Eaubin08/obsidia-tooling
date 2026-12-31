import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from obsidia_tooling.harness.portable_transport import export_portable_bundle, restore_bundle_incremental


class Native09Op04Transport(unittest.TestCase):
    def test_bundle_export_interrupt_resume_and_divergence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = pathlib.Path(tmp)
            src = t / "src"
            (src / "moteur").mkdir(parents=True)
            (src / "moteur" / "a.py").write_text("A = 1\n", encoding="utf-8")
            (src / "moteur" / "b.py").write_text("B = 2\n", encoding="utf-8")
            (src / "moteur" / "secret_token.py").write_text("TOK = 'x'\n", encoding="utf-8")

            bundle = t / "bundle"
            exp = export_portable_bundle(source_root=src, bundle_dir=bundle, include_dirs=("moteur",))
            self.assertEqual(exp["entry_count"], 2)
            self.assertIn("moteur/secret_token.py", exp["excluded_sample"])

            dst = t / "dst"
            # Simuler une divergence locale sur a.py
            (dst / "moteur").mkdir(parents=True)
            (dst / "moteur" / "a.py").write_text("A = 999\n", encoding="utf-8")

            # Passe 1 interrompue après 1 fichier
            r1 = restore_bundle_incremental(bundle_dir=bundle, target_root=dst, max_files_this_pass=1)
            self.assertTrue(r1["interrupted"])
            self.assertFalse(r1["complete"])
            self.assertEqual(r1["copied"], 1)
            self.assertTrue((dst / "moteur" / "a.py.divergent_orig").exists())

            # Passe 2 reprise incrémentale
            r2 = restore_bundle_incremental(bundle_dir=bundle, target_root=dst)
            self.assertTrue(r2["complete"])
            self.assertEqual(r2["skipped_already_valid"], 1)
            self.assertEqual(r2["copied"], 1)
            self.assertEqual(r2["verified"], 2)
