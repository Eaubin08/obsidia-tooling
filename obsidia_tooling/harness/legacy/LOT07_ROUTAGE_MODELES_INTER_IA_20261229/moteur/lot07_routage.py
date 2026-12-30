#!/usr/bin/env python3
"""LOT 07 : routage déterministe des modèles, de l'effort et des réserves de crédits.

Une décision est une recommandation : ce moteur ne lance aucun modèle et n'appelle aucune API.
Les LOT 03 à 06 sont importés en place, sans modification ; le LOT 05 reste l'autorité des responsabilités.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Callable

VERSION = "0.1.0"
ROOT = Path(__file__).resolve().parents[1]
L6_PATH = ROOT.parent / "LOT06_PERSISTANCE_INTER_IA_20261229" / "moteur" / "lot06_reprise.py"
SCHEMA = "lot07/store/1"


def _load_lot06() -> Any:
    spec = importlib.util.spec_from_file_location("lot06_engine", L6_PATH); mod = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode; sys.dont_write_bytecode = True
    try: spec.loader.exec_module(mod)
    finally: sys.dont_write_bytecode = previous
    return mod


L6 = _load_lot06(); L5 = L6.L5
Refused = L5.Refused
stamp, sha, dumps, when, canon, seal, sealed, envelope, amend, no_secret = L5.stamp, L5.sha, L5.dumps, L5.when, L6.canon, L6.seal, L6.sealed, L6.envelope, L6.amend, L6.no_secret

KINDS = ("providers", "capabilities", "models", "tasks", "quotas", "routes", "observations", "results", "changes")
PROVIDERS = ("claude-code", "codex", "agy", "local")
CAPABILITY_STATES = ("DOCUMENTED", "DETECTED", "TESTED", "USABLE", "UNAVAILABLE", "UNKNOWN")
AVAILABILITY = ("AVAILABLE_VERIFIED", "AVAILABLE_DECLARED", "UNAVAILABLE", "DEPRECATED", "UNKNOWN")
WINDOWS = ("session", "rolling_5h", "daily", "weekly", "monthly", "model_specific", "other")
RESERVE_ORDER = ("EXHAUSTED", "RESERVE_REACHED", "PREPARE_HANDOFF", "UNKNOWN", "NORMAL")
LEVELS = ("LOW", "MEDIUM", "HIGH", "VERY_HIGH", "UNKNOWN")
CRITICALITY = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
FALLBACKS = ("MODEL_UNAVAILABLE", "EFFORT_UNAVAILABLE", "QUOTA_REACHED", "QUOTA_UNKNOWN", "PROVIDER_DOWN", "CAPABILITY_MISSING", "DETERMINISTIC_AVAILABLE", "CHANTIER_SUSPENDED")


class Store(L6.Store):
    """Écriture protégée du LOT 06 (mutex et remplacement atomique du LOT 05), schéma propre."""

    def __init__(self, path: str | Path, chantiers: str | Path, rules: str | Path | None = None, persistance: str | Path | None = None, dry_run: bool = False, expected: int | None = None, timeout: float | None = None):
        super().__init__(path, chantiers, dry_run, expected, timeout)
        self.rules_path = Path(rules or ROOT / "moteur" / "regles.json"); self.persistance = Path(persistance or ROOT / "persistance.json")

    def empty(self) -> dict[str, Any]: return {"schema": SCHEMA, **{k: {} for k in KINDS}, "journal": []}

    def read(self) -> dict[str, Any]:
        if not self.path.is_file(): return self.empty()
        d = json.loads(L5.patient(self.path.read_bytes).decode("utf-8-sig"))
        if d.get("schema") != SCHEMA: raise Refused("schéma de registre de routage non pris en charge")
        return d

    def check_objects(self, d: dict[str, Any]) -> None:
        bad = [o["id"] for k in KINDS for o in d[k].values() if not sealed(o)]
        if bad: raise Refused(f"registre modifié hors protection, objets altérés : {bad[:5]}")

    def rules(self) -> dict[str, Any]:
        r = json.loads(self.rules_path.read_text(encoding="utf-8-sig"))
        if r.get("schema") != "lot07/rules/1": raise Refused("schéma de règles inconnu")
        if r["reserve_percent"] < 8: raise Refused("la réserve ne peut pas descendre sous 8 %")
        return r


def get(d: dict[str, Any], kind: str, ident: str) -> dict[str, Any]:
    if ident not in d[kind]: raise Refused(f"{kind} : identifiant inconnu {ident}")
    return d[kind][ident]


def put(d: dict[str, Any], kind: str, ident: str, chantier: str, provenance: str, state: str, **body: Any) -> dict[str, Any]:
    d[kind][ident] = envelope(kind.rstrip("s"), ident, chantier, None, None, provenance, state, **body); return d[kind][ident]


def age_seconds(text: str) -> float: return (L5.now() - when(text)).total_seconds()


# --- Fournisseurs et capacités ----------------------------------------------------------

def provider_register(st: Store, ident: str, vendor: str, subscription: str, source: str) -> dict[str, Any]:
    if ident not in PROVIDERS: raise Refused(f"environnement inconnu : {ident}")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        old = d["providers"].get(ident)
        if old:
            if (old["vendor"], old["subscription"]) != (vendor, subscription): raise Refused(f"fournisseur {ident} déjà déclaré autrement")
            return old
        return put(d, "providers", ident, "*", source, "DECLARED", vendor=vendor, subscription=subscription)
    return st.mutate("provider-register", "cli", record)


def capability_set(d: dict[str, Any], provider: str, name: str, state: str, evidence: str, proof: dict[str, str] | None = None, version: str | None = None) -> dict[str, Any]:
    if state not in CAPABILITY_STATES: raise Refused(f"état de capacité inconnu : {state}")
    if state in ("TESTED", "USABLE") and not proof: raise Refused(f"{state} exige une preuve d'essai")
    ident = f"{provider}:{name}"; old = d["capabilities"].get(ident)
    body = dict(provider=provider, name=name, evidence=evidence, proof=proof, cli_version=version, observed_at=stamp())
    if old:
        # Une observation plus faible n'efface pas un essai : seule l'indisponibilité le remplace.
        if old["state"] in ("TESTED", "USABLE") and state in ("DOCUMENTED", "DETECTED"): return old
        return amend(old, state=state, **body)
    return put(d, "capabilities", ident, "*", evidence[:200], state, **body)


HELP_FLAGS = {
    "claude-code": {"model_select": r"--model\b", "effort_select": r"--effort\b", "resume": r"--resume\b", "fallback_model": r"--fallback-model\b", "delegation": r"--agents?\b"},
    "codex": {"model_select": r"--model\b", "effort_select": r"model_reasoning_effort", "resume": r"^\s+resume\b", "model_list": r"^\s+models\s+Render", "non_interactive": r"^\s+exec\b"},
    "agy": {"model_select": r"--model\b", "effort_select": r"--effort\b", "resume": r"--resume\b", "model_list": r"^\s+models\b", "quota_read": r"^\s+usage\b", "delegation": r"^\s+agents\b"},
}
HELP_CALLS = {"claude-code": [["--help"]], "codex": [["--help"], ["exec", "--help"], ["debug", "--help"]], "agy": [["--help"]]}


def run_native(command: list[str], args: list[str], timeout: int = 60) -> str | None:
    """Commande en lecture seule d'une CLI installée ; aucune invite n'est envoyée à un modèle."""
    import shutil
    exe = shutil.which(command[0]) or command[0]
    try: r = subprocess.run([exe, *command[1:], *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired): return None
    return (r.stdout + "\n" + r.stderr) if r.returncode == 0 else None


def provider_inventory(st: Store, provider: str, command: list[str] | None = None) -> dict[str, Any]:
    if provider not in HELP_FLAGS: raise Refused(f"aucun inventaire natif pour {provider}")
    command = command or [{"claude-code": "claude"}.get(provider, provider)]
    version = run_native(command, ["--version"]); texts = [run_native(command, a) for a in HELP_CALLS[provider]]; text = "\n".join(t for t in texts if t)
    found = {name: ("UNKNOWN" if not text else "DETECTED" if re.search(rx, text, re.M) else "UNAVAILABLE") for name, rx in HELP_FLAGS[provider].items()}

    def record(d: dict[str, Any]) -> dict[str, Any]:
        for name, state in found.items():
            if state == "UNKNOWN" and f"{provider}:{name}" in d["capabilities"]: continue
            capability_set(d, provider, name, state, f"aide de {command[-1]}", version=(version or "").strip().splitlines()[0] if version else None)
        return {"id": provider, "version": version.strip().splitlines()[0] if version else None, "reachable": bool(text), "capabilities": {n: d["capabilities"].get(f"{provider}:{n}", {}).get("state", "UNKNOWN") for n in found}}
    return st.mutate("provider-inventory", provider, record)


# --- Modèles ----------------------------------------------------------------------------

def model_register(st: Store, provider: str, native_id: str, name: str, family: str, source: str, tier: int | None = None, efforts: list[str] | None = None, cost: int | None = None, cost_basis: str | None = None, context: int | None = None, restrictions: list[str] | None = None, capabilities: list[str] | None = None, availability: str = "UNKNOWN", quota_group: str | None = None, confidence: str = "declared", hidden: bool = False, effort_ids: dict[str, str] | None = None) -> dict[str, Any]:
    if provider not in PROVIDERS: raise Refused(f"environnement inconnu : {provider}")
    if availability not in AVAILABILITY: raise Refused(f"disponibilité inconnue : {availability}")
    if availability == "AVAILABLE_VERIFIED": raise Refused("AVAILABLE_VERIFIED exige une preuve : utiliser model-availability")
    if tier not in (None, 1, 2, 3): raise Refused("niveau du modèle : 1, 2, 3 ou absent")
    ident = f"{provider}:{native_id}"
    body = dict(provider=provider, native_id=native_id, name=name, family=family.casefold(), tier=tier, efforts=efforts or [], effort_ids=effort_ids or {}, relative_cost=cost, cost_basis=cost_basis if cost is not None else None, measured_cost=None, context_max=context, restrictions=restrictions or [], capabilities=capabilities or [], quota_group=quota_group or provider, confidence=confidence, hidden=hidden, observed_at=stamp())

    def record(d: dict[str, Any]) -> dict[str, Any]:
        old = d["models"].get(ident)
        if old: return amend(old, state=old["state"] if availability == "UNKNOWN" else availability, **body)
        return put(d, "models", ident, "*", source, availability, **body)
    return st.mutate("model-register", "cli", record)


def model_availability(st: Store, ident: str, state: str, source: str, proof: str | None = None) -> dict[str, Any]:
    if state not in AVAILABILITY: raise Refused(f"disponibilité inconnue : {state}")
    if state == "AVAILABLE_VERIFIED" and not proof: raise Refused("AVAILABLE_VERIFIED exige une preuve d'utilisation")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        m = get(d, "models", ident); history = m.get("availability_history", []) + [{"at": stamp(), "from": m["state"], "to": state, "source": source}]
        return amend(m, state=state, observed_at=stamp(), availability_proof=L5.reference(proof) if proof else None, availability_history=history)
    return st.mutate("model-availability", "cli", record)


def parse_listing(source: str, text: str) -> list[dict[str, Any]]:
    """Listes natives vers une forme commune. Le niveau N n'est jamais déduit du nom."""
    if source == "agy-models":
        groups: dict[str, dict[str, Any]] = {}
        for line in text.splitlines():
            m = re.match(r"^([a-z0-9.\-]+)\t(.+)$", line.strip())
            if not m: continue
            ident, label = m.groups(); e = re.match(r"^(.*)-(low|medium|high|xhigh|max)$", ident)
            base, effort = e.groups() if e else (ident, None)
            g = groups.setdefault(base, {"native_id": base, "name": re.sub(r"\s*\((Low|Medium|High|XHigh|Max)\)$", "", label), "efforts": [], "effort_ids": {}, "hidden": False, "context_max": None})
            if effort: g["efforts"].append(effort); g["effort_ids"][effort] = ident
        return list(groups.values())
    if source == "codex-models":
        return [{"native_id": m["slug"], "name": m.get("display_name") or m["slug"], "efforts": [x["effort"] for x in m.get("supported_reasoning_levels", [])], "effort_ids": {}, "hidden": m.get("visibility") == "hide", "context_max": m.get("context_window")} for m in json.loads(text)["models"]]
    if source == "catalog":
        return json.loads(text)["models"]
    raise Refused(f"source de catalogue inconnue : {source}")


def model_refresh(st: Store, provider: str, source: str, file: str | None = None, command: list[str] | None = None, complete: bool = False) -> dict[str, Any]:
    if file: text = Path(file).read_text(encoding="utf-8-sig")
    else:
        calls = {"agy-models": (["agy"], ["models"]), "codex-models": (["codex"], ["debug", "models"])}
        if source not in calls: raise Refused("cette source exige --file")
        text = run_native(command or calls[source][0], calls[source][1], 120)
        if text is None: raise Refused(f"liste native indisponible : {source}")
        if source == "codex-models": text = text[text.index("{"):text.rindex("}") + 1]
    rows = parse_listing(source, text)
    if not rows: raise Refused("liste vide : catalogue inchangé")
    keep = ("name", "efforts", "effort_ids", "hidden", "context_max")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        added, updated, missing = [], [], []
        for row in rows:
            p = row.get("provider", provider); ident = f"{p}:{row['native_id']}"; old = d["models"].get(ident)
            fields = {k: row[k] for k in (*keep, "family", "tier", "relative_cost", "cost_basis", "capabilities", "quota_group", "confidence", "restrictions") if k in row and row[k] not in (None, [], {})}
            fields["hidden"] = bool(row.get("hidden"))
            if old:
                state = "AVAILABLE_DECLARED" if old["state"] in ("UNKNOWN", "UNAVAILABLE") else old["state"]
                amend(old, state=state, observed_at=stamp(), **fields); updated.append(ident)
            else:
                body = dict(provider=p, native_id=row["native_id"], name=row["native_id"], family=row["native_id"].casefold(), tier=None, efforts=[], effort_ids={}, relative_cost=None, cost_basis=None, measured_cost=None, context_max=None, restrictions=[], capabilities=[], quota_group=p, confidence="listed", hidden=False, observed_at=stamp())
                body.update(fields); put(d, "models", ident, "*", source, "AVAILABLE_DECLARED", **body); added.append(ident)
        if complete:
            seen = {f"{r.get('provider', provider)}:{r['native_id']}" for r in rows}
            for ident, m in d["models"].items():
                if m["provider"] == provider and ident not in seen and m["state"] not in ("UNAVAILABLE", "DEPRECATED"): amend(m, state="UNAVAILABLE", observed_at=stamp()); missing.append(ident)
        return {"id": provider, "added": added, "updated": updated, "now_unavailable": missing}
    return st.mutate("model-refresh", provider, record)


def model_view(m: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    return {**m, "stale": age_seconds(m["observed_at"]) > rules["catalog_stale_days"] * 86400}


# --- Effort -----------------------------------------------------------------------------

def effort_map(rules: dict[str, Any], provider: str, abstract: str, supported: list[str] | None) -> dict[str, Any]:
    """Traduit un effort abstrait sans inventer de valeur ; le repli est explicite."""
    scale = rules["effort_scale"]; table = rules["effort_native"].get(provider, {})
    out = {"requested": abstract, "native": None, "applied": "UNKNOWN", "fallback": False, "note": None}
    if abstract not in scale: return {**out, "requested": "UNKNOWN", "note": "effort demandé inconnu : aucun paramètre émis"}
    if not supported: return {**out, "note": "efforts du modèle inconnus : aucun paramètre émis"}
    usable = [s for s in scale if table.get(s) in supported]
    if not usable: return {**out, "note": "aucun effort commun : aucun paramètre émis"}
    if abstract in usable: return {**out, "native": table[abstract], "applied": abstract}
    i = scale.index(abstract); higher = [s for s in usable if scale.index(s) > i]
    pick = higher[0] if higher else usable[-1]
    return {**out, "native": table[pick], "applied": pick, "fallback": True, "note": f"{abstract} indisponible : repli sur {pick}"}


# --- Tâches -----------------------------------------------------------------------------

TASK_FIELDS = {"difficulty": LEVELS, "criticality": CRITICALITY, "novelty": LEVELS, "uncertainty": LEVELS}


def normal_task(t: dict[str, Any], chantier: str) -> dict[str, Any]:
    out = {"objective": t.get("objective"), "operation_type": t.get("operation_type"), "difficulty": t.get("difficulty", "UNKNOWN"), "criticality": t.get("criticality", "MEDIUM"), "novelty": t.get("novelty", "UNKNOWN"), "uncertainty": t.get("uncertainty", "UNKNOWN"),
           "reversible": t.get("reversible", True), "impact": t.get("impact"), "depends_on": list(t.get("depends_on") or []), "needs_reasoning": bool(t.get("needs_reasoning")), "needs_interpretation": bool(t.get("needs_interpretation")), "independent_review": bool(t.get("independent_review")), "deterministic": t.get("deterministic"),
           "volume": dict(t.get("volume") or {}), "constraints": list(t.get("constraints") or []), "expected_proofs": list(t.get("expected_proofs") or []), "required_capabilities": list(t.get("required_capabilities") or []), "author_provider": t.get("author_provider"), "author_session": t.get("author_session"), "criteria": t.get("criteria")}
    if not out["objective"] or not out["operation_type"]: raise Refused("objectif et type d'opération obligatoires")
    for k, allowed in TASK_FIELDS.items():
        if out[k] not in allowed: raise Refused(f"{k} : valeur inconnue {out[k]}")
    if out["independent_review"] and not out["criteria"]: raise Refused("qualification indépendante : les critères se définissent avant")
    no_secret(out, chantier); return out


def classify(rules: dict[str, Any], t: dict[str, Any]) -> dict[str, Any]:
    """Niveau N0 à N4 d'après des critères explicites. Le volume n'entre jamais dans le niveau."""
    op = t["operation_type"]; why: list[str] = []; doubts: list[str] = []
    engine = rules["deterministic_operations"].get(op)
    if t["deterministic"] is not False and (engine or t["deterministic"]) and not t["needs_interpretation"] and not t["needs_reasoning"]:
        if t["difficulty"] in ("HIGH", "VERY_HIGH") and not engine: doubts.append("difficulté élevée déclarée sur un traitement dit déterministe")
        return {"level": 0, "engine": engine or "script", "reasons": [f"traitement déterministe : {engine or 'déclaré'}"], "ambiguous": bool(doubts), "doubts": doubts, "model_tier": None}
    base = rules["operation_levels"].get(op)
    if base is None: doubts.append(f"type d'opération inconnu : {op}"); base = 2
    else: why.append(f"type {op} : N{base}")
    if t["difficulty"] == "UNKNOWN" and base < 3: doubts.append("difficulté inconnue")
    floor = rules["difficulty_floor"].get(t["difficulty"], 1)
    if base == 1 and floor >= 3: doubts.append("opération réputée simple mais difficulté élevée")
    level = max(base, floor) if base < 4 else 4
    if floor > base: why.append(f"difficulté {t['difficulty']} : plancher N{floor}")
    crit = rules["criticality_floor"][t["criticality"]]
    if level < crit: level = crit; why.append(f"criticité {t['criticality']} : plancher N{crit}")
    if t["uncertainty"] in ("HIGH", "VERY_HIGH") and level < 3: level += 1; why.append(f"incertitude {t['uncertainty']} : +1")
    if t["independent_review"] and level < 4: level = 4; why.append("qualification indépendante demandée : N4")
    if level == 4: tier = 3 if floor >= 3 or t["criticality"] == "CRITICAL" else 2
    else: tier = level
    if level == 4 and not t["criteria"]: doubts.append("critères de qualification non définis avant qualification")
    return {"level": level, "engine": None, "reasons": why, "ambiguous": bool(doubts), "doubts": doubts, "model_tier": tier}


def task_register(st: Store, chantier: str, spec: dict[str, Any], ident: str | None = None, parent: str | None = None) -> dict[str, Any]:
    body = normal_task(spec, chantier); reg = st.registry()
    if chantier not in reg["chantiers"]: raise Refused(f"chantier inconnu du LOT 05 : {chantier}")
    ident = ident or "tsk-" + sha(canon([chantier, body["objective"], body["operation_type"]]))[:12]

    def record(d: dict[str, Any]) -> dict[str, Any]:
        old = d["tasks"].get(ident)
        if old:
            if old["spec"] != body: raise Refused(f"tâche {ident} déjà enregistrée avec d'autres valeurs : les critères ne changent pas en silence")
            return old
        return put(d, "tasks", ident, chantier, "déclaration", "REGISTERED", spec=body, criteria_sha256=sha(canon(body["criteria"])), parent=parent, classification=None)
    return st.mutate("task-register", chantier, record)


def task_classify(st: Store, ident: str) -> dict[str, Any]:
    rules = st.rules()

    def record(d: dict[str, Any]) -> dict[str, Any]:
        t = get(d, "tasks", ident); c = classify(rules, t["spec"]); c["rules_version"] = rules["version"]
        if t["classification"] == c: return t
        return amend(t, classification=c, state="AMBIGUOUS" if c["ambiguous"] else "CLASSIFIED")
    return st.mutate("task-classify", "cli", record)


def order_parts(parts: list[dict[str, Any]]) -> list[str]:
    ids = [p["id"] for p in parts]; pending = {p["id"]: set(p.get("depends_on") or []) for p in parts}
    unknown = sorted({x for v in pending.values() for x in v} - set(ids))
    if unknown or len(ids) != len(set(ids)): raise Refused(f"dépendances inconnues ou identifiants répétés : {unknown}")
    out: list[str] = []
    while pending:
        ready = [i for i in ids if i in pending and pending[i] <= set(out)]
        if not ready: raise Refused("cycle de dépendances")
        for i in ready: out.append(i); del pending[i]
    return out


def task_decompose(st: Store, ident: str, parts: list[dict[str, Any]]) -> dict[str, Any]:
    rules = st.rules(); d = st.read(); parent = get(d, "tasks", ident)
    if not parts: raise Refused("décomposition vide")
    if len(parts) > rules["max_parts"]: raise Refused(f"plus de {rules['max_parts']} parties : découpage artificiel refusé")
    if any(not p.get("id") for p in parts): raise Refused("chaque partie porte un identifiant")
    order = order_parts(parts); spec = parent["spec"]; prepared = {}
    for p in parts:
        merged = {**p, "constraints": sorted(set(spec["constraints"]) | set(p.get("constraints") or [])), "criticality": p.get("criticality", spec["criticality"]), "depends_on": [f"{ident}.{x}" for x in p.get("depends_on") or []]}
        if rules["deterministic_operations"].get(p.get("operation_type")) is None and CRITICALITY.index(merged["criticality"]) < CRITICALITY.index(spec["criticality"]): raise Refused(f"partie {p['id']} : criticité abaissée sous celle de la mission")
        prepared[p["id"]] = merged
    children = [task_register(st, parent["chantier"], prepared[i], f"{ident}.{i}", ident) for i in order]
    out = [task_classify(st, c["id"]) for c in children] if not st.dry_run else children

    def record(d: dict[str, Any]) -> dict[str, Any]:
        t = get(d, "tasks", ident); amend(t, parts=[f"{ident}.{i}" for i in order], state="DECOMPOSED"); return t
    st.mutate("task-decompose", "cli", record)
    return {"id": ident, "objective": spec["objective"], "order": [c["id"] for c in out], "levels": [(c["classification"] or {}).get("level") for c in out], "constraints": spec["constraints"]}


# --- Quotas et réserve ------------------------------------------------------------------

def quota_record(d: dict[str, Any], provider: str, group: str, window: str, remaining: float | None, state: str, source: str, measured_at: str, reset_at: str | None = None, upper_bound: float | None = None, unit: str = "percent_remaining", window_minutes: int | None = None, proof: dict[str, str] | None = None) -> dict[str, Any]:
    if window not in WINDOWS: raise Refused(f"fenêtre inconnue : {window}")
    for v in (remaining, upper_bound):
        if v is not None and not 0 <= v <= 100: raise Refused("pourcentage restant hors de 0..100")
    when(measured_at)
    if reset_at: when(reset_at)
    ident = f"qta-{uuid.uuid4().hex[:12]}"
    return put(d, "quotas", ident, "*", source, state, provider=provider, group=group, window=window, window_minutes=window_minutes, remaining_pct=remaining, upper_bound_pct=upper_bound, unit=unit, measured_at=measured_at, reset_at=reset_at, proof=proof, seq=len(d["quotas"]) + 1)


MODE_STATE = {"user": "DECLARED", "warning": "DECLARED", "estimate": "ESTIMATED", "none": "UNKNOWN"}


def quota_register(st: Store, provider: str, window: str, mode: str, remaining: float | None = None, upper_bound: float | None = None, group: str | None = None, reset_at: str | None = None, measured_at: str | None = None, source: str | None = None) -> dict[str, Any]:
    """Saisie déclarative. Une mesure VERIFIED ne vient que d'une interface native (quota-verify)."""
    if mode not in MODE_STATE: raise Refused(f"mode inconnu : {mode}")
    if mode == "warning" and (remaining is not None or upper_bound is None): raise Refused("un avertissement est une borne (--upper-bound), pas une mesure")
    if mode in ("user", "estimate") and remaining is None: raise Refused("pourcentage restant obligatoire")
    if mode == "none" and (remaining is not None or upper_bound is not None): raise Refused("sans information, aucune valeur n'est acceptée")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        return quota_record(d, provider, group or provider, window, remaining, MODE_STATE[mode], source or mode, measured_at or stamp(), reset_at, upper_bound)
    return st.mutate("quota-register", provider, record)


def epoch(value: float) -> str: return dt.datetime.fromtimestamp(value, dt.timezone.utc).isoformat()


def parse_quota(source: str, text: str, measured_at: str) -> list[dict[str, Any]]:
    """Formats natifs observés ou documentés ; tout champ absent reste absent."""
    rows: list[dict[str, Any]] = []
    if source == "agy-usage":
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])["command"]["data"]
        for g in data["groups"]:
            group = "gemini" if "Gemini" in g["name"] else "claude-gpt"
            for b in g["buckets"]:
                if "remaining_fraction" not in b: continue
                rows.append({"provider": "agy", "group": group, "window": {"weekly": "weekly", "5h": "rolling_5h"}.get(b.get("window"), "other"), "remaining": round(100 * b["remaining_fraction"], 1), "reset_at": b.get("reset_time"), "measured_at": measured_at})
    elif source == "codex-rollout":
        last = None
        for line in text.splitlines():
            if '"rate_limits"' not in line: continue
            o = json.loads(line); limits = (o.get("payload") or {}).get("rate_limits")
            if limits: last = (o.get("timestamp") or measured_at, limits)
        if last:
            for key in ("primary", "secondary"):
                w = last[1].get(key)
                if not w or w.get("used_percent") is None: continue
                minutes = w.get("window_minutes")
                rows.append({"provider": "codex", "group": "codex", "window": {300: "rolling_5h", 10080: "weekly"}.get(minutes, "other"), "remaining": round(100 - w["used_percent"], 1), "reset_at": epoch(w["resets_at"]) if w.get("resets_at") else None, "measured_at": last[0].replace("Z", "+00:00"), "window_minutes": minutes})
    elif source == "claude-statusline":
        limits = json.loads(text).get("rate_limits") or {}
        for key, window in (("five_hour", "rolling_5h"), ("seven_day", "weekly")):
            w = limits.get(key)
            if not w or w.get("used_percentage") is None: continue
            rows.append({"provider": "claude-code", "group": "claude-code", "window": window, "remaining": round(100 - w["used_percentage"], 1), "reset_at": epoch(w["resets_at"]) if w.get("resets_at") else None, "measured_at": measured_at})
    else: raise Refused(f"source de quota inconnue : {source}")
    return rows


def quota_verify(st: Store, source: str, file: str | None = None, command: list[str] | None = None) -> dict[str, Any]:
    """Lecture d'une interface native. Une capture fournie à la main reste DECLARED, sauf journal ou statusline de la CLI."""
    if file:
        p = Path(file); text = p.read_text(encoding="utf-8-sig", errors="replace"); measured = dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc).isoformat()
        proof = L5.reference(p); state = "DECLARED" if source == "agy-usage" else "VERIFIED"
    else:
        if source != "agy-usage": raise Refused("cette source exige --file")
        text = run_native(command or ["agy"], ["usage", "--json"], 120); measured = stamp(); proof = None; state = "VERIFIED"
    try: rows = parse_quota(source, text, measured) if text else []
    except (ValueError, KeyError, TypeError): rows = []

    def record(d: dict[str, Any]) -> dict[str, Any]:
        ids = [quota_record(d, r["provider"], r["group"], r["window"], r["remaining"], state, source, r["measured_at"], r["reset_at"], window_minutes=r.get("window_minutes"), proof=proof)["id"] for r in rows]
        return {"id": source, "recorded": ids, "state": state if ids else "UNKNOWN", "windows": [(r["group"], r["window"], r["remaining"]) for r in rows]}
    return st.mutate("quota-verify", source, record)


def window_state(rules: dict[str, Any], q: dict[str, Any]) -> dict[str, Any]:
    """État d'une fenêtre. Dans une fenêtre non rechargée, la consommation ne peut qu'augmenter."""
    passed = bool(q["reset_at"]) and L5.now() >= when(q["reset_at"]) and when(q["measured_at"]) < when(q["reset_at"])
    stale = age_seconds(q["measured_at"]) > rules["quota_stale_seconds"][q["window"]]
    value = q["remaining_pct"] if q["remaining_pct"] is not None else q["upper_bound_pct"]
    bound = q["remaining_pct"] is None and q["upper_bound_pct"] is not None
    if passed: state = "UNKNOWN"
    elif value is None: state = "UNKNOWN"
    elif value <= 0: state = "EXHAUSTED"
    elif value <= rules["reserve_percent"]: state = "RESERVE_REACHED"
    elif value <= rules["prepare_percent"]: state = "UNKNOWN" if stale else "PREPARE_HANDOFF"
    else: state = "UNKNOWN" if stale or bound else "NORMAL"
    info = "UNKNOWN" if value is None else "STALE" if stale or passed else q["state"]
    note = "recharge annoncée, non confirmée" if passed else "borne supérieure, pas une mesure" if bound else None
    return {"window": q["window"], "group": q["group"], "state": state, "information": info, "remaining_pct": q["remaining_pct"], "upper_bound_pct": q["upper_bound_pct"], "measured_at": q["measured_at"], "reset_at": q["reset_at"], "note": note}


def reserve_status(d: dict[str, Any], rules: dict[str, Any], provider: str, group: str | None = None) -> dict[str, Any]:
    """Dernière mesure de chaque fenêtre ; la plus défavorable l'emporte. Aucun pourcentage n'est additionné."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for q in sorted(d["quotas"].values(), key=lambda q: (when(q["measured_at"]), q["seq"])):
        if q["provider"] == provider and (group is None or q["group"] == group): latest[(q["group"], q["window"])] = q
    rows = [window_state(rules, q) for _, q in sorted(latest.items())]
    state = next((s for s in RESERVE_ORDER if any(r["state"] == s for r in rows)), "UNKNOWN")
    return {"provider": provider, "group": group, "state": state, "windows": rows, "reserve_guaranteed": bool(rows) and all(r["state"] == "NORMAL" for r in rows)}


def step_allowed(state: str, kind: str) -> bool:
    """kind : new (nouvelle étape), safe (interruption sûre), deterministic."""
    return kind in ("safe", "deterministic") or state not in ("RESERVE_REACHED", "EXHAUSTED")


# --- Routage ----------------------------------------------------------------------------

def snapshot(st: Store, d: dict[str, Any], task: str, driver: str | None = None, level: int | None = None, exclude: list[str] | None = None, providers_down: list[str] | None = None) -> dict[str, Any]:
    """Toutes les entrées de la décision, figées : la décision est rejouable à l'identique."""
    rules = st.rules(); t = get(d, "tasks", task); reg = st.registry()
    c = t["classification"] or classify(rules, t["spec"])
    if level is not None: c = {**c, "level": level, "model_tier": level if level < 4 else c.get("model_tier") or 2, "engine": c["engine"] if level == 0 else None, "reasons": c["reasons"] + [f"niveau imposé par changement tracé : N{level}"]}
    groups = sorted({(m["provider"], m["quota_group"]) for m in d["models"].values()})
    failures: dict[str, int] = {}
    for r in d["results"].values():
        if r["task"] == task and r["state"] == "FAILED" and r["level"] == c["level"] and r["model"]: failures[r["model"]] = failures.get(r["model"], 0) + 1
    ch = reg["chantiers"].get(t["chantier"], {})
    return {"task": {"id": task, "chantier": t["chantier"], **t["spec"]}, "classification": c, "rules": rules, "chantier_state": ch.get("state"), "driver": driver,
            "models": [{k: m[k] for k in ("id", "provider", "native_id", "family", "tier", "efforts", "effort_ids", "relative_cost", "context_max", "capabilities", "quota_group", "confidence", "hidden", "state")} | {"stale": model_view(m, rules)["stale"]} for _, m in sorted(d["models"].items())],
            "quotas": {f"{p}|{g}": reserve_status(d, rules, p, g) for p, g in groups} | ({driver: reserve_status(d, rules, driver)} if driver else {}),
            "capabilities": {k: v["state"] for k, v in sorted(d["capabilities"].items())}, "failures": failures, "exclude": sorted(exclude or []), "providers_down": sorted(providers_down or [])}


def launch_command(snap: dict[str, Any], m: dict[str, Any], effort: dict[str, Any]) -> tuple[list[str] | None, str]:
    """Commande préparée pour un lancement futur ; jamais exécutée ici."""
    state = snap["capabilities"].get(f"{m['provider']}:model_select")
    if state not in ("DETECTED", "TESTED", "USABLE"): return None, "sélection native du modèle non vérifiée : choix manuel dans l'environnement"
    e = effort["native"]
    if m["provider"] == "claude-code": return ["claude", "--model", m["native_id"], *(["--effort", e] if e else [])], "préparée, non exécutée"
    if m["provider"] == "codex": return ["codex", "exec", "-m", m["native_id"], *(["-c", f"model_reasoning_effort={e}"] if e else [])], "préparée, non exécutée"
    if m["provider"] == "agy":
        if m["effort_ids"]:
            if e not in m["effort_ids"]: return None, "identifiant natif par effort introuvable"
            return ["agy", "--model", m["effort_ids"][e]], "préparée, non exécutée"
        return ["agy", "--model", m["native_id"], *(["--effort", e] if e else [])], "préparée, non exécutée"
    return None, "aucune commande pour cet environnement"


def decide(snap: dict[str, Any]) -> dict[str, Any]:
    """Fonction pure : mêmes entrées, même sortie."""
    rules, t, c = snap["rules"], snap["task"], snap["classification"]
    out = {"verdict": "UNKNOWN", "level": c["level"], "environment": None, "model": None, "effort": None, "alternative": None, "justification": list(c["reasons"]), "rejected": {}, "constraints": t["constraints"], "quota": None, "availability": None, "command": None, "limits": [],
           "escalate_if": rules["escalation_reasons"], "fallback_if": list(FALLBACKS), "rules_version": rules["version"]}
    if snap["chantier_state"] in ("HOLD", "EN_PAUSE", "COMPLETED", "FAILED"):
        out.update(verdict="HOLD_CHANTIER"); out["justification"].append(f"chantier {snap['chantier_state']}"); return out
    if c["ambiguous"]:
        out.update(verdict="NEEDS_RECLASSIFICATION"); out["justification"] += c["doubts"]; return out
    if c["level"] == 0:
        out.update(verdict="ROUTE_DETERMINISTIC", environment="local", justification=out["justification"] + ["aucun appel à un modèle"], availability="LOCAL", quota="SANS_OBJET"); return out
    tier = c["model_tier"]; critical = t["criticality"] in ("HIGH", "CRITICAL") or c["level"] >= 4
    if not snap["models"]: out["limits"].append("catalogue vide"); return out
    forbidden = {x.split(":", 1)[1] for x in t["constraints"] if x.startswith("forbid-provider:")}
    threshold = rules["attempts_before_escalation"].get(t["operation_type"], rules["attempts_before_escalation"]["default"])
    fit, admissible = [], []
    for m in snap["models"]:
        structural = None
        if m["hidden"]: structural = "masqué ou réservé"
        elif m["tier"] is None: structural = "niveau non établi"
        elif m["tier"] < tier: structural = f"niveau {m['tier']} inférieur au niveau requis {tier}"
        elif m["provider"] in forbidden: structural = "environnement interdit par contrainte"
        elif set(t["required_capabilities"]) - set(m["capabilities"]): structural = "capacité requise absente"
        elif t["volume"].get("context_tokens") and m["context_max"] and t["volume"]["context_tokens"] > m["context_max"]: structural = "contexte maximal insuffisant"
        elif c["level"] == 4 and t["author_provider"] == m["provider"]: structural = "même environnement que l'auteur : pas d'indépendance"
        if structural: out["rejected"][m["id"]] = structural; continue
        fit.append(m)
        reason = None; quota = snap["quotas"][f"{m['provider']}|{m['quota_group']}"]["state"]
        if m["state"] not in ("AVAILABLE_VERIFIED", "AVAILABLE_DECLARED"): reason = f"disponibilité {m['state']}"
        elif m["provider"] in snap["providers_down"]: reason = "fournisseur inaccessible"
        elif m["id"] in snap["exclude"]: reason = "écarté par le repli"
        elif snap["failures"].get(m["id"], 0) >= threshold: reason = f"{snap['failures'][m['id']]} échecs sur cette tâche : ne pas répéter à l'identique"
        elif quota in ("RESERVE_REACHED", "EXHAUSTED"): reason = f"quota {quota}"
        elif quota == "UNKNOWN" and rules["unknown_quota_policy"].get(t["criticality"], rules["unknown_quota_policy"]["default"]) == "hold": reason = "quota UNKNOWN, politique hold"
        if reason: out["rejected"][m["id"]] = reason
        else: admissible.append(m)
    def quota_of(m: dict[str, Any]) -> str: return snap["quotas"][f"{m['provider']}|{m['quota_group']}"]["state"]
    def merit(m: dict[str, Any]) -> tuple: return (m["tier"] - tier, bool(snap["driver"]) and m["provider"] != snap["driver"], m["relative_cost"] if m["relative_cost"] is not None else 99, m["state"] != "AVAILABLE_VERIFIED", rules["provider_preference"].index(m["provider"]) if m["provider"] in rules["provider_preference"] else 9, m["id"])
    if not admissible:
        reasons = [out["rejected"][m["id"]] for m in fit]
        if fit and all(r.startswith("quota") for r in reasons): out["verdict"] = "HOLD_QUOTA"
        elif critical and (fit or any(m["tier"] is not None and m["tier"] < tier for m in snap["models"])): out["verdict"] = "HOLD_CRITICALITY"
        else: out["verdict"] = "HOLD_CAPABILITY"
        out["justification"].append("aucune alternative admissible : ne pas abaisser le niveau"); return out
    admissible.sort(key=lambda m: (quota_of(m) == "PREPARE_HANDOFF", *merit(m)[:3], quota_of(m) == "UNKNOWN", *merit(m)[3:]))
    chosen = admissible[0]; preferred = min(fit, key=merit)
    abstract = rules["level_effort"][str(min(tier, 3))]
    if t["criticality"] == "CRITICAL": abstract = rules["effort_scale"][min(rules["effort_scale"].index(abstract) + 1, len(rules["effort_scale"]) - 1)]
    effort = effort_map(rules, chosen["provider"], abstract, chosen["efforts"])
    command, command_note = launch_command(snap, chosen, effort)
    changed = preferred["id"] != chosen["id"]
    out.update(verdict="ROUTE_ALTERNATIVE" if changed else "ROUTE_MODEL", environment=chosen["provider"], model=chosen["id"], effort=effort, availability=chosen["state"], quota=quota_of(chosen), command=command, alternative=admissible[1]["id"] if len(admissible) > 1 else None)
    out["justification"].append(f"plus petit niveau suffisant puis coût relatif : {chosen['id']} (N{chosen['tier']}, coût {chosen['relative_cost']})")
    if changed: out["justification"].append(f"premier choix écarté : {preferred['id']} ({out['rejected'].get(preferred['id']) or 'quota ' + quota_of(preferred)})")
    if c["level"] == 4 and not t["author_provider"]: out["limits"].append("auteur inconnu : indépendance non vérifiable")
    out["limits"].append(command_note)
    if quota_of(chosen) == "UNKNOWN": out["limits"].append("quota inconnu : réserve non garantie")
    if quota_of(chosen) == "PREPARE_HANDOFF": out["limits"].append("préparer la passation")
    if chosen["state"] == "AVAILABLE_DECLARED": out["limits"].append("modèle déclaré, usage non prouvé")
    if chosen["stale"]: out["limits"].append("information de catalogue ancienne")
    if snap["driver"] and not step_allowed(snap["quotas"][snap["driver"]]["state"], "new"):
        out.update(verdict="HOLD_QUOTA", command=None); out["justification"].append(f"session pilote {snap['driver']} sous réserve : aucune nouvelle étape")
    return out


def route_store(d: dict[str, Any], snap: dict[str, Any], out: dict[str, Any], previous: str | None = None, motive: str | None = None) -> dict[str, Any]:
    ident = "rte-" + uuid.uuid4().hex[:12]
    return put(d, "routes", ident, snap["task"]["chantier"], "moteur", out["verdict"], task=snap["task"]["id"], inputs=snap, inputs_sha256=sha(canon(snap)), decision=out, decision_sha256=sha(canon(out)), previous=previous, motive=motive)


def route_plan(st: Store, task: str, driver: str | None = None) -> dict[str, Any]:
    def record(d: dict[str, Any]) -> dict[str, Any]:
        snap = snapshot(st, d, task, driver); return route_store(d, snap, decide(snap))
    return st.mutate("route-plan", "cli", record)


def route_explain(r: dict[str, Any]) -> dict[str, Any]:
    o = r["decision"]
    return {"id": r["id"], "task": r["task"], "verdict": o["verdict"], "level": f"N{o['level']}", "model": o["model"], "effort": (o["effort"] or {}).get("native"), "why": o["justification"], "rejected": o["rejected"], "limits": o["limits"], "previous": r["previous"], "motive": r["motive"]}


def route_verify(st: Store, ident: str) -> dict[str, Any]:
    d = st.read(); r = get(d, "routes", ident)
    intact = sealed(r) and sha(canon(r["inputs"])) == r["inputs_sha256"] and sha(canon(r["decision"])) == r["decision_sha256"]
    replay = decide(r["inputs"]) == r["decision"]
    exclude, down = r["inputs"]["exclude"], r["inputs"]["providers_down"]
    now = decide(snapshot(st, d, r["task"], r["inputs"]["driver"], r["inputs"]["classification"]["level"], exclude, down))
    drift = [k for k in ("verdict", "model", "effort", "rules_version") if now[k] != r["decision"][k]]
    return {"route": ident, "intact": intact, "reproduced": replay, "rules_changed": st.rules() != r["inputs"]["rules"], "current_would_differ": drift}


def route_fallback(st: Store, ident: str, reason: str, note: str) -> dict[str, Any]:
    if reason not in FALLBACKS: raise Refused(f"motif de repli inconnu : {reason}")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        r = get(d, "routes", ident); old = r["decision"]; model = old["model"]
        exclude = set(r["inputs"]["exclude"]); down = set(r["inputs"]["providers_down"])
        if reason == "MODEL_UNAVAILABLE" and model: exclude.add(model)
        if reason in ("QUOTA_REACHED", "PROVIDER_DOWN") and old["environment"]: down.add(old["environment"])
        if reason in ("EFFORT_UNAVAILABLE", "CAPABILITY_MISSING") and model: exclude.add(model)
        snap = snapshot(st, d, r["task"], r["inputs"]["driver"], r["inputs"]["classification"]["level"], sorted(exclude), sorted(down))
        if reason == "DETERMINISTIC_AVAILABLE":
            engine = snap["rules"]["deterministic_operations"].get(snap["task"]["operation_type"])
            if not engine or snap["task"]["needs_reasoning"] or snap["task"]["needs_interpretation"]: raise Refused("aucun traitement déterministe ne couvre cette tâche")
            snap["classification"] = {**snap["classification"], "level": 0, "engine": engine, "reasons": [f"repli déterministe : {engine}"], "ambiguous": False, "model_tier": None}
        return route_store(d, snap, decide(snap), ident, f"repli {reason} : {note}")
    return st.mutate("route-fallback", "cli", record)


def route_change(st: Store, ident: str, direction: str, reason: str, evidence: str | None, expected: str, target: int | None = None, remaining_steps: int | None = None) -> dict[str, Any]:
    """Escalade ou désescalade : motif, preuve et niveau précédent conservés."""
    rules = st.rules()
    if not evidence: raise Refused("un changement de niveau exige une preuve")
    proof = L5.reference(evidence)

    def record(d: dict[str, Any]) -> dict[str, Any]:
        r = get(d, "routes", ident); task = get(d, "tasks", r["task"]); level = r["inputs"]["classification"]["level"]
        attempts = [x for x in d["results"].values() if x["task"] == r["task"] and x["level"] == level]
        if direction == "escalate":
            if reason not in rules["escalation_reasons"]: raise Refused(f"motif d'escalade non admis : {reason}")
            failed = sum(x["state"] == "FAILED" for x in attempts)
            need = rules["attempts_before_escalation"].get(task["spec"]["operation_type"], rules["attempts_before_escalation"]["default"])
            if reason == "PERSISTENT_DEFECT" and failed < need: raise Refused(f"défaut non persistant : {failed} échec(s) enregistré(s), {need} requis")
            if reason == "CRITERIA_NOT_MET" and not failed: raise Refused("aucun échec enregistré : escalade injustifiée")
            new = 4 if reason == "INDEPENDENT_REVIEW_REQUIRED" else min(level + 1, 3)
            if new <= level: raise Refused(f"aucun niveau supérieur à N{level} : bloquer et demander un arbitrage")
        else:
            if reason != "RESOLVED": raise Refused("la désescalade suit une difficulté résolue (RESOLVED)")
            if not any(x["state"] == "SUCCESS" for x in attempts): raise Refused("aucun succès enregistré au niveau courant")
            new = target if target is not None else level - 1
            engine = rules["deterministic_operations"].get(task["spec"]["operation_type"])
            floor = 0 if new == 0 and engine else max(1, rules["criticality_floor"][task["spec"]["criticality"]])
            if not 0 <= new < level: raise Refused("le niveau visé doit être inférieur au niveau courant")
            if new == 0 and not engine: raise Refused("N0 exige un traitement déterministe existant")
            if new < floor or (task["spec"]["independent_review"] and new < level): raise Refused(f"désescalade incompatible avec la criticité {task['spec']['criticality']} : plancher N{floor}")
            if remaining_steps is not None and new > 0 and remaining_steps < rules["switch_min_remaining_steps"]:
                return {**r, "kept": True, "reason_kept": "changer coûterait plus que le bénéfice attendu"}
        snap = snapshot(st, d, r["task"], r["inputs"]["driver"], new)
        if new == 0: snap["classification"]["engine"] = rules["deterministic_operations"][task["spec"]["operation_type"]]
        out = decide(snap); nr = route_store(d, snap, out, ident, f"{direction} {reason}")
        budget = {k: v["state"] for k, v in snap["quotas"].items()}
        put(d, "changes", "chg-" + uuid.uuid4().hex[:12], task["chantier"], "moteur", direction.upper(), route=nr["id"], previous_route=ident, task=r["task"], level_from=level, level_to=new, reason=reason, proof=proof, attempts=[x["id"] for x in attempts], expected=expected, budget=budget, chantier_state=snap["chantier_state"])
        return nr
    return st.mutate("route-" + direction, "cli", record)


# --- Modèle réel ------------------------------------------------------------------------

def matches(requested: str | None, observed: str | None) -> bool | None:
    """Vrai si l'observé est le modèle demandé ou un membre de la famille demandée."""
    if not requested or not observed: return None
    a, b = requested.casefold().split(":")[-1], observed.casefold().split(":")[-1]
    return a == b or a in b.split("-")


def model_observe(st: Store, route: str, source: str, observed: str | None = None, requested: str | None = None, effort_requested: str | None = None, effort_observed: str | None = None, session: str | None = None, confirmed: str | None = None, proof: str | None = None) -> dict[str, Any]:
    if confirmed and not proof: raise Refused("un modèle confirmé exige une preuve")
    declared = declared_effort = None
    if session:
        s = L5.get(st.registry(), "sessions", session); declared, declared_effort = s["model"], s["effort"]

    def record(d: dict[str, Any]) -> dict[str, Any]:
        r = get(d, "routes", route); o = r["decision"]; recommended = o["model"]
        asked = requested or recommended; seen = confirmed or observed
        eff_asked = effort_requested or (o["effort"] or {}).get("native"); eff_seen = effort_observed or declared_effort
        eff_seen = None if (eff_seen or "").casefold() == "unknown" else eff_seen; seen = None if (seen or "").casefold() == "unknown" else seen
        match = matches(asked, seen)
        effort_match = None if not eff_asked or not eff_seen else eff_asked.casefold() == eff_seen.casefold()
        ident = "obs-" + uuid.uuid4().hex[:12]
        return put(d, "observations", ident, r["chantier"], source, "CONFIRMED" if confirmed else "OBSERVED" if observed else "DECLARED" if declared else "UNKNOWN",
                   route=route, session=session, recommended=recommended, requested=asked, declared=declared, observed=observed, confirmed=confirmed, model_match=match, effort_requested=eff_asked, effort_observed=eff_seen, effort_match=effort_match, proof=L5.reference(proof) if proof else None)
    return st.mutate("model-observe", session or "cli", record)


def model_compare(d: dict[str, Any], route: str | None = None) -> dict[str, Any]:
    rows = [o for o in d["observations"].values() if not route or o["route"] == route]
    keys = ("route", "recommended", "requested", "declared", "observed", "confirmed", "model_match", "effort_requested", "effort_observed", "effort_match")
    return {"observations": [{k: o[k] for k in keys} for o in rows], "model_divergences": sum(o["model_match"] is False for o in rows), "effort_divergences": sum(o["effort_match"] is False for o in rows), "unknown": sum(o["model_match"] is None for o in rows)}


def route_result(st: Store, route: str, outcome: str, proof: str, duration: float | None = None, consumption: str | None = None, reviewer_session: str | None = None) -> dict[str, Any]:
    if outcome not in ("SUCCESS", "FAILED"): raise Refused("résultat : SUCCESS ou FAILED")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        r = get(d, "routes", route); spec = r["inputs"]["task"]
        if r["decision"]["level"] == 4:
            if not reviewer_session: raise Refused("qualification indépendante : déclarer la session relectrice")
            if reviewer_session == spec["author_session"]: raise Refused("l'auteur ne peut pas qualifier son propre travail")
        ident = "res-" + uuid.uuid4().hex[:12]
        return put(d, "results", ident, r["chantier"], "déclaration", outcome, route=route, task=r["task"], model=r["decision"]["model"], level=r["decision"]["level"], proof=L5.reference(proof), duration_seconds=duration, consumption=consumption or "UNKNOWN", reviewer_session=reviewer_session, criteria_sha256=sha(canon(spec["criteria"])))
    return st.mutate("route-result", "cli", record)


# --- N0, estimation, passation ----------------------------------------------------------

def n0_run(st: Store, route: str, target: str, query: str | None = None) -> dict[str, Any]:
    """Exécute réellement un traitement N0 en lecture seule avec les moteurs des lots précédents."""
    d = st.read(); r = get(d, "routes", route)
    if r["decision"]["verdict"] != "ROUTE_DETERMINISTIC": raise Refused(f"route {r['decision']['verdict']} : n0-run n'exécute que ROUTE_DETERMINISTIC")
    op = r["inputs"]["task"]["operation_type"]; p = Path(target)
    if op == "git_status":
        inv = L5.source("lot03").inventory(p)
        if not inv.get("complete"): raise Refused(f"dépôt inaccessible : {inv.get('error')}")
        engine, value = "lot03", {k: inv.get(k) for k in ("root", "branch", "head", "modified", "untracked")}
    elif op == "hash": engine, value = "lot04", {"path": str(p.resolve()), "sha256": L5.source("lot04").sha256(p)}
    elif op == "registry_search":
        data = L5.load(p)
        if data.get("schema") != "lot04/registry/1": raise Refused("registre patrimonial LOT 04 attendu")
        engine, value = "lot04", {"matches": sorted(k for k, o in data["objects"].items() if (query or "").casefold() in o["name"].casefold())}
    elif op == "file_check": engine, value = "script", {"path": str(p.resolve()), "exists": p.is_file()}
    else: raise Refused(f"aucun exécuteur N0 pour {op} : utiliser le moteur {r['inputs']['classification']['engine']}")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        ident = "res-" + uuid.uuid4().hex[:12]
        return put(d, "results", ident, r["chantier"], engine, "SUCCESS", route=route, task=r["task"], model=None, level=0, proof=None, duration_seconds=None, consumption="aucune (local)", reviewer_session=None, criteria_sha256=None, engine=engine, value=value)
    return st.mutate("n0-run", "cli", record)


def budget_estimate(d: dict[str, Any], task: str) -> dict[str, Any]:
    t = get(d, "tasks", task); v = t["spec"]["volume"]
    past = sorted(x["duration_seconds"] for x in d["results"].values() if x["duration_seconds"] is not None and d["tasks"][x["task"]]["spec"]["operation_type"] == t["spec"]["operation_type"])
    field = lambda key: {"value": v.get(key), "nature": "déclaré" if key in v else "inconnu"}
    return {"task": task, "bytes": field("bytes"), "files": field("files"), "steps": field("steps"), "context_tokens": field("context_tokens"),
            "duration_seconds": {"value": past[len(past) // 2] if past else None, "nature": "estimation (médiane de mesures comparables)" if past else "inconnu", "samples": len(past)},
            "tokens": {"value": None, "nature": "inconnu : aucun tokenizer vérifié"}, "quota_percent": {"value": None, "nature": "inconnu : aucune conversion"}, "needs_model": (t["classification"] or {}).get("level") != 0}


def handoff_plan(st: Store, run: str, session: str, output: str, next_action: str, to_environment: str | None = None) -> dict[str, Any]:
    """Passation LOT 06 préparée quand la réserve l'exige. Aucune autre IA n'est lancée."""
    rules = st.rules(); d = st.read(); s = L5.get(st.registry(), "sessions", session); provider = s["environment"]
    status = reserve_status(d, rules, provider)
    if status["state"] not in ("PREPARE_HANDOFF", "RESERVE_REACHED", "EXHAUSTED"): raise Refused(f"réserve {status['state']} : aucune passation requise")
    others = [p for p in rules["provider_preference"] if p != provider]
    scored = sorted(others, key=lambda p: ({"NORMAL": 0, "PREPARE_HANDOFF": 2, "UNKNOWN": 1}.get(reserve_status(d, rules, p)["state"], 9), rules["provider_preference"].index(p)))
    target = to_environment or next((p for p in scored if step_allowed(reserve_status(d, rules, p)["state"], "new")), None)
    values = [w["remaining_pct"] for w in status["windows"] if w["remaining_pct"] is not None]
    six = L6.Store(st.persistance, st.chantiers, st.dry_run)
    out = L6.handoff_create(six, run, session, output, next_action, target, None, "QUOTA", credits=min(values) if values else None)
    return {"reserve": status["state"], "to_environment": target, "handoff": out.get("id"), "output": str(Path(output).resolve()), "launched": False}


# --- Reçu, export, vérification ---------------------------------------------------------

def receipt(st: Store, route: str, output: str) -> dict[str, Any]:
    out = L5.new_file(output); d = st.read(); r = get(d, "routes", route); o = r["decision"]
    obs = [x for x in d["observations"].values() if x["route"] == route]; res = [x for x in d["results"].values() if x["route"] == route]
    last = obs[-1] if obs else {}
    missing = []
    if o["verdict"].startswith("HOLD") or o["verdict"] in ("UNKNOWN", "NEEDS_RECLASSIFICATION"): missing.append(f"route {o['verdict']}")
    if o["model"] and not last.get("observed") and not last.get("confirmed"): missing.append("modèle réel inconnu")
    if last.get("model_match") is False: missing.append("modèle observé différent du modèle demandé")
    if last.get("effort_match") is False: missing.append("effort observé différent")
    if not res or res[-1]["state"] != "SUCCESS": missing.append("résultat réussi non prouvé")
    elif res[-1]["proof"] and not L5.intact(res[-1]["proof"]): missing.append("preuve absente ou modifiée")
    body = {"schema": "lot07/receipt/1", "status": "PARTIAL" if missing else "COMPLETE", "missing": missing, "task": r["task"], "level_required": o["level"], "route": route, "verdict": o["verdict"], "model_proposed": o["model"], "model_requested": last.get("requested"), "model_observed": last.get("observed"), "model_match": last.get("model_match"),
            "effort": o["effort"], "quota": o["quota"], "quota_windows": {k: v["state"] for k, v in r["inputs"]["quotas"].items()}, "motive": o["justification"], "alternative": o["alternative"], "changes": [x for x in d["changes"].values() if x["task"] == r["task"]], "result": res[-1]["state"] if res else None, "proof": res[-1]["proof"] if res else None, "duration_seconds": res[-1]["duration_seconds"] if res else None, "consumption": res[-1]["consumption"] if res else "UNKNOWN", "rules_version": o["rules_version"], "inputs_sha256": r["inputs_sha256"]}
    body["sha256"] = seal(body)
    if not st.dry_run: L5.write_new(out, dumps(body).encode("utf-8"))
    return {"status": body["status"], "missing": missing, "path": str(out), "sha256": body["sha256"]}


def export(st: Store, output: str) -> dict[str, Any]:
    out = L5.new_file(output); d = st.read(); body = {**d, "schema": "lot07/export/1"}; body["sha256"] = seal(body)
    if not st.dry_run: L5.write_new(out, dumps(body).encode("utf-8"))
    return {"output": str(out), "sha256": body["sha256"], "counts": {k: len(d[k]) for k in KINDS}}


def import_data(st: Store, file: str) -> dict[str, Any]:
    b = json.loads(Path(file).read_text(encoding="utf-8-sig"))
    if b.get("schema") != "lot07/export/1" or not sealed(b) or any(k not in b for k in (*KINDS, "journal")): raise Refused("export invalide ou altéré : rien n'est importé")
    if any(not sealed(o) for k in KINDS for o in b[k].values()): raise Refused("objet altéré dans l'export : rien n'est importé")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        clash = [f"{k}.{i}" for k in KINDS for i, o in b[k].items() if i in d[k] and d[k][i] != o]
        if clash: raise Refused(f"conflits d'identité, rien n'est importé : {clash[:5]}")
        added = {k: sum(i not in d[k] for i in b[k]) for k in KINDS}
        for k in KINDS: d[k].update(b[k])
        d["journal"] += [x for x in b["journal"] if x not in d["journal"]]
        return {"id": "import", "added": added}
    return st.mutate("import", "cli", record)


def verify(st: Store) -> dict[str, Any]:
    if not st.path.is_file(): return {"valid": False, "problems": ["registre absent"], "version": 0}
    guard = L5.Guarded(st.path); meta = guard.meta(); found = []
    try: d = st.read()
    except (ValueError, Refused) as e: return {"valid": False, "problems": [f"registre illisible : {e}"], "version": meta["version"]}
    if guard.digest() != meta["sha256"] or meta["pending"]: found.append("écriture interrompue ou hors protection")
    found += [f"objet altéré : {o['id']}" for k in KINDS for o in d[k].values() if not sealed(o)]
    found += [f"route non reproductible : {r['id']}" for r in d["routes"].values() if decide(r["inputs"]) != r["decision"]]
    return {"valid": not found, "problems": found, "version": meta["version"], "counts": {k: len(d[k]) for k in KINDS}}


def metrics(st: Store) -> dict[str, Any]:
    d = st.read(); rules = st.rules(); levels = [t["classification"]["level"] for t in d["tasks"].values() if t["classification"]]
    routes = list(d["routes"].values()); cmp_ = model_compare(d)
    return {"providers": len(d["providers"]), "capabilities": len(d["capabilities"]), "capabilities_tested_or_usable": sum(c["state"] in ("TESTED", "USABLE") for c in d["capabilities"].values()),
            "models": len(d["models"]), "models_available": sum(m["state"].startswith("AVAILABLE") for m in d["models"].values()), "models_unavailable": sum(m["state"] in ("UNAVAILABLE", "DEPRECATED") for m in d["models"].values()),
            "tasks_classified": len(levels), "tasks_by_level": {f"N{n}": levels.count(n) for n in range(5)}, "routes": len(routes), "alternatives": sum(r["state"] == "ROUTE_ALTERNATIVE" for r in routes), "holds": sum(r["state"].startswith("HOLD") for r in routes), "deterministic": sum(r["state"] == "ROUTE_DETERMINISTIC" for r in routes),
            "divergences": cmp_["model_divergences"], "escalations": sum(c["state"] == "ESCALATE" for c in d["changes"].values()), "deescalations": sum(c["state"] == "DEESCALATE" for c in d["changes"].values()),
            "quota_measures": len(d["quotas"]), "quota_verified": sum(q["state"] == "VERIFIED" for q in d["quotas"].values()), "reserve": {p: reserve_status(d, rules, p)["state"] for p in ("claude-code", "codex", "agy")}, "consumption": "UNKNOWN"}


# --- CLI --------------------------------------------------------------------------------

def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="lot07_routage.py", description="Routage des modèles et réserves de crédits. Codes : 0 succès, 1 constat négatif, 2 refus ou erreur.")
    ap.add_argument("--store", default=str(ROOT / "routage.json")); ap.add_argument("--chantiers", default=str(ROOT / "chantiers.json")); ap.add_argument("--persistance", default=str(ROOT / "persistance.json"))
    ap.add_argument("--rules", help="fichier de règles versionné"); ap.add_argument("--human", action="store_true"); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--expected-version", type=int); ap.add_argument("--timeout", type=float)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name: str, text: str, *args: Any) -> None:
        p = sub.add_parser(name, help=text)
        for a in args:
            names, kw = (a, {}) if isinstance(a, str) else (a[0], a[1]); p.add_argument(*names.split("|"), **kw)
    req = {"required": True}; many = {"action": "append"}; yes = {"action": "store_true"}; num = {"type": float}; whole = {"type": int}
    prov = ("--provider", {"required": True, "choices": PROVIDERS}); execs = ("--exec", {"action": "append", "help": "commande de la CLI, un mot par option"})
    cmd("provider-inventory", "détecte les capacités natives", prov, execs)
    cmd("provider-register", "déclare un environnement", "id", ("--vendor", req), ("--subscription", req), ("--source", req))
    cmd("provider-status", "fournisseur, capacités et réserve", "id")
    cmd("capability-list", "matrice des capacités", ("--provider", {"choices": PROVIDERS}))
    cmd("capability-register", "déclare l'état d'une capacité", prov, ("--name", req), ("--state", {"required": True, "choices": CAPABILITY_STATES}), ("--evidence", req), "--proof")
    cmd("model-register", "déclare un modèle", prov, ("--native-id", req), ("--name", req), ("--family", req), ("--source", req), ("--tier", whole), ("--effort", many), ("--cost", whole), "--cost-basis", ("--context", whole), ("--restriction", many), ("--capability", many), ("--availability", {"default": "UNKNOWN", "choices": AVAILABILITY}), "--quota-group", ("--hidden", yes))
    cmd("model-list", "catalogue", ("--provider", {"choices": PROVIDERS})); cmd("model-show", "détail", "id")
    cmd("model-refresh", "actualise depuis une liste native ou un fichier", prov, ("--from", {"dest": "source", "required": True, "choices": ["agy-models", "codex-models", "catalog"]}), "--file", execs, ("--complete", yes))
    cmd("model-availability", "change la disponibilité", "id", ("--state", {"required": True, "choices": AVAILABILITY}), ("--source", req), "--proof")
    cmd("effort-map", "traduit un effort abstrait", ("--model", req), ("--effort", req))
    cmd("task-register", "enregistre une tâche", ("--chantier", req), ("--spec", req), "--id")
    cmd("task-classify", "niveau N0 à N4", "id"); cmd("task-decompose", "décompose une mission", "id", ("--parts", req))
    cmd("route-plan", "décide", "--task", ("--driver", {"choices": PROVIDERS}))
    cmd("route-explain", "explique", "id"); cmd("route-verify", "rejoue la décision", "id")
    cmd("route-fallback", "repli motivé", "id", ("--reason", {"required": True, "choices": FALLBACKS}), ("--note", req))
    cmd("route-escalate", "escalade motivée", "id", ("--reason", req), "--evidence", ("--expected", req))
    cmd("route-deescalate", "désescalade", "id", ("--reason", req), "--evidence", ("--expected", req), ("--target", whole), ("--remaining-steps", whole))
    cmd("route-result", "résultat prouvé d'une route", "id", ("--outcome", {"required": True, "choices": ["SUCCESS", "FAILED"]}), ("--proof", req), ("--duration", num), "--consumption", "--reviewer-session")
    cmd("n0-run", "exécute un traitement déterministe en lecture seule", "id", ("--target", req), "--query")
    cmd("model-observe", "modèle demandé, observé, confirmé", ("--route", req), ("--source", req), "--observed", "--requested", "--effort-requested", "--effort-observed", "--session", "--confirmed", "--proof")
    cmd("model-compare", "divergences", "--route")
    cmd("quota-register", "saisie déclarative", prov, ("--window", {"required": True, "choices": WINDOWS}), ("--mode", {"required": True, "choices": list(MODE_STATE)}), ("--remaining", num), ("--upper-bound", num), "--group", "--reset-at", "--measured-at", "--source")
    cmd("quota-update", "nouvelle mesure d'une fenêtre, l'ancienne est conservée", "id", ("--mode", {"required": True, "choices": list(MODE_STATE)}), ("--remaining", num), ("--upper-bound", num), "--reset-at")
    cmd("quota-status", "mesures et états", ("--provider", {"choices": PROVIDERS}))
    cmd("quota-verify", "lit une interface native", ("--from", {"dest": "source", "required": True, "choices": ["agy-usage", "codex-rollout", "claude-statusline"]}), "--file", execs)
    cmd("reserve-check", "une nouvelle étape est-elle permise", prov, "--group", ("--kind", {"default": "new", "choices": ["new", "safe", "deterministic"]}))
    cmd("budget-estimate", "besoin estimé, inconnues explicites", "id")
    cmd("handoff-plan", "passation LOT 06 quand la réserve l'exige", ("--run", req), ("--session", req), ("--output", req), ("--next-action", req), ("--to-environment", {"choices": ["claude-code", "codex", "agy"]}))
    cmd("history-show", "décisions, changements, résultats", "--task")
    cmd("receipt", "reçu de routage", "id", ("--output", req)); cmd("export", "exporte le registre", ("--output", req)); cmd("import", "réimporte sans perte", "file")
    cmd("verify", "intégrité et reproductibilité"); cmd("metrics", "mesures du registre")
    return ap


def execute(a: argparse.Namespace) -> tuple[Any, int]:
    st = Store(a.store, a.chantiers, a.rules, a.persistance, a.dry_run, a.expected_version, a.timeout); c = a.cmd
    if c == "provider-inventory": v = provider_inventory(st, a.provider, a.exec); return v, 0 if v["reachable"] else 1
    if c == "provider-register": return provider_register(st, a.id, a.vendor, a.subscription, a.source), 0
    if c == "provider-status": d = st.read(); return {**get(d, "providers", a.id), "capabilities": {x["name"]: x["state"] for x in d["capabilities"].values() if x["provider"] == a.id}, "reserve": reserve_status(d, st.rules(), a.id)}, 0
    if c == "capability-list": v = [x for x in st.read()["capabilities"].values() if not a.provider or x["provider"] == a.provider]; return v, 0 if v else 1
    if c == "capability-register":
        proof = L5.reference(a.proof) if a.proof else None
        return st.mutate(c, a.provider, lambda d: capability_set(d, a.provider, a.name, a.state, a.evidence, proof)), 0
    if c == "model-register": return model_register(st, a.provider, a.native_id, a.name, a.family, a.source, a.tier, a.effort, a.cost, a.cost_basis, a.context, a.restriction, a.capability, a.availability, a.quota_group, "declared", a.hidden), 0
    if c == "model-list": rules = st.rules(); v = [model_view(m, rules) for _, m in sorted(st.read()["models"].items()) if not a.provider or m["provider"] == a.provider]; return v, 0 if v else 1
    if c == "model-show": return model_view(get(st.read(), "models", a.id), st.rules()), 0
    if c == "model-refresh": return model_refresh(st, a.provider, a.source, a.file, a.exec, a.complete), 0
    if c == "model-availability": return model_availability(st, a.id, a.state, a.source, a.proof), 0
    if c == "effort-map": m = get(st.read(), "models", a.model); v = effort_map(st.rules(), m["provider"], a.effort, m["efforts"]); return v, 0 if v["native"] and not v["fallback"] else 1
    if c == "task-register": return task_register(st, a.chantier, L5.load(a.spec), a.id), 0
    if c == "task-classify": v = task_classify(st, a.id); return v, 1 if v["classification"]["ambiguous"] else 0
    if c == "task-decompose": return task_decompose(st, a.id, L5.load(a.parts)), 0
    if c in ("route-plan", "route-fallback", "route-escalate", "route-deescalate"):
        if c == "route-plan":
            if not a.task: raise Refused("--task obligatoire")
            v = route_plan(st, a.task, a.driver)
        elif c == "route-fallback": v = route_fallback(st, a.id, a.reason, a.note)
        else: v = route_change(st, a.id, c.split("-", 1)[1], a.reason, a.evidence, a.expected, getattr(a, "target", None), getattr(a, "remaining_steps", None))
        return v, 0 if v["decision"]["verdict"].startswith("ROUTE") else 1
    if c == "route-explain": return route_explain(get(st.read(), "routes", a.id)), 0
    if c == "route-verify": v = route_verify(st, a.id); return v, 0 if v["intact"] and v["reproduced"] else 1
    if c == "route-result": return route_result(st, a.id, a.outcome, a.proof, a.duration, a.consumption, a.reviewer_session), 0
    if c == "n0-run": return n0_run(st, a.id, a.target, a.query), 0
    if c == "model-observe": v = model_observe(st, a.route, a.source, a.observed, a.requested, a.effort_requested, a.effort_observed, a.session, a.confirmed, a.proof); return v, 1 if v["model_match"] is False or v["effort_match"] is False else 0
    if c == "model-compare": v = model_compare(st.read(), a.route); return v, 1 if v["model_divergences"] or v["effort_divergences"] else 0
    if c == "quota-register": return quota_register(st, a.provider, a.window, a.mode, a.remaining, a.upper_bound, a.group, a.reset_at, a.measured_at, a.source), 0
    if c == "quota-update":
        q = get(st.read(), "quotas", a.id); return quota_register(st, q["provider"], q["window"], a.mode, a.remaining, a.upper_bound, q["group"], a.reset_at), 0
    if c == "quota-status":
        d = st.read(); rules = st.rules(); names = [a.provider] if a.provider else ["claude-code", "codex", "agy"]
        return [reserve_status(d, rules, p) for p in names], 0
    if c == "quota-verify": v = quota_verify(st, a.source, a.file, a.exec); return v, 0 if v["recorded"] else 1
    if c == "reserve-check":
        v = reserve_status(st.read(), st.rules(), a.provider, a.group); v.update(kind=a.kind, allowed=step_allowed(v["state"], a.kind)); return v, 0 if v["allowed"] else 1
    if c == "budget-estimate": return budget_estimate(st.read(), a.id), 0
    if c == "handoff-plan": return handoff_plan(st, a.run, a.session, a.output, a.next_action, a.to_environment), 0
    if c == "history-show":
        d = st.read(); pick = lambda k: [x for x in d[k].values() if not a.task or x.get("task") == a.task]
        obs = {r["id"] for r in pick("routes")}
        return {"routes": [route_explain(r) for r in pick("routes")], "changes": pick("changes"), "results": pick("results"), "observations": [o for o in d["observations"].values() if o["route"] in obs]}, 0
    if c == "receipt": v = receipt(st, a.id, a.output); return v, 0 if v["status"] == "COMPLETE" else 1
    if c == "export": return export(st, a.output), 0
    if c == "import": return import_data(st, a.file), 0
    if c == "verify": v = verify(st); return v, 0 if v["valid"] else 1
    return metrics(st), 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"): stream.reconfigure(encoding="utf-8", errors="replace")
    a = parser().parse_args(argv)
    try:
        value, code = execute(a); print(L5.human(value) if a.human else json.dumps(value, ensure_ascii=False, indent=2)); return code
    except Exception as e:
        print(json.dumps({"error": type(e).__name__, "message": str(e)}, ensure_ascii=False), file=sys.stderr); return 2


if __name__ == "__main__": raise SystemExit(main())
