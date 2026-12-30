#!/usr/bin/env python3
"""LOT 05 : gestionnaire déterministe des chantiers, runs, sessions, périmètres et verrous.

Bibliothèque standard. Aucun service, aucun processus externe arrêté, aucune conversation lue.
Les moteurs LOT 02, 03 et 04 sont importés en place, sans bytecode ni modification de fichier.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import datetime as dt
import hashlib
import importlib.util
import io
import json
import ntpath
import os
import platform
import random
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable

VERSION = "0.1.0"
ROOT = Path(__file__).resolve().parents[1]
DESK = ROOT.parent
SOURCES = {
    "lot02": DESK / "LOT02_REFERENTIEL_INTER_IA_20261229" / "outils" / "referentiel.py",
    "lot03": DESK / "LOT03_DISCIPLINE_GIT_INTER_IA_20261229" / "moteur" / "lot03_git.py",
    "lot04": DESK / "LOT04_PATRIMOINE_INTER_IA_20261229" / "moteur" / "lot04_registry.py",
}
SCHEMA = "lot05/registry/1"
TERMINAL = {"COMPLETED", "FAILED"}
SUSPENDED = {"PAUSED", "BLOCKED", "HOLD", "INTERRUPTED", "HANDOFF_READY", "READY", "PARTIAL"}
_modules: dict[str, Any] = {}


class Refused(Exception):
    """Opération refusée : règle du contrat non respectée."""


class Busy(Refused):
    """Mutex de registre non obtenu dans le délai."""


class StaleVersion(Refused):
    """La version attendue par l'appelant n'est plus la version courante."""


def source(name: str) -> Any:
    if name not in _modules:
        path = SOURCES[name]
        if not path.is_file(): raise Refused(f"moteur {name} absent : {path}")
        spec = importlib.util.spec_from_file_location(f"{name}_engine", path); mod = importlib.util.module_from_spec(spec)
        previous = sys.dont_write_bytecode; sys.dont_write_bytecode = True
        try: spec.loader.exec_module(mod)
        finally: sys.dont_write_bytecode = previous
        _modules[name] = mod
    return _modules[name]


def load(path: str | Path) -> Any: return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def contract(name: str) -> dict[str, Any]:
    if name not in _modules: _modules[name] = load(next(ROOT.glob(name + "_*.json")))
    return _modules[name]
def config() -> dict[str, Any]: return load(ROOT / "moteur" / "config.json")
def now() -> dt.datetime: return dt.datetime.now(dt.timezone.utc)
def stamp() -> str: return now().isoformat()
def when(text: str) -> dt.datetime: return dt.datetime.fromisoformat(text)
def age(text: str) -> float: return (now() - when(text)).total_seconds()
def local_machine() -> str: return platform.node()
def sha(data: bytes) -> str: return hashlib.sha256(data).hexdigest()
def dumps(value: Any) -> str: return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def reference(path: str | Path) -> dict[str, str]:
    p = Path(path).resolve(); return {"path": str(p), "sha256": sha(p.read_bytes())}


def intact(ref: dict[str, str] | None) -> bool:
    return bool(ref) and Path(ref["path"]).is_file() and sha(Path(ref["path"]).read_bytes()) == ref["sha256"]


def new_file(path: str | Path) -> Path:
    p = Path(path).resolve()
    if p.exists(): raise Refused(f"le fichier existe déjà, aucune preuve n'est écrasée : {p}")
    return p


def write_new(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f: f.write(data)


# --- Processus -------------------------------------------------------------------------

def process_info(pid: int) -> dict[str, Any]:
    """Observation en lecture seule. os.kill(pid, 0) est évité : sous Windows 0 vaut CTRL_C_EVENT."""
    if os.name != "nt":
        try: os.kill(pid, 0)
        except ProcessLookupError: return {"state": "STOPPED", "started": None}
        except PermissionError: return {"state": "INACCESSIBLE", "started": None}
        try: started = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
        except (OSError, IndexError, ValueError): started = None
        return {"state": "RUNNING", "started": started}
    k = ctypes.WinDLL("kernel32", use_last_error=True); k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    handle = k.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle: return {"state": "STOPPED" if ctypes.get_last_error() == 87 else "INACCESSIBLE", "started": None}
    h = ctypes.c_void_p(handle)
    try:
        code = ctypes.c_uint32(); times = [ctypes.c_uint64() for _ in range(4)]
        if not k.GetExitCodeProcess(h, ctypes.byref(code)): return {"state": "INACCESSIBLE", "started": None}
        started = times[0].value if k.GetProcessTimes(h, *[ctypes.byref(t) for t in times]) else None
        return {"state": "RUNNING" if code.value == 259 else "STOPPED", "started": started}
    finally: k.CloseHandle(h)


def process_record(pid: int | None, machine: str | None = None) -> dict[str, Any] | None:
    if pid is None: return None
    machine = machine or local_machine()
    return {"pid": pid, "machine": machine, "started": process_info(pid)["started"] if machine == local_machine() else None}


def observe(record: dict[str, Any] | None) -> str:
    """NOT_DECLARED, RUNNING, STOPPED ou INACCESSIBLE. Un PID réattribué compte comme arrêté."""
    if not record: return "NOT_DECLARED"
    if record["machine"] != local_machine(): return "INACCESSIBLE"
    info = process_info(int(record["pid"]))
    if info["state"] == "RUNNING" and record.get("started") and info["started"] and info["started"] != record["started"]: return "STOPPED"
    return info["state"]


# --- Protection des registres -----------------------------------------------------------

def patient(action: Callable[[], Any], seconds: float = 5.0) -> Any:
    """Windows refuse brièvement un remplacement ou une lecture pendant une ouverture concurrente."""
    limit = time.monotonic() + seconds
    while True:
        try: return action()
        except PermissionError:
            if time.monotonic() > limit: raise
            time.sleep(0.01)


class Mutex:
    """Section critique courte, fondée sur acquire_lock et release_lock du LOT 03."""

    def __init__(self, target: str | Path, timeout: float | None = None):
        self.target = Path(target).resolve(); self.dir = Path(str(self.target) + ".lock"); self.run_id = uuid.uuid4().hex
        self.timeout = config()["mutex_timeout_seconds"] if timeout is None else timeout; self.recovered: list[str] = []

    def status(self) -> dict[str, Any]:
        if not self.dir.exists(): return {"state": "RELEASED", "owner": None}
        try: owner = json.loads((self.dir / "owner.json").read_text(encoding="utf-8"))
        except (OSError, ValueError): return {"state": "UNKNOWN", "owner": None}
        seen = observe({"pid": owner["pid"], "machine": owner["machine"], "started": owner.get("process_started")})
        return {"state": {"RUNNING": "ACQUIRED", "STOPPED": "EXPIRED"}.get(seen, "UNKNOWN"), "owner": owner}

    def recover(self) -> bool:
        """Écarte le verrou d'un propriétaire prouvé mort. L'ancien dossier est conservé."""
        guard = Path(str(self.dir) + ".reclaim")
        try: guard.mkdir()
        except OSError: return False
        try:
            if self.status()["state"] != "EXPIRED": return False
            kept = Path(f"{self.dir}.stale.{uuid.uuid4().hex[:8]}"); patient(lambda: os.replace(self.dir, kept)); self.recovered.append(str(kept)); return True
        finally: guard.rmdir()

    def __enter__(self) -> "Mutex":
        engine = source("lot03"); limit = time.monotonic() + self.timeout; look = time.monotonic() + 0.2
        while True:
            try: owner = engine.acquire_lock(self.dir, "LOT05", self.run_id, [str(self.target)]); break
            except (engine.GitError, PermissionError):
                if time.monotonic() >= look:
                    if self.status()["state"] == "EXPIRED": self.recover()
                    look = time.monotonic() + 0.2
                if time.monotonic() > limit: raise Busy(f"registre occupé : {self.dir} ({self.status()['state']})")
                time.sleep(random.uniform(0.005, 0.03))
        owner["process_started"] = process_info(os.getpid())["started"]
        patient(lambda: (self.dir / "owner.json").write_text(json.dumps(owner), encoding="utf-8")); return self

    def __exit__(self, *exc: Any) -> None:
        released = Path(patient(lambda: source("lot03").release_lock(self.dir, self.run_id)))
        # Trace de notre propre mutex relâché, sans valeur de preuve.
        with contextlib.suppress(OSError): (released / "owner.json").unlink(); released.rmdir()


class Guarded:
    """Écriture versionnée d'un registre JSON. À n'utiliser que sous Mutex."""

    def __init__(self, path: str | Path):
        self.path = Path(path).resolve(); self.side = Path(str(self.path) + ".version.json")

    def digest(self) -> str | None: return sha(patient(self.path.read_bytes)) if self.path.is_file() else None
    def meta(self) -> dict[str, Any]: return load(self.side) if self.side.is_file() else {"version": 0, "sha256": None, "updated_at": None, "by": None, "pending": None, "incidents": []}

    def put(self, path: Path, text: str) -> None:
        tmp = Path(f"{path}.tmp-{os.getpid()}")
        with tmp.open("w", encoding="utf-8", newline="\n") as f: f.write(text); f.flush(); os.fsync(f.fileno())
        patient(lambda: os.replace(tmp, path))

    def settle(self) -> dict[str, Any]:
        """Range une écriture interrompue et consigne une écriture faite hors protection."""
        meta = self.meta(); actual = self.digest(); pending = meta["pending"]; state = "CONSISTENT"
        if pending and actual == pending["sha256"]: meta.update(version=pending["version"], sha256=actual, by=pending["by"], updated_at=pending["at"]); state = "INTERRUPTED_AFTER_COMMIT"
        elif pending and actual == meta["sha256"]: state = "INTERRUPTED_BEFORE_COMMIT"
        elif actual != meta["sha256"]:
            state = "NEW" if meta["version"] == 0 else "EXTERNAL_WRITE"; meta.update(version=meta["version"] + 1, sha256=actual, by="hors protection", updated_at=stamp())
        if state != "CONSISTENT":
            meta["pending"] = None
            if state != "NEW": meta["incidents"].append({"at": stamp(), "state": state, "version": meta["version"]})
            self.put(self.side, dumps(meta))
            for left in self.path.parent.glob(self.path.name + "*.tmp-*"): left.unlink(missing_ok=True)  # brouillon d'un écrivain interrompu
        return {**meta, "state": state}

    def commit(self, text: str, by: str) -> int:
        meta = self.meta(); wanted = sha(text.encode("utf-8")); version = meta["version"] + 1
        meta["pending"] = {"version": version, "sha256": wanted, "by": by, "at": stamp()}; self.put(self.side, dumps(meta))
        self.put(self.path, text)
        if self.digest() != wanted: raise Refused("empreinte relue différente de l'empreinte écrite")
        meta.update(version=version, sha256=wanted, by=by, updated_at=meta["pending"]["at"], pending=None); self.put(self.side, dumps(meta)); return version


def expect(meta: dict[str, Any], expected: int | None) -> None:
    if expected is not None and expected != meta["version"]: raise StaleVersion(f"version attendue {expected}, version courante {meta['version']}")


def patrimoine(registry: str | Path, argv: list[str], actor: str, expected: int | None = None, timeout: float | None = None) -> dict[str, Any]:
    """Exécute une commande LOT 04 sous protection. Seul save est remplacé, en mémoire."""
    if "--registry" in argv: raise Refused("le registre se donne à la commande patrimoine, pas dans les arguments LOT 04")
    engine = source("lot04"); target = Path(registry).resolve(); original = engine.Registry.save; versions: list[int] = []
    with Mutex(target, timeout) as lock:
        guard = Guarded(target); before = guard.settle(); expect(before, expected)

        def save(self: Any) -> None:
            if self.dry_run: return
            if self.data.get("schema") != "lot04/registry/1" or any(x["object_id"] not in self.data["objects"] for x in self.data["locations"]): raise ValueError("registre patrimonial incohérent, écriture refusée")
            versions.append(guard.commit(json.dumps(self.data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", actor))

        out, err = io.StringIO(), io.StringIO(); engine.Registry.save = save
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err): code = engine.main(["--registry", str(target), *argv])
        finally: engine.Registry.save = original
        text = out.getvalue().strip()
        return {"exit_code": code, "result": json.loads(text) if text else None, "error": json.loads(err.getvalue()) if err.getvalue().strip() else None, "version_before": before["version"], "version": guard.meta()["version"], "settled": before["state"], "writes": len(versions), "recovered_locks": lock.recovered}


# --- Registre des chantiers ------------------------------------------------------------

EMPTY = {"schema": SCHEMA, "chantiers": {}, "campaigns": {}, "runs": {}, "sessions": {}, "scopes": {}, "locks": {}, "handoffs": {}, "machines": {}, "journal": []}


def problems(d: dict[str, Any]) -> list[str]:
    """Contrats, références croisées et chaînes de transitions."""
    if d.get("schema") != SCHEMA or any(k not in d for k in EMPTY): return ["schéma de registre invalide"]
    check = source("lot02").erreurs; r: list[str] = []
    shapes = {"chantiers": contract("03"), "campaigns": contract("04")["campaign"], "runs": contract("04")["run"], "sessions": contract("05"), "scopes": contract("06"), "locks": contract("07"), "handoffs": contract("12"), "machines": contract("13")}
    for kind, shape in shapes.items():
        for k, v in d[kind].items():
            r += check(shape, v, f"{kind}.{k}")
            if v.get("id") != k: r.append(f"{kind}.{k} : identifiant différent de la clé")
    if r: return r
    for v in d["campaigns"].values():
        if v["chantier_id"] not in d["chantiers"]: r.append(f"campagne {v['id']} : chantier inconnu")
    for v in d["runs"].values():
        c = d["campaigns"].get(v["campaign_id"])
        if not c or c["chantier_id"] != v["chantier_id"]: r.append(f"run {v['id']} : campagne ou chantier incohérent")
        r += [f"run {v['id']} : session inconnue {s}" for s in v["sessions"] if s not in d["sessions"]]
        if v["responsible_session"] and v["responsible_session"] not in v["sessions"]: r.append(f"run {v['id']} : responsable non associé")
        if v["heartbeat"]: r += check(contract("10"), v["heartbeat"], f"runs.{v['id']}.heartbeat")
        previous = None
        for t in v["transitions"]:
            if t["from"] != previous or (previous and t["to"] not in contract("09")["transitions"][previous]): r.append(f"run {v['id']} : transition incohérente {t['from']} vers {t['to']}")
            previous = t["to"]
        if previous != v["state"]: r.append(f"run {v['id']} : état sans transition correspondante")
    for v in d["sessions"].values():
        if v["active_chantier"] and v["active_chantier"] not in d["chantiers"]: r.append(f"session {v['id']} : chantier actif inconnu")
    for kind in ("scopes", "locks"): r += [f"{kind}.{v['id']} : session inconnue" for v in d[kind].values() if v["session"] not in d["sessions"]]
    r += [f"handoffs.{v['id']} : run inconnu" for v in d["handoffs"].values() if v["run"] not in d["runs"]]
    return r


class Store:
    def __init__(self, path: str | Path, dry_run: bool = False, expected: int | None = None, timeout: float | None = None):
        self.path = Path(path).resolve(); self.dry_run, self.expected, self.timeout = dry_run, expected, timeout; self.version: int | None = None

    def read(self) -> dict[str, Any]:
        if not self.path.is_file(): return json.loads(json.dumps(EMPTY))
        d = json.loads(patient(self.path.read_bytes).decode("utf-8-sig"))
        if d.get("schema") != SCHEMA: raise Refused("schéma de registre non pris en charge")
        return d

    def mutate(self, command: str, actor: str, fn: Callable[[dict[str, Any]], Any]) -> Any:
        if self.dry_run:
            d = self.read(); value = fn(d); bad = problems(d)
            if bad: raise Refused("; ".join(bad[:5]))
            return value
        with Mutex(self.path, self.timeout) as lock:
            guard = Guarded(self.path); meta = guard.settle(); expect(meta, self.expected); d = self.read(); before = dumps(d); value = fn(d)
            if lock.recovered: d["journal"].append({"at": stamp(), "command": "mutex-recovered", "actor": actor, "kept": lock.recovered})
            if dumps(d) != before:
                d["journal"].append({"at": stamp(), "command": command, "actor": actor})
                bad = problems(d)
                if bad: raise Refused("; ".join(bad[:5]))
                meta["version"] = guard.commit(dumps(d), actor)
            self.version = meta["version"]; return value


def get(d: dict[str, Any], kind: str, key: str) -> dict[str, Any]:
    if key not in d[kind]: raise Refused(f"{kind} : identifiant inconnu {key}")
    return d[kind][key]


def touch(d: dict[str, Any], session: str) -> dict[str, Any]:
    s = get(d, "sessions", session)
    if s["state"] != "DECLARED": raise Refused(f"session {session} : {s['state']}, elle ne peut plus agir")
    s["last_activity"] = stamp(); return s


# --- Machines et chemins ----------------------------------------------------------------

def machine_seen(d: dict[str, Any], name: str) -> None:
    local = name == local_machine(); m = d["machines"].setdefault(name, {"id": name, "identity": "DECLARED", "availability": "DECLARED", "roots": {}, "last_seen": None})
    if local: m.update(identity="VERIFIED", availability="LOCAL", last_seen=stamp())


def machine_declare(d: dict[str, Any], name: str, roots: dict[str, str], unavailable: bool = False) -> dict[str, Any]:
    machine_seen(d, name); m = d["machines"][name]; m["roots"].update(roots)
    if unavailable:
        if name == local_machine(): raise Refused("la machine locale ne peut pas être déclarée indisponible")
        m["availability"] = "UNAVAILABLE"
    return m


def resolve(d: dict[str, Any], machine: str, raw: str, base: str | None = None) -> str:
    """Chemin absolu sur la machine donnée ; {RACINE} vient de sa configuration."""
    text = raw
    if text.startswith("{"):
        name, _, rest = text[1:].partition("}"); roots = d["machines"].get(machine, {}).get("roots", {})
        if name not in roots: raise Refused(f"racine {name} non configurée pour la machine {machine}")
        text = roots[name].rstrip("/\\") + rest
    if machine != local_machine():
        if not (ntpath.isabs(text) or text.startswith("/")): text = f"{base or ''}/{text}"
        return ntpath.normpath(text)
    if not os.path.isabs(text):
        if not base: raise Refused(f"chemin relatif sans dépôt : {raw}")
        text = os.path.join(base, text)
    return str(Path(text).resolve())


def key(path: str) -> str: return ntpath.normcase(path) if os.name == "nt" or "\\" in path else path
def contains(parent: str, child: str) -> bool:
    a, b = key(parent), key(child); return b != a and b.startswith(a.rstrip("\\/") + ("\\" if "\\" in a else "/"))
def overlaps(a: str, b: str) -> bool: return key(a) == key(b) or contains(a, b) or contains(b, a)


# --- Chantiers et campagnes -------------------------------------------------------------

def chantier_create(d: dict[str, Any], cid: str, name: str, objective: str, **o: Any) -> dict[str, Any]:
    fields = {"name": name, "objective": objective, "scope": {k: list(o.get(k) or []) for k in ("write", "read", "exclude")}, "priority": o.get("priority"), "dependencies": list(o.get("dependencies") or []), "repository": o.get("repository"), "remote": o.get("remote"), "branch": o.get("branch"), "worktree": o.get("worktree")}
    old = d["chantiers"].get(cid)
    if old:
        diff = [k for k, v in fields.items() if old[k] != v]
        if diff: raise Refused(f"chantier {cid} déjà déclaré avec d'autres valeurs ({', '.join(diff)}) : utiliser chantier-update")
        return old
    for dep in fields["dependencies"]: get(d, "chantiers", dep)
    machine_seen(d, local_machine()); at = stamp()
    d["chantiers"][cid] = {"id": cid, **fields, "state": "PREPARE", "machines": [local_machine()], "created_at": at, "updated_at": at, "next_action": o.get("next_action"), "state_history": []}
    return d["chantiers"][cid]


def chantier_update(d: dict[str, Any], cid: str, actor: str, cause: str, **changes: Any) -> dict[str, Any]:
    c = get(d, "chantiers", cid); changes = {k: v for k, v in changes.items() if v is not None}
    if changes.get("state") == "COMPLETED":
        opened = [k["id"] for k in d["campaigns"].values() if k["chantier_id"] == cid and not k["closed"]]
        if opened: raise Refused(f"campagnes non closes : {', '.join(opened)}")
    for k, v in changes.items():
        if c[k] != v: c["state_history"].append({"at": stamp(), "field": k, "from": c[k], "to": v, "actor": actor, "cause": cause}); c[k] = v
    c["updated_at"] = stamp(); return c


def relation(d: dict[str, Any], cid: str, session: str | None) -> str:
    c = get(d, "chantiers", cid); s = d["sessions"].get(session or "")
    if c["state"] in ("COMPLETED", "FAILED"): return "FINISHED"
    if s and s["active_chantier"] == cid: return "ACTIVE_HERE"
    if c["state"] in ("EN_PAUSE", "HOLD"): return "SUSPENDED"
    if any(x["active_chantier"] == cid and x["state"] == "DECLARED" for x in d["sessions"].values()): return "OPEN_ELSEWHERE"
    return "CONSULTED" if s and any(x["chantier"] == cid for x in s["consulted"]) else "AVAILABLE"


def chantier_view(d: dict[str, Any], cid: str, session: str | None = None) -> dict[str, Any]:
    c = get(d, "chantiers", cid); runs = [r for r in d["runs"].values() if r["chantier_id"] == cid]
    return {**c, "relation": relation(d, cid, session), "campaigns": [campaign_view(d, k) for k, v in d["campaigns"].items() if v["chantier_id"] == cid], "runs": {r["id"]: r["state"] for r in runs}, "sessions": sorted({s for r in runs for s in r["sessions"]} | {k for k, s in d["sessions"].items() if s["active_chantier"] == cid}), **{k: [x for r in runs for x in r[k]] for k in ("checkpoints", "receipts", "artifacts")}}


def chantier_list(d: dict[str, Any], text: str | None = None, state: str | None = None, session: str | None = None) -> list[dict[str, Any]]:
    return [{"id": k, "name": c["name"], "state": c["state"], "priority": c["priority"], "relation": relation(d, k, session), "next_action": c["next_action"]} for k, c in d["chantiers"].items() if (not text or text.casefold() in f"{k} {c['name']} {c['objective']} {c['repository'] or ''}".casefold()) and (not state or c["state"] == state)]


def chantier_select(d: dict[str, Any], cid: str, session: str, cause: str) -> dict[str, Any]:
    c = get(d, "chantiers", cid); s = touch(d, session)
    if c["state"] in ("COMPLETED", "FAILED"): raise Refused(f"chantier {cid} terminé")
    if s["active_chantier"] != cid: s["active_history"].append({"at": stamp(), "from": s["active_chantier"], "to": cid, "cause": cause}); s["active_chantier"] = cid
    if s["machine"] not in c["machines"]: c["machines"].append(s["machine"])
    return {"session": session, "active_chantier": cid, "history": s["active_history"]}


def chantier_consult(d: dict[str, Any], cid: str, session: str, reason: str) -> dict[str, Any]:
    get(d, "chantiers", cid); s = touch(d, session); s["consulted"].append({"at": stamp(), "chantier": cid, "reason": reason})
    return {"session": session, "active_chantier": s["active_chantier"], "consulted": chantier_view(d, cid, session)}


def next_id(d: dict[str, Any], kind: str, prefix: str) -> str:
    n = 1
    while f"{prefix}{n:02}" in d[kind]: n += 1
    return f"{prefix}{n:02}"


def campaign_create(d: dict[str, Any], chantier: str, mission: str, cid: str | None = None, instruction: str | None = None) -> dict[str, Any]:
    if get(d, "chantiers", chantier)["state"] in ("COMPLETED", "FAILED"): raise Refused("chantier terminé")
    cid = cid or next_id(d, "campaigns", chantier + ".C"); old = d["campaigns"].get(cid); ref = reference(instruction) if instruction else None
    if old:
        if (old["chantier_id"], old["mission"], old["instruction"]) != (chantier, mission, ref): raise Refused(f"campagne {cid} déjà déclarée autrement")
        return old
    d["campaigns"][cid] = {"id": cid, "chantier_id": chantier, "mission": mission, "instruction": ref, "created_at": stamp(), "closed": None}; return d["campaigns"][cid]


def campaign_view(d: dict[str, Any], cid: str) -> dict[str, Any]:
    c = get(d, "campaigns", cid); runs = [r for r in d["runs"].values() if r["campaign_id"] == cid]; replaced = {r["replaces"] for r in runs}
    states = {r["state"] for r in runs if r["id"] not in replaced}
    order = ("RUNNING", "BLOCKED", "HOLD", "INTERRUPTED", "HANDOFF_READY", "PAUSED", "READY", "DECLARED", "FAILED", "PARTIAL")
    state = next((s for s in order if s in states), "DECLARED" if not states else "COMPLETED" if c["closed"] else "PARTIAL")
    return {**c, "state": state, "runs": {r["id"]: r["state"] for r in runs}, "awaiting_closure": states == {"COMPLETED"} and not c["closed"]}


def campaign_close(d: dict[str, Any], cid: str, actor: str) -> dict[str, Any]:
    v = campaign_view(d, cid)
    if v["closed"]: return v
    if not v["awaiting_closure"]: raise Refused(f"campagne {cid} non clôturable : {v['runs'] or 'aucun run'}")
    d["campaigns"][cid]["closed"] = {"at": stamp(), "actor": actor}; return campaign_view(d, cid)


# --- Sessions ---------------------------------------------------------------------------

def session_register(d: dict[str, Any], environment: str, sid: str | None = None, machine: str | None = None, pid: int | None = None, model: str | None = None, effort: str | None = None) -> dict[str, Any]:
    sid = sid or "ses-" + uuid.uuid4().hex[:12]; machine = machine or local_machine(); proc = process_record(pid, machine); old = d["sessions"].get(sid)
    if old:
        if (old["environment"], old["machine"]) != (environment, machine) or (proc and old["process"] and old["process"] != proc): raise Refused(f"session {sid} déjà déclarée avec une autre identité")
        old["process"] = old["process"] or proc; return touch(d, sid)
    machine_seen(d, machine); at = stamp()
    d["sessions"][sid] = {"id": sid, "environment": environment, "machine": machine, "process": proc, "active_chantier": None, "active_history": [], "consulted": [], "run": None, "model": model, "effort": effort, "declared_at": at, "last_activity": at, "state": "DECLARED", "end_cause": None}
    return d["sessions"][sid]


def session_observed(d: dict[str, Any], sid: str) -> str:
    s = d["sessions"].get(sid)
    if not s: return "UNKNOWN"
    if s["state"] != "DECLARED": return s["state"]
    seen = observe(s["process"]); recent = age(s["last_activity"]) <= config()["stale_after_seconds"]
    if seen == "STOPPED": return "PROCESS_STOPPED"
    if seen == "RUNNING": return "ACTIVE_VERIFIED" if recent else "PROCESS_OBSERVED"
    if recent: return "ASSUMED_ACTIVE"
    return "PROCESS_INACCESSIBLE" if seen == "INACCESSIBLE" else "UNKNOWN"


def session_status(d: dict[str, Any], sid: str | None = None, pid: int | None = None) -> dict[str, Any]:
    if sid is None:
        match = [k for k, s in d["sessions"].items() if s["process"] and s["process"]["pid"] == pid and observe(s["process"]) == "RUNNING"]
        if len(match) != 1: return {"id": None, "known": False, "observed": "UNKNOWN", "process": process_info(pid or 0)["state"], "active_chantier": None, "run": None, "note": "un processus observé n'identifie pas un chantier"}
        sid = match[0]
    if sid not in d["sessions"]: return {"id": sid, "known": False, "observed": "UNKNOWN", "process": "NOT_DECLARED", "active_chantier": None, "run": None}
    s = d["sessions"][sid]; return {**s, "known": True, "observed": session_observed(d, sid), "process_observed": observe(s["process"]), "locks": [k for k, x in d["locks"].items() if x["session"] == sid and x["state"] == "ACQUIRED"], "scopes": [k for k, x in d["scopes"].items() if x["session"] == sid]}


def session_end(d: dict[str, Any], sid: str, cause: str) -> dict[str, Any]:
    s = touch(d, sid); held = [r["id"] for r in d["runs"].values() if r["responsible_session"] == sid and r["state"] == "RUNNING"]
    if held: raise Refused(f"runs encore RUNNING sous cette session : {', '.join(held)}")
    locks = [k for k, x in d["locks"].items() if x["session"] == sid and x["state"] == "ACQUIRED"]
    if locks: raise Refused(f"verrous encore tenus : {', '.join(locks)}")
    s.update(state="ENDED", end_cause=cause); return s


# --- Runs, temps, progression -----------------------------------------------------------

def run_create(d: dict[str, Any], campaign: str, rid: str | None = None, **o: Any) -> dict[str, Any]:
    c = get(d, "campaigns", campaign); ch = d["chantiers"][c["chantier_id"]]
    if c["closed"]: raise Refused("campagne close")
    rid = rid or next_id(d, "runs", campaign + ".R")
    if rid in d["runs"]: raise Refused(f"run {rid} déjà déclaré")
    if o.get("replaces") and get(d, "runs", o["replaces"])["state"] not in TERMINAL | {"PARTIAL"}: raise Refused("seul un run terminé ou partiel peut être remplacé")
    total = o.get("steps_total"); at = stamp()
    if total is not None and total <= 0: raise Refused("le nombre d'étapes doit être positif")
    d["runs"][rid] = {"id": rid, "campaign_id": campaign, "chantier_id": ch["id"], "state": "DECLARED", "responsible_session": None, "sessions": [], "machines": [], **{k: o.get(k) or ch[k] for k in ("repository", "remote", "branch", "worktree")}, "replaces": o.get("replaces"), "created_at": at,
        "transitions": [{"from": None, "to": "DECLARED", "cause": "création", "at": at, "actor": o.get("actor") or "inconnu", "evidence": [], "checkpoint": None, "next_action": "préparer le run"}],
        "timing": {"requested_seconds": o.get("requested_seconds"), "first_start": None, "active_seconds": 0.0, "suspended_seconds": 0.0, "since": None}, "steps": {"total": total, "done": []}, "heartbeat": None, "thresholds": {k: v for k, v in (o.get("thresholds") or {}).items() if v is not None}, "checkpoints": [], "receipts": [], "artifacts": [], "objects": [], "git": {}, "next_action": "préparer le run"}
    return d["runs"][rid]


def account(run: dict[str, Any], target: str, at: str) -> None:
    """Le temps actif n'est compté qu'en RUNNING."""
    t = run["timing"]
    if t["since"]:
        end = at
        if target == "INTERRUPTED" and run["state"] == "RUNNING" and run["heartbeat"] and when(run["heartbeat"]["at"]) >= when(t["since"]): end = run["heartbeat"]["at"]
        spent = (when(end) - when(t["since"])).total_seconds(); t["active_seconds" if run["state"] == "RUNNING" else "suspended_seconds"] += spent; t["since"] = end
    if target == "RUNNING" and not t["first_start"]: t["first_start"] = t["since"] = at
    if target in TERMINAL: t["since"] = None


def transition(d: dict[str, Any], rid: str, target: str, actor: str, cause: str, next_action: str, evidence: list[str] | None = None, system: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    r = get(d, "runs", rid); allowed = contract("09")["transitions"]
    if target not in allowed: raise Refused(f"état inconnu : {target}")
    if target not in allowed[r["state"]]: raise Refused(f"transition interdite : {r['state']} vers {target}")
    if not cause or not next_action: raise Refused("cause et prochaine action obligatoires")
    if system is None:
        if actor.startswith("humain:"):
            if target != "HOLD" and r["state"] != "HOLD": raise Refused("un humain pose ou lève HOLD ; les autres transitions reviennent à la session responsable")
        else:
            touch(d, actor)
            if r["responsible_session"] not in (None, actor): raise Refused(f"run sous la responsabilité de {r['responsible_session']}")
            if target == "RUNNING" and r["state"] == "HANDOFF_READY": raise Refused("une passation s'accepte avec resume")
            if target == "RUNNING" and r["responsible_session"] is None: raise Refused("démarrer avec run-start ou resume")
    if target == "COMPLETED":
        done = [x for x in r["receipts"] if intact(x) and load(x["path"])["receipt"]["etat"] == "COMPLETED"]
        if not done: raise Refused("COMPLETED exige un reçu COMPLETED intact pour ce run")
    proofs = system if system is not None else [reference(p) for p in evidence or []]; at = stamp(); account(r, target, at)
    r["transitions"].append({"from": r["state"], "to": target, "cause": cause, "at": at, "actor": actor, "evidence": proofs, "checkpoint": r["checkpoints"][-1]["path"] if r["checkpoints"] else None, "next_action": next_action})
    r.update(state=target, next_action=next_action)
    if target in TERMINAL and r["responsible_session"]: d["sessions"][r["responsible_session"]]["run"] = None
    return r


def attach(d: dict[str, Any], run: dict[str, Any], sid: str) -> None:
    s = d["sessions"][sid]
    if s["active_chantier"] != run["chantier_id"]: raise Refused(f"chantier actif de la session : {s['active_chantier']} ; sélectionner explicitement {run['chantier_id']}")
    run["responsible_session"] = sid; s["run"] = run["id"]
    if sid not in run["sessions"]: run["sessions"].append(sid)
    if s["machine"] not in run["machines"]: run["machines"].append(s["machine"])


def run_start(d: dict[str, Any], rid: str, sid: str, cause: str, next_action: str) -> dict[str, Any]:
    r = get(d, "runs", rid); touch(d, sid)
    if r["state"] != "READY": raise Refused(f"run-start exige READY, état courant {r['state']}")
    if r["responsible_session"] not in (None, sid): raise Refused(f"run sous la responsabilité de {r['responsible_session']}")
    scope = scope_check(d, sid)
    if scope["verdict"] == "REAL_COLLISION": raise Refused("collision réelle d'écriture : " + "; ".join(f"{x['session']} sur {x['paths']}" for x in scope["findings"] if x["verdict"] == "REAL_COLLISION"))
    attach(d, r, sid); transition(d, rid, "RUNNING", sid, cause, next_action); return {**run_view(d, rid), "scope_verdict": scope["verdict"]}


def worker_status(r: dict[str, Any]) -> str:
    h = r["heartbeat"]
    if not h: return "UNKNOWN"
    seen = observe(h["process"]); old = age(h["at"]); limit = {**config(), **r["thresholds"]}
    if seen == "STOPPED": return "STOPPED"
    if old <= (h["next_check_seconds"] or limit["silent_after_seconds"]): return "ACTIVE"
    if h["machine"] != local_machine() or seen == "INACCESSIBLE": return "INACCESSIBLE"
    return "SILENT" if old <= limit["stale_after_seconds"] else "STALE_HEARTBEAT"


def timing_view(r: dict[str, Any]) -> dict[str, Any]:
    t = r["timing"]; active, idle = t["active_seconds"], t["suspended_seconds"]
    if t["since"]: extra = age(t["since"]); active, idle = (active + extra, idle) if r["state"] == "RUNNING" else (active, idle + extra)
    left = None if t["requested_seconds"] is None else max(0.0, t["requested_seconds"] - active)
    return {"first_start": t["first_start"], "requested_seconds": t["requested_seconds"], "active_seconds": round(active, 3), "suspended_seconds": round(idle, 3), "elapsed_seconds": round(active + idle, 3), "remaining_seconds_estimate": None if left is None else round(left, 3), "time_elapsed": left == 0.0}


def progress_view(r: dict[str, Any]) -> dict[str, Any]:
    done, total = len(r["steps"]["done"]), r["steps"]["total"]
    return {"done": done, "total": total, "remaining": None if total is None else total - done, "percent": None if total is None else round(100 * done / total, 1), "basis": "UNKNOWN" if total is None else "MEASURED"}


def run_view(d: dict[str, Any], rid: str) -> dict[str, Any]:
    r = get(d, "runs", rid); return {**r, "worker_observed": worker_status(r), "responsible_observed": session_observed(d, r["responsible_session"]) if r["responsible_session"] else None, "time": timing_view(r), "progress": progress_view(r)}


def owned(d: dict[str, Any], rid: str, sid: str) -> dict[str, Any]:
    r = get(d, "runs", rid); touch(d, sid)
    if r["responsible_session"] != sid: raise Refused(f"run {rid} sous la responsabilité de {r['responsible_session']}")
    return r


def step(d: dict[str, Any], rid: str, sid: str, name: str, evidence: str | None = None) -> dict[str, Any]:
    r = owned(d, rid, sid); s = r["steps"]
    if any(x["name"] == name for x in s["done"]): return progress_view(r)
    if s["total"] is not None and len(s["done"]) >= s["total"]: raise Refused("toutes les étapes prévues sont déjà terminées")
    s["done"].append({"name": name, "at": stamp(), "evidence": reference(evidence) if evidence else None}); return progress_view(r)


def heartbeat(d: dict[str, Any], rid: str, sid: str, worker: str | None = None, pid: int | None = None, state: str = "RUNNING", step_name: str | None = None, evidence: str | None = None, next_check: float | None = None) -> dict[str, Any]:
    r = owned(d, rid, sid); s = d["sessions"][sid]
    if r["state"] != "RUNNING": raise Refused(f"heartbeat refusé : run {r['state']}")
    r["heartbeat"] = {"worker_id": worker or sid, "session": sid, "at": stamp(), "machine": s["machine"], "process": process_record(pid, s["machine"]) or s["process"], "declared_state": state, "step": step_name, "evidence": evidence, "next_check_seconds": next_check}
    return {"run": rid, "worker": worker_status(r), "heartbeat": r["heartbeat"]}


def reconcile(d: dict[str, Any]) -> dict[str, Any]:
    """Compare déclaré et observé. Seul un arrêt prouvé modifie un état."""
    rows = []
    for sid, s in d["sessions"].items():
        if s["state"] == "DECLARED" and observe(s["process"]) == "STOPPED": s.update(state="INTERRUPTED", end_cause="processus déclaré arrêté"); rows.append({"session": sid, "action": "INTERRUPTED", "observed": "STOPPED"})
    for rid, r in d["runs"].items():
        if r["state"] not in ("RUNNING", "PAUSED"): continue
        worker = worker_status(r); who = session_observed(d, r["responsible_session"]); row = {"run": rid, "declared": r["state"], "worker": worker, "session_observed": who, "time_elapsed": timing_view(r)["time_elapsed"], "action": "NONE"}
        if who == "INTERRUPTED" or (worker == "STOPPED" and who not in ("ACTIVE_VERIFIED", "ASSUMED_ACTIVE")):
            transition(d, rid, "INTERRUPTED", "reconcile", "arrêt établi par observation", "reprendre avec resume", system=[{"worker": worker, "session": who, "heartbeat": r["heartbeat"], "observed_at": stamp()}]); row["action"] = "INTERRUPTED"
        elif worker == "STOPPED": row["action"] = "REPORT_WORKER_STOPPED"
        elif worker not in ("ACTIVE", "SILENT"): row["action"] = "UNDETERMINED"
        rows.append(row)
    return {"at": stamp(), "findings": rows, "changed": sum(x["action"] == "INTERRUPTED" for x in rows)}


# --- Périmètres et verrous --------------------------------------------------------------

def scope_declare(d: dict[str, Any], sid: str, scope_id: str | None = None, cause: str = "déclaration", **o: Any) -> dict[str, Any]:
    s = touch(d, sid); old = d["scopes"].get(scope_id or "")
    if scope_id and old and old["session"] != sid: raise Refused("périmètre d'une autre session")
    if scope_id and not old: raise Refused(f"périmètre inconnu : {scope_id}")
    base = {k: o.get(k) or (old or {}).get(k) for k in ("run", "repository", "remote", "branch", "worktree")}
    if base["run"]:
        r = get(d, "runs", base["run"])
        for k in ("repository", "remote", "branch", "worktree"): base[k] = base[k] or r[k]
    root = resolve(d, s["machine"], base["worktree"] or base["repository"]) if base["worktree"] or base["repository"] else None
    lists = {k: [{"raw": x, "path": resolve(d, s["machine"], x, root)} for x in o[k]] if o.get(k) is not None else (old or {}).get(k, []) for k in ("write", "read", "shared", "exclude")}
    at = stamp(); expires = (now() + dt.timedelta(seconds=o["duration"])).isoformat() if o.get("duration") else (old or {}).get("expires_at")
    sc = {"id": scope_id or "per-" + uuid.uuid4().hex[:10], "session": sid, "machine": s["machine"], **base, **lists, "operations": o.get("operations") or (old or {}).get("operations", []), "expires_at": expires, "updated_at": at, "history": (old or {}).get("history", []) + [{"at": at, "cause": cause, "write": [x["path"] for x in lists["write"]]}]}
    d["scopes"][sc["id"]] = sc; return sc


def paths(sc: dict[str, Any], kind: str) -> list[str]: return [x["path"] for x in sc[kind]]


def relative(sc: dict[str, Any], path: str) -> str | None:
    root = sc["worktree"] or sc["repository"]
    if not root: return None
    if key(root) == key(path): return "."
    return key(path)[len(key(root).rstrip("\\/")) + 1:] if contains(root, path) else None


def compare_scopes(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    if not (a["write"] or a["read"]) or not (b["write"] or b["read"]): return {"verdict": "UNKNOWN", "paths": [], "reason": "périmètre vide"}
    found: list[tuple[str, str]] = []; same = a["machine"] == b["machine"]
    free = lambda x, y: any(overlaps(e, x) and not contains(x, e) for e in paths(b, "exclude")) or any(overlaps(e, y) and not contains(y, e) for e in paths(a, "exclude"))
    shared = paths(a, "shared") + paths(b, "shared")
    if same:
        # Les égalités exactes passent par scope_collisions du LOT 03.
        exact = {p for c in source("lot03").scope_collisions({"sessions": [{"id": "a", "paths": [key(p) for p in paths(a, "write")]}, {"id": "b", "paths": [key(p) for p in paths(b, "write")]}]}) for p in c["paths"]}
        for x in paths(a, "write"):
            for y in paths(b, "write"):
                if not overlaps(x, y) or free(x, y): continue
                if any(key(z) in (key(x), key(y)) for z in shared): found.append(("SHARED_WRITE", y))
                else: found.append(("REAL_COLLISION" if key(x) == key(y) and key(x) in exact else "POTENTIAL_COLLISION", y))
        for one, two in ((a, b), (b, a)): found += [("POTENTIAL_COLLISION", x) for x in paths(one, "write") for y in paths(two, "read") if overlaps(x, y) and not free(x, y)]
        found += [("CONCURRENT_READ", x) for x in paths(a, "read") for y in paths(b, "read") if overlaps(x, y)]
    if a["remote"] and a["remote"] == b["remote"] and a["branch"] == b["branch"] and (not same or key(a["worktree"] or a["repository"] or "") != key(b["worktree"] or b["repository"] or "")):
        for x in paths(a, "write"):
            for y in paths(b, "write"):
                i, j = relative(a, x), relative(b, y)
                if i and j and ("." in (i, j) or overlaps("/" + i.replace("\\", "/"), "/" + j.replace("\\", "/"))): found.append(("POTENTIAL_COLLISION", f"{b['machine']}:{y}"))
    for v in ("REAL_COLLISION", "SHARED_WRITE", "POTENTIAL_COLLISION", "CONCURRENT_READ"):
        hits = sorted({p for k, p in found if k == v})
        if hits: return {"verdict": v, "paths": hits, "reason": contract("06")["verdicts"][v]}
    return {"verdict": "INDEPENDENT", "paths": [], "reason": contract("06")["verdicts"]["INDEPENDENT"]}


def live_scopes(d: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for sc in d["scopes"].values():
        run = d["runs"].get(sc["run"] or ""); over = sc["expires_at"] and now() >= when(sc["expires_at"])
        if d["sessions"][sc["session"]]["state"] != "ENDED" and not over and not (run and (run["state"] in TERMINAL or (run["responsible_session"] not in (None, sc["session"])))): out.append(sc)
    return out


def scope_check(d: dict[str, Any], sid: str) -> dict[str, Any]:
    get(d, "sessions", sid); live = live_scopes(d); mine = [x for x in live if x["session"] == sid]; rows = []
    if not mine: return {"session": sid, "verdict": "UNKNOWN", "findings": [], "reason": "aucun périmètre déclaré"}
    for a in mine:
        for b in live:
            if b["session"] != sid: rows.append({"scope": a["id"], "other_scope": b["id"], "session": b["session"], "session_observed": session_observed(d, b["session"]), **compare_scopes(a, b)})
    order = ("REAL_COLLISION", "UNKNOWN", "SHARED_WRITE", "POTENTIAL_COLLISION", "CONCURRENT_READ", "INDEPENDENT")
    return {"session": sid, "verdict": next((v for v in order if any(x["verdict"] == v for x in rows)), "INDEPENDENT"), "findings": rows, "limit": "les sessions non déclarées ne sont pas visibles"}


def lock_state(d: dict[str, Any], x: dict[str, Any]) -> str:
    if x["state"] == "RELEASED": return "RELEASED"
    if age(x["renewed_at"]) <= x["lease_seconds"]: return "ACQUIRED"
    s = d["sessions"][x["session"]]
    return "UNKNOWN" if s["state"] == "DECLARED" and observe(s["process"]) in ("INACCESSIBLE", "NOT_DECLARED") else "EXPIRED"


def lock_acquire(d: dict[str, Any], sid: str, raw: str, mode: str = "exclusive", lease: float | None = None, run: str | None = None) -> dict[str, Any]:
    s = touch(d, sid); r = get(d, "runs", run) if run else None; res = resolve(d, s["machine"], raw, (r or {}).get("worktree") or (r or {}).get("repository"))
    for x in d["locks"].values():
        if x["state"] == "RELEASED" or x["machine"] != s["machine"] or not overlaps(x["resource"], res): continue
        if x["session"] == sid:
            if key(x["resource"]) == key(res) and x["mode"] == mode: return {"result": "ACQUIRED", "lock": x["id"], "already_held": True, "resource": res}
            continue
        if mode == x["mode"] == "shared": continue
        state = lock_state(d, x); result = state if state != "ACQUIRED" else "BUSY" if key(x["resource"]) == key(res) else "CONFLICT"
        return {"result": result, "resource": res, "held_by": x["session"], "lock": x["id"], "held_resource": x["resource"], "recoverable": lock_recoverable(d, x)[0]}
    if mode == "exclusive":
        for sc in live_scopes(d):
            if sc["session"] != sid and sc["machine"] == s["machine"] and any(key(p) == key(res) for p in paths(sc, "write")) and not any(key(p) == key(res) for p in paths(sc, "shared")): return {"result": "CONFLICT", "resource": res, "held_by": sc["session"], "scope": sc["id"], "recoverable": False}
    at = stamp(); lid = "ver-" + uuid.uuid4().hex[:10]
    d["locks"][lid] = {"id": lid, "resource": res, "raw": raw, "machine": s["machine"], "mode": mode, "session": sid, "run": run, "acquired_at": at, "renewed_at": at, "lease_seconds": lease if lease is not None else config()["lock_lease_seconds"], "state": "ACQUIRED", "history": [{"at": at, "event": "ACQUIRED", "session": sid}]}
    return {"result": "ACQUIRED", "lock": lid, "already_held": False, "resource": res}


def lock_owned(d: dict[str, Any], lid: str, sid: str) -> dict[str, Any]:
    x = get(d, "locks", lid); touch(d, sid)
    if x["session"] != sid: raise Refused(f"verrou tenu par {x['session']}")
    if x["state"] == "RELEASED": raise Refused("verrou déjà libéré")
    return x


def lock_renew(d: dict[str, Any], lid: str, sid: str) -> dict[str, Any]:
    x = lock_owned(d, lid, sid); x["renewed_at"] = stamp(); x["history"].append({"at": x["renewed_at"], "event": "RENEWED", "session": sid}); return {"result": "ACQUIRED", "lock": lid, "renewed_at": x["renewed_at"]}


def lock_release(d: dict[str, Any], lid: str, sid: str) -> dict[str, Any]:
    x = lock_owned(d, lid, sid); x["state"] = "RELEASED"; x["history"].append({"at": stamp(), "event": "RELEASED", "session": sid}); return {"result": "RELEASED", "lock": lid}


def lock_recoverable(d: dict[str, Any], x: dict[str, Any]) -> tuple[bool, str]:
    """L'âge du bail ne suffit jamais : il faut la preuve que le propriétaire n'agit plus."""
    s = d["sessions"][x["session"]]; seen = observe(s["process"])
    if s["state"] != "DECLARED": return True, f"session {s['state']}"
    if seen == "STOPPED": return True, "processus propriétaire arrêté"
    return False, f"propriétaire non prouvé inactif (processus {seen})"


def lock_recover(d: dict[str, Any], lid: str, sid: str, cause: str) -> dict[str, Any]:
    x = get(d, "locks", lid); touch(d, sid)
    if x["state"] == "RELEASED": raise Refused("verrou déjà libéré")
    ok, why = lock_recoverable(d, x)
    if not ok: raise Refused(f"récupération refusée : {why}")
    x["state"] = "RELEASED"; x["history"].append({"at": stamp(), "event": "RECOVERED", "session": sid, "cause": cause, "evidence": why}); return {"result": "RELEASED", "lock": lid, "evidence": why, "previous_owner": x["session"]}


def lock_status(d: dict[str, Any], lid: str | None = None, everything: bool = False) -> list[dict[str, Any]]:
    rows = [get(d, "locks", lid)] if lid else [x for x in d["locks"].values() if everything or x["state"] != "RELEASED"]
    return [{"lock": x["id"], "resource": x["resource"], "state": lock_state(d, x), "session": x["session"], "mode": x["mode"], "age_seconds": round(age(x["renewed_at"]), 3), "recoverable": x["state"] != "RELEASED" and lock_recoverable(d, x)[0]} for x in rows]


# --- Intégration Git et patrimoine ------------------------------------------------------

def need_repo(r: dict[str, Any]) -> str:
    repo = r["worktree"] or r["repository"]
    if not repo: raise Refused(f"run {r['id']} sans dépôt déclaré")
    return repo


def git_card(repo: str | None) -> dict[str, Any]:
    """État Git au format des contrats LOT 02, établi par l'inventaire LOT 03."""
    if not repo: return {"machine": local_machine(), "depot": "SANS_DEPOT", "branche": "SANS_BRANCHE", "head": "AUCUN"}
    inv = source("lot03").inventory(repo)
    if not inv.get("complete"): raise Refused(f"dépôt inaccessible : {inv.get('error')}")
    return {"machine": local_machine(), "depot": inv["root"], "branche": inv["branch"] or "(HEAD détaché)", "head": inv["head"] or "AUCUN", "modifies": sorted(set(inv["modified"]) | set(inv["staged"])), "non_suivis": inv["untracked"], "stashs": len(inv["stash"])}


def changes(repo: str, pre: dict[str, Any], post: dict[str, Any]) -> dict[str, Any]:
    """Fichiers et commits apparus entre deux inventaires LOT 03."""
    git = source("lot03").run_git; seen = lambda k: set(post.get(k) or []) - set(pre.get(k) or []); a, b = pre.get("head"), post.get("head"); new, mod, commits = seen("untracked"), seen("modified") | seen("staged") | seen("deleted"), []
    if a and b and a != b:
        rows = [x for x in git(repo, "diff", "--name-status", "--no-renames", "-z", a, b).stdout.split("\0") if x]
        for kind, name in zip(rows[::2], rows[1::2]): (new if kind == "A" else mod).add(name)
        commits = [{"sha": x[:40], "message": x[41:] or "(sans message)"} for x in git(repo, "log", "--format=%H %s", f"{a}..{b}").stdout.splitlines()]
    return {"new": sorted(new), "modified": sorted(mod - new), "commits": commits}


def pre_run(st: Store, rid: str, sid: str, output: str, registry: str | None = None, files: list[str] | None = None) -> dict[str, Any]:
    r = owned(st.read(), rid, sid); repo = need_repo(r)
    if "pre" in r["git"]: raise Refused("PRE-RUN déjà enregistré pour ce run")
    out = new_file(output); entry: dict[str, Any] = {}; objects: list[str] = []
    if registry:
        side = out.with_name(out.stem + ".lot03.json"); new_file(side)
        v = patrimoine(registry, ["pre-run", rid, repo, *[a for f in files or [] for a in ("--path", f)], "--output", str(out)], sid)
        if v["exit_code"] == 2: raise Refused(f"PRE-RUN LOT 04 refusé : {v['error']}")
        entry = {"lot03": reference(side), "patrimoine": reference(out), "registry": str(Path(registry).resolve())}; objects = v["result"]["selected_ids"]
    else: source("lot03").pre_run(repo, out, rid, ai_environment="script"); entry = {"lot03": reference(out)}

    def record(d: dict[str, Any]) -> dict[str, Any]:
        x = owned(d, rid, sid); x["git"]["pre"] = entry; x["objects"] = sorted(set(x["objects"]) | set(objects)); return {"run": rid, "pre": entry, "objects": x["objects"], "head": load(entry["lot03"]["path"])["repository"].get("head")}
    return st.mutate("pre-run", sid, record)


def post_run(st: Store, rid: str, sid: str, output: str) -> dict[str, Any]:
    r = owned(st.read(), rid, sid); repo = need_repo(r); pre = r["git"].get("pre")
    if not pre or not intact(pre["lot03"]): raise Refused("PRE-RUN absent ou altéré")
    out = new_file(output); objects: list[str] = []
    if pre.get("patrimoine"):
        if not intact(pre["patrimoine"]): raise Refused("PRE-RUN patrimonial altéré")
        side = out.with_name(out.stem + ".lot03.json"); new_file(side)
        v = patrimoine(pre["registry"], ["post-run", rid, repo, "--pre", pre["patrimoine"]["path"], "--output", str(out)], sid)
        if v["exit_code"] == 2: raise Refused(f"POST-RUN LOT 04 refusé : {v['error']}")
        entry = {"lot03": reference(side), "patrimoine": reference(out)}; objects = v["result"]["new_ids"]; unregistered = v["result"]["unregistered_outputs"]
    else: source("lot03").post_run(repo, pre["lot03"]["path"], out); entry = {"lot03": reference(out)}; unregistered = None
    delta = changes(repo, load(pre["lot03"]["path"])["repository"], load(entry["lot03"]["path"])["final_inventory"])

    def record(d: dict[str, Any]) -> dict[str, Any]:
        x = owned(d, rid, sid); x["git"]["post"] = entry; x["objects"] = sorted(set(x["objects"]) | set(objects))
        x["artifacts"] = [reference(Path(repo) / f) for f in delta["new"] if (Path(repo) / f).is_file()]
        return {"run": rid, "post": entry, "changes": delta, "new_objects": objects, "unregistered_outputs": unregistered}
    return st.mutate("post-run", sid, record)


def checkpoint(st: Store, rid: str, sid: str, output: str, summary: str, next_action: str, git_files: list[str] | None = None, message: str | None = None, remaining: list[str] | None = None) -> dict[str, Any]:
    r = owned(st.read(), rid, sid); out = new_file(output); commit = None
    if git_files: commit = source("lot03").checkpoint(need_repo(r), git_files, rid, "checkpoint", message or summary, False)
    body = {"schema": "lot05/checkpoint/1", "run": rid, "chantier": r["chantier_id"], "session": sid, "state": r["state"], "at": stamp(), "summary": summary, "progress": progress_view(r), "steps_done": [x["name"] for x in r["steps"]["done"]], "remaining": remaining or [], "git": git_card(r["worktree"] or r["repository"]), "git_checkpoint": commit, "next_action": next_action}
    write_new(out, dumps(body).encode("utf-8")); ref = reference(out)

    def record(d: dict[str, Any]) -> dict[str, Any]: x = owned(d, rid, sid); x["checkpoints"].append(ref); x["next_action"] = next_action; return {"run": rid, "checkpoint": ref, "git_checkpoint": commit}
    return st.mutate("checkpoint", sid, record)


def same_run(seen: dict[str, Any], r: dict[str, Any]) -> None:
    """Git est observé hors mutex : le run ne doit pas avoir changé de preuves ou de dépôt entre-temps."""
    if any(seen[k] != r[k] for k in ("git", "repository", "worktree")): raise Refused("le run a changé pendant l'observation Git : recommencer")


def contract02(prefix: str, value: dict[str, Any]) -> list[str]:
    return source("lot02").erreurs(load(next(SOURCES["lot02"].parents[1].glob(prefix + "_*.json"))), value)


def author(d: dict[str, Any], sid: str) -> dict[str, Any]:
    s = d["sessions"][sid]; env = s["environment"]; return {"environnement": env if env in ("claude-code", "codex", "agy") else "script", "modele": s["model"], "effort": s["effort"], "session": sid}


def second() -> str: return now().isoformat(timespec="seconds")


def handoff(st: Store, rid: str, sid: str, output: str, next_action: str, to_environment: str | None = None, to_session: str | None = None, tests: list[dict[str, Any]] | None = None, evidence: list[str] | None = None, blockers: list[str] | None = None, remaining: list[str] | None = None, cause: str = "TRANSFERT") -> dict[str, Any]:
    out = new_file(output); seen = owned(st.read(), rid, sid); repo = seen["worktree"] or seen["repository"]
    current = git_card(repo); start = dict(current); delta: dict[str, Any] = {"new": [], "modified": [], "commits": []}
    if repo and seen["git"].get("pre") and intact(seen["git"]["pre"]["lot03"]):
        inv = load(seen["git"]["pre"]["lot03"]["path"])["repository"]; start = {"machine": inv["machine"], "depot": inv["root"], "branche": inv["branch"] or "(HEAD détaché)", "head": inv["head"] or "AUCUN"}; delta = changes(repo, inv, source("lot03").inventory(repo))

    def record(d: dict[str, Any]) -> dict[str, Any]:
        r = owned(d, rid, sid); same_run(seen, r); c = d["campaigns"][r["campaign_id"]]; ch = d["chantiers"][r["chantier_id"]]
        if not c["instruction"] or not intact(c["instruction"]): raise Refused("instruction principale absente ou modifiée : la passation ne serait pas autonome")
        if to_session and to_environment and get(d, "sessions", to_session)["environment"] != to_environment: raise Refused("session et environnement destinataires incohérents")
        held = [k for k, x in d["locks"].items() if x["run"] == rid and x["state"] == "ACQUIRED"]
        rep = {"contrat": "reprise/1", "chantier_id": ch["id"], "mission": c["mission"], "objectif": ch["objective"], "statut": "EN_COURS", "ecrit_le": second(), "auteur": author(d, sid), "cause": cause, "etat_initial": start, "etat_actuel": current, "decisions_validees": [], "taches_terminees": [x["name"] for x in r["steps"]["done"]], "taches_restantes": remaining or [], "fichiers_modifies": delta["modified"], "nouveaux_fichiers": delta["new"], "tests": tests or [], "preuves": [{"chemin": x["path"], "sha256": x["sha256"]} for x in [reference(p) for p in evidence or []] + r["checkpoints"]], "commits": delta["commits"], "blocages": blockers or [], "prochaine_action": next_action, **({"transfert": {"vers": to_environment, "statut_transfert": "PROPOSE"}} if to_environment else {})}
        bad = contract02("06", rep)
        if bad: raise Refused("reprise LOT 02 invalide : " + "; ".join(bad[:5]))
        hid = "pas-" + uuid.uuid4().hex[:10]; scope = [{k: x[k] for k in ("id", "write", "read", "shared", "exclude")} for x in d["scopes"].values() if x["session"] == sid and x["run"] == rid]
        doc = {"schema": "lot05/handoff/1", "id": hid, "source_run": rid, "source_session": sid, "to_environment": to_environment, "to_session": to_session, "instruction": c["instruction"], "scope": scope, "locks": [{"id": k, "resource": d["locks"][k]["resource"]} for k in held], "checkpoints": r["checkpoints"], "reprise": rep}
        transition(d, rid, "HANDOFF_READY", sid, f"passation {hid}", next_action)
        body = dumps(doc).encode("utf-8")
        d["handoffs"][hid] = {"id": hid, "run": rid, "source_session": sid, "to_environment": to_environment, "to_session": to_session, "status": "PROPOSED", "proposed_at": stamp(), "accepted_at": None, "accepted_by": None, "document": {"path": str(out), "sha256": sha(body)}, "locks": held}
        if not st.dry_run: write_new(out, body)
        return {"handoff": hid, "run": rid, "state": "HANDOFF_READY", "document": d["handoffs"][hid]["document"], "locks": held}
    return st.mutate("handoff", sid, record)


def resume_view(d: dict[str, Any], rid: str) -> dict[str, Any]:
    r = run_view(d, rid); waiting = [h for h in d["handoffs"].values() if h["run"] == rid and h["status"] == "PROPOSED"]
    return {"run": rid, "chantier": r["chantier_id"], "state": r["state"], "responsible_session": r["responsible_session"], "responsible_observed": r["responsible_observed"], "instruction": d["campaigns"][r["campaign_id"]]["instruction"], "checkpoints": [{**x, "intact": intact(x)} for x in r["checkpoints"]], "handoffs": waiting, "progress": r["progress"], "next_action": r["next_action"]}


def resume(d: dict[str, Any], sid: str, rid: str | None = None, hid: str | None = None) -> dict[str, Any]:
    """Prise de responsabilité unique : sous mutex, la première acceptation l'emporte."""
    s = touch(d, sid)
    if hid:
        h = get(d, "handoffs", hid); rid = h["run"]; r = d["runs"][rid]
        if h["status"] != "PROPOSED": raise Refused(f"passation déjà acceptée par {h['accepted_by']}")
        if r["state"] != "HANDOFF_READY": raise Refused(f"run {r['state']} : passation inactive")
        if h["to_environment"] and h["to_environment"] != s["environment"]: raise Refused(f"passation destinée à {h['to_environment']}")
        if h["to_session"] and h["to_session"] != sid: raise Refused(f"passation destinée à la session {h['to_session']}")
        if not intact(h["document"]): raise Refused("document de passation absent ou modifié")
        ins = load(h["document"]["path"])["instruction"]
        if not intact(ins): raise Refused("instruction principale absente ou modifiée")
        source_sid = h["source_session"]; h.update(status="ACCEPTED", accepted_at=stamp(), accepted_by=sid); evidence = [h["document"]]; cause = f"passation {hid} acceptée"
    else:
        r = get(d, "runs", rid or ""); source_sid = r["responsible_session"]
        if r["state"] == "HANDOFF_READY": raise Refused("accepter la passation par son identifiant")
        if r["state"] not in ("INTERRUPTED", "PAUSED"): raise Refused(f"reprise impossible depuis {r['state']}")
        if source_sid != sid and d["sessions"][source_sid]["state"] == "DECLARED" and session_observed(d, source_sid) != "PROCESS_STOPPED": raise Refused(f"la session {source_sid} n'est pas prouvée inactive")
        evidence = [x for x in r["checkpoints"][-1:] if intact(x)]; cause = "reprise après " + r["state"]
    attach(d, r, sid)
    if source_sid and source_sid != sid and d["sessions"][source_sid]["run"] == rid: d["sessions"][source_sid]["run"] = None
    moved = []
    for x in d["locks"].values():
        if x["run"] == rid and x["session"] == source_sid and x["state"] == "ACQUIRED" and source_sid != sid and x["machine"] == s["machine"]:
            x["session"] = sid; x["renewed_at"] = stamp(); x["history"].append({"at": stamp(), "event": "TRANSFERRED", "from": source_sid, "session": sid}); moved.append(x["id"])
    for sc in d["scopes"].values():
        if sc["run"] == rid and sc["session"] == source_sid != sid and sc["machine"] == s["machine"]: sc["session"] = sid; sc["history"].append({"at": stamp(), "cause": f"transfert depuis {source_sid}", "write": paths(sc, "write")})
    r["heartbeat"] = None; transition(d, rid, "RUNNING", sid, cause, r["next_action"] or "poursuivre", system=evidence)
    return {**resume_view(d, rid), "previous_session": source_sid, "locks_transferred": moved}


def receipt(st: Store, rid: str, sid: str, output: str, tests: list[dict[str, Any]], evidence: list[str], rest: list[str], next_action: str, patrimony_receipt: str | None = None, sync_expected: bool = False) -> dict[str, Any]:
    """Reçu LOT02 receipt/1 dérivé des preuves ; l'état est calculé, jamais fourni."""
    out = new_file(output); seen = owned(st.read(), rid, sid); repo = seen["worktree"] or seen["repository"]; pre, post = seen["git"].get("pre"), seen["git"].get("post"); a = b = live = None; delta: dict[str, Any] = {"new": [], "modified": [], "commits": []}
    if repo and pre and post and intact(pre["lot03"]) and intact(post["lot03"]):
        a, b = load(pre["lot03"]["path"])["repository"], load(post["lot03"]["path"])["final_inventory"]; delta = changes(repo, a, b); live = source("lot03").inventory(repo)

    def record(d: dict[str, Any]) -> dict[str, Any]:
        r = owned(d, rid, sid); same_run(seen, r); why: list[str] = []; start = end = None; sync = "SANS_OBJET"; inside = True
        proofs = []
        for p in evidence:
            if Path(p).is_file(): proofs.append(reference(p))
            else: why.append(f"preuve absente : {p}")
        if not proofs: why.append("aucune preuve")
        if not tests: why.append("aucun test déclaré")
        why += [f"test non PASS : {t.get('commande')}" for t in tests if t.get("resultat") != "PASS"]; why += [f"reste : {x}" for x in rest]
        left = progress_view(r)["remaining"]
        if left: why.append(f"{left} étape(s) non terminée(s)")
        if repo:
            if live is None: why.append("PRE-RUN ou POST-RUN Git absent ou altéré")
            else:
                card = lambda v: {"machine": v["machine"], "depot": v["root"], "branche": v["branch"] or "(HEAD détaché)", "head": v["head"] or "AUCUN", "modifies": sorted(set(v["modified"]) | set(v["staged"])), "non_suivis": v["untracked"]}
                start, end = card(a), card(b)
                if any(live.get(k) != b.get(k) for k in ("head", "modified", "staged", "untracked")): why.append("le dépôt a changé depuis le POST-RUN")
                sync = "ls-remote" if source("lot04").sync_state(b) == "SYNCED" else "NON_VERIFIEE"
                scopes = [x for x in d["scopes"].values() if x["run"] == rid]; allowed = [p for x in scopes for p in paths(x, "write")]; banned = [p for x in scopes for p in paths(x, "exclude")]
                outside = [f for f in delta["new"] + delta["modified"] if not any(key(p) == key(str(Path(repo).resolve() / f)) or contains(p, str(Path(repo).resolve() / f)) for p in allowed) or any(key(p) == key(str(Path(repo).resolve() / f)) or contains(p, str(Path(repo).resolve() / f)) for p in banned)]
                inside = not outside; why += [f"hors périmètre : {f}" for f in outside]
                if sync_expected and sync != "ls-remote": why.append("synchronisation attendue non vérifiée")
        if pre and pre.get("patrimoine"):
            if not patrimony_receipt or not Path(patrimony_receipt).is_file(): why.append("reçu patrimonial absent")
            else:
                pat = load(patrimony_receipt); proofs.append(reference(patrimony_receipt))
                if pat.get("campaign_id") != rid or not post or pat.get("post_run_reference", {}).get("sha256") != post.get("patrimoine", {}).get("sha256"): why.append("reçu patrimonial d'une autre campagne")
                elif pat.get("status") != "COMPLETED": why.append("reçu patrimonial incomplet")
        body = {"contrat": "receipt/1", "chantier_id": r["chantier_id"], "etat": "PARTIAL" if why else "COMPLETED", "ecrit_le": second(), "auteur": author(d, sid), "git_initial": start, "git_final": end, "fichiers_nouveaux": delta["new"], "fichiers_modifies": delta["modified"], "tests": tests, "preuves": [{"chemin": x["path"], "sha256": x["sha256"]} for x in proofs], "commits": delta["commits"], "synchronisation": {"attendue": sync_expected, "verifiee": sync}, "ressources": {"duree": f"{timing_view(r)['active_seconds']} s actives"}, "perimetre_respecte": inside, "restes": why, "prochaine_action": next_action}
        bad = contract02("18", body)
        if bad: raise Refused("reçu LOT 02 invalide : " + "; ".join(bad[:5]))
        raw = dumps({"schema": "lot05/receipt/1", "run": rid, "campaign": r["campaign_id"], "objects": r["objects"], "git": r["git"], "receipt": body}).encode("utf-8")
        if not st.dry_run: write_new(out, raw)
        ref = {"path": str(out), "sha256": sha(raw)}; r["receipts"].append(ref); return {"run": rid, "status": body["etat"], "reasons": why, "receipt": ref}
    return st.mutate("receipt", sid, record)


# --- Export, import, vérification -------------------------------------------------------

def import_data(d: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    bad = problems(other)
    if bad: raise Refused("export invalide : " + "; ".join(bad[:5]))
    kinds = [k for k in EMPTY if k not in ("schema", "journal")]
    clash = [f"{k}.{i}" for k in kinds if k != "machines" for i, v in other[k].items() if i in d[k] and d[k][i] != v]
    if clash: raise Refused(f"conflits d'identité, rien n'est importé : {clash[:5]}")
    added = {k: [i for i in other[k] if i not in d[k]] for k in kinds}
    for k in kinds:
        for i in added[k]: d[k][i] = other[k][i]
    d["journal"] = other["journal"] + d["journal"] if not d["journal"] else d["journal"] + [x for x in other["journal"] if x not in d["journal"]]
    return {"added": {k: len(v) for k, v in added.items()}}


def verify(st: Store) -> dict[str, Any]:
    if not st.path.is_file(): return {"valid": False, "problems": ["registre absent"], "version": 0, "protection": "NEW"}
    guard = Guarded(st.path); meta = guard.meta(); actual = guard.digest(); found: list[str] = []
    state = "CONSISTENT" if actual == meta["sha256"] and not meta["pending"] else "PENDING_WRITE" if meta["pending"] else "EXTERNAL_WRITE"
    try: d = st.read(); found = problems(d)
    except (ValueError, Refused) as e: return {"valid": False, "problems": [f"registre illisible : {e}"], "version": meta["version"], "protection": state}
    for r in d["runs"].values(): found += [f"run {r['id']} : fichier absent ou modifié {x['path']}" for k in ("checkpoints", "receipts") for x in r[k] if not intact(x)]
    if state != "CONSISTENT": found.append(f"protection : {state}")
    return {"valid": not found, "problems": found, "version": meta["version"], "protection": state, "incidents": meta["incidents"], "counts": {k: len(d[k]) for k in EMPTY if k != "schema"}}


# --- CLI --------------------------------------------------------------------------------

READ_ONLY = {"chantier-list", "chantier-show", "session-status", "run-status", "campaign-status", "scope-check", "lock-status", "export", "verify", "process-observe"}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="lot05_chantiers.py", description="Gestionnaire coopératif des chantiers inter-IA. Codes : 0 succès, 1 constat négatif, 2 refus ou erreur.")
    ap.add_argument("--store", default=str(ROOT / "chantiers.json"), help="registre des chantiers"); ap.add_argument("--human", action="store_true", help="sortie lisible"); ap.add_argument("--dry-run", action="store_true", help="simulation sans écriture")
    ap.add_argument("--expected-version", type=int, help="refuse si le registre a changé"); ap.add_argument("--timeout", type=float, help="attente maximale du mutex, en secondes")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name: str, text: str, *args: Any) -> None:
        p = sub.add_parser(name, help=text)
        for a in args:
            names, kw = (a, {}) if isinstance(a, str) else (a[0], a[1]); p.add_argument(*names.split("|"), **kw)
    req = {"required": True}; many = {"action": "append"}; num = {"type": float}; whole = {"type": int}; yes = {"action": "store_true"}
    states = contract("09")["states"]; envs = contract("05")["properties"]["environment"]["enum"]; ses = ("--session", req); nxt = ("--next-action", req); cause = ("--cause", req); run = ("--run", req); out = ("--output", req)
    place = ["--repository", "--remote", "--branch", "--worktree"]; scoped = [(f"--{k}", many) for k in ("write", "read", "exclude")]
    cmd("chantier-create", "déclare un chantier", "id", ("--name", req), ("--objective", req), "--priority", ("--dependency", many), "--next-action", *place, *scoped)
    cmd("chantier-update", "modifie un chantier, avec historique", "id", ("--actor", req), cause, ("--state", {"choices": contract("03")["properties"]["state"]["enum"]}), "--priority", "--next-action")
    cmd("chantier-list", "liste et recherche", "--text", "--state", "--session"); cmd("chantier-show", "détail, sans effet", "id", "--session")
    cmd("chantier-select", "change le chantier actif de la session", "id", ses, cause); cmd("chantier-consult", "consulte sans changer le chantier actif", "id", ses, ("--reason", req))
    cmd("campaign-create", "ajoute une campagne", "chantier", ("--mission", req), "--id", "--instruction"); cmd("campaign-status", "état dérivé des runs", "id"); cmd("campaign-close", "clôt une campagne terminée", "id", ("--actor", req))
    cmd("session-register", "déclare une session", "--id", ("--environment", {"required": True, "choices": envs}), "--machine", ("--pid", whole), "--model", "--effort")
    cmd("session-status", "déclaré et observé", "--id", ("--pid", whole)); cmd("session-end", "termine une session", "id", cause); cmd("process-observe", "observe un PID local", ("pid", whole))
    cmd("machine-declare", "déclare une machine et ses racines", "id", ("--root", {"action": "append", "help": "NOM=CHEMIN"}), ("--unavailable", yes))
    cmd("run-create", "crée un run", "campaign", "--id", "--actor", ("--requested-seconds", num), ("--steps-total", whole), ("--silent-after", num), ("--stale-after", num), "--replaces", *place)
    cmd("run-start", "READY vers RUNNING", "id", ses, cause, nxt); cmd("run-status", "état, temps, progression, worker", "id")
    cmd("run-transition", "applique une transition", "id", ("state", {"choices": states}), ("--actor", req), cause, nxt, ("--evidence", many))
    cmd("step", "termine une étape", ("--run", req), ses, ("--name", req), "--evidence")
    cmd("scope-declare", "déclare ou actualise un périmètre", ses, "--id", "--run", *place, *scoped, ("--shared", many), ("--operation", many), ("--duration", num), ("--cause", {"default": "déclaration"})); cmd("scope-check", "compare aux autres sessions", ses)
    cmd("lock-acquire", "verrouille une ressource", "resource", ses, "--run", ("--mode", {"choices": ["exclusive", "shared"], "default": "exclusive"}), ("--lease", num))
    for n, t in (("lock-renew", "renouvelle"), ("lock-release", "libère")): cmd(n, t, "id", ses)
    cmd("lock-recover", "récupère sur preuve d'arrêt", "id", ses, cause); cmd("lock-status", "états des verrous", "--id", ("--all", yes))
    cmd("heartbeat", "signe de vie d'un worker", run, ses, "--worker", ("--pid", whole), ("--state", {"default": "RUNNING"}), "--step", "--evidence", ("--next-check", num)); cmd("reconcile", "aligne le déclaré sur l'arrêt prouvé")
    cmd("pre-run", "PRE-RUN LOT 03, et LOT 04 si --registry", run, ses, out, "--registry", ("--path", many)); cmd("post-run", "POST-RUN correspondant", run, ses, out)
    cmd("checkpoint", "point de reprise, commit Git optionnel", run, ses, out, ("--summary", req), nxt, ("--git-file", many), "--message", ("--remaining", many))
    cmd("handoff", "propose une passation", run, ses, out, nxt, ("--to-environment", {"choices": ["claude-code", "codex", "agy"]}), "--to-session", "--tests", ("--evidence", many), ("--blocker", many), ("--remaining", many))
    cmd("resume", "consulte, ou prend la responsabilité avec --session", "--run", "--handoff", "--session")
    cmd("receipt", "reçu calculé", run, ses, out, nxt, "--tests", ("--evidence", many), ("--rest", many), "--patrimony-receipt", ("--sync-expected", yes))
    cmd("export", "exporte le registre", "--output"); cmd("import", "importe sans conflit", "file"); cmd("verify", "contrats, références et protection")
    cmd("patrimoine", "commande LOT 04 sous protection", ("--registry", req), ("--actor", req), ("--registry-version", whole), ("args", {"nargs": argparse.REMAINDER}))
    return ap


def execute(a: argparse.Namespace) -> tuple[Any, int]:
    st = Store(a.store, a.dry_run, a.expected_version, a.timeout); c = a.cmd
    pick = lambda *k: {x: getattr(a, x) for x in k}
    if a.dry_run and c in ("pre-run", "post-run", "checkpoint", "patrimoine"): return {"dry_run": True, "command": c, "would_write": [str(Path(x).resolve()) for x in (getattr(a, "output", None), getattr(a, "registry", None)) if x]}, 0
    if c in READ_ONLY:
        if c == "verify": v = verify(st); return v, 0 if v["valid"] else 1
        if c == "process-observe": v = {"pid": a.pid, "process": process_info(a.pid)["state"], "chantier": "UNKNOWN"}; return v, 0
        d = st.read()
        if c == "chantier-list": v = chantier_list(d, a.text, a.state, a.session); return v, 0 if v else 1
        if c == "chantier-show": return chantier_view(d, a.id, a.session), 0
        if c == "campaign-status": return campaign_view(d, a.id), 0
        if c == "session-status":
            if a.id is None and a.pid is None: return [session_status(d, k) for k in d["sessions"]], 0
            v = session_status(d, a.id, a.pid); return v, 0 if v["known"] else 1
        if c == "run-status": return run_view(d, a.id), 0
        if c == "scope-check": v = scope_check(d, a.session); return v, 1 if v["verdict"] in ("REAL_COLLISION", "POTENTIAL_COLLISION", "UNKNOWN") else 0
        if c == "lock-status": return lock_status(d, a.id, a.all), 0
        if a.output and not a.dry_run: write_new(new_file(a.output), dumps(d).encode("utf-8")); return {"output": str(Path(a.output).resolve()), "sha256": reference(a.output)["sha256"]}, 0
        return d, 0
    tests = load(a.tests) if getattr(a, "tests", None) else []
    if c == "resume" and not a.session:
        d = st.read(); rid = a.run or get(d, "handoffs", a.handoff or "")["run"]; return resume_view(d, rid), 0
    if c == "pre-run": return pre_run(st, a.run, a.session, a.output, a.registry, a.path), 0
    if c == "post-run": return post_run(st, a.run, a.session, a.output), 0
    if c == "checkpoint": return checkpoint(st, a.run, a.session, a.output, a.summary, a.next_action, a.git_file, a.message, a.remaining), 0
    if c == "handoff": return handoff(st, a.run, a.session, a.output, a.next_action, a.to_environment, a.to_session, tests, a.evidence, a.blocker, a.remaining), 0
    if c == "receipt": v = receipt(st, a.run, a.session, a.output, tests, a.evidence or [], a.rest or [], a.next_action, a.patrimony_receipt, a.sync_expected); return v, 0 if v["status"] == "COMPLETED" else 1
    if c == "patrimoine": v = patrimoine(a.registry, a.args[1:] if a.args[:1] == ["--"] else a.args, a.actor, a.registry_version, a.timeout); return v, v["exit_code"]
    place = pick("repository", "remote", "branch", "worktree") if hasattr(a, "repository") else {}
    table: dict[str, Callable[[dict[str, Any]], Any]] = {
        "chantier-create": lambda d: chantier_create(d, a.id, a.name, a.objective, dependencies=a.dependency, **pick("priority", "next_action", "write", "read", "exclude"), **place),
        "chantier-update": lambda d: chantier_update(d, a.id, a.actor, a.cause, **pick("state", "priority", "next_action")),
        "chantier-select": lambda d: chantier_select(d, a.id, a.session, a.cause), "chantier-consult": lambda d: chantier_consult(d, a.id, a.session, a.reason),
        "campaign-create": lambda d: campaign_create(d, a.chantier, a.mission, a.id, a.instruction), "campaign-close": lambda d: campaign_close(d, a.id, a.actor),
        "session-register": lambda d: session_register(d, a.environment, a.id, a.machine, a.pid, a.model, a.effort), "session-end": lambda d: session_end(d, a.id, a.cause),
        "machine-declare": lambda d: machine_declare(d, a.id, dict(x.split("=", 1) for x in a.root or []), a.unavailable),
        "run-create": lambda d: run_create(d, a.campaign, a.id, thresholds={"silent_after_seconds": a.silent_after, "stale_after_seconds": a.stale_after}, **pick("actor", "requested_seconds", "steps_total", "replaces"), **place),
        "run-start": lambda d: run_start(d, a.id, a.session, a.cause, a.next_action), "run-transition": lambda d: transition(d, a.id, a.state, a.actor, a.cause, a.next_action, a.evidence),
        "step": lambda d: step(d, a.run, a.session, a.name, a.evidence),
        "scope-declare": lambda d: scope_declare(d, a.session, a.id, a.cause, operations=a.operation, **pick("run", "write", "read", "exclude", "shared", "duration"), **place),
        "lock-acquire": lambda d: lock_acquire(d, a.session, a.resource, a.mode, a.lease, a.run), "lock-renew": lambda d: lock_renew(d, a.id, a.session), "lock-release": lambda d: lock_release(d, a.id, a.session), "lock-recover": lambda d: lock_recover(d, a.id, a.session, a.cause),
        "heartbeat": lambda d: heartbeat(d, a.run, a.session, a.worker, a.pid, a.state, a.step, a.evidence, a.next_check), "reconcile": reconcile,
        "resume": lambda d: resume(d, a.session, a.run, a.handoff), "import": lambda d: import_data(d, load(a.file)),
    }
    v = st.mutate(c, getattr(a, "session", None) or getattr(a, "actor", None) or "cli", table[c])
    return v, 1 if isinstance(v, dict) and v.get("result") in ("BUSY", "CONFLICT", "EXPIRED", "UNKNOWN") else 0


def human(value: Any, depth: int = 0) -> str:
    pad = "  " * depth
    if isinstance(value, dict): return "\n".join(f"{pad}{k} :" + (f" {'(aucun)' if v in (None, [], {}) else v}" if not isinstance(v, (dict, list)) or not v else "\n" + human(v, depth + 1)) for k, v in value.items())
    if isinstance(value, list): return "\n".join(human(v, depth) if isinstance(v, dict) else f"{pad}- {v}" for v in value) or pad + "(aucun)"
    return pad + str(value)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"): stream.reconfigure(encoding="utf-8", errors="replace")
    a = parser().parse_args(argv)
    try:
        value, code = execute(a); print(human(value) if a.human else json.dumps(value, ensure_ascii=False, indent=2)); return code
    except Exception as e:
        print(json.dumps({"error": type(e).__name__, "message": str(e)}, ensure_ascii=False), file=sys.stderr); return 2


if __name__ == "__main__": raise SystemExit(main())
