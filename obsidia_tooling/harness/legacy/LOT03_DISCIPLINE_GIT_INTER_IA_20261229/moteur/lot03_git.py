#!/usr/bin/env python3
"""Deterministic, local-first Git campaign inventory and checkpoint CLI."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

VERSION = "0.1.0"
CATEGORIES = ("source", "composant_fonctionnel", "test", "preuve", "recherche", "rapport", "recu", "configuration", "archive", "donnee", "temporaire", "cache", "inconnu")
ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
CONFIG_PATH = Path(__file__).with_name("config.json")


class GitError(RuntimeError):
    pass


def run_git(repo: str | Path, *args: str, check: bool = True, timeout: int = 20) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV, timeout=timeout)
    if check and p.returncode:
        raise GitError(f"git {' '.join(args)}: {p.stderr.strip() or p.stdout.strip()} (code {p.returncode})")
    return p


def lines(s: str) -> list[str]:
    return s.splitlines() if s else []


def inventory(repo: str | Path, query_remote: bool = False) -> dict:
    original = str(Path(repo).resolve())
    try:
        root = run_git(original, "rev-parse", "--show-toplevel").stdout.strip()
    except (GitError, OSError, subprocess.TimeoutExpired) as e:
        return {"schema": "lot03/inventory/1", "requested_path": original, "classification": "inaccessible", "error": str(e), "complete": False}
    def g(*a: str, check: bool = True) -> str:
        return run_git(root, *a, check=check).stdout.rstrip("\n")
    gitdir = g("rev-parse", "--absolute-git-dir")
    branch = g("symbolic-ref", "--quiet", "--short", "HEAD", check=False) or None
    head = g("rev-parse", "--verify", "HEAD", check=False) or None
    status = g("status", "--porcelain=v2", "-z", "--untracked-files=all")
    # -z records contain paths separately for rename/copy. Preserve all records as raw entries.
    recs = status.split("\0") if status else []
    tracked = []; modified = []; staged = []; untracked = []; deleted = []; renamed = []; conflicts = []
    i = 0
    while i < len(recs):
        r = recs[i]; i += 1
        if not r: continue
        kind = r[:1]
        if kind == "?": untracked.append(r[2:]); continue
        if kind == "u":
            path = r.split(" ", 10)[-1]; conflicts.append(path); tracked.append(path); modified.append(path); continue
        if kind == "1":
            f = r.split(" ", 8); xy = f[1]; path = f[8] if len(f) > 8 else r
        elif kind == "2":
            f = r.split(" ", 9); xy = f[1]; path = f[9] if len(f) > 9 else r
            renamed.append(path)
            if i < len(recs): i += 1
        else: continue
        tracked.append(path)
        if xy[0] != ".": staged.append(path)
        if xy[1] != ".": modified.append(path)
        if "D" in xy: deleted.append(path)
    remotes = {}
    for name in lines(g("remote",)):
        fetch = g("remote", "get-url", name, check=False)
        push = g("remote", "get-url", "--push", name, check=False)
        fetch = re.sub(r"(://)[^/@]+@", r"\1[REDACTED]@", fetch)
        push = re.sub(r"(://)[^/@]+@", r"\1[REDACTED]@", push)
        remotes[name] = {"fetch_url": fetch, "push_url": push}
    upstream = g("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}", check=False) or None
    upstream_ahead = upstream_behind = None
    if upstream:
        counts = g("rev-list", "--left-right", "--count", f"HEAD...{upstream}", check=False).split()
        if len(counts) == 2: upstream_ahead, upstream_behind = map(int, counts)
    branches = lines(g("for-each-ref", "--format=%(refname:short)", "refs/heads"))
    remote_branches = lines(g("for-each-ref", "--format=%(refname:short)", "refs/remotes"))
    local_commits = lines(g("rev-list", "HEAD", "--not", upstream, check=False)) if upstream and head else None
    ignored = [x for x in g("ls-files", "--others", "--ignored", "--exclude-standard", "-z").split("\0") if x]
    tags = []
    for row in lines(g("for-each-ref", "--format=%(refname:short)%09%(objectname)%09%(objecttype)%09%(*objectname)", "refs/tags")):
        f = row.split("\t"); tags.append({"name": f[0], "object": f[1], "kind": "annotated" if len(f) > 2 and f[2] == "tag" else "lightweight", "target": f[3] if len(f) > 3 and f[3] else f[1]})
    stash = lines(g("stash", "list", "--format=%gd%x09%H%x09%s", check=False))
    worktrees_raw = g("worktree", "list", "--porcelain", check=False).splitlines()
    worktrees = []; cur = {}
    for line in worktrees_raw + [""]:
        if not line:
            if cur: worktrees.append(cur); cur = {}
        else:
            k, _, v = line.partition(" "); cur[k] = v or True
    submodules = lines(g("submodule", "status", "--recursive", check=False))
    git_state = []
    for n in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "rebase-merge", "rebase-apply", "sequencer"):
        if (Path(gitdir) / n).exists(): git_state.append(n)
    remote_state = {"queried": False, "refs": None, "error": None}
    if query_remote and remotes:
        remote_state["queried"] = True; remote_state["refs"] = {}
        for name in remotes:
            p = run_git(root, "ls-remote", "--heads", "--tags", name, check=False, timeout=15)
            if p.returncode: remote_state["error"] = p.stderr.strip() or f"exit {p.returncode}"
            else: remote_state["refs"][name] = [x.split("\t", 1) for x in lines(p.stdout) if "\t" in x]
    conflicted = bool(conflicts or any(x.startswith(("UU", "AA", "DD", "AU", "UA", "DU", "UD")) for x in lines(g("status", "--short"))))
    if conflicted: classification = "conflict"
    elif git_state: classification = "operation_in_progress"
    elif not remotes: classification = "no_remote" if not modified and not staged and not untracked else "modified_no_remote"
    elif branch and not upstream: classification = "no_upstream"
    elif upstream and (upstream_ahead or upstream_behind): classification = "unsynchronized"
    elif modified or staged or untracked: classification = "modified"
    elif query_remote and remote_state["error"]: classification = "remote_unknown"
    else: classification = "clean"
    conditions = []
    if modified or staged or untracked: conditions.append("modified")
    if not remotes: conditions.append("no_remote")
    if remotes and branch and not upstream: conditions.append("no_upstream")
    if upstream and (upstream_ahead or upstream_behind): conditions.append("unsynchronized")
    if conflicted: conditions.append("conflict")
    if git_state: conditions.append("operation_in_progress")
    if query_remote and remote_state["error"]: conditions.append("remote_unknown")
    return {"schema": "lot03/inventory/1", "version": VERSION, "root": str(Path(root).resolve()), "git_dir": gitdir, "repository_id": hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode()).hexdigest()[:16], "machine": platform.node(), "branch": branch, "detached_head": branch is None, "head": head, "remotes": remotes, "upstream": upstream, "upstream_ahead": upstream_ahead, "upstream_behind": upstream_behind, "local_commits_not_in_upstream": local_commits, "worktrees": worktrees, "submodules": submodules, "tracked_status_paths": sorted(set(tracked)), "modified": sorted(set(modified)), "staged": sorted(set(staged)), "untracked": sorted(set(untracked)), "ignored_untracked": sorted(set(ignored)), "deleted": sorted(set(deleted)), "renamed": sorted(set(renamed)), "conflicts": sorted(set(conflicts)), "stash": stash, "local_branches": branches, "known_remote_branches": remote_branches, "local_tags": tags, "remote_state": remote_state, "git_operations": git_state, "classification": classification, "conditions": conditions, "complete": True}


def classify(path: str) -> str:
    p = path.replace("\\", "/").lower(); name = p.rsplit("/", 1)[-1]
    if any(x in p for x in ("__pycache__", "/.pytest_cache/", "/node_modules/")) or name.endswith((".pyc", ".tmp", ".swp")): return "cache" if "cache" in p or ".pyc" in name else "temporaire"
    if any(x in name for x in ("receipt", "recu", "reçu")): return "recu"
    if any(x in p for x in ("component", "composant", "/runtime/")): return "composant_fonctionnel"
    if any(x in p for x in ("test", "spec")): return "test"
    if any(x in p for x in ("proof", "preuve", "evidence", "qualification")): return "preuve"
    if any(x in name for x in ("report", "rapport", "readme")) or name.endswith((".md", ".rst")): return "rapport"
    if any(x in p for x in ("research", "recherche", "paper")): return "recherche"
    if name.endswith((".zip", ".7z", ".tar", ".gz")): return "archive"
    if any(x in p for x in ("data", "dataset", "donnee", "donnée")): return "donnee"
    if name.startswith((".", "config")) or name.endswith((".toml", ".ini", ".yaml", ".yml")): return "configuration"
    if name.endswith((".py", ".rs", ".js", ".ts", ".ps1", ".sh", ".go", ".java")): return "source"
    if name.endswith((".json", ".csv", ".txt")): return "inconnu"
    return "inconnu"


def classify_untracked(repo: str | Path, paths: list[str] | None = None) -> list[dict]:
    inv = inventory(repo); root = Path(inv["root"]); selected = paths if paths is not None else inv.get("untracked", [])
    out = []
    for rel in selected:
        p = root / rel
        try: size = p.stat().st_size
        except OSError: size = None
        out.append({"path": rel, "category": classify(rel), "bytes": size, "provenance": "unknown", "campaign": None, "recommendation": "leave_pending", "reason": "Classification heuristic only; no file is staged or deleted.", "final_state": "untracked"})
    return out


def save_json(path: str | Path, value: dict) -> None:
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def pre_run(repo: str | Path, out: str | Path, campaign: str, run_id: str | None = None, ai_environment: str | None = None, session: str | None = None) -> dict:
    inv = inventory(repo, query_remote=True)
    value = {"schema": "lot03/pre-run/1", "campaign_id": campaign, "run_id": run_id or str(uuid.uuid4()), "captured_at": dt.datetime.now().astimezone().isoformat(), "machine": platform.node(), "session": session or os.environ.get("LOT03_SESSION_ID"), "ai_environment": ai_environment or os.environ.get("LOT03_AI_ENV", "unknown"), "repository": inv, "preexisting": {k: inv.get(k) for k in ("modified", "staged", "untracked", "stash", "head")}, "concurrent_interventions": "not independently discoverable; registry is advisory", "interference_assessed": False}
    save_json(out, value); return value


def checkpoint(repo: str | Path, files: list[str], campaign: str, stage: str, message: str, dry_run: bool) -> dict:
    inv = inventory(repo)
    if not inv.get("complete"): raise GitError("Repository inaccessible")
    if inv["conflicts"] or inv["git_operations"]: raise GitError("Git conflict or operation in progress; no mutation attempted")
    if not files: raise GitError("Empty selection")
    for f in files:
        p = Path(inv["root"]) / f
        if not p.exists() and not p.is_symlink(): raise GitError(f"Selected path absent: {f}")
    before = run_git(repo, "diff", "--cached", "--name-only", "-z").stdout.split("\0")
    before = [x for x in before if x]
    overlap = set(before) & set(files)
    if overlap: raise GitError("Selected path is already staged by prior work: " + ", ".join(sorted(overlap)))
    cmd = ["add", "--"] + files
    if dry_run: return {"operation": "checkpoint", "dry_run": True, "selected": files, "preexisting_index": before, "commit_message": f"{campaign}: {stage} {message}"}
    run_git(repo, *cmd)
    staged = [x for x in run_git(repo, "diff", "--cached", "--name-only", "-z").stdout.split("\0") if x]
    allowed = set(before) | set(files)
    if set(staged) - allowed: raise GitError("Index contains paths outside explicit selection; refusing commit")
    if not (run_git(repo, "diff", "--cached", "--quiet", check=False).returncode): raise GitError("Refusing empty commit")
    run_git(repo, "-c", "user.name=LOT03 Git Discipline", "-c", "user.email=lot03@localhost", "commit", "--only", "-m", f"{campaign}: {stage} {message}", "--", *files)
    return {"operation": "checkpoint", "dry_run": False, "selected": files, "preexisting_index": before, "committed_paths": sorted(set(staged) - set(before)), "head": run_git(repo, "rev-parse", "HEAD").stdout.strip()}


def sync_plan(repo: str | Path, remote: str | None = None, tag: str | None = None) -> dict:
    inv = inventory(repo, query_remote=True); remote = remote or next(iter(inv.get("remotes", {})), None)
    if not remote: return {"action": "none", "reason": "no remote", "inventory": inv}
    refs = (inv.get("remote_state", {}).get("refs") or {}).get(remote)
    if inv.get("remote_state", {}).get("error"): return {"action": "none", "reason": "remote inaccessible", "error": inv["remote_state"]["error"]}
    if tag:
        local = {x["name"]: x for x in inv["local_tags"]}.get(tag)
        remote_ref = next((x for x in refs or [] if x[1] in (f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}")), None)
        if not local: return {"action": "none", "reason": "local tag absent"}
        return {"action": "push_tag" if not remote_ref else "inspect_tag_divergence", "remote": remote, "tag": tag, "local_target": local["target"], "remote_ref": remote_ref}
    branch = inv.get("branch"); local_head = inv.get("head")
    remote_head = next((sha for sha, ref in refs or [] if ref == f"refs/heads/{branch}"), None) if branch else None
    relation = "unknown"
    if local_head and not remote_head: relation = "new_remote_branch"
    elif local_head and remote_head == local_head: relation = "synchronized"
    elif local_head and remote_head:
        remote_object_known = run_git(repo, "cat-file", "-e", f"{remote_head}^{{commit}}", check=False).returncode == 0
        if not remote_object_known: relation = "unknown"
        else:
            remote_is_ancestor = run_git(repo, "merge-base", "--is-ancestor", remote_head, local_head, check=False).returncode == 0
            local_is_ancestor = run_git(repo, "merge-base", "--is-ancestor", local_head, remote_head, check=False).returncode == 0
            relation = "ahead" if remote_is_ancestor else "behind" if local_is_ancestor else "divergent"
    return {"action": "push_branch" if branch and local_head else "none", "remote": remote, "branch": branch, "upstream": inv.get("upstream"), "ahead": inv.get("upstream_ahead"), "behind": inv.get("upstream_behind"), "remote_refs_queried": refs is not None, "remote_head": remote_head, "remote_relation": relation}


def create_tag(repo: str | Path, name: str, message: str | None = None) -> dict:
    if not name or "freeze" in name.casefold(): raise GitError("Empty tag or Freeze tag without an explicit decision")
    if run_git(repo, "check-ref-format", f"refs/tags/{name}", check=False).returncode: raise GitError("Invalid tag name")
    if run_git(repo, "show-ref", "--verify", "--quiet", f"refs/tags/{name}", check=False).returncode == 0: raise GitError("Tag already exists; refusing to move it")
    args = ["tag"]
    if message is not None: args += ["-a", name, "-m", message]
    else: args += [name]
    run_git(repo, *args)
    return next(x for x in inventory(repo)["local_tags"] if x["name"] == name)


def sync(repo: str | Path, remote: str, branch: str | None, tag: str | None, dry_run: bool) -> dict:
    inv = inventory(repo, query_remote=True)
    if inv["classification"] in ("conflict", "operation_in_progress", "inaccessible"): raise GitError("Unsafe Git state")
    if not inv["remote_state"]["queried"] or inv["remote_state"]["error"]: raise GitError("Remote state not verified")
    remote_url = inv.get("remotes", {}).get(remote, {}).get("push_url", "")
    # A child-process push would bypass native command hooks. Limit this LOT03
    # executor to local laboratory remotes; external pushes stay native/tool-gated.
    if "://" in remote_url and not remote_url.lower().startswith("file://"):
        raise GitError("External push disabled: native hooks must observe and authorize the Git command")
    local_remote = Path(remote_url[7:] if remote_url.lower().startswith("file://") else remote_url)
    if not local_remote.exists(): raise GitError("Push target is not an existing local laboratory remote")
    if not tag:
        plan = sync_plan(repo, remote)
        if plan.get("remote_relation") not in ("ahead", "new_remote_branch", "synchronized"):
            raise GitError("Remote branch is " + str(plan.get("remote_relation")) + "; automatic push refused")
    # Fail closed on common high-confidence credential formats in objects being sent.
    if tag:
        target = next((x["target"] for x in inv["local_tags"] if x["name"] == tag), None)
        commits = [target] if target else []
    else:
        target_branch = branch or inv["branch"]
        remote_ref = f"refs/remotes/{remote}/{target_branch}"
        revspec = ["rev-list", "HEAD", "--not", remote_ref] if run_git(repo, "show-ref", "--verify", "--quiet", remote_ref, check=False).returncode == 0 else ["rev-list", "HEAD"]
        commits = lines(run_git(repo, *revspec, check=False).stdout)
    secret_rx = re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16})\b")
    for commit_id in commits:
        blob = run_git(repo, "show", "--format=", "--binary", commit_id, check=False).stdout.encode("utf-8", errors="replace")
        if secret_rx.search(blob): raise GitError(f"Potential credential in outgoing commit {commit_id[:12]}; push refused")
    args = ["push", remote, f"refs/tags/{tag}:refs/tags/{tag}" if tag else f"HEAD:refs/heads/{branch or inv['branch']}"]
    if tag and any(x["name"] == tag for x in inv["local_tags"]):
        refs = inv["remote_state"]["refs"].get(remote, [])
        if any(ref == f"refs/tags/{tag}" for _, ref in refs): raise GitError("Tag already exists remotely; refusing to move it")
    if dry_run: return {"dry_run": True, "argv": args}
    p = run_git(repo, *args, check=False, timeout=60)
    if p.returncode: raise GitError(p.stderr.strip() or p.stdout.strip())
    return {"dry_run": False, "argv": args, "output": p.stderr.strip() or p.stdout.strip()}


def post_run(repo: str | Path, pre_file: str | Path, out: str | Path) -> dict:
    pre = json.loads(Path(pre_file).read_text(encoding="utf-8")); final = inventory(repo, query_remote=True); before = pre["repository"]
    value = {"schema": "lot03/post-run/1", "campaign_id": pre["campaign_id"], "run_id": pre["run_id"], "captured_at": dt.datetime.now().astimezone().isoformat(), "pre_head": before.get("head"), "post_head": final.get("head"), "delta": {k: sorted(set(final.get(k, [])) - set(before.get(k, []))) for k in ("modified", "staged", "untracked", "deleted", "renamed")}, "preexisting": pre.get("preexisting"), "final_inventory": final}
    save_json(out, value); return value


def verify_receipt(path: str | Path) -> list[str]:
    d = json.loads(Path(path).read_text(encoding="utf-8-sig")); errors = []
    required = ("schema", "campaign_id", "run_id", "state", "tests", "evidence", "next_action")
    errors += [f"missing {k}" for k in required if k not in d]
    if d.get("state") == "COMPLETED" and (d.get("restes") or any(x.get("result") != "PASS" for x in d.get("tests", [])) or not d.get("evidence")): errors.append("COMPLETED has remaining work, non-PASS test, or no evidence")
    for e in d.get("evidence", []):
        p = Path(e.get("path", ""))
        if not p.is_file(): errors.append(f"evidence absent: {p}"); continue
        if e.get("sha256") and hashlib.sha256(p.read_bytes()).hexdigest() != e["sha256"]: errors.append(f"evidence hash mismatch: {p}")
    return errors


def scope_collisions(registry: dict) -> list[dict]:
    sessions = registry.get("sessions", [])
    out = []
    for i, a in enumerate(sessions):
        for b in sessions[i+1:]:
            overlap = sorted(set(a.get("paths", [])) & set(b.get("paths", [])))
            if overlap: out.append({"sessions": [a.get("id"), b.get("id")], "paths": overlap})
    return out


def lock_status(lock_dir: str | Path) -> dict:
    p = Path(lock_dir); owner = p / "owner.json"
    if not p.exists(): return {"exists": False, "stale": False}
    try: data = json.loads(owner.read_text(encoding="utf-8"))
    except (OSError, ValueError): return {"exists": True, "stale": None, "reason": "owner record absent or invalid; manual review required"}
    same_machine = data.get("machine") == platform.node()
    alive = True
    if same_machine:
        try: os.kill(int(data["pid"]), 0)
        except (OSError, ValueError, KeyError): alive = False
    stale = same_machine and not alive
    return {"exists": True, "stale": stale, "same_machine": same_machine, "owner": data, "reason": "local owner process absent" if stale else "owner may still be active; no automatic removal"}


def acquire_lock(lock_dir: str | Path, campaign_id: str, run_id: str, paths: list[str], reclaim_stale: bool = False) -> dict:
    p = Path(lock_dir); p.parent.mkdir(parents=True, exist_ok=True)
    owner = {"campaign_id": campaign_id, "run_id": run_id, "machine": platform.node(), "pid": os.getpid(), "paths": paths, "heartbeat": dt.datetime.now().astimezone().isoformat()}
    try: p.mkdir()
    except FileExistsError:
        if not reclaim_stale: raise GitError("Lock exists; explicit stale-lock review required")
        guard = p.with_name(p.name + ".reclaim")
        try: guard.mkdir()  # serializes cooperative stale-lock recovery
        except FileExistsError: raise GitError("Stale-lock recovery is already in progress or needs manual review")
        try:
            status = lock_status(p)  # re-check after taking the recovery guard
            if status.get("stale") is not True: raise GitError("Lock is not provably stale: " + status["reason"])
            archive = p.with_name(p.name + ".stale." + uuid.uuid4().hex[:8])
            os.replace(p, archive)  # preserve stale evidence; never delete it
            p.mkdir()
            owner["reclaimed_lock"] = str(archive)
        finally:
            guard.rmdir()
    (p / "owner.json").write_text(json.dumps(owner, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return owner


def heartbeat_lock(lock_dir: str | Path, run_id: str) -> dict:
    p = Path(lock_dir); owner = json.loads((p / "owner.json").read_text(encoding="utf-8"))
    if owner.get("run_id") != run_id or owner.get("machine") != platform.node() or owner.get("pid") != os.getpid(): raise GitError("Lock ownership mismatch")
    owner["heartbeat"] = dt.datetime.now().astimezone().isoformat()
    (p / "owner.json").write_text(json.dumps(owner, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return owner


def release_lock(lock_dir: str | Path, run_id: str) -> str:
    p = Path(lock_dir); owner = json.loads((p / "owner.json").read_text(encoding="utf-8"))
    if owner.get("run_id") != run_id or owner.get("machine") != platform.node() or owner.get("pid") != os.getpid(): raise GitError("Lock ownership mismatch")
    archive = p.with_name(p.name + ".released." + uuid.uuid4().hex[:8]); os.replace(p, archive)
    return str(archive)


def credit_reserve_state(remaining_pct: float | None, reserve_pct: float = 8.0) -> str:
    if not 0 <= reserve_pct <= 100: raise ValueError("reserve_pct must be between 0 and 100")
    if remaining_pct is None: return "UNKNOWN"
    if not 0 <= remaining_pct <= 100: raise ValueError("remaining_pct must be between 0 and 100")
    return "STOP_AT_RESERVE" if remaining_pct <= reserve_pct else "CONTINUE"


def checkpoint_due(signals: dict, config: dict) -> list[str]:
    rules = config.get("checkpoint_triggers", {})
    keys = ("functional_stage_complete", "imminent_interruption", "model_changed", "context_saturation", "quota_near_reserve")
    due = [k for k in keys if rules.get(k, True) and signals.get(k) is True]
    count_limit = rules.get("changed_paths_threshold")
    if isinstance(count_limit, int) and signals.get("changed_paths", 0) >= count_limit: due.append("changed_paths_threshold")
    minutes = rules.get("elapsed_minutes")
    if isinstance(minutes, (int, float)) and signals.get("elapsed_minutes", 0) >= minutes: due.append("elapsed_minutes")
    return due


def human_output(value) -> str:
    if isinstance(value, dict):
        preferred = ("classification", "conditions", "root", "branch", "head", "upstream", "remote_relation", "action", "reserve_percent", "overall", "error")
        keys = [k for k in preferred if k in value] + [k for k in value if k not in preferred]
        return "\n".join(f"{k}: {value[k] if not isinstance(value[k], (dict, list)) else json.dumps(value[k], ensure_ascii=False)}" for k in keys)
    if isinstance(value, list): return "\n".join(json.dumps(x, ensure_ascii=False) for x in value) if value else "(aucun)"
    return str(value)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__); fmt=ap.add_mutually_exclusive_group(); fmt.add_argument("--json", action="store_true", help="JSON output (default)"); fmt.add_argument("--human", action="store_true", help="Readable output")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("inventory", "status", "tags"): p=sp.add_parser(name); p.add_argument("repo"); p.add_argument("--remote", action="store_true")
    p=sp.add_parser("classify-untracked"); p.add_argument("repo"); p.add_argument("paths", nargs="*")
    p=sp.add_parser("pre-run"); p.add_argument("repo"); p.add_argument("--out", required=True); p.add_argument("--campaign", required=True); p.add_argument("--run-id"); p.add_argument("--ai", choices=["claude-code","codex","agy","script"]); p.add_argument("--session")
    p=sp.add_parser("checkpoint"); p.add_argument("repo"); p.add_argument("--campaign", required=True); p.add_argument("--stage", required=True); p.add_argument("--message", required=True); p.add_argument("--files", nargs="+", required=True); p.add_argument("--dry-run", action="store_true")
    p=sp.add_parser("sync-plan"); p.add_argument("repo"); p.add_argument("--remote"); p.add_argument("--tag")
    p=sp.add_parser("sync"); p.add_argument("repo"); p.add_argument("--remote", required=True); p.add_argument("--branch"); p.add_argument("--tag"); p.add_argument("--dry-run", action="store_true")
    p=sp.add_parser("tag-create"); p.add_argument("repo"); p.add_argument("name"); p.add_argument("--message")
    p=sp.add_parser("post-run"); p.add_argument("repo"); p.add_argument("--pre", required=True); p.add_argument("--out", required=True)
    p=sp.add_parser("receipt"); p.add_argument("receipt")
    p=sp.add_parser("verify"); p.add_argument("receipt")
    p=sp.add_parser("resume"); p.add_argument("checkpoint")
    p=sp.add_parser("lock"); p.add_argument("path"); p.add_argument("action",choices=["inspect","acquire","heartbeat","release"]); p.add_argument("--campaign",default="LOT03"); p.add_argument("--run-id",required=True); p.add_argument("--paths",nargs="*",default=[]); p.add_argument("--reclaim-stale",action="store_true")
    p=sp.add_parser("credits"); p.add_argument("--window",action="append",default=[],help="WINDOW=REMAINING_PERCENT; repeat per quota window"); p.add_argument("--reserve-pct",type=float)
    p=sp.add_parser("checkpoint-due"); p.add_argument("signals_json")
    a=ap.parse_args(argv)
    try:
        if a.cmd in ("inventory", "status", "tags"): out=inventory(a.repo, a.remote)
        elif a.cmd == "classify-untracked": out=classify_untracked(a.repo, a.paths or None)
        elif a.cmd == "pre-run": out=pre_run(a.repo, a.out, a.campaign, a.run_id, a.ai, a.session)
        elif a.cmd == "checkpoint": out=checkpoint(a.repo,a.files,a.campaign,a.stage,a.message,a.dry_run)
        elif a.cmd == "sync-plan": out=sync_plan(a.repo,a.remote,a.tag)
        elif a.cmd == "sync": out=sync(a.repo,a.remote,a.branch,a.tag,a.dry_run)
        elif a.cmd == "tag-create": out=create_tag(a.repo,a.name,a.message)
        elif a.cmd == "post-run": out=post_run(a.repo,a.pre,a.out)
        elif a.cmd in ("receipt", "verify"):
            errs=verify_receipt(a.receipt); out={"valid": not errs,"errors":errs}; print(human_output(out) if a.human else json.dumps(out,ensure_ascii=False,indent=2)); return 0 if not errs else 1
        elif a.cmd == "resume": out=json.loads(Path(a.checkpoint).read_text(encoding="utf-8"))
        elif a.cmd == "lock":
            if a.action == "inspect": out=lock_status(a.path)
            elif a.action == "acquire": out=acquire_lock(a.path,a.campaign,a.run_id,a.paths,a.reclaim_stale)
            elif a.action == "heartbeat": out=heartbeat_lock(a.path,a.run_id)
            else: out={"released_to":release_lock(a.path,a.run_id)}
        elif a.cmd == "credits":
            reserve = a.reserve_pct
            if reserve is None:
                try: reserve=float(json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["credit_reserve_percent"])
                except (OSError,ValueError,KeyError,TypeError): reserve=8.0
            windows={}
            for item in a.window:
                key,sep,val=item.partition("=")
                if not sep: raise ValueError("window must be NAME=PERCENT")
                windows[key]=credit_reserve_state(float(val),reserve)
            out={"reserve_percent":reserve,"windows":windows,"overall":"UNKNOWN" if not windows else ("STOP_AT_RESERVE" if "STOP_AT_RESERVE" in windows.values() else "CONTINUE"),"quota_source":"explicit caller-supplied values only; no quota API queried"}
        elif a.cmd == "checkpoint-due":
            config=json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig")); signals=json.loads(Path(a.signals_json).read_text(encoding="utf-8-sig")); due=checkpoint_due(signals,config); out={"checkpoint_due":bool(due),"triggers":due,"note":"Advisory only; no commit is created by this command."}
        print(human_output(out) if a.human else json.dumps(out,ensure_ascii=False,indent=2)); return 0 if not isinstance(out,dict) or out.get("complete",True) else 2
    except (GitError, OSError, ValueError, json.JSONDecodeError, subprocess.TimeoutExpired) as e:
        print(json.dumps({"error":str(e)},ensure_ascii=False),file=sys.stderr); return 2


if __name__ == "__main__": raise SystemExit(main())
