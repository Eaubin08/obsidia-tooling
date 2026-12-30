"""Moteur de graphe patrimonial et structurel LOT15 (Graphify) — sans duplication d'obsidia-tooling."""
from __future__ import annotations

import datetime
import hashlib
import json
import pathlib
from collections import defaultdict, deque
from typing import Any

import obsidia_tooling as ot


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _canonical_hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_patrimonial_graph(
    *,
    root: pathlib.Path,
    source_rel: str,
    runtime_roots: tuple[str, ...] = ("moteur",),
    attested_edges: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Construit un graphe typé (noeuds, arêtes, composantes, centralité) en réutilisant obsidia-tooling v0.4.8."""
    snap = ot.build_runtime_snapshot(root=root, runtime_roots=runtime_roots)
    scan = ot.scan_heritage_source(source_rel, root=root, runtime_roots=runtime_roots, snapshot=snap)
    index = {"sources": {source_rel: scan}}
    candidates = ot.compute_inter_pack_candidates(index, limit=200)

    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    for entry in scan.get("py_entries", []):
        rel = entry.get("rel_path") or entry.get("path") or ""
        if not rel:
            continue
        nid = f"mod:{rel}"
        nodes[nid] = {
            "node_id": nid,
            "kind": "module",
            "category": "CAT29",
            "norm_sha256": entry.get("norm_sha256"),
            "status": entry.get("status"),
        }

    # Arêtes candidates issues de l'AST (jamais promues ATTESTED_FUNCTIONAL sans preuve d'exécution)
    for c in candidates:
        src = f"mod:{c.get('source_file', c.get('caller_file', 'unknown'))}"
        dst = f"sym:{c.get('symbol', c.get('callee', 'unknown'))}"
        if src not in nodes:
            nodes[src] = {"node_id": src, "kind": "module", "category": "CAT29"}
        if dst not in nodes:
            nodes[dst] = {"node_id": dst, "kind": "symbol", "category": "CAT35"}
        edges.append({
            "source": src,
            "target": dst,
            "relation": "CANDIDATE_CALL_OR_REF",
            "attestation_status": "CANDIDATE_NOT_ATTESTED",
            "category": "CAT37",
        })

    # Arêtes fonctionnelles attestées (LOT08_TER / LOT12 / LOT13)
    for ae in (attested_edges or []):
        s_id = ae["source"]
        t_id = ae["target"]
        if s_id not in nodes:
            nodes[s_id] = {"node_id": s_id, "kind": "organ", "category": "CAT35"}
        if t_id not in nodes:
            nodes[t_id] = {"node_id": t_id, "kind": "organ", "category": "CAT35"}
        edges.append({
            "source": s_id,
            "target": t_id,
            "relation": ae.get("relation", "ATTESTED_FLOW"),
            "attestation_status": "ATTESTED_FUNCTIONAL",
            "category": "CAT31",
        })

    graph = {
        "schema": "lot15/patrimonial-graph/1",
        "built_at": _utc_now(),
        "source_rel": source_rel,
        "categories": ["CAT28", "CAT29", "CAT31", "CAT33", "CAT34", "CAT35", "CAT36", "CAT37"],
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes": nodes,
        "edges": edges,
        "metrics": compute_graph_metrics(nodes, edges),
        "llm_calls": 0,
    }
    graph["graph_signature_sha256"] = _canonical_hash({"nodes": sorted(nodes.keys()), "edge_count": len(edges)})
    return graph


def compute_graph_metrics(nodes: dict[str, dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    adj: dict[str, set[str]] = defaultdict(set)
    deg: dict[str, int] = defaultdict(int)
    directed: dict[str, list[str]] = defaultdict(list)

    for e in edges:
        u, v = e["source"], e["target"]
        adj[u].add(v)
        adj[v].add(u)
        directed[u].append(v)
        deg[u] += 1
        deg[v] += 1

    # Composantes connexes (non orientées)
    visited: set[str] = set()
    components: list[list[str]] = []
    for nid in sorted(nodes):
        if nid in visited:
            continue
        comp: list[str] = []
        q = deque([nid])
        visited.add(nid)
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nxt in sorted(adj.get(cur, set())):
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        components.append(comp)

    # Détection de cycles (orientée)
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    has_cycle = False

    def _dfs(u: str) -> None:
        nonlocal has_cycle
        state[u] = 1
        for v in directed.get(u, []):
            st = state.get(v, 0)
            if st == 1:
                has_cycle = True
            elif st == 0:
                _dfs(v)
        state[u] = 2

    for nid in sorted(nodes):
        if state.get(nid, 0) == 0:
            _dfs(nid)

    top_hubs = sorted(
        [{"node_id": k, "degree": deg.get(k, 0)} for k in nodes],
        key=lambda x: (-x["degree"], x["node_id"]),
    )[:10]

    return {
        "connected_components_count": len(components),
        "has_directed_cycle": has_cycle,
        "attested_edges_count": sum(1 for e in edges if e.get("attestation_status") == "ATTESTED_FUNCTIONAL"),
        "candidate_edges_count": sum(1 for e in edges if e.get("attestation_status") == "CANDIDATE_NOT_ATTESTED"),
        "top_hubs": top_hubs,
    }
