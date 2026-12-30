"""Persistent off-runtime heritage indexing, AST/SHA-256 comparison, inter-pack mapping & batch copy tool (V4).

Generic core (raw + normalized SHA-256, schema-versioned mtime/size incremental cache,
live-updated snapshot during multi-batch copy, inter-pack candidate producer-consumer links,
non-Python asset inventory, no-overwrite guard, resume tracking) separated from Brody config.
"""
from __future__ import annotations

import ast
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

# ── Brody-specific configuration ──────────────────────────────────────────────
ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = ROOT / "F10_RF_HERITAGE_INDEX.json"
BRODY_RUNTIME_ROOTS: tuple[str, ...] = ("brody", "app", "apps", "periphery", "translator")
BRODY_DATA_EXTS: set[str] = {
    ".json", ".jsonl", ".csv", ".tsv", ".sqlite", ".sqlite3", ".db",
    ".txt", ".md", ".gz", ".yaml", ".yml", ".toml", ".npy", ".npz", ".pkl", ".mat",
}
AST_CACHE_VERSION = 4


# ── Generic heritage core ─────────────────────────────────────────────────────
def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalized_text(raw: bytes) -> str:
    return raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")


def _norm_sha256(raw: bytes) -> str:
    return hashlib.sha256(_normalized_text(raw).encode("utf-8")).hexdigest()


def classify_heritage_role(path_str: str, is_data: bool = False) -> str:
    """Classify a file into project source, third-party env, cache, installer, harness/test, or data."""
    if is_data:
        return "HISTORICAL_DATA"
    norm = path_str.replace("\\", "/").lower()
    parts = set(norm.split("/"))
    name = norm.rsplit("/", 1)[-1]
    if parts & {"site-packages", "dist-packages", "node_modules", ".venv", "venv"} or "/lib/site-packages/" in norm:
        return "THIRD_PARTY_ENV"
    if parts & {"__pycache__", ".pytest_cache"} or name.endswith((".pyc", ".pyo")):
        return "CACHE_OR_GENERATED"
    if name.startswith(("install_", "rollback_", "tpl_install", "tpl_rollback")):
        return "INSTALLER"
    if name.startswith("test_") or "tests" in parts or "harness" in name or name.endswith("_runner.py"):
        return "HARNESS_OR_TEST"
    return "PROJECT_SOURCE"


def ast_structural_summary(text: str) -> dict[str, Any]:
    """Extract top-level defs, all imports (incl. conditional), and call targets."""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return {"syntax_error": f"{exc.msg}:{exc.lineno}", "classes": [], "functions": [], "imports": [], "calls": []}
    classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
    functions = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    imports: set[str] = set()
    calls: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                calls.add(node.func.id)
                if node.func.id == "import_module" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    imported_modules.add(node.args[0].value)
            elif isinstance(node.func, ast.Attribute):
                calls.add(node.func.attr)
                if node.func.attr == "import_module" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    imported_modules.add(node.args[0].value)
    return {
        "ast_version": AST_CACHE_VERSION,
        "classes": classes,
        "functions": functions,
        "imports": sorted(imports),
        "calls": sorted(calls)[:80],
    }


def _register_in_snapshot(snap: dict[str, Any], rel: str, raw: bytes) -> None:
    snap["by_sha"].setdefault(_sha256_bytes(raw), []).append(rel)
    snap["by_norm_sha"].setdefault(_norm_sha256(raw), []).append(rel)
    snap["by_name"].setdefault(Path(rel).name, []).append(rel)
    mod = rel[:-3].replace("/", ".")
    snap["modules"].add(mod[:-9] if mod.endswith(".__init__") else mod)


def build_runtime_snapshot(
    root: Path | None = None,
    runtime_roots: tuple[str, ...] = BRODY_RUNTIME_ROOTS,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    root = root or ROOT
    snap: dict[str, Any] = {"by_sha": {}, "by_norm_sha": {}, "by_name": {}, "modules": set(), "unreadable": []}
    for top in runtime_roots:
        tp = root / top
        if not tp.exists():
            continue
        for p in tp.rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            rel = str(p.relative_to(root)).replace("\\", "/")
            try:
                _register_in_snapshot(snap, rel, p.read_bytes())
            except OSError as exc:
                snap["unreadable"].append({"path": rel, "error": str(exc)})
    snap["snapshot_elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return snap


def classify_dependencies(imports: list[str], runtime_modules: set[str]) -> dict[str, list[str]]:
    stdlib = set(sys.stdlib_module_names)
    resolved, external_stdlib, unresolved = [], [], []
    for imp in imports:
        top = imp.split(".")[0]
        if imp in runtime_modules or any(m.startswith(imp + ".") or imp.startswith(m + ".") for m in runtime_modules if "." in m):
            resolved.append(imp)
        elif top in stdlib:
            external_stdlib.append(imp)
        else:
            unresolved.append(imp)
    return {"resolved_internal": resolved, "external_stdlib": external_stdlib, "unresolved": unresolved}


def scan_heritage_source(
    source_rel: str,
    *,
    root: Path | None = None,
    runtime_roots: tuple[str, ...] = BRODY_RUNTIME_ROOTS,
    data_exts: set[str] = BRODY_DATA_EXTS,
    snapshot: dict[str, Any] | None = None,
    prev_source_entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    root = root or ROOT
    src = root / source_rel
    if not src.exists():
        raise FileNotFoundError(source_rel)
    snap = snapshot or build_runtime_snapshot(root, runtime_roots)
    by_sha, by_norm_sha, by_name, rt_mods = snap["by_sha"], snap["by_norm_sha"], snap["by_name"], snap["modules"]
    prev_by_path = {
        e["path"]: e for e in (prev_source_entry or {}).get("py_entries", [])
        if e.get("ast_version") == AST_CACHE_VERSION and "mtime_ns" in e
    }

    py_entries, data_entries = [], []
    reused_cache = 0
    for p in sorted(src.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        st = p.stat()
        if p.suffix == ".py":
            prev = prev_by_path.get(rel)
            if prev and prev.get("mtime_ns") == st.st_mtime_ns and prev.get("size") == st.st_size:
                sha, nsha = prev["sha256"], prev["norm_sha256"]
                ast_info = {k: prev[k] for k in ("ast_version", "classes", "functions", "imports", "calls") if k in prev}
                reused_cache += 1
            else:
                raw = p.read_bytes()
                sha, nsha = _sha256_bytes(raw), _norm_sha256(raw)
                ast_info = ast_structural_summary(_normalized_text(raw))
            status = (
                "EXACT_SHA_IN_RUNTIME" if sha in by_sha else
                "NORM_MATCH_IN_RUNTIME" if nsha in by_norm_sha else
                "SAME_NAME_DIVERGENT" if p.name in by_name else
                "MISSING_FROM_RUNTIME"
            )
            role = classify_heritage_role(rel, is_data=False)
            py_entries.append({
                "path": rel, "name": p.name, "sha256": sha, "norm_sha256": nsha,
                "mtime_ns": st.st_mtime_ns, "size": st.st_size, "status": status, "role": role,
                "runtime_matches": (by_sha.get(sha) or by_norm_sha.get(nsha) or by_name.get(p.name, [])[:3]),
                "dependencies": classify_dependencies(ast_info.get("imports", []), rt_mods),
                **ast_info,
            })
        elif p.suffix.lower() in data_exts:
            data_entries.append({"path": rel, "name": p.name, "sha256": _sha256_bytes(p.read_bytes()), "bytes": st.st_size, "role": "HISTORICAL_DATA"})

    def_index: dict[str, str] = {}
    for e in py_entries:
        for fn in e.get("functions", []) + e.get("classes", []):
            def_index.setdefault(fn, e["path"])
    candidate_links = [
        {"consumer": e["path"], "symbol": c, "producer": def_index[c], "relation_status": "CANDIDATE_NOT_ATTESTED"}
        for e in py_entries for c in e.get("calls", [])
        if c in def_index and def_index[c] != e["path"]
    ][:100]

    role_counts: dict[str, int] = {}
    for e in py_entries:
        r = e.get("role", "PROJECT_SOURCE")
        role_counts[r] = role_counts.get(r, 0) + 1
    if data_entries:
        role_counts["HISTORICAL_DATA"] = len(data_entries)

    counts = {
        "total_py": len(py_entries),
        "exact_sha": sum(1 for e in py_entries if e["status"] == "EXACT_SHA_IN_RUNTIME"),
        "norm_match": sum(1 for e in py_entries if e["status"] == "NORM_MATCH_IN_RUNTIME"),
        "same_name_divergent": sum(1 for e in py_entries if e["status"] == "SAME_NAME_DIVERGENT"),
        "missing_from_runtime": sum(1 for e in py_entries if e["status"] == "MISSING_FROM_RUNTIME"),
        "associated_data_files": len(data_entries),
        "role_counts": role_counts,
        "candidate_producer_consumer_links": len(candidate_links),
        "reused_ast_cache": reused_cache,
        "scan_elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
    return {"source": source_rel, "counts": counts, "py_entries": py_entries, "data_entries": data_entries, "candidate_links": candidate_links}


def compute_provenance_map(index: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Preserve all historical campaign memberships for every norm_sha256 across packs."""
    prov: dict[str, dict[str, Any]] = {}
    for src_key, rep in index.get("sources", {}).items():
        for e in rep.get("py_entries", []):
            nsha = e.get("norm_sha256")
            if not nsha:
                continue
            slot = prov.setdefault(nsha, {"name": e["name"], "runtime_matches": list(e.get("runtime_matches", [])), "memberships": []})
            slot["memberships"].append({"pack": src_key, "path": e["path"], "status": e["status"]})
    return prov


def compute_inter_pack_candidates(index: dict[str, Any], limit: int = 150) -> list[dict[str, Any]]:
    """Build inter-pack candidate producer->consumer links (explicitly non-attested)."""
    global_defs: dict[str, tuple[str, str]] = {}
    for src_key, rep in index.get("sources", {}).items():
        for e in rep.get("py_entries", []):
            for sym in e.get("functions", []) + e.get("classes", []):
                if len(sym) > 4:
                    global_defs.setdefault(sym, (src_key, e["path"]))
    links: list[dict[str, Any]] = []
    for src_key, rep in index.get("sources", {}).items():
        for e in rep.get("py_entries", []):
            for c in e.get("calls", []):
                hit = global_defs.get(c)
                if hit and hit[0] != src_key:
                    links.append({
                        "consumer_pack": src_key, "consumer": e["path"],
                        "symbol": c, "producer_pack": hit[0], "producer": hit[1],
                        "relation_status": "CANDIDATE_NOT_ATTESTED",
                    })
                    if len(links) >= limit:
                        return links
    return links


def copy_faithful_batch(
    source_rel: str,
    dest_rel: str,
    *,
    root: Path | None = None,
    runtime_roots: tuple[str, ...] = BRODY_RUNTIME_ROOTS,
    data_exts: set[str] = BRODY_DATA_EXTS,
    include_data: bool = True,
    only_missing_or_divergent: bool = True,
    exclude_roles: tuple[str, ...] | set[str] = (),
    dry_run: bool = False,
    snapshot: dict[str, Any] | None = None,
    index: dict[str, Any] | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    root = root or ROOT
    snap = snapshot or build_runtime_snapshot(root, runtime_roots)
    prev_entry = (index or {}).get("sources", {}).get(source_rel)
    report = scan_heritage_source(source_rel, root=root, runtime_roots=runtime_roots, data_exts=data_exts, snapshot=snap, prev_source_entry=prev_entry)
    src_root, dst_root = root / source_rel, root / dest_rel
    excluded_set = set(exclude_roles)
    copied_py, copied_data, skipped_match, skipped_filtered, refused_overwrite = 0, 0, 0, 0, 0
    for entry in report["py_entries"]:
        if entry.get("role") in excluded_set:
            skipped_filtered += 1
            continue
        if only_missing_or_divergent and entry["status"] in ("EXACT_SHA_IN_RUNTIME", "NORM_MATCH_IN_RUNTIME"):
            skipped_match += 1
            continue
        src_f, out_f = root / entry["path"], dst_root / (root / entry["path"]).relative_to(src_root)
        if out_f.exists() and _norm_sha256(out_f.read_bytes()) != entry["norm_sha256"]:
            refused_overwrite += 1
            continue
        out_bytes = _normalized_text(src_f.read_bytes()).encode("utf-8")
        if not dry_run:
            out_f.parent.mkdir(parents=True, exist_ok=True)
            out_f.write_bytes(out_bytes)
            _register_in_snapshot(snap, str(out_f.relative_to(root)).replace("\\", "/"), out_bytes)
        copied_py += 1
    if copied_py > 0 and not dry_run:
        dst_root.mkdir(parents=True, exist_ok=True)
        for sub in [dst_root] + [d for d in dst_root.rglob("*") if d.is_dir()]:
            init = sub / "__init__.py"
            if not init.exists():
                init.write_text("# Reunified historical heritage package.\n", encoding="utf-8")
    if include_data:
        for d_entry in report["data_entries"]:
            src_d, out_d = root / d_entry["path"], dst_root / (root / d_entry["path"]).relative_to(src_root)
            if out_d.exists() and _sha256_bytes(out_d.read_bytes()) != d_entry["sha256"]:
                refused_overwrite += 1
                continue
            if not dry_run:
                out_d.parent.mkdir(parents=True, exist_ok=True)
                out_d.write_bytes(src_d.read_bytes())
            copied_data += 1
    if index is not None and not dry_run:
        index["sources"][source_rel] = report
        index.setdefault("completed_batches", {})[source_rel] = dest_rel
        index["inter_pack_candidate_links"] = compute_inter_pack_candidates(index)
        index["provenance_by_norm_sha_count"] = len(compute_provenance_map(index))
        index["provenance_by_norm_sha"] = compute_provenance_map(index)
    return {
        "dry_run": dry_run,
        "copied_py": copied_py, "copied_data": copied_data, "skipped_match": skipped_match,
        "skipped_filtered": skipped_filtered, "refused_overwrite": refused_overwrite,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2), "dest": dest_rel,
    }


def compute_heritage_coverage_report(
    index: dict[str, Any],
    *,
    root: Path | None = None,
    candidate_roots: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Compute scope-explicit heritage coverage, role breakdown, storage metrics, and pending dirs."""
    sources = index.get("sources", {})
    completed = index.get("completed_batches", {})
    status_counts: dict[str, int] = {}
    role_counts: dict[str, int] = {}
    py_bytes = 0
    third_party_bytes = 0
    data_bytes = 0
    data_count = 0
    total_scan_ms = 0.0
    for rep in sources.values():
        total_scan_ms += float(rep.get("counts", {}).get("scan_elapsed_ms", 0.0))
        for e in rep.get("py_entries", []):
            st = e.get("status", "UNKNOWN")
            status_counts[st] = status_counts.get(st, 0) + 1
            r = e.get("role", "PROJECT_SOURCE")
            role_counts[r] = role_counts.get(r, 0) + 1
            sz = int(e.get("size", 0))
            py_bytes += sz
            if r == "THIRD_PARTY_ENV":
                third_party_bytes += sz
        for d in rep.get("data_entries", []):
            data_count += 1
            data_bytes += int(d.get("bytes", 0))
    if data_count:
        role_counts["HISTORICAL_DATA"] = data_count
    pending: list[str] = []
    if root is not None and candidate_roots:
        known = set(sources) | set(completed)
        for cr in candidate_roots:
            cp = root / cr
            if not cp.exists():
                continue
            for sub in sorted(cp.iterdir()):
                if sub.is_dir():
                    rel = str(sub.relative_to(root)).replace("\\", "/")
                    if rel not in known:
                        pending.append(rel)
    disk_free = shutil.disk_usage(root or Path(".")).free
    return {
        "indexed_sources": len(sources),
        "completed_batches": len(completed),
        "total_py_entries": sum(status_counts.values()),
        "py_status_counts": status_counts,
        "total_data_entries": data_count,
        "role_counts": role_counts,
        "unique_norm_sha_provenances": len(index.get("provenance_by_norm_sha", {})),
        "inter_pack_candidate_links": len(index.get("inter_pack_candidate_links", [])),
        "storage_metrics": {
            "indexed_py_bytes": py_bytes,
            "indexed_data_bytes": data_bytes,
            "third_party_bytes": third_party_bytes,
            "free_disk_bytes": disk_free,
            "total_scan_ms": round(total_scan_ms, 2),
        },
        "pending_unindexed_dirs": pending,
    }


def refresh_coverage_against_snapshot(
    index: dict[str, Any],
    snapshot: dict[str, Any],
    *,
    exclude_roles: tuple[str, ...] | set[str] = ("THIRD_PARTY_ENV", "CACHE_OR_GENERATED"),
) -> dict[str, Any]:
    """Recompute live post-restitution coverage and deduplicated unique-content gaps without re-reading sources."""
    by_sha = snapshot.get("by_sha", {})
    by_nsha = snapshot.get("by_norm_sha", {})
    by_name = snapshot.get("by_name", {})
    excluded_set = set(exclude_roles)
    pre_counts: dict[str, int] = {}
    live_counts: dict[str, int] = {}
    unique_live: dict[str, str] = {}
    excluded_unique: set[str] = set()
    missing_samples: list[dict[str, str]] = []
    for src_key, rep in index.get("sources", {}).items():
        for e in rep.get("py_entries", []):
            pre_st = e.get("status", "UNKNOWN")
            pre_counts[pre_st] = pre_counts.get(pre_st, 0) + 1
            sha, nsha, name = e.get("sha256", ""), e.get("norm_sha256", ""), e.get("name", "")
            live_st = (
                "EXACT_SHA_IN_RUNTIME" if sha in by_sha else
                "NORM_MATCH_IN_RUNTIME" if nsha in by_nsha else
                "SAME_NAME_DIVERGENT" if name in by_name else
                "MISSING_FROM_RUNTIME"
            )
            live_counts[live_st] = live_counts.get(live_st, 0) + 1
            if e.get("role") in excluded_set:
                if nsha:
                    excluded_unique.add(nsha)
                continue
            if nsha and nsha not in unique_live:
                unique_live[nsha] = live_st
                if live_st == "MISSING_FROM_RUNTIME" and len(missing_samples) < 50:
                    missing_samples.append({"source": src_key, "path": e["path"], "role": e.get("role", "PROJECT_SOURCE")})
    u_counts: dict[str, int] = {}
    for st in unique_live.values():
        u_counts[st] = u_counts.get(st, 0) + 1
    return {
        "pre_restitution_status_counts": pre_counts,
        "live_runtime_status_counts": live_counts,
        "unique_norm_sha_total_non_excluded": len(unique_live),
        "unique_norm_sha_excluded_roles": len(excluded_unique),
        "unique_norm_sha_live_status_counts": u_counts,
        "missing_non_excluded_samples": missing_samples,
    }


def analyze_structural_reunification(
    *,
    root: Path | None = None,
    runtime_roots: tuple[str, ...] = BRODY_RUNTIME_ROOTS,
    heritage_markers: tuple[str, ...] = (),
    sample_limit: int = 50,
) -> dict[str, Any]:
    """Compare AST signatures, body hashes, and call sites between active runtime and heritage subtrees."""
    t0 = time.perf_counter()
    root = root or ROOT
    markers = set(heritage_markers)
    rt_defs: dict[str, list[dict[str, Any]]] = {}
    hg_defs: dict[str, list[dict[str, Any]]] = {}
    rt_calls: set[str] = set()
    for top in runtime_roots:
        tp = root / top
        if not tp.exists():
            continue
        for fp in tp.rglob("*.py"):
            if "__pycache__" in fp.parts:
                continue
            rel = str(fp.relative_to(root)).replace("\\", "/")
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8-sig", errors="replace"))
            except (OSError, SyntaxError):
                continue
            is_hg = bool(set(rel.split("/")) & markers)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    name = node.name
                    if name.startswith("_") or len(name) <= 4:
                        continue
                    sig = [a.arg for a in node.args.args] if hasattr(node, "args") else [m.name for m in node.body if isinstance(m, ast.FunctionDef)]
                    bhash = hashlib.sha256(ast.dump(node).encode("utf-8")).hexdigest()[:16]
                    entry = {"path": rel, "kind": type(node).__name__, "sig": sig, "body_hash": bhash}
                    (hg_defs if is_hg else rt_defs).setdefault(name, []).append(entry)
            if not is_hg:
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        if isinstance(node.func, ast.Name):
                            rt_calls.add(node.func.id)
                        elif isinstance(node.func, ast.Attribute):
                            rt_calls.add(node.func.attr)
    absent_from_rt = [k for k in hg_defs if k not in rt_defs and not k.startswith("test_")]
    body_divergent = [
        k for k, v in hg_defs.items()
        if k in rt_defs and not k.startswith("test_")
        and not ({e["body_hash"] for e in rt_defs[k]} & {e["body_hash"] for e in v})
    ]
    uncalled_rt = [k for k in rt_defs if k not in rt_calls and not k.startswith("test_")]
    return {
        "runtime_symbol_count": len(rt_defs),
        "heritage_symbol_count": len(hg_defs),
        "absent_from_runtime_count": len(absent_from_rt),
        "body_divergent_count": len(body_divergent),
        "uncalled_runtime_count": len(uncalled_rt),
        "absent_from_runtime_samples": sorted(absent_from_rt)[:sample_limit],
        "body_divergent_samples": sorted(body_divergent)[:sample_limit],
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }


def _extract_ast_relations(tree: ast.AST) -> dict[str, Any]:
    """Extract qualified imports, aliases, __all__ exports, and call targets from an AST."""
    imported_modules: set[str] = set()
    imported_symbols: dict[str, str] = {}
    calls: set[str] = set()
    exports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imported_modules.add(a.name)
                imported_symbols[a.asname or a.name.split(".")[0]] = a.name
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod:
                imported_modules.add(mod)
            for a in node.names:
                imported_symbols[a.asname or a.name] = f"{mod}.{a.name}" if mod else a.name
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                calls.add(node.func.id)
                if node.func.id == "import_module" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    imported_modules.add(node.args[0].value)
            elif isinstance(node.func, ast.Attribute):
                calls.add(node.func.attr)
                if node.func.attr == "import_module" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    imported_modules.add(node.args[0].value)
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            exports.add(elt.value)
    return {"imported_modules": imported_modules, "imported_symbols": imported_symbols, "calls": calls, "exports": exports}


def build_reunification_queue(
    *,
    root: Path | None = None,
    runtime_roots: tuple[str, ...] = BRODY_RUNTIME_ROOTS,
    heritage_roots: tuple[str, ...] = (),
    heritage_markers: tuple[str, ...] = (),
    exclude_paths_containing: tuple[str, ...] = ("__pycache__", "/backups/", "/site-packages/"),
    min_absent_symbols: int = 1,
    already_queued_sources: set[str] | tuple[str, ...] = (),
    classifier: Any = None,
) -> dict[str, Any]:
    """Build a persistent deduplicated reunification queue with AST-resolved imports/calls & variant preservation."""
    t0 = time.perf_counter()
    root = root or ROOT
    markers, already_set = set(heritage_markers), set(already_queued_sources)
    rt_defs: dict[str, set[str]] = {}
    rt_relations: dict[str, dict[str, Any]] = {}
    for top in runtime_roots:
        tp = root / top
        if not tp.exists():
            continue
        for fp in tp.rglob("*.py"):
            if "__pycache__" in fp.parts:
                continue
            rel = str(fp.relative_to(root)).replace("\\", "/")
            if set(rel.split("/")) & markers:
                continue
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8-sig", errors="replace"))
            except (OSError, SyntaxError):
                continue
            rt_relations[rel] = _extract_ast_relations(tree)
            for n in tree.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.name.startswith("_") and len(n.name) > 4:
                    rt_defs.setdefault(n.name, set()).add(hashlib.sha256(ast.dump(n).encode("utf-8")).hexdigest()[:16])

    items: list[dict[str, Any]] = []
    seen_variants: set[tuple[Any, ...]] = set()
    by_state: dict[str, int] = {}
    for hr in heritage_roots or runtime_roots:
        hp = root / hr
        if not hp.exists():
            continue
        for fp in sorted(hp.rglob("*.py")):
            rel = str(fp.relative_to(root)).replace("\\", "/")
            if rel in already_set or any(b in rel for b in exclude_paths_containing):
                continue
            if fp.name.startswith(("test_", "run_", "verify_", "audit_", "check_")):
                continue
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8-sig", errors="replace"))
            except (OSError, SyntaxError):
                continue
            mod_name = rel[:-3].replace("/", ".")
            absent, divergent, body_hashes, all_syms = [], [], [], []
            for n in tree.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.name.startswith("_") and not n.name.startswith("test_") and len(n.name) > 5:
                    all_syms.append(n.name)
                    bh = hashlib.sha256(ast.dump(n).encode("utf-8")).hexdigest()[:16]
                    body_hashes.append(bh)
                    if n.name not in rt_defs:
                        absent.append(n.name)
                    elif bh not in rt_defs[n.name]:
                        divergent.append(n.name)
            if len(absent) < min_absent_symbols and not divergent:
                continue
            variant_key = (tuple(absent[:4]), tuple(body_hashes[:4])) if absent else (fp.stem, tuple(divergent[:3]), tuple(body_hashes[:3]))
            if variant_key in seen_variants:
                continue
            seen_variants.add(variant_key)
            imported_by, exported_by, called_by = [], [], []
            sym_set = set(all_syms)
            for rt_path, rel_info in rt_relations.items():
                mod_hit = any(m == mod_name or m.endswith("." + fp.stem) for m in rel_info["imported_modules"]) or any(v.startswith(mod_name) or f".{fp.stem}." in v for v in rel_info["imported_symbols"].values())
                sym_call = bool(sym_set & rel_info["calls"])
                if mod_hit:
                    if rt_path.endswith("__init__.py") and (sym_set & rel_info["exports"] or not sym_set):
                        exported_by.append(rt_path)
                    else:
                        imported_by.append(rt_path)
                if mod_hit and sym_call:
                    called_by.append(rt_path)
            callers = sorted(set(imported_by + exported_by + called_by))
            if classifier is not None:
                ens, owner, base_state = classifier(rel, callers)
            else:
                ens, owner = hr, hr
                base_state = "RUNTIME_CONNECTED" if (called_by or imported_by) else ("EXPORTED" if exported_by else "SOURCE_PRESENT")
            by_state[base_state] = by_state.get(base_state, 0) + 1
            items.append({
                "source": rel, "stem": fp.stem, "module": mod_name, "ensemble": ens, "native_owner": owner,
                "absent_symbols": absent[:15], "divergent_symbols": divergent[:15],
                "imported_by": imported_by[:5], "exported_by": exported_by[:5], "called_by": called_by[:5],
                "active_callers": callers[:5], "state": base_state,
            })
    return {"total_items": len(items), "by_state": by_state, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2), "items": items}


def verify_manifest_replay(manifest: dict[str, str], *, root: Path | None = None) -> dict[str, Any]:
    """Verify a {rel_path: expected_sha256} transfer manifest by deterministic replay hashing."""
    root = root or ROOT
    verified, mismatched, missing = 0, [], []
    for rel, expected in manifest.items():
        fp = root / rel
        if not fp.is_file():
            missing.append(rel)
            continue
        actual = _sha256_bytes(fp.read_bytes())
        if actual != expected:
            mismatched.append({"path": rel, "expected": expected, "actual": actual})
        else:
            verified += 1
    return {
        "status": "REPLAY_VERIFIED" if not mismatched and not missing else "REPLAY_MISMATCH",
        "verified": verified, "mismatched": mismatched, "missing": missing,
    }


def extract_attested_import_edges(
    *,
    root: Path | None = None,
    runtime_roots: tuple[str, ...] = BRODY_RUNTIME_ROOTS,
    exclude_markers: tuple[str, ...] = (),
) -> list[dict[str, str]]:
    """Extract AST-attested module import edges ({from, to, relation}) compatible with LOT15 Graphify."""
    root = root or ROOT
    markers = set(exclude_markers)
    mod_to_rel: dict[str, str] = {}
    parsed: list[tuple[str, dict[str, Any]]] = []
    for top in runtime_roots:
        tp = root / top
        if not tp.exists():
            continue
        for fp in tp.rglob("*.py"):
            if "__pycache__" in fp.parts:
                continue
            rel = str(fp.relative_to(root)).replace("\\", "/")
            if markers and (set(rel.split("/")) & markers):
                continue
            mod = rel[:-3].replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[:-9]
            mod_to_rel[mod] = rel
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8-sig", errors="replace"))
            except (OSError, SyntaxError):
                continue
            parsed.append((rel, _extract_ast_relations(tree)))
    edges: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for src_rel, rel_info in parsed:
        for imp in rel_info["imported_modules"]:
            tgt = mod_to_rel.get(imp)
            if tgt and tgt != src_rel and (src_rel, tgt) not in seen:
                seen.add((src_rel, tgt))
                edges.append({"source": src_rel, "target": tgt, "relation": "ATTESTED_IMPORT"})
    return edges


def _load_index(index_path: Path = INDEX_PATH) -> dict[str, Any]:
    if index_path.exists():
        idx = json.loads(index_path.read_text(encoding="utf-8"))
        idx["schema"] = "F10_RF_HERITAGE_INDEX_V4"
        return idx
    return {"schema": "F10_RF_HERITAGE_INDEX_V4", "sources": {}, "completed_batches": {}}


def _save_index(idx: dict[str, Any], index_path: Path = INDEX_PATH) -> None:
    index_path.write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "scan"
    idx = _load_index()
    snap = build_runtime_snapshot()
    if cmd == "scan":
        rep = scan_heritage_source(sys.argv[2], snapshot=snap, prev_source_entry=idx["sources"].get(sys.argv[2]))
        idx["sources"][sys.argv[2]] = rep
        idx["inter_pack_candidate_links"] = compute_inter_pack_candidates(idx)
        idx["provenance_by_norm_sha"] = compute_provenance_map(idx)
        _save_index(idx)
        print(json.dumps({"snapshot_ms": snap["snapshot_elapsed_ms"], **rep["counts"]}, ensure_ascii=False))
    elif cmd == "copy":
        res = copy_faithful_batch(sys.argv[2], sys.argv[3], snapshot=snap, index=idx)
        _save_index(idx)
        print(json.dumps({"snapshot_ms": snap["snapshot_elapsed_ms"], **res}, ensure_ascii=False))
    elif cmd == "batch-copy":
        pairs = [arg.split("=", 1) for arg in sys.argv[2:]]
        results = [copy_faithful_batch(s, d, snapshot=snap, index=idx) for s, d in pairs]
        _save_index(idx)
        print(json.dumps({"snapshot_ms": snap["snapshot_elapsed_ms"], "batches": len(results), "copied_py": sum(r["copied_py"] for r in results), "copied_data": sum(r["copied_data"] for r in results), "skipped_match": sum(r["skipped_match"] for r in results), "refused_overwrite": sum(r["refused_overwrite"] for r in results), "inter_pack_links": len(idx.get("inter_pack_candidate_links", []))}, ensure_ascii=False))
