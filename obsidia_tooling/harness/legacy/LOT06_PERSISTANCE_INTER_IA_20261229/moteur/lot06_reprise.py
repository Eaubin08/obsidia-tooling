#!/usr/bin/env python3
"""LOT 06 : persistance opérationnelle et reprise inter-IA.

Bibliothèque standard. Aucun service, aucune conversation lue, aucun code issu d'un paquet exécuté.
Le LOT 05 reste l'autorité des responsabilités et des verrous ; les LOT 03 et 04 sont atteints par lui.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable

VERSION = "0.1.0"
ROOT = Path(__file__).resolve().parents[1]
L5_PATH = ROOT.parent / "LOT05_CHANTIERS_INTER_IA_20261229" / "moteur" / "lot05_chantiers.py"
SCHEMA, CKPT, BUNDLE = "lot06/store/1", "lot06/checkpoint/1", "lot06/bundle/1"


def _load_lot05() -> Any:
    spec = importlib.util.spec_from_file_location("lot05_engine", L5_PATH); mod = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode; sys.dont_write_bytecode = True
    try: spec.loader.exec_module(mod)
    finally: sys.dont_write_bytecode = previous
    return mod


L5 = _load_lot05()
Refused, Stale = L5.Refused, L5.StaleVersion
stamp, sha, dumps, age, when = L5.stamp, L5.sha, L5.dumps, L5.age, L5.when

KINDS = ("instructions", "decisions", "constraints", "operations", "checkpoints", "handoffs", "resumes")
DECISION_NEXT = {
    "PROPOSED": {"ACCEPTED", "REJECTED", "DEFERRED", "UNKNOWN"},
    "DEFERRED": {"ACCEPTED", "REJECTED", "PROPOSED"},
    "UNKNOWN": {"PROPOSED", "ACCEPTED", "REJECTED", "DEFERRED"},
    "ACCEPTED": {"SUPERSEDED", "REVOKED"},
    "REJECTED": set(), "SUPERSEDED": set(), "REVOKED": set(),
}
USER_ONLY = {"ACCEPTED", "REJECTED", "DEFERRED", "REVOKED", "SUPERSEDED"}
CONSTRAINT_KINDS = ("AUTORISATION", "INTERDICTION", "EXCLUSION", "PROTEGE", "PERIMETRE", "CLOTURE", "RESSOURCE", "FREEZE", "REPRISE")
DENY = ("INTERDICTION", "EXCLUSION", "PROTEGE", "FREEZE")
OPEN_STATES = ("STARTED", "INTERRUPTED", "UNKNOWN")
INSTRUCTION_TYPES = ("PRINCIPALE", "ADDENDUM", "CORRECTION", "REMPLACEMENT")
SECRETS = re.compile(r"(sk-[A-Za-z0-9_\-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?i:bearer)\s+[A-Za-z0-9._\-]{20,}|(?i:password|api[_-]?key|token|secret)\s*[=:]\s*[^\s\"']{8,})")


def config() -> dict[str, Any]: return json.loads((ROOT / "moteur" / "config.json").read_text(encoding="utf-8"))
def canon(value: Any) -> bytes: return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
def seal(body: dict[str, Any]) -> str: return sha(canon({k: v for k, v in body.items() if k != "sha256"}))
def sealed(body: dict[str, Any]) -> bool: return body.get("sha256") == seal(body)


def no_secret(*values: Any) -> None:
    for v in values:
        if v and SECRETS.search(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)): raise Refused("secret probable détecté : rien n'est enregistré")


def envelope(kind: str, ident: str, chantier: str, campaign: str | None, run: str | None, provenance: str, state: str, refs: list[Any] | None = None, version: int = 1, **body: Any) -> dict[str, Any]:
    at = stamp(); o = {"id": ident, "kind": kind, "chantier": chantier, "campaign": campaign, "run": run, "provenance": provenance, "version": version, "created_at": at, "updated_at": at, "state": state, "refs": refs or [], **body}
    o["sha256"] = seal(o); return o


def amend(o: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """Toute modification incrémente la version et recalcule l'empreinte."""
    o.update(changes); o["version"] += 1; o["updated_at"] = stamp(); o["sha256"] = seal(o); return o


class Store:
    def __init__(self, path: str | Path, chantiers: str | Path, dry_run: bool = False, expected: int | None = None, timeout: float | None = None):
        self.path = Path(path).resolve(); self.chantiers = Path(chantiers).resolve(); self.dry_run, self.expected, self.timeout = dry_run, expected, timeout; self.version: int | None = None

    def empty(self) -> dict[str, Any]: return {"schema": SCHEMA, **{k: {} for k in KINDS}, "journal": []}
    def blob_dir(self) -> Path: return Path(str(self.path) + ".blobs")
    def ckpt_dir(self, run: str) -> Path: return Path(str(self.path) + ".checkpoints") / run

    def read(self) -> dict[str, Any]:
        if not self.path.is_file(): return self.empty()
        d = json.loads(L5.patient(self.path.read_bytes).decode("utf-8-sig"))
        if d.get("schema") != SCHEMA: raise Refused("schéma de registre de persistance non pris en charge")
        return d

    def registry(self) -> dict[str, Any]:
        """Lecture seule du registre LOT 05."""
        return L5.Store(self.chantiers).read()

    def mutate(self, command: str, actor: str, fn: Callable[[dict[str, Any]], Any]) -> Any:
        if self.dry_run: return fn(self.read())
        with L5.Mutex(self.path, self.timeout) as lock:
            guard = L5.Guarded(self.path); meta = guard.settle(); L5.expect(meta, self.expected)
            if meta["state"] == "EXTERNAL_WRITE": self.check_objects(self.read())
            d = self.read(); before = dumps(d); value = fn(d)
            if lock.recovered: d["journal"].append({"at": stamp(), "command": "mutex-recovered", "actor": actor, "object": lock.recovered})
            if dumps(d) != before:
                d["journal"].append({"at": stamp(), "command": command, "actor": actor, "object": value.get("id") if isinstance(value, dict) else None})
                meta["version"] = guard.commit(dumps(d), actor)
            self.version = meta["version"]; return value

    def check_objects(self, d: dict[str, Any]) -> None:
        bad = [o["id"] for k in KINDS for o in d[k].values() if not sealed(o)]
        if bad: raise Refused(f"registre modifié hors protection, objets altérés : {bad[:5]}")

    def blob(self, data: bytes) -> str:
        digest = sha(data); target = self.blob_dir() / digest
        if not self.dry_run and not target.is_file(): L5.write_new(target, data)
        return digest


def get(d: dict[str, Any], kind: str, ident: str) -> dict[str, Any]:
    if ident not in d[kind]: raise Refused(f"{kind} : identifiant inconnu {ident}")
    return d[kind][ident]


def known_chantier(st: Store, chantier: str, run: str | None = None, campaign: str | None = None) -> None:
    reg = st.registry()
    if chantier != "*" and chantier not in reg["chantiers"]: raise Refused(f"chantier inconnu du LOT 05 : {chantier}")
    if campaign and reg["campaigns"].get(campaign, {}).get("chantier_id") != chantier: raise Refused(f"campagne étrangère au chantier : {campaign}")
    if run and reg["runs"].get(run, {}).get("chantier_id") != chantier: raise Refused(f"run étranger au chantier : {run}")


def responsible(st: Store, run: str, session: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """L'autorité de responsabilité est le registre LOT 05 ; il n'est pas modifié ici."""
    reg = st.registry(); r = L5.owned(copy.deepcopy(reg), run, session); return r, reg


# --- Instructions -----------------------------------------------------------------------

def clauses_of(text: str, extra: list[str] | None) -> list[dict[str, str]]:
    out = [{"mode": m.group(1).upper(), "key": m.group(2).strip().casefold()} for m in re.finditer(r"(?mi)^\s*(AUTORISE|INTERDIT)\s*:\s*(\S.*?)\s*$", text)]
    for x in extra or []:
        mode, _, key = x.partition(":")
        if mode.upper() not in ("AUTORISE", "INTERDIT") or not key.strip(): raise Refused(f"clause invalide : {x}")
        out.append({"mode": mode.upper(), "key": key.strip().casefold()})
    return out


def instruction_register(st: Store, chantier: str, kind: str, file: str, author: str, provenance: str, campaign: str | None = None, run: str | None = None, relates: str | None = None, clauses: list[str] | None = None, authority: str = "ia", proof: str | None = None) -> dict[str, Any]:
    if kind not in INSTRUCTION_TYPES: raise Refused(f"type d'instruction inconnu : {kind}")
    known_chantier(st, chantier, run, campaign); data = Path(file).read_bytes(); text = data.decode("utf-8")
    if not text.strip(): raise Refused("instruction vide")
    no_secret(text, provenance, author); digest = sha(data); proof_ref = L5.reference(proof) if proof else None

    def record(d: dict[str, Any]) -> dict[str, Any]:
        scope = [o for o in d["instructions"].values() if o["chantier"] == chantier]
        same = [o for o in scope if (o["content_sha256"], o["type"], o["campaign"], o["run"]) == (digest, kind, campaign, run)]
        if same: return same[0]
        principal = [o for o in scope if o["type"] == "PRINCIPALE" and o["campaign"] == campaign]
        if kind == "PRINCIPALE":
            if principal: raise Refused(f"instruction principale déjà enregistrée ({principal[0]['id']}) : utiliser ADDENDUM, CORRECTION ou REMPLACEMENT")
            target = None
        else:
            if not relates: raise Refused(f"{kind} exige l'instruction à laquelle il se rapporte")
            target = get(d, "instructions", relates)
            if target["chantier"] != chantier: raise Refused("instruction liée d'un autre chantier")
        if kind in ("CORRECTION", "REMPLACEMENT") and (authority != "utilisateur" or not proof_ref): raise Refused(f"{kind} : autorité utilisateur et preuve obligatoires")
        if kind == "REMPLACEMENT": amend(target, state="REPLACED")
        lineage = target["lineage"] if target else "lin-" + digest[:10]
        number = 1 + max([o["lineage_version"] for o in scope if o["lineage"] == lineage] or [0])
        ident = "ins-" + sha(canon([chantier, campaign, run, kind, digest]))[:12]
        st.blob(data)
        d["instructions"][ident] = envelope("instruction", ident, chantier, campaign, run, provenance, "ACTIVE", [proof_ref] if proof_ref else [], type=kind, author=author, authority=authority, relates_to=relates, lineage=lineage, lineage_version=number, content_sha256=digest, bytes=len(data), clauses=clauses_of(text, clauses))
        return d["instructions"][ident]
    return st.mutate("instruction-register", author, record)


def instruction_text(st: Store, o: dict[str, Any]) -> str:
    p = st.blob_dir() / o["content_sha256"]
    if not p.is_file() or sha(p.read_bytes()) != o["content_sha256"]: raise Refused(f"contenu d'instruction absent ou altéré : {o['id']}")
    return p.read_bytes().decode("utf-8")


def applicable(d: dict[str, Any], chantier: str, campaign: str | None, run: str | None) -> list[dict[str, Any]]:
    """Principale puis compléments, dans l'ordre d'enregistrement ; une instruction remplacée est écartée."""
    return [o for o in d["instructions"].values() if o["chantier"] == chantier and o["state"] == "ACTIVE" and o["campaign"] in (None, campaign) and o["run"] in (None, run)]


def contradictions(instructions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Clauses déclarées seulement : aucune détection sémantique. Une CORRECTION liée prime sur sa cible."""
    overridden = {(o["relates_to"], c["key"]) for o in instructions if o["type"] == "CORRECTION" for c in o["clauses"]}
    seen: dict[str, dict[str, list[str]]] = {}
    for o in instructions:
        for c in o["clauses"]:
            if (o["id"], c["key"]) not in overridden: seen.setdefault(c["key"], {}).setdefault(c["mode"], []).append(o["id"])
    return [{"key": k, "allow": v["AUTORISE"], "forbid": v["INTERDIT"], "resolution": None} for k, v in sorted(seen.items()) if "AUTORISE" in v and "INTERDIT" in v]


def instruction_check(st: Store, chantier: str, campaign: str | None = None, run: str | None = None) -> dict[str, Any]:
    d = st.read(); rows = applicable(d, chantier, campaign, run); broken = []
    for o in rows:
        try: instruction_text(st, o)
        except Refused: broken.append(o["id"])
        if not sealed(o): broken.append(o["id"])
    return {"chantier": chantier, "run": run, "applicable": [o["id"] for o in rows], "contradictions": contradictions(rows), "altered": sorted(set(broken)), "has_principal": any(o["type"] == "PRINCIPALE" for o in rows)}


# --- Décisions --------------------------------------------------------------------------

def normal(text: str) -> str: return " ".join(text.casefold().split())


def statement_proof(path: str | None, ident: str, formulation: str) -> dict[str, str]:
    """La preuve doit citer la décision. Son authenticité n'est pas vérifiable ici."""
    if not path: raise Refused("aucune validation sans preuve de la déclaration de l'utilisateur")
    text = Path(path).read_text(encoding="utf-8-sig")
    if ident not in text and normal(formulation) not in normal(text): raise Refused("la preuve ne cite ni l'identifiant ni la formulation de la décision")
    return L5.reference(path)


def decision_record(st: Store, chantier: str, formulation: str, source: str, author: str, authority: str, perimeter: str, campaign: str | None = None, run: str | None = None, justification: str | None = None, consequences: list[str] | None = None, reopen_of: str | None = None, refs: list[str] | None = None) -> dict[str, Any]:
    if authority not in ("ia", "utilisateur"): raise Refused("autorité inconnue : ia ou utilisateur")
    known_chantier(st, chantier, run, campaign); no_secret(formulation, justification, consequences, source)
    if not formulation.strip() or not source.strip(): raise Refused("formulation et source obligatoires")

    def record(d: dict[str, Any]) -> dict[str, Any]:
        twins = [o for o in d["decisions"].values() if o["chantier"] == chantier and normal(o["formulation"]) == normal(formulation)]
        rejected = [o for o in twins if o["state"] == "REJECTED"]
        if rejected and reopen_of != rejected[0]["id"]: raise Refused(f"formulation déjà rejetée ({rejected[0]['id']}) : la réouverture doit être explicite")
        live = [o for o in twins if o["state"] in ("PROPOSED", "ACCEPTED", "DEFERRED")]
        if live: return live[0]
        ident = "dec-" + sha(canon([chantier, normal(formulation), len(twins)]))[:12]
        d["decisions"][ident] = envelope("decision", ident, chantier, campaign, run, source, "PROPOSED", [L5.reference(p) for p in refs or []], formulation=formulation, author=author, authority=authority, perimeter=perimeter, justification=justification, consequences=consequences or [], reopen_of=reopen_of, replaces=None, replaced_by=None, history=[{"at": stamp(), "from": None, "to": "PROPOSED", "by": author, "proof": None}])
        return d["decisions"][ident]
    return st.mutate("decision-record", author, record)


def decision_transition(st: Store, ident: str, target: str, actor: str, authority: str, proof: str | None = None, by: str | None = None) -> dict[str, Any]:
    def record(d: dict[str, Any]) -> dict[str, Any]:
        o = get(d, "decisions", ident)
        if target not in DECISION_NEXT: raise Refused(f"état inconnu : {target}")
        if o["state"] == target: return o
        if target not in DECISION_NEXT[o["state"]]: raise Refused(f"transition interdite : {o['state']} vers {target}")
        if target in USER_ONLY and authority != "utilisateur": raise Refused(f"{target} revient à l'utilisateur, pas à une IA")
        ref = statement_proof(proof, ident, o["formulation"]) if target in USER_ONLY else None
        if target == "SUPERSEDED":
            new = get(d, "decisions", by or "")
            if new["state"] != "ACCEPTED" or new["chantier"] != o["chantier"] or new["id"] == ident: raise Refused("le remplacement exige une autre décision ACCEPTED du même chantier")
            amend(new, replaces=ident)
        history = o["history"] + [{"at": stamp(), "from": o["state"], "to": target, "by": actor, "proof": ref}]
        return amend(o, state=target, history=history, replaced_by=by if target == "SUPERSEDED" else o["replaced_by"])
    return st.mutate("decision-transition", actor, record)


def decisions_in(d: dict[str, Any], chantier: str, state: str | None = None) -> list[dict[str, Any]]:
    return [o for o in d["decisions"].values() if o["chantier"] == chantier and (not state or o["state"] == state)]


# --- Contraintes ------------------------------------------------------------------------

def constraint_register(st: Store, chantier: str, kind: str, action: str, duration: str, source: str, author: str, resource: str | None = None, run: str | None = None, expires_at: str | None = None, text: str | None = None) -> dict[str, Any]:
    if kind not in CONSTRAINT_KINDS: raise Refused(f"nature de contrainte inconnue : {kind}")
    if duration not in ("PERMANENTE", "CHANTIER", "TEMPORAIRE"): raise Refused("durée inconnue")
    if chantier == "*" and (duration != "PERMANENTE" or kind == "AUTORISATION"): raise Refused("seules des restrictions permanentes s'appliquent à tous les chantiers")
    if duration == "TEMPORAIRE" and not (expires_at or run): raise Refused("une contrainte temporaire exige une échéance ou un run")
    if expires_at: when(expires_at)
    known_chantier(st, chantier, run); no_secret(text, source, resource)

    def record(d: dict[str, Any]) -> dict[str, Any]:
        ident = "ctr-" + sha(canon([chantier, kind, action, resource, duration, run, expires_at]))[:12]
        if ident not in d["constraints"]: d["constraints"][ident] = envelope("constraint", ident, chantier, None, run, source, "ACTIVE", nature=kind, action=action, resource=resource, duration=duration, expires_at=expires_at, author=author, text=text)
        return d["constraints"][ident]
    return st.mutate("constraint-register", author, record)


def in_force(o: dict[str, Any], chantier: str, run: str | None) -> bool:
    if o["state"] != "ACTIVE" or o["chantier"] not in (chantier, "*"): return False
    if o["expires_at"] and L5.now() >= when(o["expires_at"]): return False
    return o["run"] is None or o["run"] == run


def covers(o: dict[str, Any], action: str, resource: str | None) -> bool:
    if o["action"] not in ("*", action): return False
    if not o["resource"]: return True
    if not resource: return o["nature"] in DENY
    a, b = o["resource"].replace("\\", "/").casefold().rstrip("/"), resource.replace("\\", "/").casefold().rstrip("/")
    return a == b or b.startswith(a + "/")


def constraint_check(d: dict[str, Any], chantier: str, run: str | None, action: str, resource: str | None = None) -> dict[str, Any]:
    """Une interdiction l'emporte toujours. Une action sensible sans autorisation en cours est refusée."""
    rows = [o for o in d["constraints"].values() if in_force(o, chantier, run) and covers(o, action, resource)]
    deny = [o["id"] for o in rows if o["nature"] in DENY]; allow = [o["id"] for o in rows if o["nature"] == "AUTORISATION"]
    sensitive = action in config()["authorization_required"]
    verdict = "FORBIDDEN" if deny else "ALLOWED" if allow else "NOT_AUTHORIZED" if sensitive else "UNRESTRICTED"
    return {"action": action, "resource": resource, "verdict": verdict, "forbidding": deny, "authorizing": allow}


# --- Opérations -------------------------------------------------------------------------

def operation_key(chantier: str, campaign: str, action: str, resources: list[str], intention: str) -> str:
    return "op-" + sha(canon([chantier, campaign, action, sorted(x.replace("\\", "/") for x in resources), normal(intention)]))[:16]


def file_refs(paths: list[str]) -> list[dict[str, Any]]:
    return [{"path": str(Path(p).resolve()), "sha256": sha(Path(p).read_bytes()) if Path(p).is_file() else None} for p in paths]


def parse_expect(text: str) -> dict[str, str]:
    kind, _, rest = text.partition("=")
    fields = {"file-sha": ("path", "sha256"), "file-exists": ("path",), "git-commit": ("repo", "subject"), "git-remote": ("repo", "remote", "branch", "sha")}
    if kind not in fields: raise Refused(f"vérification inconnue : {kind}")
    values = rest.split("|")
    if len(values) != len(fields[kind]) or not all(values): raise Refused(f"{kind} attend {'|'.join(fields[kind])}")
    return {"check": kind, **dict(zip(fields[kind], values))}


def verify_expect(e: dict[str, str]) -> str:
    """Observation en lecture seule : DONE, NOT_DONE ou UNKNOWN. Rien n'est rejoué."""
    if e["check"] in ("file-sha", "file-exists"):
        p = Path(e["path"])
        if not p.parent.is_dir(): return "UNKNOWN"
        if e["check"] == "file-exists": return "DONE" if p.is_file() else "NOT_DONE"
        return "DONE" if p.is_file() and sha(p.read_bytes()) == e["sha256"] else "NOT_DONE"
    git = L5.source("lot03").run_git
    if not Path(e["repo"]).is_dir(): return "UNKNOWN"
    if e["check"] == "git-commit":
        r = git(e["repo"], "log", "--format=%s", check=False)
        return "UNKNOWN" if r.returncode else "DONE" if e["subject"] in r.stdout.splitlines() else "NOT_DONE"
    r = git(e["repo"], "ls-remote", e["remote"], "refs/heads/" + e["branch"], check=False)
    return "UNKNOWN" if r.returncode else "DONE" if r.stdout.split("\t")[0] == e["sha"] else "NOT_DONE"


def credit_state(remaining: float | None) -> str:
    if remaining is None: return "UNKNOWN"
    state = L5.source("lot03").credit_reserve_state(remaining, config()["credit_reserve_percent"])
    return "PREPARE_HANDOFF" if state == "CONTINUE" and remaining < config()["credit_warning_percent"] else state


def operation_start(st: Store, run: str, session: str, intention: str, action: str, resources: list[str], replay: str = "MANUAL", external: bool = False, expects: list[str] | None = None, planned: bool = False, critical: bool = False, credits: float | None = None) -> dict[str, Any]:
    r, reg = responsible(st, run, session); chantier = r["chantier_id"]; no_secret(intention, resources, expects)
    if r["state"] != "RUNNING": raise Refused(f"run {r['state']} : aucune opération ne démarre")
    if replay not in ("REPLAYABLE", "MANUAL"): raise Refused("replay : REPLAYABLE ou MANUAL")
    checks = [parse_expect(x) for x in expects or []]; key = operation_key(chantier, r["campaign_id"], action, resources, intention)

    def record(d: dict[str, Any]) -> dict[str, Any]:
        last = d["checkpoints"].get(latest_id(d, run) or "")
        remaining = credits if credits is not None else (last or {}).get("credits_remaining")
        if credit_state(remaining) == "STOP_AT_RESERVE": raise Refused(f"réserve de crédits atteinte ({remaining} %) : aucune nouvelle étape")
        verdict = constraint_check(d, chantier, run, action)["verdict"]
        for res in resources or [None]:
            v = constraint_check(d, chantier, run, action, res)["verdict"]
            if v in ("FORBIDDEN", "NOT_AUTHORIZED"): raise Refused(f"contrainte : {action} {v} sur {res}")
            verdict = v
        old = d["operations"].get(key)
        if old:
            if old["state"] == "COMPLETED" or (old["state"] == "RECONCILED" and old["outcome"] == "DONE"): raise Refused(f"ALREADY_DONE : opération {key} déjà réalisée, aucune répétition")
            if old["state"] in OPEN_STATES or (old["state"] == "RECONCILED" and old["outcome"] in ("PARTIAL", "UNKNOWN")): raise Refused(f"opération {key} {old['state']} : vérifier et réconcilier avant tout nouvel essai")
            if old["state"] == "FAILED" and old["replay"] != "REPLAYABLE": raise Refused(f"opération {key} échouée et non rejouable automatiquement")
        if critical and (not last or any(o["run"] == run and o["updated_at"] > last["created_at"] for o in d["operations"].values())): raise Refused("opération critique : créer d'abord un checkpoint à jour")
        state = "PLANNED" if planned else "STARTED"; attempt = {"at": stamp(), "session": session, "run": run, "before": file_refs(resources)}
        body = dict(intention=intention, action=action, resources=resources, session=session, machine=reg["sessions"][session]["machine"], perimeter=r["worktree"] or r["repository"], started_at=None if planned else attempt["at"], ended_at=None, before=attempt["before"], after=[], result=None, proof=None, external=external, replay=replay, expects=checks, outcome=None, critical=critical, constraint_verdict=verdict)
        if old: return amend(old, state=state, run=run, attempts=old["attempts"] + [attempt], **body)
        d["operations"][key] = envelope("operation", key, chantier, r["campaign_id"], run, session, state, attempts=[] if planned else [attempt], **body)
        return d["operations"][key]
    return st.mutate("operation-start", session, record)


def operation_finish(st: Store, key: str, session: str, state: str, result: str, proof: str | None = None) -> dict[str, Any]:
    if state not in ("COMPLETED", "FAILED", "INTERRUPTED", "UNKNOWN"): raise Refused("état final : COMPLETED, FAILED, INTERRUPTED ou UNKNOWN")
    no_secret(result)
    if len(result) > config()["result_max_chars"]: raise Refused("résultat trop long : référencer une preuve, pas la sortie complète")
    o = get(st.read(), "operations", key); responsible(st, o["run"], session)

    def record(d: dict[str, Any]) -> dict[str, Any]:
        o = get(d, "operations", key)
        if o["state"] != "STARTED": raise Refused(f"opération {o['state']} : seule une opération STARTED se termine")
        ref = L5.reference(proof) if proof else None; after = file_refs(o["resources"])
        if state == "COMPLETED":
            if not ref: raise Refused("COMPLETED exige une preuve")
            unmet = [c for c in o["expects"] if verify_expect(c) != "DONE"]
            if unmet: raise Refused(f"COMPLETED contredit par l'état réel : {[c['check'] for c in unmet]}")
        return amend(o, state=state, ended_at=stamp(), result=result, proof=ref, after=after, outcome="DONE" if state == "COMPLETED" else None)
    return st.mutate("operation-finish", session, record)


def classify(o: dict[str, Any]) -> str:
    s, out = o["state"], o["outcome"]
    if s == "COMPLETED" or out == "DONE": return "realisee"
    if out == "PARTIAL": return "partiellement_realisee"
    if s == "PLANNED" or out == "NOT_DONE" or s == "FAILED": return "rejouable" if o["replay"] == "REPLAYABLE" else "non_rejouable_automatiquement"
    if o["external"] and not o["expects"]: return "effet_externe_inconnu"
    return "a_verifier"


def operation_status(d: dict[str, Any], key: str) -> dict[str, Any]:
    o = get(d, "operations", key); return {**o, "classification": classify(o)}


def operation_reconcile(st: Store, key: str, session: str, run: str, outcome: str | None = None, proof: str | None = None) -> dict[str, Any]:
    r, _ = responsible(st, run, session); o = get(st.read(), "operations", key)
    if o["chantier"] != r["chantier_id"]: raise Refused("opération d'un autre chantier")
    if o["state"] not in OPEN_STATES + ("RECONCILED",): raise Refused(f"opération {o['state']} : rien à réconcilier")
    observed = [verify_expect(c) for c in o["expects"]]
    if observed:
        found = "DONE" if set(observed) == {"DONE"} else "NOT_DONE" if set(observed) == {"NOT_DONE"} else "UNKNOWN" if "UNKNOWN" in observed else "PARTIAL"
        if outcome and outcome != found: raise Refused(f"résultat déclaré {outcome} contredit par l'observation {found}")
        ref = L5.reference(proof) if proof else None
    else:
        if outcome not in ("DONE", "NOT_DONE", "PARTIAL", "UNKNOWN") or not proof: raise Refused("aucune vérification automatique possible : résultat et preuve obligatoires")
        found, ref = outcome, L5.reference(proof)

    def record(d: dict[str, Any]) -> dict[str, Any]:
        o = get(d, "operations", key)
        return amend(o, state="RECONCILED", outcome=found, ended_at=o["ended_at"] or stamp(), after=file_refs(o["resources"]), proof=ref or o["proof"], reconciliation={"at": stamp(), "session": session, "observed": observed})
    return st.mutate("operation-reconcile", session, record)


# --- Checkpoints ------------------------------------------------------------------------

def run_checkpoints(d: dict[str, Any], run: str) -> list[dict[str, Any]]:
    return sorted([c for c in d["checkpoints"].values() if c["run"] == run], key=lambda c: c["ckpt_version"])


def latest_id(d: dict[str, Any], run: str) -> str | None:
    rows = run_checkpoints(d, run); return rows[-1]["id"] if rows else None


def git_state(repo: str | None) -> dict[str, Any] | None:
    """État Git et empreintes des fichiers non commités, pour voir un changement de contenu."""
    if not repo: return None
    card = L5.git_card(repo); root = Path(card["depot"])
    card["empreintes"] = {f: sha((root / f).read_bytes()) for f in sorted(set(card["modifies"]) | set(card["non_suivis"])) if (root / f).is_file()}
    return card


def patrimony(registry: str | None, objects: list[str]) -> list[dict[str, Any]]:
    return [{"object_id": o, "registry": str(Path(registry).resolve()) if registry else None} for o in objects]


def checkpoint_create(st: Store, run: str, session: str, next_action: str, summary: str, blockers: list[str] | None = None, tests: list[dict[str, Any]] | None = None, proofs: list[str] | None = None, files: list[str] | None = None, registry: str | None = None, objects: list[str] | None = None, credits: float | None = None, if_due: bool = False, base_version: int | None = None, cause: str = "ETAPE") -> dict[str, Any]:
    r, reg = responsible(st, run, session); chantier = r["chantier_id"]; no_secret(next_action, summary, blockers, tests)
    if not next_action.strip(): raise Refused("prochaine action obligatoire")
    repo = r["worktree"] or r["repository"]; state = git_state(repo)
    pre = r["git"].get("pre"); initial = None
    if pre and L5.intact(pre["lot03"]):
        inv = L5.load(pre["lot03"]["path"])["repository"]; initial = {"depot": inv["root"], "branche": inv["branch"], "head": inv["head"]}
    held = [{"id": k, "resource": x["resource"], "session": x["session"]} for k, x in reg["locks"].items() if x["run"] == run and x["state"] == "ACQUIRED"]
    scope = sorted({p["path"] for x in reg["scopes"].values() if x["run"] == run for p in x["write"]})
    pat = patrimony(registry, sorted(set(objects or []) | set(r["objects"])))

    def record(d: dict[str, Any]) -> dict[str, Any]:
        rows = run_checkpoints(d, run); current = rows[-1]["ckpt_version"] if rows else 0
        if base_version is not None and base_version != current: raise Stale(f"checkpoint courant v{current}, base v{base_version} : relire avant d'écrire")
        if if_due and rows and age(rows[-1]["created_at"]) < config()["checkpoint_interval_seconds"]: return {**rows[-1], "created": False}
        folder = st.ckpt_dir(run); used = [int(p.stem[1:]) for p in folder.glob("v*.json")] if folder.is_dir() else []
        version = 1 + max([current, *used])
        ins = applicable(d, chantier, r["campaign_id"], run); ops = [o for o in d["operations"].values() if o["chantier"] == chantier and o["campaign"] == r["campaign_id"]]
        done = [o["id"] for o in ops if classify(o) == "realisee"]
        body = {
            "schema": CKPT, "id": f"ckp-{run}-v{version}", "chantier": chantier, "mission": reg["campaigns"][r["campaign_id"]]["mission"], "campaign": r["campaign_id"], "run": run, "session": session,
            "machine": reg["sessions"][session]["machine"], "environment": reg["sessions"][session]["environment"], "model": reg["sessions"][session]["model"], "version": version, "created_at": stamp(), "cause": cause, "summary": summary,
            "instructions": [{"id": o["id"], "type": o["type"], "sha256": o["content_sha256"]} for o in ins],
            "decisions_accepted": [{"id": o["id"], "sha256": o["sha256"]} for o in decisions_in(d, chantier, "ACCEPTED")],
            "decisions_rejected": [{"id": o["id"], "sha256": o["sha256"]} for o in decisions_in(d, chantier, "REJECTED")],
            "constraints": [{"id": o["id"], "nature": o["nature"], "action": o["action"], "resource": o["resource"]} for o in d["constraints"].values() if in_force(o, chantier, run)],
            "write_scope": scope, "git_initial": initial, "git": state, "operations_done": done,
            "operations_open": [{"id": o["id"], "state": o["state"], "classification": classify(o)} for o in ops if o["id"] not in done],
            "files": file_refs(files or []), "commits": L5.source("lot03").run_git(repo, "log", "--format=%H", f"{initial['head']}..HEAD", check=False).stdout.split() if repo and initial and initial["head"] else [],
            "tests": tests or [], "proofs": [L5.reference(p) for p in proofs or []], "objects": pat, "blockers": blockers or [], "locks": held, "next_action": next_action,
            "credits_remaining": credits, "credit_state": credit_state(credits),
        }
        body["sha256"] = seal(body); path = folder / f"v{version}.json"
        if not st.dry_run:
            if path.exists(): raise Refused(f"version déjà écrite : {path}")
            folder.mkdir(parents=True, exist_ok=True); L5.Guarded(path).put(path, dumps(body))
        ident = body["id"]
        d["checkpoints"][ident] = envelope("checkpoint", ident, chantier, r["campaign_id"], run, session, "WRITTEN", ckpt_version=version, path=str(path), body_sha256=body["sha256"], credits_remaining=credits)
        return {**d["checkpoints"][ident], "created": True}
    return st.mutate("checkpoint-create", session, record)


REQUIRED = ("schema", "id", "chantier", "mission", "campaign", "run", "session", "machine", "version", "created_at", "instructions", "decisions_accepted", "decisions_rejected", "constraints", "operations_done", "operations_open", "next_action", "sha256")


def read_checkpoint(path: str | Path) -> tuple[str, dict[str, Any] | None, list[str]]:
    p = Path(path)
    if not p.is_file(): return "UNAVAILABLE", None, ["fichier de checkpoint absent"]
    try: body = json.loads(p.read_bytes().decode("utf-8"))
    except ValueError: return "CORRUPTED", None, ["JSON illisible"]
    if not isinstance(body, dict) or not sealed(body): return "CORRUPTED", None, ["empreinte du contenu divergente"]
    missing = [k for k in REQUIRED if k not in body or body[k] in (None, "")]
    if missing: return "INCOMPLETE", body, [f"champs absents : {', '.join(missing)}"]
    if body["schema"] != CKPT: return "CONFLICT", body, [f"schéma incompatible : {body['schema']}"]
    return "VALID", body, []


def checkpoint_verify(st: Store, ident: str, repo: str | None = None) -> dict[str, Any]:
    d = st.read(); meta = get(d, "checkpoints", ident); state, body, reasons = read_checkpoint(meta["path"])
    if body and state == "VALID" and body["sha256"] != meta["body_sha256"]: state, reasons = "CORRUPTED", ["empreinte différente de celle enregistrée"]
    out = {"checkpoint": ident, "run": meta["run"], "version": meta["ckpt_version"], "findings": {}}
    if state != "VALID": return {**out, "state": state, "findings": {state: reasons}}
    found: dict[str, list[str]] = {}
    def add(level: str, text: str) -> None: found.setdefault(level, []).append(text)
    reg = st.registry(); run = reg["runs"].get(meta["run"])
    if not run: add("UNAVAILABLE", "run inconnu du registre LOT 05")
    else:
        if run["responsible_session"] not in (None, body["session"]): add("CONFLICT", f"responsabilité reprise par {run['responsible_session']}")
        extra = sorted({p["path"] for x in reg["scopes"].values() if x["run"] == meta["run"] for p in x["write"]})
        wider = [p for p in extra if not any(L5.key(p) == L5.key(q) or L5.contains(q, p) for q in body["write_scope"])]
        if wider: add("CONFLICT", f"élargissement de périmètre : {wider}")
    for ref in body["proofs"] + [i for i in body.get("files", []) if i["sha256"]]:
        p = Path(ref["path"])
        if not p.is_file(): add("INCOMPLETE", f"référence manquante : {p}")
        elif sha(p.read_bytes()) != ref["sha256"]: add("CONFLICT", f"empreinte divergente : {p}")
    for obj in body["objects"]:
        if not obj["registry"]: continue
        if not Path(obj["registry"]).is_file(): add("INCOMPLETE", f"registre patrimonial absent : {obj['registry']}")
        elif obj["object_id"] not in L5.load(obj["registry"])["objects"]: add("INCOMPLETE", f"objet patrimonial manquant : {obj['object_id']}")
    for item in body["instructions"]:
        o = d["instructions"].get(item["id"])
        try: instruction_text(st, o) if o else None
        except Refused as e: add("CONFLICT", str(e))
        if not o: add("INCOMPLETE", f"instruction manquante : {item['id']}")
    ins = applicable(d, body["chantier"], body["campaign"], body["run"])
    if contradictions(ins): add("CONFLICT", "instructions contradictoires non résolues")
    if [o["id"] for o in ins] != [x["id"] for x in body["instructions"]]: add("STALE", "instructions applicables modifiées")
    for label, state_name in (("decisions_accepted", "ACCEPTED"), ("decisions_rejected", "REJECTED")):
        if {o["id"] for o in decisions_in(d, body["chantier"], state_name)} != {x["id"] for x in body[label]}: add("STALE", f"décisions {state_name} modifiées")
    newer = [o["id"] for o in d["operations"].values() if o["chantier"] == body["chantier"] and o["campaign"] == body["campaign"] and o["updated_at"] > body["created_at"]]
    if newer: add("STALE", f"opérations postérieures : {newer}")
    if meta["ckpt_version"] != run_checkpoints(d, meta["run"])[-1]["ckpt_version"]: add("STALE", "un checkpoint plus récent existe")
    if body["git"]:
        target = repo or body["git"]["depot"]
        if not Path(target).is_dir(): add("UNKNOWN", f"dépôt inaccessible : {target}")
        else:
            live = git_state(target)
            changed = [k for k in ("branche", "head", "modifies", "non_suivis", "empreintes") if live.get(k) != body["git"].get(k)]
            if changed: add("STALE", f"état Git modifié depuis le checkpoint : {', '.join(changed)}")
    order = ("UNAVAILABLE", "CORRUPTED", "INCOMPLETE", "CONFLICT", "STALE", "UNKNOWN")
    return {**out, "state": next((s for s in order if s in found), "VALID"), "findings": found}


def checkpoint_recover(st: Store, run: str, reindex: bool = False) -> dict[str, Any]:
    """Distingue le dernier écrit du dernier intègre. Ne restaure et n'écrase aucun travail."""
    d = st.read(); folder = st.ckpt_dir(run)
    files = sorted(folder.glob("v*.json"), key=lambda p: int(p.stem[1:])) if folder.is_dir() else []
    seen = [(int(p.stem[1:]), *read_checkpoint(p)[:2], p) for p in files]
    for c in run_checkpoints(d, run):
        if not Path(c["path"]).is_file(): seen.append((c["ckpt_version"], "UNAVAILABLE", None, Path(c["path"])))
    seen.sort(key=lambda x: x[0])
    good = [x for x in seen if x[1] == "VALID"]
    indexed = {c["ckpt_version"] for c in run_checkpoints(d, run)}
    orphans = [x for x in good if x[0] not in indexed]
    out = {"run": run, "last_written": seen[-1][0] if seen else None, "last_intact": good[-1][0] if good else None, "intact_path": str(good[-1][3]) if good else None, "damaged": {x[0]: x[1] for x in seen if x[1] != "VALID"}, "orphans": [x[0] for x in orphans], "restored_over_work": False, "reindexed": []}
    if reindex and orphans:
        def record(d: dict[str, Any]) -> dict[str, Any]:
            for version, _, body, path in orphans:
                if body["id"] not in d["checkpoints"]: d["checkpoints"][body["id"]] = envelope("checkpoint", body["id"], body["chantier"], body["campaign"], run, "récupération", "RECOVERED", ckpt_version=version, path=str(path), body_sha256=body["sha256"], credits_remaining=body["credits_remaining"])
            return {"id": run}
        st.mutate("checkpoint-recover", "récupération", record); out["reindexed"] = [] if st.dry_run else out["orphans"]
    return out


# --- PRE-RESUME et reprise --------------------------------------------------------------

def resume_check(st: Store, run: str, session: str, repo: str | None = None, checkpoint: str | None = None) -> dict[str, Any]:
    """Compare l'enregistré à l'accessible. Aucune écriture, aucune exécution."""
    d = st.read(); reg = st.registry()
    r = L5.get(reg, "runs", run); s = L5.get(reg, "sessions", session); chantier = r["chantier_id"]
    ident = checkpoint or latest_id(d, run); reasons: dict[str, list[str]] = {}
    def add(level: str, text: str) -> None: reasons.setdefault(level, []).append(text)
    check = body = None
    if not ident: add("INFORMATION_INACCESSIBLE", "aucun checkpoint pour ce run")
    else:
        check = checkpoint_verify(st, ident, repo); state, body, _ = read_checkpoint(get(d, "checkpoints", ident)["path"])
        for level, items in check["findings"].items():
            for text in items:
                if level in ("CORRUPTED", "UNAVAILABLE", "INCOMPLETE"): add("SUSPENDRE", text)
                elif level == "UNKNOWN": add("INFORMATION_INACCESSIBLE", text)
                elif level == "STALE": add("VERIFIER_AVANT_REPRISE", text)
                elif not text.startswith("responsabilité reprise"): add("CONFLIT", text)
    if r["state"] in L5.TERMINAL: add("SUSPENDRE", f"run {r['state']}")
    if r["state"] == "HOLD": add("SUSPENDRE", "run en HOLD : levée humaine requise")
    holder = r["responsible_session"]
    if holder and holder != session and r["state"] != "HANDOFF_READY":
        seen = L5.session_observed(reg, holder)
        if seen not in ("PROCESS_STOPPED", "INTERRUPTED", "ENDED"): add("CONFLIT", f"la session {holder} est responsable et non prouvée inactive ({seen})")
    if s["active_chantier"] != chantier: add("CONFLIT", f"chantier actif de la session : {s['active_chantier']}")
    waiting = [h for h in reg["handoffs"].values() if h["run"] == run and h["status"] == "PROPOSED"]
    for h in waiting:
        if (h["to_environment"] and h["to_environment"] != s["environment"]) or (h["to_session"] and h["to_session"] != session): add("CONFLIT", "passation destinée à un autre repreneur")
    for k, x in reg["locks"].items():
        if x["state"] == "RELEASED" or x["session"] in (session, holder): continue
        if body and any(L5.overlaps(x["resource"], p) for p in body["write_scope"]): add("CONFLIT", f"verrou incompatible {k} tenu par {x['session']}")
    target = repo or r["worktree"] or r["repository"]
    if target and not Path(target).is_dir(): add("INFORMATION_INACCESSIBLE", f"dépôt inaccessible sur cette machine : {target}")
    ops = [operation_status(d, k) for k, o in d["operations"].items() if o["chantier"] == chantier and o["campaign"] == r["campaign_id"]]
    pending = [o for o in ops if o["classification"] in ("a_verifier", "effet_externe_inconnu", "partiellement_realisee")]
    for o in pending: add("RECONCILIER", f"{o['id']} {o['classification']} : {o['intention']}")
    ins = applicable(d, chantier, r["campaign_id"], run)
    if not any(o["type"] == "PRINCIPALE" for o in ins): add("INFORMATION_INACCESSIBLE", "instruction principale non enregistrée")
    order = ("CONFLIT", "SUSPENDRE", "INFORMATION_INACCESSIBLE", "RECONCILIER", "VERIFIER_AVANT_REPRISE")
    verdict = next((v for v in order if v in reasons), "REPRENDRE")
    return {"run": run, "session": session, "chantier": chantier, "checkpoint": ident, "checkpoint_state": check["state"] if check else "UNAVAILABLE", "verdict": verdict, "reasons": reasons, "responsible": holder, "run_state": r["state"]}


def resume_plan(st: Store, run: str, session: str, repo: str | None = None) -> dict[str, Any]:
    v = resume_check(st, run, session, repo); d = st.read(); r = st.registry()["runs"][run]
    ops = [operation_status(d, k) for k, o in d["operations"].items() if o["chantier"] == r["chantier_id"] and o["campaign"] == r["campaign_id"]]
    body = read_checkpoint(d["checkpoints"][v["checkpoint"]]["path"])[1] if v["checkpoint"] else None
    group = lambda *names: [{"id": o["id"], "intention": o["intention"]} for o in ops if o["classification"] in names]
    return {**v, "do_not_repeat": group("realisee"), "verify_first": group("a_verifier", "effet_externe_inconnu", "partiellement_realisee"), "may_replay": group("rejouable"), "needs_decision": group("non_rejouable_automatiquement"),
            "next_action": (body or {}).get("next_action") if v["verdict"] == "REPRENDRE" else {"CONFLIT": "ne rien exécuter : résoudre le conflit", "SUSPENDRE": "ne rien exécuter", "INFORMATION_INACCESSIBLE": "rendre l'information accessible", "RECONCILIER": "operation-reconcile sur chaque opération ouverte", "VERIFIER_AVANT_REPRISE": "relire les écarts puis écrire un nouveau checkpoint"}[v["verdict"]]}


def resume_execute(st: Store, run: str, session: str, handoff: str | None = None, repo: str | None = None, acknowledge: bool = False) -> dict[str, Any]:
    """Seule action : la prise de responsabilité prévue par le LOT 05, puis sa trace."""
    begun = time.perf_counter(); v = resume_check(st, run, session, repo)
    accepted = ("REPRENDRE",) + (("VERIFIER_AVANT_REPRISE", "RECONCILIER") if acknowledge else ())
    if v["verdict"] not in accepted: raise Refused(f"PRE-RESUME {v['verdict']} : " + "; ".join(x for items in v["reasons"].values() for x in items)[:600])
    if st.dry_run: return {"dry_run": True, **v}

    def take(reg: dict[str, Any]) -> dict[str, Any]:
        L5.touch(reg, session); r = L5.get(reg, "runs", run)
        if r["responsible_session"] == session and r["state"] == "RUNNING": return {"previous_session": session, "locks_transferred": [], "already": True}
        if r["state"] == "RUNNING": L5.reconcile(reg)
        out = L5.resume(reg, session, run, handoff)
        return {"previous_session": out["previous_session"], "locks_transferred": out["locks_transferred"], "already": False}
    taken = L5.Store(st.chantiers).mutate("resume", session, take)

    def record(d: dict[str, Any]) -> dict[str, Any]:
        ident = "res-" + uuid.uuid4().hex[:10]
        d["resumes"][ident] = envelope("resume", ident, v["chantier"], None, run, session, "RESUMED", pre_resume=v, checkpoint=v["checkpoint"], previous_session=taken["previous_session"], locks_transferred=taken["locks_transferred"], already=taken["already"], duration_seconds=round(time.perf_counter() - begun, 4))
        return d["resumes"][ident]
    return st.mutate("resume-execute", session, record)


# --- Paquet de reprise ------------------------------------------------------------------

def bundle_build(st: Store, run: str) -> dict[str, Any]:
    d = st.read(); reg = st.registry(); r = L5.get(reg, "runs", run); chantier = r["chantier_id"]
    ident = latest_id(d, run)
    if not ident: raise Refused("aucun checkpoint : le paquet ne serait pas autonome")
    state, ck, why = read_checkpoint(d["checkpoints"][ident]["path"])
    if state != "VALID": raise Refused(f"checkpoint {state} : {why}")
    ins = applicable(d, chantier, r["campaign_id"], run)
    if not any(o["type"] == "PRINCIPALE" for o in ins): raise Refused("instruction principale non enregistrée")
    repo = r["worktree"] or r["repository"]
    def portable(path: str) -> str:
        return "{REPO}" + path[len(repo):].replace("\\", "/") if repo and (L5.key(path) == L5.key(repo) or L5.contains(repo, path)) else path
    ops = [operation_status(d, k) for k, o in d["operations"].items() if o["chantier"] == chantier and o["campaign"] == r["campaign_id"]]
    body = {
        "schema": BUNDLE, "generated_at": stamp(), "version": ck["version"], "chantier": chantier, "campaign": r["campaign_id"], "run": run, "mission": ck["mission"], "source_machine": ck["machine"], "source_repository": repo,
        "instructions": [{**o, "content": instruction_text(st, o)} for o in ins],
        "contradictions": contradictions(ins),
        "decisions": [o for o in d["decisions"].values() if o["chantier"] == chantier],
        "constraints": [o for o in d["constraints"].values() if in_force(o, chantier, run)],
        "operations": [{k: v for k, v in o.items() if k != "classification"} for o in ops],
        "done": [o["intention"] for o in ops if o["classification"] == "realisee"],
        "remaining": [{"id": o["id"], "intention": o["intention"], "classification": o["classification"]} for o in ops if o["classification"] != "realisee"],
        "proofs": [{"path": portable(x["path"]), "sha256": x["sha256"]} for x in ck["proofs"]] + [{"path": portable(o["proof"]["path"]), "sha256": o["proof"]["sha256"]} for o in ops if o["proof"]],
        "files": sorted({portable(x["path"]) for x in ck["files"]} | {portable(x) for o in ops for x in o["resources"]}),
        "state": {"run": r["state"], "git": ck["git"], "objects": ck["objects"]}, "blockers": ck["blockers"], "next_action": ck["next_action"],
        "checkpoint": {"id": ident, "path": d["checkpoints"][ident]["path"], "sha256": ck["sha256"]},
    }
    body["sha256"] = seal(body); return body


def markdown(b: dict[str, Any]) -> str:
    """Rendu déterministe du paquet JSON ; aucun texte n'est résumé."""
    L = [f"# Paquet de reprise : {b['run']}", "", f"- chantier : {b['chantier']} ; campagne : {b['campaign']}", f"- mission : {b['mission']}", f"- version : {b['version']} ; généré le {b['generated_at']}", f"- empreinte : {b['sha256']}", f"- machine source : {b['source_machine']} ; dépôt : {b['source_repository']}", ""]
    L += ["## Prochaine action autorisée", "", b["next_action"], ""]
    for o in b["instructions"]:
        fence = "~~~~~~"
        L += [f"## Instruction {o['type']} {o['id']} (v{o['lineage_version']}, sha256 {o['content_sha256']})", "", fence, o["content"], fence, ""]
    for title, states in (("Décisions validées", ("ACCEPTED",)), ("Décisions rejetées (ne pas réintroduire)", ("REJECTED",)), ("Autres décisions (non validées)", ("PROPOSED", "DEFERRED", "SUPERSEDED", "REVOKED", "UNKNOWN"))):
        rows = [f"- {o['id']} [{o['state']}] {o['formulation']} (source : {o['provenance']})" for o in b["decisions"] if o["state"] in states]
        L += [f"## {title}", "", *(rows or ["(aucune)"]), ""]
    L += ["## Contraintes", "", *([f"- {o['nature']} {o['action']} {o['resource'] or ''} ({o['duration']})".rstrip() for o in b["constraints"]] or ["(aucune)"]), ""]
    L += ["## Acquis (ne pas répéter)", "", *([f"- {x}" for x in b["done"]] or ["(aucun)"]), ""]
    L += ["## Opérations restantes", "", *([f"- {x['id']} [{x['classification']}] {x['intention']}" for x in b["remaining"]] or ["(aucune)"]), ""]
    L += ["## Preuves", "", *([f"- {x['path']} ({x['sha256']})" for x in b["proofs"]] or ["(aucune)"]), ""]
    L += ["## Fichiers concernés", "", *([f"- {x}" for x in b["files"]] or ["(aucun)"]), ""]
    L += ["## Blocages", "", *([f"- {x}" for x in b["blockers"]] or ["(aucun)"]), ""]
    L += ["## État", "", f"- run : {b['state']['run']}", f"- git : {json.dumps(b['state']['git'], ensure_ascii=False)}", f"- contradictions : {json.dumps(b['contradictions'], ensure_ascii=False)}", f"- checkpoint : {b['checkpoint']['id']} ({b['checkpoint']['sha256']})", ""]
    return "\n".join(L)


BUNDLE_KEYS = ("schema", "generated_at", "version", "chantier", "campaign", "run", "mission", "source_machine", "source_repository", "instructions", "contradictions", "decisions", "constraints", "operations", "done", "remaining", "proofs", "files", "state", "blockers", "next_action", "checkpoint", "sha256")


def bundle_problems(b: Any, md: str | None = None) -> list[str]:
    if not isinstance(b, dict) or b.get("schema") != BUNDLE: return ["schéma de paquet inconnu"]
    out = [f"champ absent : {k}" for k in BUNDLE_KEYS if k not in b] + [f"champ non prévu : {k}" for k in b if k not in BUNDLE_KEYS]
    if out: return out
    if not sealed(b): return ["empreinte du paquet divergente : contenu altéré"]
    if not any(o.get("type") == "PRINCIPALE" for o in b["instructions"]): out.append("instruction principale absente")
    out += [f"contenu d'instruction altéré : {o['id']}" for o in b["instructions"] if sha(o.get("content", "").encode("utf-8")) != o.get("content_sha256")]
    out += [f"objet altéré : {o.get('id')}" for k in ("decisions", "constraints", "operations") for o in b[k] if not sealed(o)]
    if not str(b["next_action"]).strip(): out.append("prochaine action absente")
    if md is not None and md != markdown(b): out.append("le Markdown ne correspond pas au JSON")
    return out


def bundle_export(st: Store, run: str, out: str) -> dict[str, Any]:
    begun = time.perf_counter(); b = bundle_build(st, run); folder = Path(out).resolve()
    j, m = folder / f"reprise_{run}_v{b['version']}.json", folder / f"reprise_{run}_v{b['version']}.md"
    L5.new_file(j); L5.new_file(m); data, text = dumps(b).encode("utf-8"), markdown(b).encode("utf-8")
    if not st.dry_run: L5.write_new(j, data); L5.write_new(m, text)
    return {"json": str(j), "markdown": str(m), "sha256": b["sha256"], "bytes_json": len(data), "bytes_markdown": len(text), "duration_seconds": round(time.perf_counter() - begun, 4)}


def resolve_paths(b: dict[str, Any], repo: str | None) -> dict[str, Any]:
    found, missing = {}, []
    for item in b["files"] + [x["path"] for x in b["proofs"]]:
        target = item.replace("{REPO}", str(Path(repo).resolve())) if repo and item.startswith("{REPO}") else item
        if target.startswith("{REPO}") or not Path(target).exists(): missing.append(item)
        else: found[item] = str(Path(target).resolve())
    divergent = [x["path"] for x in b["proofs"] if x["path"] in found and sha(Path(found[x["path"]]).read_bytes()) != x["sha256"]]
    return {"resolved": found, "missing": sorted(set(missing)), "divergent": divergent}


def bundle_import(st: Store, file: str, repo: str | None = None) -> dict[str, Any]:
    """Données seulement : rien n'est exécuté, aucune responsabilité n'est prise."""
    b = json.loads(Path(file).read_text(encoding="utf-8-sig")); bad = bundle_problems(b)
    if bad: raise Refused("paquet refusé : " + "; ".join(bad[:5]))

    def record(d: dict[str, Any]) -> dict[str, Any]:
        added: dict[str, int] = {}; clash = []
        for kind in ("instructions", "decisions", "constraints", "operations"):
            added[kind] = 0
            for item in b[kind]:
                o = {k: v for k, v in item.items() if k != "content"}; old = d[kind].get(o["id"])
                if old and old["sha256"] != o["sha256"]: clash.append(o["id"])
                elif not old:
                    if kind == "instructions": o["sha256"] = seal(o); st.blob(item["content"].encode("utf-8"))
                    d[kind][o["id"]] = o; added[kind] += 1
        if clash: raise Refused(f"conflit avec les objets locaux, rien n'est importé : {clash[:5]}")
        return {"id": b["run"], "added": added}
    out = st.mutate("bundle-import", "import", record)
    return {**out, "paths": resolve_paths(b, repo), "source_machine": b["source_machine"], "executed": False}


# --- Passation --------------------------------------------------------------------------

def handoff_create(st: Store, run: str, session: str, output: str, next_action: str, to_environment: str | None = None, to_session: str | None = None, cause: str = "TRANSFERT", tests: list[dict[str, Any]] | None = None, proofs: list[str] | None = None, blockers: list[str] | None = None, credits: float | None = None) -> dict[str, Any]:
    """Checkpoint, passation LOT 05 inchangée, puis complément LOT 06 qui la référence."""
    out = L5.new_file(output); base = out.with_name(out.stem + ".lot05.json"); L5.new_file(base)
    if st.dry_run: responsible(st, run, session); return {"dry_run": True, "would_write": [str(out), str(base)]}
    ck = checkpoint_create(st, run, session, next_action, "passation", tests=tests, proofs=proofs, blockers=blockers, credits=credits, cause=cause)
    five = L5.handoff(L5.Store(st.chantiers, st.dry_run), run, session, str(base), next_action, to_environment, to_session, tests or [], proofs, blockers, None, cause)
    d = st.read(); r = st.registry()["runs"][run]; chantier = r["chantier_id"]
    reprise = L5.load(base)["reprise"]
    reprise["decisions_validees"] = [{"decision": o["formulation"], "par": o["author"], "date": o["history"][-1]["at"][:10]} for o in decisions_in(d, chantier, "ACCEPTED")]
    reprise["taches_terminees"] += [o["intention"] for o in d["operations"].values() if o["chantier"] == chantier and classify(o) == "realisee"]
    reprise["taches_restantes"] += [o["intention"] for o in d["operations"].values() if o["chantier"] == chantier and classify(o) != "realisee"]
    bad = L5.contract02("06", reprise)
    if bad: raise Refused("reprise LOT 02 invalide : " + "; ".join(bad[:5]))
    body = {"schema": "lot06/handoff/1", "lot05": {"id": five["handoff"], **five["document"]}, "checkpoint": {"id": ck["id"], "path": ck["path"], "sha256": ck["body_sha256"]}, "bundle": bundle_build(st, run), "reprise": reprise}
    body["sha256"] = seal(body)
    if not st.dry_run: L5.write_new(out, dumps(body).encode("utf-8"))

    def record(d: dict[str, Any]) -> dict[str, Any]:
        ident = five["handoff"]
        d["handoffs"][ident] = envelope("handoff", ident, chantier, r["campaign_id"], run, session, "PROPOSED", [L5.reference(out)] if not st.dry_run else [], to_environment=to_environment, to_session=to_session, path=str(out), checkpoint=ck["id"])
        return d["handoffs"][ident]
    return st.mutate("handoff-create", session, record)


def handoff_accept(st: Store, handoff: str, session: str, repo: str | None = None) -> dict[str, Any]:
    d = st.read(); h = get(d, "handoffs", handoff)
    if h["state"] != "PROPOSED": raise Refused("passation déjà acceptée")
    if not L5.intact(h["refs"][0]) or not sealed(L5.load(h["path"])): raise Refused("document de passation LOT 06 absent ou modifié")
    res = resume_execute(st, h["run"], session, handoff, repo)

    def record(d: dict[str, Any]) -> dict[str, Any]: return amend(get(d, "handoffs", handoff), state="ACCEPTED", accepted_by=session)
    st.mutate("handoff-accept", session, record); return res


# --- Reçu, vérification, métriques ------------------------------------------------------

def receipt(st: Store, run: str, session: str, output: str, next_action: str, tests: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """L'état est calculé à partir des registres, jamais fourni."""
    out = L5.new_file(output); r, reg = responsible(st, run, session); d = st.read(); chantier = r["chantier_id"]
    resumes = [x for x in d["resumes"].values() if x["run"] == run and x["provenance"] == session]
    ident = latest_id(d, run); why: list[str] = []
    if not resumes: why.append("aucune reprise enregistrée pour cette session")
    check = checkpoint_verify(st, ident) if ident else None
    if not check or check["state"] != "VALID": why.append(f"dernier checkpoint {check['state'] if check else 'UNAVAILABLE'}")
    ops = [o for o in d["operations"].values() if o["chantier"] == chantier and o["campaign"] == r["campaign_id"]]
    why += [f"opération non aboutie : {o['id']} {classify(o)}" for o in ops if classify(o) != "realisee"]
    if not tests: why.append("aucun test déclaré")
    why += [f"test non PASS : {t.get('commande')}" for t in tests or [] if t.get("resultat") != "PASS"]
    proofs = [{"chemin": o["proof"]["path"], "sha256": o["proof"]["sha256"]} for o in ops if o["proof"]]
    if ident: proofs.append({"chemin": d["checkpoints"][ident]["path"], "sha256": sha(Path(d["checkpoints"][ident]["path"]).read_bytes())})
    why += [f"preuve absente ou modifiée : {p['chemin']}" for p in proofs if not L5.intact({"path": p["chemin"], "sha256": p["sha256"]})]
    s = reg["sessions"][session]; env = s["environment"] if s["environment"] in ("claude-code", "codex", "agy") else "script"
    core = {"contrat": "receipt/1", "chantier_id": chantier, "etat": "PARTIAL" if why else "COMPLETED", "ecrit_le": L5.second(), "auteur": {"environnement": env, "modele": s["model"], "effort": s["effort"], "session": session},
            "git_initial": None, "git_final": None, "fichiers_nouveaux": [], "fichiers_modifies": [], "tests": tests or [], "preuves": proofs, "commits": [], "synchronisation": {"attendue": False, "verifiee": "SANS_OBJET"}, "ressources": {}, "perimetre_respecte": not any("élargissement" in x for v in (check or {}).get("findings", {}).values() for x in v), "restes": why, "prochaine_action": next_action}
    bad = L5.contract02("18", core)
    if bad: raise Refused("reçu LOT 02 invalide : " + "; ".join(bad[:5]))
    body = {"schema": "lot06/receipt/1", "run": run, "checkpoint": ident, "resume": resumes[-1]["id"] if resumes else None, "operations_done": [o["id"] for o in ops if classify(o) == "realisee"], "receipt": core}
    body["sha256"] = seal(body)
    if not st.dry_run: L5.write_new(out, dumps(body).encode("utf-8"))
    return {"status": core["etat"], "reasons": why, "path": str(out), "sha256": body["sha256"]}


def receipt_verify(path: str) -> dict[str, Any]:
    b = L5.load(path); bad = [] if sealed(b) else ["reçu modifié"]
    bad += [f"preuve absente ou modifiée : {p['chemin']}" for p in b["receipt"]["preuves"] if not L5.intact({"path": p["chemin"], "sha256": p["sha256"]})]
    return {"valid": not bad, "problems": bad, "status": b["receipt"]["etat"]}


def verify(st: Store) -> dict[str, Any]:
    if not st.path.is_file(): return {"valid": False, "problems": ["registre absent"], "version": 0}
    guard = L5.Guarded(st.path); meta = guard.meta(); found = []
    try: d = st.read()
    except (ValueError, Refused) as e: return {"valid": False, "problems": [f"registre illisible : {e}"], "version": meta["version"]}
    if guard.digest() != meta["sha256"] or meta["pending"]: found.append("écriture interrompue ou hors protection")
    found += [f"objet altéré : {o['id']}" for k in KINDS for o in d[k].values() if not sealed(o)]
    for o in d["instructions"].values():
        try: instruction_text(st, o)
        except Refused as e: found.append(str(e))
    for c in d["checkpoints"].values():
        state = read_checkpoint(c["path"])[0]
        if state != "VALID": found.append(f"checkpoint {c['id']} : {state}")
    return {"valid": not found, "problems": found, "version": meta["version"], "counts": {k: len(d[k]) for k in KINDS}}


def metrics(st: Store) -> dict[str, Any]:
    d = st.read(); ops = d["operations"].values(); dec = d["decisions"].values()
    states = {c: checkpoint_verify(st, c)["state"] for c in d["checkpoints"]}
    return {"instructions": len(d["instructions"]), "instruction_versions": max([o["lineage_version"] for o in d["instructions"].values()] or [0]),
            "contradictions": sum(len(contradictions(applicable(d, c, None, None))) for c in {o["chantier"] for o in d["instructions"].values()}),
            "decisions": len(dec), "decisions_accepted": sum(o["state"] == "ACCEPTED" for o in dec), "decisions_rejected": sum(o["state"] == "REJECTED" for o in dec), "constraints": len(d["constraints"]),
            "operations": len(ops), "operations_open": sum(o["state"] in OPEN_STATES for o in ops), "operations_reconciled": sum(o["state"] == "RECONCILED" for o in ops),
            "checkpoints": len(states), "checkpoints_valid": sum(s == "VALID" for s in states.values()), "checkpoints_stale": sum(s == "STALE" for s in states.values()),
            "handoffs": len(d["handoffs"]), "resumes": len(d["resumes"]), "resume_seconds": [x["duration_seconds"] for x in d["resumes"].values()],
            "disk_bytes": sum(p.stat().st_size for p in [st.path, *st.blob_dir().glob("*"), *Path(str(st.path) + ".checkpoints").glob("*/*.json")] if p.is_file()), "credits": "UNKNOWN"}


# --- CLI --------------------------------------------------------------------------------

def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="lot06_reprise.py", description="Persistance et reprise inter-IA. Codes : 0 succès, 1 constat négatif, 2 refus ou erreur.")
    ap.add_argument("--store", default=str(ROOT / "persistance.json"), help="registre de persistance"); ap.add_argument("--chantiers", default=str(ROOT / "chantiers.json"), help="registre LOT 05")
    ap.add_argument("--human", action="store_true", help="sortie lisible"); ap.add_argument("--dry-run", action="store_true", help="simulation sans écriture")
    ap.add_argument("--expected-version", type=int, help="refuse si le registre a changé"); ap.add_argument("--timeout", type=float, help="attente maximale du mutex")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name: str, text: str, *args: Any) -> None:
        p = sub.add_parser(name, help=text)
        for a in args:
            names, kw = (a, {}) if isinstance(a, str) else (a[0], a[1]); p.add_argument(*names.split("|"), **kw)
    req = {"required": True}; many = {"action": "append"}; yes = {"action": "store_true"}; num = {"type": float}
    ch = ("--chantier", req); ses = ("--session", req); run = ("--run", req); out = ("--output", req); nxt = ("--next-action", req)
    cmd("instruction-register", "enregistre une instruction telle quelle", ch, ("--type", {"required": True, "choices": INSTRUCTION_TYPES}), ("--file", req), ("--author", req), ("--provenance", req), "--campaign", "--run", "--relates-to", ("--clause", many), ("--authority", {"default": "ia", "choices": ["ia", "utilisateur"]}), "--proof")
    cmd("instruction-show", "contenu exact d'une instruction", "id"); cmd("instruction-version", "versions d'une lignée", "id")
    cmd("instruction-check", "instructions applicables, contradictions, empreintes", ch, "--campaign", "--run")
    cmd("decision-record", "propose une décision", ch, ("--formulation", req), ("--source", req), ("--author", req), ("--authority", {"required": True, "choices": ["ia", "utilisateur"]}), ("--perimeter", req), "--campaign", "--run", "--justification", ("--consequence", many), "--reopen-of", ("--ref", many))
    cmd("decision-list", "liste", ch, ("--state", {"choices": list(DECISION_NEXT)})); cmd("decision-show", "détail", "id")
    cmd("decision-transition", "change l'état d'une décision", "id", ("state", {"choices": list(DECISION_NEXT)}), ("--actor", req), ("--authority", {"required": True, "choices": ["ia", "utilisateur"]}), "--proof", "--by")
    cmd("constraint-register", "enregistre une contrainte", ch, ("--kind", {"required": True, "choices": CONSTRAINT_KINDS}), ("--action", req), ("--duration", {"required": True, "choices": ["PERMANENTE", "CHANTIER", "TEMPORAIRE"]}), ("--source", req), ("--author", req), "--resource", "--run", "--expires-at", "--text")
    cmd("constraint-check", "l'action est-elle permise", ch, ("--action", req), "--run", "--resource")
    cmd("operation-start", "déclare une opération", run, ses, ("--intention", req), ("--action", req), ("--resource", many), ("--replay", {"default": "MANUAL", "choices": ["REPLAYABLE", "MANUAL"]}), ("--external", yes), ("--expect", many), ("--planned", yes), ("--critical", yes), ("--credits", num))
    cmd("operation-finish", "termine une opération", "id", ses, ("--state", {"required": True, "choices": ["COMPLETED", "FAILED", "INTERRUPTED", "UNKNOWN"]}), ("--result", req), "--proof")
    cmd("operation-status", "état et classification", "id"); cmd("operation-reconcile", "vérifie l'état réel", "id", ses, run, ("--outcome", {"choices": ["DONE", "NOT_DONE", "PARTIAL", "UNKNOWN"]}), "--proof")
    cmd("checkpoint-create", "écrit une version de checkpoint", run, ses, nxt, ("--summary", req), ("--blocker", many), "--tests", ("--proof", many), ("--file", many), "--registry", ("--object", many), ("--credits", num), ("--if-due", yes), ("--base-version", {"type": int}), ("--cause", {"default": "ETAPE"}))
    cmd("checkpoint-list", "versions d'un run", run); cmd("checkpoint-show", "contenu", "id"); cmd("checkpoint-verify", "validité", "id", "--repo")
    cmd("checkpoint-recover", "dernier écrit et dernier intègre", run, ("--reindex", yes))
    cmd("resume-check", "PRE-RESUME", run, ses, "--repo"); cmd("resume-plan", "plan de reprise", run, ses, "--repo")
    cmd("resume-execute", "prend la responsabilité", run, ses, "--handoff", "--repo", ("--acknowledge", yes))
    cmd("handoff-create", "passation enrichie", run, ses, out, nxt, ("--to-environment", {"choices": ["claude-code", "codex", "agy"]}), "--to-session", ("--cause", {"default": "TRANSFERT"}), "--tests", ("--proof", many), ("--blocker", many), ("--credits", num))
    cmd("handoff-accept", "accepte une passation", "id", ses, "--repo")
    cmd("bundle-export", "paquet JSON et Markdown", run, out); cmd("bundle-import", "importe un paquet, sans rien exécuter", "file", "--repo")
    cmd("journal-show", "journal des mutations", ("--last", {"type": int, "default": 50}))
    cmd("receipt", "reçu calculé, ou vérification", "--run", "--session", "--output", "--next-action", "--tests", "--check")
    cmd("verify", "intégrité du registre, ou d'un paquet", "--bundle", "--markdown"); cmd("metrics", "mesures du registre")
    return ap


def execute(a: argparse.Namespace) -> tuple[Any, int]:
    st = Store(a.store, a.chantiers, a.dry_run, a.expected_version, a.timeout); c = a.cmd
    tests = L5.load(a.tests) if getattr(a, "tests", None) else []
    if c == "instruction-register": return instruction_register(st, a.chantier, a.type, a.file, a.author, a.provenance, a.campaign, a.run, a.relates_to, a.clause, a.authority, a.proof), 0
    if c == "instruction-show": o = get(st.read(), "instructions", a.id); return {**o, "content": instruction_text(st, o)}, 0
    if c == "instruction-version": d = st.read(); o = get(d, "instructions", a.id); return sorted([{k: x[k] for k in ("id", "type", "lineage_version", "state", "content_sha256", "created_at")} for x in d["instructions"].values() if x["lineage"] == o["lineage"]], key=lambda x: x["lineage_version"]), 0
    if c == "instruction-check": v = instruction_check(st, a.chantier, a.campaign, a.run); return v, 1 if v["contradictions"] or v["altered"] or not v["has_principal"] else 0
    if c == "decision-record": return decision_record(st, a.chantier, a.formulation, a.source, a.author, a.authority, a.perimeter, a.campaign, a.run, a.justification, a.consequence, a.reopen_of, a.ref), 0
    if c == "decision-list": return decisions_in(st.read(), a.chantier, a.state), 0
    if c == "decision-show": return get(st.read(), "decisions", a.id), 0
    if c == "decision-transition": return decision_transition(st, a.id, a.state, a.actor, a.authority, a.proof, a.by), 0
    if c == "constraint-register": return constraint_register(st, a.chantier, a.kind, a.action, a.duration, a.source, a.author, a.resource, a.run, a.expires_at, a.text), 0
    if c == "constraint-check": v = constraint_check(st.read(), a.chantier, a.run, a.action, a.resource); return v, 1 if v["verdict"] in ("FORBIDDEN", "NOT_AUTHORIZED") else 0
    if c == "operation-start": return operation_start(st, a.run, a.session, a.intention, a.action, a.resource or [], a.replay, a.external, a.expect, a.planned, a.critical, a.credits), 0
    if c == "operation-finish": return operation_finish(st, a.id, a.session, a.state, a.result, a.proof), 0
    if c == "operation-status": v = operation_status(st.read(), a.id); return v, 0 if v["classification"] in ("realisee", "rejouable") else 1
    if c == "operation-reconcile": v = operation_reconcile(st, a.id, a.session, a.run, a.outcome, a.proof); return v, 0 if v["outcome"] in ("DONE", "NOT_DONE") else 1
    if c == "checkpoint-create": return checkpoint_create(st, a.run, a.session, a.next_action, a.summary, a.blocker, tests, a.proof, a.file, a.registry, a.object, a.credits, a.if_due, a.base_version, a.cause), 0
    if c == "checkpoint-list": v = run_checkpoints(st.read(), a.run); return v, 0 if v else 1
    if c == "checkpoint-show": m = get(st.read(), "checkpoints", a.id); state, body, why = read_checkpoint(m["path"]); return {"state": state, "reasons": why, "body": body}, 0 if state == "VALID" else 1
    if c == "checkpoint-verify": v = checkpoint_verify(st, a.id, a.repo); return v, 0 if v["state"] == "VALID" else 1
    if c == "checkpoint-recover": v = checkpoint_recover(st, a.run, a.reindex); return v, 0 if v["last_intact"] and not v["damaged"] else 1
    if c in ("resume-check", "resume-plan"): v = (resume_check if c == "resume-check" else resume_plan)(st, a.run, a.session, a.repo); return v, 0 if v["verdict"] == "REPRENDRE" else 1
    if c == "resume-execute": return resume_execute(st, a.run, a.session, a.handoff, a.repo, a.acknowledge), 0
    if c == "handoff-create": return handoff_create(st, a.run, a.session, a.output, a.next_action, a.to_environment, a.to_session, a.cause, tests, a.proof, a.blocker, a.credits), 0
    if c == "handoff-accept": return handoff_accept(st, a.id, a.session, a.repo), 0
    if c == "bundle-export": return bundle_export(st, a.run, a.output), 0
    if c == "bundle-import": v = bundle_import(st, a.file, a.repo); return v, 1 if v["paths"]["missing"] or v["paths"]["divergent"] else 0
    if c == "journal-show": return st.read()["journal"][-a.last:], 0
    if c == "receipt":
        if a.check: v = receipt_verify(a.check); return v, 0 if v["valid"] else 1
        if not all((a.run, a.session, a.output, a.next_action)): raise Refused("--run, --session, --output et --next-action obligatoires")
        v = receipt(st, a.run, a.session, a.output, a.next_action, tests); return v, 0 if v["status"] == "COMPLETED" else 1
    if c == "verify":
        if a.bundle:
            bad = bundle_problems(L5.load(a.bundle), Path(a.markdown).read_bytes().decode("utf-8") if a.markdown else None); return {"valid": not bad, "problems": bad}, 1 if bad else 0
        v = verify(st); return v, 0 if v["valid"] else 1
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
