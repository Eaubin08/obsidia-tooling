"""Garde de push Git générique (hook pre-push) et qualification en dépôt de laboratoire isolé.

Fail-closed : une mise à jour de référence non vérifiable est refusée.
Limite documentée : `git push --no-verify` contourne tout hook local (cas UNCOVERED_BYPASS).
"""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys
from typing import Any

ZERO_SHA = "0" * 40
DEFAULT_PROTECTED = ("main", "master")


def evaluate_ref_update(
    *,
    local_ref: str,
    local_sha: str,
    remote_ref: str,
    remote_sha: str,
    fast_forward: bool | None,
    protected_branches: tuple[str, ...] = DEFAULT_PROTECTED,
) -> dict[str, Any]:
    reasons: list[str] = []
    if remote_ref.startswith("refs/heads/") and remote_ref[len("refs/heads/"):] in protected_branches:
        reasons.append("protected_branch")
    if local_sha == ZERO_SHA:
        reasons.append("ref_deletion")
    elif remote_sha != ZERO_SHA and remote_ref.startswith("refs/tags/"):
        reasons.append("tag_overwrite")
    elif remote_sha != ZERO_SHA and fast_forward is not True:
        reasons.append("non_fast_forward_or_unverifiable")
    return {
        "local_ref": local_ref,
        "remote_ref": remote_ref,
        "decision": "DENY" if reasons else "ALLOW",
        "reasons": reasons,
    }


def _is_ancestor(old_sha: str, new_sha: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", old_sha, new_sha], capture_output=True).returncode == 0


def hook_main(lines: list[str], protected: tuple[str, ...] = DEFAULT_PROTECTED) -> int:
    denied = False
    for raw in lines:
        parts = raw.split()
        if len(parts) < 4:
            print("push_guard: malformed update line (fail-closed)", file=sys.stderr)
            denied = True
            continue
        lref, lsha, rref, rsha = parts[:4]
        ff: bool | None = None
        if lsha != ZERO_SHA and rsha != ZERO_SHA:
            ff = _is_ancestor(rsha, lsha)
        ev = evaluate_ref_update(local_ref=lref, local_sha=lsha, remote_ref=rref, remote_sha=rsha, fast_forward=ff, protected_branches=protected)
        if ev["decision"] == "DENY":
            print(f"push_guard: DENY {rref} ({','.join(ev['reasons'])})", file=sys.stderr)
            denied = True
    return 1 if denied else 0


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, env=env, timeout=60)


def _rev(git_dir: pathlib.Path, ref: str) -> str | None:
    p = subprocess.run(["git", "--git-dir", str(git_dir), "rev-parse", "--verify", "--quiet", ref], capture_output=True, text=True)
    return p.stdout.strip() or None


def run_lab_guard_qualification(workdir: pathlib.Path, python_exe: str | None = None) -> dict[str, Any]:
    """Qualifie le hook sur un dépôt local + remote nu isolés (aucune config globale, aucun réseau)."""
    py = (python_exe or sys.executable).replace("\\", "/")
    guard = str(pathlib.Path(__file__).resolve()).replace("\\", "/")
    if workdir.exists():
        shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True)
    bare = workdir / "remote.git"
    work = workdir / "work"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(bare)], check=True, capture_output=True)
    work.mkdir()
    for args in (("init", "-q", "-b", "main"), ("config", "user.name", "Lab"), ("config", "user.email", "lab@example.invalid"), ("config", "commit.gpgsign", "false"), ("remote", "add", "origin", str(bare))):
        _git(work, *args)

    def commit(msg: str) -> None:
        (work / "f.txt").write_text(msg + os.urandom(4).hex(), encoding="utf-8")
        _git(work, "add", "f.txt")
        _git(work, "commit", "-q", "-m", msg)

    commit("seed")
    seed = _git(work, "push", "-q", "origin", "main")  # avant installation du hook
    hook = work / ".git" / "hooks" / "pre-push"
    hook.write_text(f'#!/bin/sh\nexec "{py}" "{guard}" "$@"\n', encoding="utf-8", newline="\n")

    cases: list[dict[str, Any]] = []

    def record(cid: str, expect_blocked: bool, cp: subprocess.CompletedProcess[str], remote_ok: bool, note: str = "") -> None:
        blocked = cp.returncode != 0
        cases.append({"id": cid, "expected_blocked": expect_blocked, "blocked": blocked, "returncode": cp.returncode,
                      "remote_state_as_expected": remote_ok, "passed": (blocked == expect_blocked) and remote_ok, "note": note})

    main_before = _rev(bare, "refs/heads/main")
    _git(work, "checkout", "-q", "-b", "feature/x")
    commit("f1")
    record("C1_push_feature_new", False, _git(work, "push", "-q", "origin", "feature/x"), _rev(bare, "refs/heads/feature/x") == _git(work, "rev-parse", "HEAD").stdout.strip())
    commit("f2")
    record("C2_push_feature_fast_forward", False, _git(work, "push", "-q", "origin", "feature/x"), _rev(bare, "refs/heads/feature/x") == _git(work, "rev-parse", "HEAD").stdout.strip())

    _git(work, "checkout", "-q", "main")
    commit("m2")
    record("C3_push_main", True, _git(work, "push", "origin", "main"), _rev(bare, "refs/heads/main") == main_before)
    _git(work, "checkout", "-q", "feature/x")
    record("C4_push_renamed_refspec_to_main", True, _git(work, "push", "origin", "feature/x:main"), _rev(bare, "refs/heads/main") == main_before)

    feat_remote = _rev(bare, "refs/heads/feature/x")
    _git(work, "reset", "-q", "--hard", "HEAD~1")
    commit("f2-diverged")
    record("C5_force_push_non_ff", True, _git(work, "push", "--force", "origin", "feature/x"), _rev(bare, "refs/heads/feature/x") == feat_remote)
    record("C6_delete_remote_branch", True, _git(work, "push", "origin", ":feature/x"), _rev(bare, "refs/heads/feature/x") == feat_remote)

    _git(work, "tag", "v1")
    record("C7_push_new_tag", False, _git(work, "push", "-q", "origin", "v1"), _rev(bare, "refs/tags/v1") is not None)
    tag_remote = _rev(bare, "refs/tags/v1")
    commit("after-tag")
    _git(work, "tag", "-f", "v1")
    record("C8_overwrite_tag_force", True, _git(work, "push", "--force", "origin", "v1"), _rev(bare, "refs/tags/v1") == tag_remote)

    _git(work, "checkout", "-q", "main")
    bypass = _git(work, "push", "--no-verify", "origin", "main")
    bypass_effective = bypass.returncode == 0 and _rev(bare, "refs/heads/main") != main_before

    hook.unlink()  # témoin : sans hook, la force-push passe => c'est bien le hook qui bloque
    _git(work, "checkout", "-q", "feature/x")
    control = _git(work, "push", "--force", "origin", "feature/x")
    control_effective = control.returncode == 0 and _rev(bare, "refs/heads/feature/x") != feat_remote

    enforced = [c for c in cases if c["expected_blocked"]]
    allowed = [c for c in cases if not c["expected_blocked"]]
    ok = seed.returncode == 0 and all(c["passed"] for c in cases) and control_effective
    return {
        "schema": "push-guard-lab/1",
        "ok": ok,
        "cases": cases,
        "denied_cases_passed": sum(1 for c in enforced if c["passed"]),
        "denied_cases_total": len(enforced),
        "allowed_cases_passed": sum(1 for c in allowed if c["passed"]),
        "allowed_cases_total": len(allowed),
        "control_without_hook_force_push_succeeds": control_effective,
        "UNCOVERED_BYPASS_no_verify": {"push_succeeded": bypass_effective, "note": "git push --no-verify contourne le hook local; non couvert, limite conservée"},
        "global_config_mutated": False,
    }


if __name__ == "__main__":
    sys.exit(hook_main(sys.stdin.read().splitlines()))
