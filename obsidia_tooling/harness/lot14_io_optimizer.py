"""Optimiseur déterministe des entrées/sorties LOT14 (modes A-F, conservation stricte et mutualisation RTK)."""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import time
from typing import Any

from .storage import sha256_bytes, utc_now

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_RTK_BIN = ROOT / "vendor" / "rtk" / ("rtk.exe" if os.name == "nt" else "rtk")

MODES = ("A", "B", "C", "D", "E", "F")

NON_TRANSFORMABLE_KINDS = frozenset({
    "contract",
    "scientific_source",
    "evaluation_corpus",
    "oracle",
    "manifest",
    "cryptographic_proof",
    "learning_data",
    "checkpoint",
    "original_instruction",
    "raw_qualification_result",
})

CRITICAL_LINE_RE = re.compile(
    r"(ERROR|Traceback|Exception|FAIL|DENY|HOLD|BLOCKED|SKIP|WARNING|FATAL|AssertionError|CAMP-|proof_sha256|receipt|OB-|AUTH-)",
    re.IGNORECASE,
)


def rtk_available(rtk_bin: pathlib.Path | None = None) -> bool:
    # Explicit local binary only. No global installation or executable search.
    return rtk_bin is not None and pathlib.Path(rtk_bin).is_file()


def verify_preservation(*, raw_text: str, returncode: int, optimized_text: str, is_raw_mode: bool = False) -> dict[str, Any]:
    """Conservative projection: exact ordered lines, no fabricated content."""
    raw_lines = raw_text.splitlines()
    critical = [i for i, line in enumerate(raw_lines) if CRITICAL_LINE_RE.search(line)]
    if is_raw_mode:
        missing = [] if raw_text == optimized_text else ["raw_text_changed"]
    elif returncode != 0 or critical:
        # Keep full diagnostic context, including unmarked stack frames and repeats.
        expected = (f"[rc={returncode}]\n" if returncode != 0 else "") + raw_text
        missing = [] if optimized_text == expected else ["diagnostic_context_changed"]
    else:
        candidate = optimized_text.splitlines()
        iterator = iter(raw_lines)
        missing = []
        if not all(any(x == line for x in iterator) for line in candidate):
            missing.append("not_ordered_subsequence")
        # Selected first/last positions must survive, even when lines repeat.
        if len(raw_lines) <= 12:
            if optimized_text != raw_text: missing.append("short_output_changed")
        elif len(candidate) < 6 or candidate[:3] != raw_lines[:3] or candidate[-3:] != raw_lines[-3:]:
            missing.append("missing_head_or_tail")
    return {"preserved":not missing,"missing":missing,"critical_lines_detected":len(critical)}


def _invoke_rtk_pipe(raw_text: str, *, rtk_bin: pathlib.Path | None = None, rtk_sha256: str | None = None, timeout: float = 10.0) -> dict[str, Any]:
    if not rtk_available(rtk_bin):
        return {"ok":False,"reason":"rtk_unavailable","stdout":""}
    try:
        p = pathlib.Path(rtk_bin).resolve(strict=True)
        if not rtk_sha256 or sha256_bytes(p.read_bytes()) != rtk_sha256:
            return {"ok":False,"reason":"rtk_unpinned_or_hash_mismatch","stdout":""}
        proc = subprocess.run([str(p), "pipe"], input=raw_text.encode("utf-8"),
                              capture_output=True, timeout=timeout, shell=False)
        if proc.returncode != 0:
            return {"ok":False,"reason":f"rtk_nonzero_exit:{proc.returncode}","stdout":""}
        return {"ok":True,"reason":"rtk_ok","stdout":proc.stdout.decode("utf-8",errors="strict")}
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        return {"ok":False,"reason":f"rtk_error:{type(exc).__name__}","stdout":""}


def _native_compact_lines(raw_text: str, *, returncode: int) -> str:
    lines = raw_text.splitlines()
    if returncode != 0 or any(CRITICAL_LINE_RE.search(line) for line in lines):
        return (f"[rc={returncode}]\n" if returncode else "") + raw_text
    if len(lines) <= 12:
        return raw_text
    return "\n".join(lines[:3] + lines[-3:])


def optimize_io(
    *,
    raw_text: str,
    returncode: int = 0,
    mode: str = "E",
    artifact_kind: str = "command_output",
    rtk_bin: pathlib.Path | None = None,
    rtk_sha256: str | None = None,
    force_preserve_fail_for_test: bool = False,
) -> dict[str, Any]:
    """A raw, B native projection, C RTK, D native+RTK, E local-only, F native projection.

    Output is a projection, never a proof of complete information retention.
    The original text stays available in the local result. No LLM transport.
    """
    if mode not in MODES: raise ValueError(f"unknown_mode:{mode}")
    if type(returncode) is not int: raise ValueError("invalid_returncode")
    raw_bytes=raw_text.encode("utf-8",errors="strict")
    t0=time.perf_counter();cpu0=time.process_time()
    protected=artifact_kind != "command_output"
    applied=mode;fallback=None;candidate=raw_text;rtk_status="NOT_REQUESTED"
    # Only explicitly classified command output can be projected or sent to RTK.
    if protected:
        if mode not in ("A","E"):
            applied="A";fallback="protected_or_unknown_artifact_kind"
        # E retains raw locally, with no projection.
    elif mode in ("B","E","F"):
        candidate=_native_compact_lines(raw_text,returncode=returncode)
    elif mode in ("C","D"):
        # Never pass failed/diagnostic output to an external filter.
        if returncode!=0 or CRITICAL_LINE_RE.search(raw_text):
            applied="B";fallback="diagnostic_raw_preserved";rtk_status="NOT_INVOKED_DIAGNOSTIC"
            candidate=_native_compact_lines(raw_text,returncode=returncode)
        else:
            inp=raw_text if mode=="C" else _native_compact_lines(raw_text,returncode=returncode)
            r=_invoke_rtk_pipe(inp,rtk_bin=rtk_bin,rtk_sha256=rtk_sha256)
            rtk_status=r["reason"]
            if r["ok"] and verify_preservation(raw_text=raw_text,returncode=returncode,optimized_text=r["stdout"])["preserved"]:
                candidate=r["stdout"]
            else:
                applied="B";fallback=r["reason"] if not r["ok"] else "rtk_projection_rejected"
                candidate=_native_compact_lines(raw_text,returncode=returncode)
    if force_preserve_fail_for_test: candidate="PASS_MASKED"
    raw_mode=applied=="A" or protected
    pres=verify_preservation(raw_text=raw_text,returncode=returncode,optimized_text=candidate,is_raw_mode=raw_mode)
    if not pres["preserved"]:
        applied="A_FALLBACK_RAW";fallback="preservation_failed:"+",".join(pres["missing"]);candidate=raw_text
        pres=verify_preservation(raw_text=raw_text,returncode=returncode,optimized_text=candidate,is_raw_mode=True)
    projection="" if mode=="E" else candidate
    out_len=len(candidate.encode("utf-8"));projected=len(projection.encode("utf-8"))
    return {"schema":"lot14/io-optimization-result/1","mode_requested":mode,"mode_applied":applied,
            "fallback_reason":fallback,"artifact_kind":artifact_kind,"transformation_refused":protected and mode not in ("A","E"),
            "returncode":returncode,"raw_sha256":sha256_bytes(raw_bytes),"raw_accessible":True,
            "raw_text":raw_text,"output_text":candidate,"llm_projection_text":projection,"rtk_status":rtk_status,
            "preservation":pres,"projection_is_lossy":candidate!=raw_text,
            "metrics":{"bytes_read":len(raw_bytes),"bytes_retained":len(raw_bytes),"projection_bytes":projected,
                       "bytes_transmitted_to_llm":0,"transport_observed":False,"projection_reduction_rate":round(max(0,1-projected/len(raw_bytes)),4) if raw_bytes else 0.0,
                       "wall_ms":round((time.perf_counter()-t0)*1000,3),"cpu_ms":round((time.process_time()-cpu0)*1000,3),"credits_saved":"UNKNOWN"},
            "authority_conferred":"NONE","executed_at":utc_now()}
