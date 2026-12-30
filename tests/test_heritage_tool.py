"""Synthetic unit tests for obsidia_tooling.heritage (extracted from Brody F10_RF V4)."""
from __future__ import annotations

from pathlib import Path

from obsidia_tooling import heritage


def test_norm_sha_distinguishes_crlf_and_bom(tmp_path: Path) -> None:
    (tmp_path / "rt").mkdir()
    (tmp_path / "rt" / "mod.py").write_bytes(b"def f():\n    return 42\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "mod.py").write_bytes(b"\xef\xbb\xbfdef f():\r\n    return 42\r\n")
    (tmp_path / "src" / "new_mod.py").write_bytes(b"from rt import mod\ndef g():\n    return mod.f()\n")
    (tmp_path / "src" / "data.json").write_text('{"ok": true}\n', encoding="utf-8")

    snap = heritage.build_runtime_snapshot(root=tmp_path, runtime_roots=("rt",))
    rep = heritage.scan_heritage_source("src", root=tmp_path, runtime_roots=("rt",), snapshot=snap)
    by_name = {e["name"]: e for e in rep["py_entries"]}

    assert by_name["mod.py"]["status"] == "NORM_MATCH_IN_RUNTIME"
    assert by_name["new_mod.py"]["status"] == "MISSING_FROM_RUNTIME"
    assert "f" in by_name["new_mod.py"]["calls"]
    assert rep["counts"]["associated_data_files"] == 1


def test_no_overwrite_guard_and_provenance(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(heritage, "ROOT", tmp_path)
    (tmp_path / "rt").mkdir()
    (tmp_path / "dst").mkdir()
    (tmp_path / "dst" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
    (tmp_path / "src" / "b.py").write_text("y = 3\n", encoding="utf-8")

    idx: dict = {"schema": "F10_RF_HERITAGE_INDEX_V4", "sources": {}, "completed_batches": {}}
    snap = heritage.build_runtime_snapshot(root=tmp_path, runtime_roots=("rt",))
    res = heritage.copy_faithful_batch("src", "dst", snapshot=snap, index=idx)

    assert res["refused_overwrite"] == 1
    assert res["copied_py"] == 1
    assert (tmp_path / "dst" / "a.py").read_text(encoding="utf-8") == "x = 1\n"
    assert idx["provenance_by_norm_sha_count"] == 2


def test_role_classification_and_non_silent_filter(tmp_path: Path) -> None:
    (tmp_path / "rt").mkdir()
    (tmp_path / "src" / "site-packages" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "site-packages" / "pkg" / "third.py").write_text("z = 1\n", encoding="utf-8")
    (tmp_path / "src" / "own.py").write_text("k = 2\n", encoding="utf-8")
    idx: dict = {"schema": "F10_RF_HERITAGE_INDEX_V4", "sources": {}, "completed_batches": {}}
    snap = heritage.build_runtime_snapshot(root=tmp_path, runtime_roots=("rt",))
    res = heritage.copy_faithful_batch("src", "dst", root=tmp_path, runtime_roots=("rt",), exclude_roles=("THIRD_PARTY_ENV",), snapshot=snap, index=idx)
    assert res["copied_py"] == 1
    assert res["skipped_filtered"] == 1
    assert idx["sources"]["src"]["counts"]["role_counts"]["THIRD_PARTY_ENV"] == 1
    assert idx["provenance_by_norm_sha_count"] == 2
    (tmp_path / "cand" / "pending_dir").mkdir(parents=True)
    cov = heritage.compute_heritage_coverage_report(idx, root=tmp_path, candidate_roots=("cand",))
    assert cov["indexed_sources"] == 1
    assert cov["storage_metrics"]["third_party_bytes"] > 0
    assert cov["pending_unindexed_dirs"] == ["cand/pending_dir"]
    live = heritage.refresh_coverage_against_snapshot(idx, snap)
    assert live["unique_norm_sha_excluded_roles"] == 1
    assert live["unique_norm_sha_live_status_counts"]["NORM_MATCH_IN_RUNTIME"] >= 1
    (tmp_path / "rt" / "hg").mkdir()
    (tmp_path / "rt" / "hg" / "eng.py").write_text("def legacy_fn(x):\n    return x + 1\n", encoding="utf-8")
    struct = heritage.analyze_structural_reunification(root=tmp_path, runtime_roots=("rt",), heritage_markers=("hg",))
    assert "legacy_fn" in struct["absent_from_runtime_samples"]
    rq = heritage.build_reunification_queue(root=tmp_path, runtime_roots=("rt",), heritage_roots=("rt/hg",), heritage_markers=("hg",))
    assert rq["total_items"] == 1
    assert rq["items"][0]["state"] == "SOURCE_PRESENT"
    # False-positive comment mention must NOT mark as RUNTIME_CONNECTED; divergent variant must be preserved
    (tmp_path / "rt" / "mention.py").write_text("# comment mentioning eng\n", encoding="utf-8")
    (tmp_path / "rt" / "hg" / "eng_v2.py").write_text("def legacy_fn(x):\n    return x + 2\n", encoding="utf-8")
    rq2 = heritage.build_reunification_queue(root=tmp_path, runtime_roots=("rt",), heritage_roots=("rt/hg",), heritage_markers=("hg",))
    assert rq2["total_items"] == 2
    assert all(i["state"] == "SOURCE_PRESENT" for i in rq2["items"])
    dr = heritage.copy_faithful_batch("src", "dst_dry", root=tmp_path, runtime_roots=("rt",), dry_run=True, snapshot=snap)
    assert dr["dry_run"] is True and not (tmp_path / "dst_dry").exists()
    rep = heritage.verify_manifest_replay({"src/own.py": heritage._sha256_bytes((tmp_path / "src" / "own.py").read_bytes())}, root=tmp_path)
    assert rep["status"] == "REPLAY_VERIFIED"
    (tmp_path / "rt" / "caller.py").write_text("import rt.mention\nfrom importlib import import_module\nimport_module('rt.hg.eng')\n", encoding="utf-8")
    edges = heritage.extract_attested_import_edges(root=tmp_path, runtime_roots=("rt",))
    assert any(e["source"] == "rt/caller.py" and e["target"] == "rt/mention.py" for e in edges)
    assert any(e["source"] == "rt/caller.py" and e["target"] == "rt/hg/eng.py" for e in edges)
