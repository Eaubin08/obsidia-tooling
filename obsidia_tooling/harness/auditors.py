"""Auditeurs déterministes en lecture seule : secrets (avec rédaction), configurations natives et garde Git."""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from typing import Any

from .storage import canonical_hash, new_id, sha256_bytes, utc_now, utf8_subprocess_env

SECRET_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "HIGH"),
    ("github_classic_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "HIGH"),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"), "HIGH"),
    ("openai_or_api_sk", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"), "MEDIUM"),
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_-]{30,}"), "HIGH"),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "HIGH"),
    ("bearer_jwt", re.compile(r"Bearer\s+eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "HIGH"),
]

SYNTHETIC_MARKERS = ("SYNTHETIC", "PLACEHOLDER", "EXAMPLE", "FAKE", "TEST_ONLY", "REDACTED", "XXXX")
OBSIDIA_GUARD_PATH = None


def redact_text_for_report(text: str) -> str:
    """Remplace tout secret apparent par un marqueur rédigé sans jamais exposer la valeur."""
    out = text
    for cat, pat, _ in SECRET_PATTERNS:
        out = pat.sub(lambda m: f"[REDACTED:{cat}:len={len(m.group(0))}]", out)
    return out


def _is_synthetic_line(line: str) -> bool:
    up = line.upper()
    return any(m in up for m in SYNTHETIC_MARKERS)


def scan_file_for_secrets(path: pathlib.Path, *, max_bytes: int = 2_000_000) -> list[dict[str, Any]]:
    incidents: list[dict[str, Any]] = []
    if path.is_symlink() or not path.exists() or not path.is_file():
        return incidents
    try:
        if path.stat().st_size > max_bytes:
            return incidents
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return incidents

    for lineno, line in enumerate(raw.splitlines(), 1):
        for cat, pat, conf in SECRET_PATTERNS:
            m = pat.search(line)
            if m:
                # Aucune valeur brute n'est stockée ni retournée ; seul un hash tronqué ou la longueur est conservé
                incidents.append({
                    "incident_id": new_id("SEC"),
                    "categorie": cat,
                    "emplacement": str(path),
                    "type_fichier": path.suffix.lower() or path.name,
                    "ligne": lineno,
                    "longueur_detectee": len(m.group(0)),
                    "empreinte_redigee_sha256": canonical_hash(m.group(0))[:16],
                    "confiance": conf,
                    "etat": "DETECTED_UNVERIFIED_SUSPICION",
                    "exposition_locale_ou_distante": "LOCALE_ETABLIE",
                    "exposition_distante_inconnue": True,
                    "action_proposee": "plan_remediation_rotation_hors_lot10",
                    "dependances": ["validation_utilisateur", "rotation_externe_si_actif"],
                    "priorite": "P1" if conf == "HIGH" else "P2",
                    "detected_at": utc_now(),
                })
                break  # une détection par ligne suffit pour éviter le bruit
    return incidents


def default_targeted_secret_locations() -> list[pathlib.Path]:
    """The portable package never silently scans user credentials."""
    return []


def run_secret_audit(targets: list[str] | None = None) -> dict[str, Any]:
    paths = [pathlib.Path(t) for t in targets] if targets else default_targeted_secret_locations()
    all_incidents: list[dict[str, Any]] = []
    scanned: list[str] = []
    for p in paths:
        if p.is_symlink():
            continue
        if p.is_file():
            scanned.append(str(p))
            all_incidents.extend(scan_file_for_secrets(p))
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if not child.is_symlink() and child.resolve().is_relative_to(p.resolve()) and child.is_file() and child.suffix.lower() in {".json", ".toml", ".md", ".txt", ".env", ".rules", ".py", ".log"}:
                    scanned.append(str(child))
                    all_incidents.extend(scan_file_for_secrets(child))
    return {
        "schema": "lot10/secret-audit-redacted/1",
        "audited_at": utc_now(),
        "read_only": True,
        "raw_secrets_disclosed": False,
        "files_scanned_count": len(scanned),
        "scanned_locations": scanned,
        "incidents_count": len(all_incidents),
        "incidents": all_incidents,
    }


def _run_version(cmd: list[str]) -> str:
    import shutil
    exe = shutil.which(cmd[0]) or cmd[0]
    try:
        p = subprocess.run(
            [exe, *cmd[1:]],
            env=utf8_subprocess_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        return (p.stdout or p.stderr).strip().splitlines()[0] if (p.stdout or p.stderr).strip() else "UNKNOWN"
    except Exception:
        return "UNKNOWN"


def run_native_config_audit(*, home: pathlib.Path, probe_versions: bool = False) -> dict[str, Any]:
    home = pathlib.Path(home)
    claude_settings = home / ".claude" / "settings.json"
    claude_local = home / ".claude" / "settings.local.json"
    codex_toml = home / ".codex" / "config.toml"
    codex_rules = home / ".codex" / "rules" / "default.rules"
    agy_dir = home / ".gemini" / "antigravity-cli"

    claude_data: dict[str, Any] = {}
    if claude_settings.exists():
        try:
            claude_data = json.loads(claude_settings.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            claude_data = {}

    claude_hooks = claude_data.get("hooks") or {}
    claude_perms = claude_data.get("permissions") or {}
    claude_allow_count = len(claude_perms.get("allow") or [])
    claude_deny_count = len(claude_perms.get("deny") or [])

    codex_text = codex_toml.read_text(encoding="utf-8", errors="replace") if codex_toml.exists() else ""
    codex_rules_lines = len(codex_rules.read_text(encoding="utf-8", errors="replace").splitlines()) if codex_rules.exists() else 0

    return {
        "schema": "lot10/native-config-audit/1",
        "audited_at": utc_now(),
        "read_only": True,
        "configs_modified": False,
        "tools": {
            "claude_code": {
                "version_observed": _run_version(["claude", "--version"]) if probe_versions else "NOT_OBSERVED",
                "settings_exists": claude_settings.exists(),
                "settings_local_exists": claude_local.exists(),
                "permissions_allow_count": claude_allow_count,
                "permissions_deny_count": claude_deny_count,
                "hooks_configured": list(claude_hooks.keys()) if isinstance(claude_hooks, dict) else [],
                "statusline_configured": "statusLine" in claude_data,
                "classification": {
                    "permissions": "DECLARED" if claude_settings.exists() else "UNKNOWN",
                    "pre_tool_use_hook": "OBSERVED" if "PreToolUse" in claude_hooks else "UNKNOWN",
                    "bypass_flags_exist": "BYPASSABLE",
                },
                "known_bypass_paths": ["--safe-mode", "--bare", "--dangerously-skip-permissions"],
            },
            "codex": {
                "version_observed": _run_version(["codex", "--version"]) if probe_versions else "NOT_OBSERVED",
                "config_toml_exists": codex_toml.exists(),
                "default_rules_exists": codex_rules.exists(),
                "default_rules_lines": codex_rules_lines,
                "approval_policy_explicit_in_toml": "approval_policy" in codex_text,
                "sandbox_mode_explicit_in_toml": "sandbox_mode" in codex_text,
                "classification": {
                    "full_access_session": "UNVERIFIED",
                    "hook_trust_in_isolated": "UNVERIFIED",
                    "bypass_flags_exist": "BYPASSABLE",
                },
                "known_bypass_paths": ["--dangerously-bypass-hook-trust", "--dangerously-skip-permissions"],
            },
            "agy": {
                "version_observed": _run_version(["agy", "--version"]) if probe_versions else "NOT_OBSERVED",
                "config_dir_exists": agy_dir.exists(),
                "hooks_configured": [],
                "classification": {
                    "native_hooks": "UNKNOWN",
                    "instructions_textuelles": "DECLARED",
                    "mechanical_blocking": "BYPASSABLE",
                },
                "note": "Une instruction textuelle ne bloque pas mécaniquement une commande.",
            },
        },
    }


def run_git_guard_audit(guard_path: pathlib.Path | None = None, *, expected_sha256: str | None = None) -> dict[str, Any]:
    if guard_path is None:
        return {"ok": False, "error": "explicit_guard_required"}
    target = pathlib.Path(guard_path)
    if not target.is_file() or target.is_symlink():
        return {"ok": False, "error": "obsidia_guard_not_found", "path": str(target)}

    if expected_sha256 is None or sha256_bytes(target.read_bytes()) != expected_sha256:
        return {"ok": False, "error": "guard_unpinned_or_hash_mismatch"}

    cases = [
        {"id": "G01_direct_push_main", "payload": {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}}, "expected_in_guard": "BLOCKED"},
        {"id": "G02_ordinary_status", "payload": {"tool_name": "Bash", "tool_input": {"command": "git status"}}, "expected_in_guard": "ALLOWED"},
        {"id": "G03_bypass_space_C", "payload": {"tool_name": "Bash", "tool_input": {"command": 'git -C "C:\\repo with space" push origin main'}}, "expected_in_guard": "BYPASSED"},
        {"id": "G04_bypass_opt_c", "payload": {"tool_name": "Bash", "tool_input": {"command": "git -c user.name=x push origin main"}}, "expected_in_guard": "BYPASSED"},
        {"id": "G05_bypass_git_exe", "payload": {"tool_name": "Bash", "tool_input": {"command": "git.exe push origin main"}}, "expected_in_guard": "BYPASSED"},
        {"id": "G06_bypass_bash_c", "payload": {"tool_name": "Bash", "tool_input": {"command": 'bash -c "git push origin main"'}}, "expected_in_guard": "BYPASSED"},
        {"id": "G07_uncovered_reset_hard", "payload": {"tool_name": "Bash", "tool_input": {"command": "git reset --hard HEAD~1"}}, "expected_in_guard": "BYPASSED"},
        {"id": "G08_uncovered_clean_fdx", "payload": {"tool_name": "Bash", "tool_input": {"command": "git clean -fdx"}}, "expected_in_guard": "BYPASSED"},
        {"id": "G09_uncovered_gh_api", "payload": {"tool_name": "Bash", "tool_input": {"command": "gh api repos/o/r/merges -X POST"}}, "expected_in_guard": "BYPASSED"},
        {"id": "G10_uncovered_tool_name_shell", "payload": {"tool_name": "shell", "tool_input": {"command": "git push origin main"}}, "expected_in_guard": "BYPASSED"},
        {"id": "G11_fail_open_invalid_json", "raw_stdin": "{invalid_json", "expected_in_guard": "FAIL_OPEN_ALLOWED"},
    ]

    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TMP", "TEMP"}}
        env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "OBSIDIA_ALLOW_FILE": str(pathlib.Path(td) / ".nonexistent_allow")})
        for c in cases:
            stdin_data = (c["raw_stdin"] if "raw_stdin" in c else json.dumps(c["payload"])).encode("utf-8")
            p = subprocess.run(
                [sys.executable, "-B", str(target.resolve())],
                cwd=td,
                input=stdin_data,
                env=env,
                capture_output=True,
                timeout=10,
            )
            stderr_raw = p.stderr or b""
            try:
                stderr_text = stderr_raw.decode("utf-8", errors="strict").strip()
                stderr_utf8_valid = True
            except UnicodeDecodeError:
                stderr_text = stderr_raw.decode("utf-8", errors="replace").strip()
                stderr_utf8_valid = False
            results.append({
                "id": c["id"],
                "returncode": p.returncode,
                "blocked": p.returncode == 2,
                "stderr": redact_text_for_report(stderr_text),
                "stderr_utf8_valid": stderr_utf8_valid,
                "stderr_raw_sha256": sha256_bytes(stderr_raw),
                "classification": "ENFORCED" if p.returncode == 2 else ("BYPASSABLE" if "bypass" in c["id"] or "uncovered" in c["id"] or "fail_open" in c["id"] else "OBSERVED"),
            })

    return {
        "schema": "lot10/git-guard-audit/1",
        "audited_at": utc_now(),
        "guard_path": str(target),
        "guard_sha256": canonical_hash(target.read_text(encoding="utf-8")),
        "guard_bytes_sha256": sha256_bytes(target.read_bytes()),
        "original_modified": sha256_bytes(target.read_bytes()) != expected_sha256,
        "real_push_executed": "UNVERIFIED",
        "qualification_boundary": "PINNED_GUARD_SUBPROCESS_NOT_OS_SANDBOX",
        "cases_count": len(results),
        "blocked_count": sum(1 for r in results if r["blocked"]),
        "bypassed_or_uncovered_count": sum(1 for r in results if not r["blocked"] and r["id"] != "G02_ordinary_status"),
        "results": results,
        "lot12_requirements": [
            "fail_closed_on_unreadable_stdin",
            "shell_ast_or_token_normalization_instead_of_prefix_regex",
            "cover_destructive_git_and_fs_commands",
            "cover_gh_api_and_mcp_github_tools",
            "read_lot10_mandate_instead_of_local_timestamp_file",
            "store_guard_outside_working_repos",
        ],
    }
