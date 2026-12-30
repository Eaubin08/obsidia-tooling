import hashlib, pathlib, tempfile, unittest
from unittest.mock import patch
from obsidia_tooling.harness import lot14_io_optimizer as io, lot14_adapters as adapters
import test_harness_native02 as fixture02

class Native04(unittest.TestCase):
    def setUp(self):
        self.raw="\n".join(f"line {i}" for i in range(60))+"\n"
    def test_all_modes(self):
        for m in io.MODES:
            r=io.optimize_io(raw_text=self.raw,mode=m)
            self.assertTrue(r["preservation"]["preserved"],r)
            self.assertEqual(r["raw_text"],self.raw)
            self.assertEqual(r["raw_sha256"],hashlib.sha256(self.raw.encode()).hexdigest())
            self.assertEqual(r["metrics"]["bytes_transmitted_to_llm"],0)
            self.assertEqual(r["metrics"]["projection_bytes"],len(r["llm_projection_text"].encode()))
        self.assertEqual(io.optimize_io(raw_text=self.raw,mode="E")["llm_projection_text"],"")
        self.assertLess(io.optimize_io(raw_text=self.raw,mode="B")["metrics"]["projection_bytes"],len(self.raw.encode()))
    def test_full_diagnostics(self):
        raw="\n".join(f"ERROR unique {i}\n  stack {i}" for i in range(70))+"\n"
        for m in io.MODES:
            r=io.optimize_io(raw_text=raw,returncode=5,mode=m)
            self.assertTrue(r["preservation"]["preserved"])
            self.assertIn(raw,r["output_text"])
        self.assertFalse(io.verify_preservation(raw_text=raw,returncode=5,optimized_text="[rc=5]\nERROR unique 0")["preserved"])
    def test_no_fake_content(self):
        self.assertFalse(io.verify_preservation(raw_text=self.raw,returncode=0,optimized_text="PASS inflated")["preserved"])
        r=io.optimize_io(raw_text=self.raw,mode="B",force_preserve_fail_for_test=True)
        self.assertEqual(r["mode_applied"],"A_FALLBACK_RAW");self.assertEqual(r["output_text"],self.raw)
    def test_protected(self):
        for kind in [*io.NON_TRANSFORMABLE_KINDS,"unknown_kind"]:
            for mode in io.MODES:
                r=io.optimize_io(raw_text=self.raw,mode=mode,artifact_kind=kind)
                self.assertEqual(r["output_text"],self.raw)
    def test_repeated_diagnostics(self):
        raw="ERROR repeated\n"*70
        self.assertFalse(io.verify_preservation(raw_text=raw,returncode=0,optimized_text="ERROR repeated\n")["preserved"])
    def test_utf8(self):
        raw="é\r\n\ufeff exemple\r\n"
        r=io.optimize_io(raw_text=raw,mode="A")
        self.assertEqual(r["raw_sha256"],hashlib.sha256(raw.encode()).hexdigest())
        with self.assertRaises(UnicodeEncodeError):io.optimize_io(raw_text="\ud800")
    def test_rtk_missing_or_unpinned(self):
        with tempfile.TemporaryDirectory() as d:
            f=pathlib.Path(d)/"rtk";f.write_bytes(b"not executable")
            with patch.object(io.subprocess,"run") as run:
                r=io.optimize_io(raw_text=self.raw,mode="C",rtk_bin=f)
                self.assertEqual(r["fallback_reason"],"rtk_unpinned_or_hash_mismatch");run.assert_not_called()
            self.assertEqual(io.optimize_io(raw_text=self.raw,mode="D",rtk_bin=f.with_name("absent"))["mode_applied"],"B")
    def test_rtk_projection_mutation(self):
        with patch.object(io,"_invoke_rtk_pipe",return_value={"ok":True,"stdout":"invented","reason":"rtk_ok"}):
            r=io.optimize_io(raw_text=self.raw,mode="C")
        self.assertEqual(r["fallback_reason"],"rtk_projection_rejected")
    def test_rtk_diagnostics_no_invocation(self):
        with patch.object(io,"_invoke_rtk_pipe") as run:
            r=io.optimize_io(raw_text="ERROR stack",mode="D",returncode=2)
            run.assert_not_called()
        self.assertIn("ERROR stack",r["output_text"])
    def test_adapters(self):
        for c in adapters.SUPPORTED_CLIENTS:
            r=adapters.handle_client_io_request(client=c,raw_text=self.raw,mode="E")
            self.assertTrue(r["ok"]);self.assertFalse(r["global_config_modified"])
        self.assertFalse(adapters.handle_client_io_request(client="other",raw_text=self.raw)["ok"])
    def test_guarded_projection(self):
        f=fixture02.Native02();f.setUp();self.addCleanup(f.doCleanups)
        f.f.write_bytes(self.raw.encode())
        r=f.fixture("ag-lot14-io-optimizer",{"mode":"B"})
        o=f.run_bus(r);self.assertTrue(o["ok"],o)
        self.assertEqual(o["data"]["result"]["result"]["mode_applied"],"B")
    def test_guarded_external_refusal(self):
        f=fixture02.Native02();f.setUp();self.addCleanup(f.doCleanups)
        r=f.fixture("ag-lot14-io-optimizer",{"mode":"C"})
        self.assertFalse(f.run_bus(r)["invoked"])
# avoid unittest rediscovering imported class
