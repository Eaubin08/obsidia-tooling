"""Sondes CLI génériques (stdlib) : version sans inférence et classification des échecs pytest."""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from typing import Any


def probe_cli(names: list[str], args: tuple[str, ...] = ("--version",), timeout: int = 30) -> dict[str, Any]:
    """Exécute `<cli> --version` (aucune inférence, aucune lecture de configuration)."""
    for name in names:
        path = shutil.which(name)
        if not path:
            continue
        t0 = time.perf_counter()
        try:
            p = subprocess.run([path, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
            return {"detected": True, "cli": name, "path": path, "returncode": p.returncode,
                    "version_output": (p.stdout or p.stderr).strip()[:200], "elapsed_s": round(time.perf_counter() - t0, 3)}
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"detected": True, "cli": name, "path": path, "returncode": None, "error": str(exc)[:200]}
    return {"detected": False, "cli": names[0] if names else None, "path": None}


def classify_failure(message: str, text: str) -> str:
    blob = f"{message}\n{text}"
    if "Could not determine home directory" in blob:
        return "ENV_HOME_RESOLUTION"
    if "AssertionError" in blob or "assert " in blob:
        if "\\tmp" in blob or "/tmp/" in blob or "artifacts/" in blob or "artifacts\\" in blob:
            return "WINDOWS_PATH_SEPARATOR_ASSERTION"
        return "ASSERTION_UNCLASSIFIED"
    return "UNCLASSIFIED"


def run_pytest_classified(python_exe: str, target: str, timeout: int = 600, env_extra: dict[str, str] | None = None) -> dict[str, Any]:
    """Exécute pytest, conserve chaque échec upstream et le classe par cause observée."""
    with tempfile.TemporaryDirectory() as tmp:
        xml_path = pathlib.Path(tmp) / "r.xml"
        env = dict(os.environ, **(env_extra or {}))
        p = subprocess.run([python_exe, "-m", "pytest", target, "-q", "--tb=short", f"--junitxml={xml_path}"], capture_output=True, text=True, timeout=timeout, env=env)
        if not xml_path.exists():
            return {"ok": False, "reason": "no_junit_output", "returncode": p.returncode, "tail": (p.stdout + p.stderr)[-400:]}
        root = ET.parse(xml_path).getroot()
        suite = root if root.tag == "testsuite" else root.find("testsuite")
        failures: list[dict[str, str]] = []
        for tc in suite.iter("testcase"):
            f = tc.find("failure")
            if f is None:
                f = tc.find("error")
            if f is not None:
                failures.append({"test_id": f"{tc.get('classname')}::{tc.get('name')}", "category": classify_failure(f.get("message") or "", f.text or ""),
                                 "message": (f.get("message") or "")[:160]})
        tests = int(suite.get("tests", 0))
        nfail = int(suite.get("failures", 0)) + int(suite.get("errors", 0))
        cats: dict[str, int] = {}
        for f in failures:
            cats[f["category"]] = cats.get(f["category"], 0) + 1
        return {"ok": True, "tests": tests, "failed": nfail, "passed": tests - nfail - int(suite.get("skipped", 0)),
                "skipped": int(suite.get("skipped", 0)), "categories": cats, "failures": failures, "returncode": p.returncode}
