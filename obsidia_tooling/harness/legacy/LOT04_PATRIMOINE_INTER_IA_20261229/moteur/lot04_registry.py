#!/usr/bin/env python3
"""Local-first, deterministic patrimonial registry for LOT 04."""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import os
import re
import sys
import unicodedata
import zipfile
import zlib
from pathlib import Path
from typing import Any

VERSION = "0.2.0"
CATEGORIES = {
    "source_canonique", "source_historique", "composant_fonctionnel", "recherche",
    "experimentation", "preuve", "test", "resultat_test", "rapport", "recu",
    "configuration", "documentation", "donnee", "modele", "artefact_genere",
    "archive", "sauvegarde", "temporaire", "cache", "inconnu",
}
RELATION_TYPES = {"source_de", "derive_de", "version_de", "copie_de", "archive_de", "sauvegarde_de", "test_de", "preuve_de", "resultat_de", "rapport_de", "recu_de", "depend_de", "remplace_explicitement", "transfere_depuis", "transfere_vers"}
RELATION_STATES = {"VERIFIED", "DECLARED", "INFERRED", "UNKNOWN", "CONTRADICTED"}
LOCATION_STATES = {"PRESENT_VERIFIED", "PRESENT_UNVERIFIED", "REMOTE_DECLARED", "UNAVAILABLE", "MISSING", "MOVED", "UNKNOWN"}
DECLARABLE_STATES = {"REMOTE_DECLARED", "UNAVAILABLE", "UNKNOWN"}
LOCATION_TYPES = {"local", "remote_repository", "archive", "backup", "transferred", "unknown"}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def logical_id(digest: str | None, provenance: str | None, name: str) -> str:
    seed = f"sha256:{digest}" if digest else f"declared:{provenance or 'unknown'}:{name}"
    return "pat-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


# Whole-token conventions. Substring matching misfiled names such as "latest" or "recursive".
TOKEN_RULES = (
    ("recu", {"receipt", "receipts", "recu", "recus", "reçu", "reçus"}),
    ("preuve", {"proof", "proofs", "preuve", "preuves", "evidence"}),
    ("test", {"test", "tests"}),
    ("rapport", {"report", "reports", "rapport", "rapports"}),
)


def tokens(text: str) -> set[str]:
    return {x for x in re.split(r"[\W_]+", unicodedata.normalize("NFC", text).casefold()) if x}


def classify(path: str | Path, metadata: dict[str, Any] | None = None) -> tuple[str, str]:
    p = Path(path)
    explicit = (metadata or {}).get("category")
    if explicit is not None:
        if explicit not in CATEGORIES: raise ValueError(f"unknown category: {explicit}")
        return str(explicit), "explicit_metadata"
    # The file name outranks its two nearest directories.
    for part in (p.name, *[x.name for x in list(p.parents)[:2]]):
        found = tokens(part)
        for category, words in TOKEN_RULES:
            if found & words: return category, "path_convention"
    if p.suffix.lower() in {".tst"}: return "test", "extension_hint"
    if p.suffix.lower() in {".zip", ".7z", ".tar", ".gz", ".bundle"}: return "archive", "extension_hint"
    if p.suffix.lower() in {".py", ".rs", ".js", ".ts", ".exe", ".dll"}: return "composant_fonctionnel", "extension_hint"
    if p.suffix.lower() in {".md", ".txt", ".rst"}: return "documentation", "extension_hint"
    return "inconnu", "no_confident_rule"


def local_machine() -> str:
    return os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "UNKNOWN"


def same_path(a: str | None, b: str | None) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


class Registry:
    def __init__(self, path: str | Path, dry_run: bool = False):
        self.path = Path(path)
        self.dry_run = dry_run
        self.data = {"schema": "lot04/registry/1", "version": VERSION, "objects": {}, "locations": [], "relations": [], "machines": {}, "history": []}
        if self.path.exists():
            loaded = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if loaded.get("schema") != "lot04/registry/1": raise ValueError("unsupported registry schema")
            self.data = loaded

    def save(self) -> None:
        if self.dry_run: return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def log(self, event: str, **details: Any) -> None:
        self.data["history"].append({"at": now(), "event": event, **details})

    def locations(self, oid: str) -> list[dict[str, Any]]:
        return [x for x in self.data["locations"] if x["object_id"] == oid]

    def register(self, path: str | Path, *, category: str | None = None, project: str | None = None, provenance: str | None = None, machine: str | None = None, repository: str | None = None, branch: str | None = None, commit: str | None = None, version: str | None = None, object_id: str | None = None, historical: bool = False, hash_content: bool = True, incremental: bool = False) -> dict[str, Any]:
        p = Path(path).expanduser().resolve()
        if not p.is_file(): raise FileNotFoundError(str(p))
        cat, rule = classify(p, {"category": category})
        st = p.stat(); host = local_machine()
        prior = next((x for x in self.data["locations"] if same_path(x["path"], p) and (x["machine"] == machine if machine else x.get("observed_by", x["machine"]) == host)), None)
        # Incremental mode trusts size+mtime of a previously verified location; the
        # reused digest never refreshes last_verified.
        cached = bool(incremental and hash_content and prior and prior.get("sha256") and prior.get("state") == "PRESENT_VERIFIED" and prior.get("size_bytes") == st.st_size and prior.get("mtime_ns") == st.st_mtime_ns)
        digest = prior["sha256"] if cached else sha256(p) if hash_content else None
        known = digest or (prior or {}).get("sha256")
        oid = object_id or (prior["object_id"] if prior else None)
        if prior and not object_id and digest and prior.get("sha256") not in (None, digest) and any(x is not prior and x.get("sha256") == prior["sha256"] and x["state"] not in ("MISSING", "MOVED") for x in self.locations(oid)):
            # One copy changed while another still holds the original bytes: two objects now.
            self.log("copy_diverged", object_id=oid, path=str(p), sha256=digest); oid = None
        if oid is None:
            oid = logical_id(digest, provenance, p.name)
            holder = self.data["objects"].get(oid)
            if holder and holder.get("sha256") != digest:
                # The identifier was seeded by bytes its holder no longer contains.
                oid = logical_id(None, f"{digest}|{host}|{p}", p.name)
        is_new = oid not in self.data["objects"]
        obj = self.data["objects"].setdefault(oid, {"id": oid, "name": p.name, "type": "file", "category": cat, "classification_basis": rule, "project": None, "provenance": None, "version": None, "version_history": [], "created_at": None, "relations": [], "qualification": "UNQUALIFIED", "evidence": [], "git": {}, "created_registry_at": now()})
        if category is None and obj.get("classification_basis") == "explicit_metadata": cat, rule = obj["category"], "explicit_metadata"
        previous_git = obj.get("git", {})
        history = obj.setdefault("version_history", [])
        entry = {"version": version, "sha256": known, "size_bytes": st.st_size, "recorded_at": now()}
        last = history[-1] if history else None
        if last is None or (known and last["sha256"] != known) or (version and last["version"] != version): history.append(entry)
        obj.update({"name": p.name, "category": cat, "classification_basis": rule, "project": project or obj.get("project"), "provenance": provenance or obj.get("provenance"), "version": version or obj.get("version"), "size_bytes": st.st_size, "sha256": known, "modified_at": dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat(), "historical": historical or bool(obj.get("historical"))})
        obj["git"] = {"state": "UNKNOWN", "sync": "UNKNOWN", "repository": repository or previous_git.get("repository"), "branch": branch or previous_git.get("branch"), "commit": commit or previous_git.get("commit")}
        label = machine or (prior["machine"] if prior else host)
        loc = {"object_id": oid, "machine": label, "observed_by": host, "path": str(p), "location_type": "local", "state": "PRESENT_VERIFIED" if digest else "PRESENT_UNVERIFIED", "sha256": known, "size_bytes": st.st_size, "mtime_ns": st.st_mtime_ns, "last_verified": prior.get("last_verified") if cached or (prior and not digest) else now() if digest else None}
        if prior: prior.pop("observed_sha256", None); prior.update(loc)
        else: self.data["locations"].append(loc)
        self.data["machines"][label] = {"state": "REACHABLE", "last_seen": now()}
        self.log("register" if is_new else "refresh", object_id=oid, path=str(p), hash_recomputed=bool(digest) and not cached)
        return obj

    def declare_location(self, oid: str, machine: str, path: str, state: str, location_type: str = "unknown") -> dict[str, Any]:
        """Record an unobserved location; it can never be declared as verified."""
        if oid not in self.data["objects"]: raise ValueError("object must be registered")
        if state not in DECLARABLE_STATES: raise ValueError(f"state cannot be declared without observation: {state}")
        if location_type not in LOCATION_TYPES: raise ValueError("invalid location type")
        loc = {"object_id": oid, "machine": machine, "observed_by": None, "path": path, "location_type": location_type, "state": state, "sha256": None, "last_verified": None}
        existing = next((x for x in self.locations(oid) if x["machine"] == machine and same_path(x["path"], path)), None)
        if existing and existing.get("observed_by"): raise ValueError("an observed location cannot be overwritten by a declaration")
        if existing: existing.update(loc)
        else: self.data["locations"].append(loc)
        self.data["machines"][machine] = {"state": "UNAVAILABLE" if state == "UNAVAILABLE" else "DECLARED", "last_seen": self.data["machines"].get(machine, {}).get("last_seen")}
        self.log("declare_location", object_id=oid, machine=machine, path=path, state=state)
        return loc

    def view(self, oid: str) -> dict[str, Any]:
        """Object as described by contract 03: identity plus locations and conservation."""
        locs = self.locations(oid); checked = [x["last_verified"] for x in locs if x.get("last_verified")]
        return {**self.data["objects"][oid], "locations": locs, "conservation": conservation(locs), "last_verified": max(checked) if checked else None}

    def search(self, **filters: str) -> list[dict[str, Any]]:
        out=[]
        for oid in self.data["objects"]:
            obj=self.view(oid); locs=obj["locations"]; git=obj.get("git",{})
            hay={"id":oid,"name":obj.get("name"),"project":obj.get("project"),"category":obj.get("category"),"version":" ".join(str(v["version"]) for v in obj.get("version_history",[]) if v.get("version")),"sha256":obj.get("sha256"),"repository":git.get("repository"),"branch":git.get("branch"),"commit":git.get("commit"),"relation":json.dumps(self.relations(oid),ensure_ascii=False),"qualification":obj.get("qualification"),"date":obj.get("modified_at"),"conservation":obj["conservation"],"path":" ".join(x["path"] for x in locs),"machine":" ".join(x["machine"] for x in locs)}
            unknown=set(filters)-set(hay)
            if unknown: raise ValueError(f"unknown search field: {sorted(unknown)}")
            if all(str(v).casefold() in str(hay[k] or "").casefold() for k,v in filters.items()): out.append(obj)
        return out

    def locate(self, query: str) -> list[dict[str, Any]]:
        found = {x["id"]: x for key in ("name", "id", "sha256", "path") for x in self.search(**{key: query})}
        return [{"id": x["id"], "name": x["name"], "provenance": x["provenance"], "conservation": x["conservation"], "locations": [{k: l.get(k) for k in ("machine", "path", "state", "last_verified")} for l in x["locations"]]} for x in found.values()]

    def versions(self, oid: str) -> dict[str, Any]:
        obj = self.data["objects"].get(oid)
        if not obj: raise ValueError(f"unknown object: {oid}")
        return {"id": oid, "current_version": obj.get("version"), "current_sha256": obj.get("sha256"), "history": obj.get("version_history", []), "related": [r for r in self.relations(oid) if r["type"] == "version_de"], "canonical": obj["category"] == "source_canonique", "canonical_basis": "explicit category only; recency never selects a canonical version"}

    def relation(self, source: str, target: str, kind: str, state: str, provenance: str | None) -> dict[str, Any]:
        if source not in self.data["objects"] or target not in self.data["objects"]: raise ValueError("both relation endpoints must be registered")
        if kind not in RELATION_TYPES or state not in RELATION_STATES: raise ValueError("invalid relation type or state")
        if state == "VERIFIED" and not provenance: raise ValueError("a VERIFIED relation requires its provenance")
        r={"source":source,"target":target,"type":kind,"status":state,"provenance":provenance,"created_at":now()}
        self.data["relations"].append(r); self.data["objects"][source].setdefault("relations",[]).append(dict(r)); self.log("relation",source=source,target=target,type=kind,status=state); return r

    def relations(self, oid: str | None = None, kind: str | None = None, state: str | None = None) -> list[dict[str, Any]]:
        return [r for r in self.data["relations"] if (oid is None or oid in (r["source"], r["target"])) and (kind is None or r["type"] == kind) and (state is None or r["status"] == state)]

    def verify(self, ids: set[str] | None = None) -> dict[str, Any]:
        """Re-read local files. Locations this machine cannot observe keep their state."""
        checks=[]; host=local_machine()
        scope=[x for x in self.data["locations"] if ids is None or x["object_id"] in ids]
        for loc in scope:
            p=Path(loc["path"]); obj=self.data["objects"].get(loc["object_id"],{}); result={"object_id":loc["object_id"],"machine":loc["machine"],"path":loc["path"]}
            if loc.get("observed_by",loc["machine"]) != host: result["status"]="NOT_CHECKED"; result["declared_state"]=loc["state"]
            elif not p.is_file(): loc["state"]="MISSING"; result["status"]="MISSING"
            else:
                digest=sha256(p); expected=loc.get("sha256") or obj.get("sha256"); loc.pop("observed_sha256",None)
                if not expected: loc["state"]="PRESENT_UNVERIFIED"; result.update(status="NO_REFERENCE_HASH",actual_sha256=digest)
                elif digest != expected: loc["state"]="PRESENT_UNVERIFIED"; loc["observed_sha256"]=digest; result.update(status="MODIFIED",expected_sha256=expected,actual_sha256=digest)
                else: loc["state"]="PRESENT_VERIFIED"; loc["last_verified"]=now(); result.update(status="PRESENT_VERIFIED",sha256=digest,size_bytes=p.stat().st_size)
            checks.append(result)
        # An absent path is a move only when the same object is verified elsewhere.
        for loc,result in zip(scope,checks):
            if result["status"]=="MISSING" and any(x["state"]=="PRESENT_VERIFIED" and x.get("sha256")==loc.get("sha256") for x in self.locations(loc["object_id"])): loc["state"]="MOVED"; result["status"]="MOVED"
        self.log("verify",checked=len(checks),scope="all" if ids is None else "selection")
        return {"at":now(),"checks":checks,"complete":bool(checks) and all(c["status"] in ("PRESENT_VERIFIED","MOVED") for c in checks)}

    def duplicates(self) -> list[dict[str, Any]]:
        """Exact-content groups over distinct places; reports only, never deletes or merges."""
        groups: dict[str, list[dict[str, Any]]] = {}; host=local_machine()
        for loc in self.data["locations"]:
            p=Path(loc["path"]); observed=loc.get("observed_by",loc["machine"])==host
            if observed and not p.is_file(): continue
            digest=sha256(p) if observed else loc.get("sha256")
            if digest: groups.setdefault(digest,[]).append({"object_id":loc["object_id"],"machine":loc["machine"],"path":loc["path"],"basis":"current_bytes" if observed else "recorded_digest"})
        return [{"sha256":k,"object_ids":sorted({x["object_id"] for x in v}),"locations":v} for k,v in groups.items() if len({(x["machine"],os.path.normcase(x["path"])) for x in v})>1]

    def compare(self, before: dict[str, Any], ids: set[str] | None = None) -> dict[str, Any]:
        """Compare a snapshot with this registry; call verify() first for current file states."""
        old=before.get("objects",{}); new=self.data["objects"]
        def locs(data: dict[str, Any], k: str) -> list[dict[str, Any]]: return [x for x in data.get("locations",[]) if x["object_id"]==k]
        def key(x: dict[str, Any]) -> tuple[str, str]: return (x["machine"],os.path.normcase(x["path"]))
        scope=(set(old)|set(new)) if ids is None else set(ids)
        r: dict[str, list[str]]={k:[] for k in ("retained","modified","missing","created","moved","relocated_machine","transferred","archived","unverifiable","already_missing")}
        for k in sorted(scope):
            if k not in old and k not in new: r["missing"].append(k); continue
            if k not in new: r["missing"].append(k); continue
            cur=locs(self.data,k); state=conservation(cur)
            if k not in old: r["created"].append(k)
            if state in ("MISSING","MOVED"):
                r["missing"].append(k)
                if k in old and conservation(locs(before,k))=="MISSING": r["already_missing"].append(k)
                continue
            changed=any(x.get("observed_sha256") for x in cur) or (k in old and old[k].get("sha256") and new[k].get("sha256")!=old[k]["sha256"])
            if changed and k in old: r["modified"].append(k)
            elif state!="PRESENT_VERIFIED" or not new[k].get("sha256"): r["unverifiable"].append(k)
            elif k in old:
                r["retained"].append(k)
                was={key(x) for x in locs(before,k) if x["state"] not in ("MISSING","MOVED")}; live={key(x) for x in cur if x["state"]=="PRESENT_VERIFIED"}
                if live-was and was-live: r["moved"].append(k)
                if {m for m,_ in live}-{m for m,_ in was}: r["relocated_machine"].append(k)
            rel=[x for x in self.data["relations"] if x["source"]==k or x["target"]==k]
            if any(x["source"]==k and x["type"] in ("transfere_vers","transfere_depuis") for x in rel): r["transferred"].append(k)
            if any(x["target"]==k and x["type"]=="archive_de" for x in rel): r["archived"].append(k)
        return {**r,"duplicated":self.duplicates(),"conservation_complete":bool(scope) and not r["missing"] and not r["unverifiable"],"scope_count":len(scope)}

    def import_data(self, data: dict[str, Any]) -> dict[str, Any]:
        """Merge an export. Any identity conflict rejects the whole import."""
        if data.get("schema")!="lot04/registry/1" or not isinstance(data.get("objects"),dict) or not isinstance(data.get("locations"),list): raise ValueError("invalid registry export")
        if any(x.get("object_id") not in data["objects"] for x in data["locations"]): raise ValueError("export has a location without its object")
        conflicts=sorted(k for k,v in data["objects"].items() if k in self.data["objects"] and self.data["objects"][k].get("sha256")!=v.get("sha256"))
        if conflicts: raise ValueError(f"identity conflict, nothing imported: {conflicts}")
        added=[k for k in data["objects"] if k not in self.data["objects"]]
        for k in added: self.data["objects"][k]=copy.deepcopy(data["objects"][k])
        seen={(x["object_id"],x["machine"],os.path.normcase(x["path"])) for x in self.data["locations"]}
        for x in data["locations"]:
            if (x["object_id"],x["machine"],os.path.normcase(x["path"])) not in seen: self.data["locations"].append(copy.deepcopy(x))
        for x in data.get("relations",[]):
            if x not in self.data["relations"]: self.data["relations"].append(copy.deepcopy(x))
        for k,v in data.get("machines",{}).items(): self.data["machines"].setdefault(k,copy.deepcopy(v))
        self.log("import",added=len(added))
        return {"added_objects":added,"already_known":len(data["objects"])-len(added),"objects":len(self.data["objects"])}


def conservation(locs: list[dict[str, Any]]) -> str:
    states={x["state"] for x in locs}
    return next((s for s in ("PRESENT_VERIFIED","PRESENT_UNVERIFIED","REMOTE_DECLARED","UNAVAILABLE","UNKNOWN","MOVED","MISSING") if s in states),"UNKNOWN")


def load_json(path: str | Path) -> dict[str, Any]:
    value=json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value,dict): raise ValueError(f"expected JSON object: {path}")
    return value


def save_json(path: str | Path, value: Any) -> None:
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")


def lot03_engine() -> Any:
    """Import the qualified LOT03 engine in place, without writing bytecode beside it."""
    engine=Path(__file__).resolve().parents[2] / "LOT03_DISCIPLINE_GIT_INTER_IA_20261229" / "moteur" / "lot03_git.py"
    if not engine.is_file(): return None
    import importlib.util
    spec=importlib.util.spec_from_file_location("lot03_git",engine); mod=importlib.util.module_from_spec(spec)
    previous=sys.dont_write_bytecode; sys.dont_write_bytecode=True
    try: spec.loader.exec_module(mod)
    finally: sys.dont_write_bytecode=previous
    return mod


def git_status(repo: str, query_remote: bool = False) -> dict[str, Any]:
    mod=lot03_engine()
    if mod is None: return {"classification":"UNAVAILABLE","complete":False,"reason":"LOT03 engine not found at declared sibling path"}
    return mod.inventory(repo,query_remote=query_remote)


def sync_state(inv: dict[str, Any]) -> str:
    """Repository-level state. SYNCED needs a successful remote query, not a cached ref."""
    if not inv.get("complete"): return "UNKNOWN"
    if not inv["remotes"]: return "NO_REMOTE"
    if not inv["upstream"]: return "NO_UPSTREAM"
    if inv["upstream_ahead"]: return "NOT_PUSHED"
    remote=inv["remote_state"]; name=next((n for n in inv["remotes"] if inv["upstream"].startswith(n+"/")),None)
    if not remote["queried"] or remote["error"] or name is None: return "REMOTE_UNKNOWN"
    wanted="refs/heads/"+inv["upstream"][len(name)+1:]
    actual=next((sha for sha,ref in remote["refs"].get(name,[]) if ref==wanted),None)
    if actual is None: return "REMOTE_UNKNOWN"
    return "SYNCED" if actual==inv["head"] else "BEHIND"


def git_object_state(path: str | Path, inv: dict[str, Any]) -> dict[str, Any]:
    """Derive one file's Git state from a LOT03 inventory; nothing is staged."""
    out={"state":"UNKNOWN","sync":"UNKNOWN","repository":inv.get("root"),"branch":inv.get("branch"),"commit":None}
    if not inv.get("complete"): return {**out,"reason":inv.get("error") or inv.get("reason") or "repository inaccessible"}
    p=Path(path).resolve()
    try: rel=p.relative_to(inv["root"]).as_posix()
    except ValueError: return {**out,"repository":None,"branch":None,"reason":"outside repository"}
    def listed(key: str) -> bool: return any(same_path(x.rstrip("/"),rel) for x in inv[key])
    if not p.is_file(): return {**out,"reason":"file absent"}
    if listed("untracked") or listed("ignored_untracked"): return {**out,"state":"UNTRACKED","sync":"NOT_PUSHED","ignored":listed("ignored_untracked")}
    if listed("modified"): return {**out,"state":"MODIFIED","sync":"NOT_PUSHED"}
    if listed("staged"): return {**out,"state":"STAGED","sync":"NOT_PUSHED"}
    run=lot03_engine().run_git
    commit=run(inv["root"],"log","-1","--format=%H","--",rel,check=False).stdout.strip()
    if not commit: return {**out,"reason":"no commit contains this path"}
    out.update(state="COMMITTED",commit=commit); overall=sync_state(inv)
    if inv["upstream"] and run(inv["root"],"log","-1","--format=%H",f"{inv['upstream']}..HEAD","--",rel,check=False).stdout.strip(): out["sync"]="NOT_PUSHED"
    elif overall=="SYNCED": out["sync"]="SYNCED"
    else: out["sync"]="REMOTE_UNKNOWN"
    return out


def refresh_git(reg: Registry, ids: Any, inv: dict[str, Any]) -> None:
    for oid in ids:
        for loc in reg.locations(oid):
            if loc.get("observed_by")!=local_machine(): continue
            state=git_object_state(loc["path"],inv)
            if state["repository"] or not inv.get("complete"): reg.data["objects"][oid]["git"]=state; break


def sidecar(output: str) -> Path:
    p=Path(output); return p.with_name(p.stem+".lot03.json")


def reference(path: str | Path) -> dict[str, str]:
    p=Path(path).resolve(); return {"path":str(p),"sha256":sha256(p)}


def pre_run(reg: Registry, campaign: str, repository: str, paths: list[str], output: str) -> dict[str, Any]:
    mod=lot03_engine()
    if mod is None: raise RuntimeError("LOT03 engine unavailable: no Git baseline can be captured")
    registered=[]; absent=[]
    for raw in paths:
        p=Path(raw)
        if p.is_file(): registered.append(reg.register(p,repository=repository)["id"])
        else: absent.append(str(p.resolve()))
    lot03=mod.pre_run(repository,sidecar(output),campaign,ai_environment="script"); git=lot03["repository"]
    if registered: reg.verify(set(registered))
    refresh_git(reg,registered,git); reg.save()
    snap={"schema":"lot04/campaign-snapshot/1","phase":"PRE-RUN","campaign_id":campaign,"run_id":lot03["run_id"],"generated_at":now(),"registry":copy.deepcopy(reg.data),"git":git,"lot03_pre_run":reference(sidecar(output)),"selected_ids":sorted(set(registered)),"absent_paths":absent,"provenance":{"registry":str(reg.path.resolve()),"repository":str(Path(repository).resolve()),"paths":[str(Path(x).resolve()) for x in paths]}}
    save_json(output,snap); return snap


def post_run(reg: Registry, before_path: str, campaign: str, repository: str, output: str) -> dict[str, Any]:
    before=load_json(before_path)
    if before.get("phase")!="PRE-RUN" or before.get("campaign_id")!=campaign: raise ValueError("snapshot is not the PRE-RUN of this campaign")
    if not same_path(before["provenance"]["repository"],Path(repository).resolve()): raise ValueError("PRE-RUN was captured on another repository")
    if reference(before["lot03_pre_run"]["path"])["sha256"]!=before["lot03_pre_run"]["sha256"]: raise ValueError("LOT03 PRE-RUN evidence changed since capture")
    mod=lot03_engine(); lot03=mod.post_run(repository,before["lot03_pre_run"]["path"],sidecar(output)); git=lot03["final_inventory"]; pre_git=before["git"]
    root=Path(repository).resolve(); old=before["registry"]["objects"]
    def inside(raw: str) -> bool:
        try: Path(raw).relative_to(root); return True
        except ValueError: return False
    in_repo={x["object_id"] for x in reg.data["locations"] if x.get("observed_by")==local_machine() and inside(x["path"])}
    created={k for k,v in reg.data["objects"].items() if k not in old and (k in in_repo or v.get("project")==campaign)}
    scope=set(before["selected_ids"])|in_repo|created
    reg.verify(scope); comparison=reg.compare(before["registry"],scope)
    refresh_git(reg,sorted(scope&set(reg.data["objects"])),git); reg.save()
    # Campaign files Git can see but the registry does not know.
    seen=[x for k in ("untracked","modified","staged") for x in git.get(k,[])]
    if git.get("complete") and pre_git.get("head") and git.get("head")!=pre_git["head"]:
        seen+=[x for x in mod.run_git(root,"diff","--name-only","-z",pre_git["head"],git["head"]).stdout.split("\0") if x]
    known={os.path.normcase(x["path"]) for x in reg.data["locations"]}
    known|={os.path.normcase(str(Path(x).resolve())) for x in (reg.path,before_path,output,sidecar(output),before["lot03_pre_run"]["path"])}
    unknown=sorted({x for x in seen if (root/x).is_file() and os.path.normcase(str((root/x).resolve())) not in known})
    earlier={x for k in ("untracked","modified","staged") for x in pre_git.get(k,[])}
    result={"schema":"lot04/campaign-snapshot/1","phase":"POST-RUN","campaign_id":campaign,"run_id":before["run_id"],"generated_at":now(),"pre_run_reference":reference(before_path),"lot03_post_run":reference(sidecar(output)),"registry":copy.deepcopy(reg.data),"git":git,"git_state":git.get("classification","UNKNOWN"),"sync_state":sync_state(git),"comparison":comparison,"git_delta":{"pre_head":lot03["pre_head"],"post_head":lot03["post_head"],"changed":lot03["pre_head"]!=lot03["post_head"],**lot03["delta"]},"historical_ids":sorted(k for k in scope if k in old or reg.data["objects"].get(k,{}).get("historical")),"new_ids":sorted(k for k in created if not reg.data["objects"][k].get("historical")),"modified_ids":comparison["modified"],"retained_ids":comparison["retained"],"missing_ids":comparison["missing"],"moved_ids":comparison["moved"],"unverifiable_ids":comparison["unverifiable"],"absent_paths":before["absent_paths"],"unregistered_outputs":[x for x in unknown if x not in earlier],"preexisting_unregistered":[x for x in unknown if x in earlier]}
    save_json(output,result); return result


def zip_integrity(path: Path) -> tuple[str, str | None, list[str]]:
    try:
        with zipfile.ZipFile(path) as z:
            bad=z.testzip(); return ("CORRUPT" if bad else "INTEGRITY_OK"),bad,z.namelist()
    except (zipfile.BadZipFile,zlib.error,EOFError,OSError,NotImplementedError,ValueError) as e: return "CORRUPT",f"{type(e).__name__}: {e}",[]


def restore_check(archive: str, destination: str, output: str, expected: dict[str, str] | None = None) -> dict[str, Any]:
    """Really extract to an empty directory and re-read every restored file."""
    src=Path(archive).resolve(); dst=Path(destination).resolve()
    if not src.is_file(): raise FileNotFoundError(str(src))
    if dst.exists() and any(dst.iterdir()): raise FileExistsError(f"restore destination must be absent or empty: {dst}")
    state,bad,_=zip_integrity(src)
    if state!="INTEGRITY_OK": raise ValueError(f"archive integrity failed: {bad}")
    members=[]
    with zipfile.ZipFile(src) as z:
        infos=z.infolist()
        for info in infos:
            target=(dst/info.filename).resolve()
            if target != dst and dst not in target.parents: raise ValueError(f"unsafe archive member: {info.filename}")
        if len({os.path.normcase(x.filename) for x in infos})!=len(infos): raise ValueError("archive members collide on this filesystem")
        dst.mkdir(parents=True,exist_ok=True)
        for info in infos:
            target=(dst/info.filename).resolve()
            if info.is_dir(): target.mkdir(parents=True,exist_ok=True); continue
            target.parent.mkdir(parents=True,exist_ok=True)
            payload=z.read(info.filename); target.write_bytes(payload)
            wanted=hashlib.sha256(payload).hexdigest() if expected is None else expected.get(info.filename)
            actual=sha256(target)
            members.append({"path":info.filename,"expected_sha256":wanted,"restored_sha256":actual,"match":actual==wanted,"size_bytes":len(payload)})
    absent=sorted(set(expected or {})-{x["path"] for x in members})
    verified=bool(members) and all(x["match"] for x in members) and not absent
    result={"schema":"lot04/restore-check/1","archive":str(src),"archive_sha256":sha256(src),"archive_present":True,"archive_integrity":"INTEGRITY_VERIFIED","content_verified":verified,"content_basis":"declared_source_digests" if expected is not None else "archive_payload_only","restore_executed":True,"restore_destination":str(dst),"restoration_qualified":verified,"members":members,"absent_members":absent,"verified_at":now()}
    save_json(output,result); return result


def archive_check(path: str, evidence: str | None = None) -> dict[str, Any]:
    """Report the highest demonstrated level; integrity alone never qualifies a restoration."""
    p=Path(path).resolve(); fmt=p.suffix.lower().lstrip(".")
    value={"path":str(p),"present":p.is_file(),"format":fmt,"sha256":None,"size_bytes":None,"integrity":"UNKNOWN","bad_member":None,"members":None,"restoration_qualified":False,"restoration_reason":"no restoration evidence supplied","level":"DECLARED"}
    if not p.is_file(): value["restoration_reason"]="archive absent"; return value
    value.update(sha256=sha256(p),size_bytes=p.stat().st_size,level="PRESENT")
    if fmt=="zip": value["integrity"],value["bad_member"],value["members"]=zip_integrity(p)
    if value["integrity"]=="INTEGRITY_OK": value["level"]="INTEGRITY_VERIFIED"
    if evidence:
        proof=load_json(evidence); rows=proof.get("members") or []
        if proof.get("schema")!="lot04/restore-check/1" or proof.get("restore_executed") is not True: reason="evidence does not record an executed restoration"
        elif proof.get("archive_sha256")!=value["sha256"]: reason="evidence concerns different archive bytes"
        elif value["integrity"]!="INTEGRITY_OK": reason="archive integrity not verified"
        elif not rows or proof.get("absent_members") or any(not x.get("expected_sha256") or x["expected_sha256"]!=x.get("restored_sha256") for x in rows): reason="restored contents were not all verified"
        elif {x["path"] for x in rows}!={x for x in value["members"] if not x.endswith("/")}: reason="evidence does not cover every archive member"
        else: reason=None
        if reason is None: value.update(restoration_qualified=True,level="RESTORATION_QUALIFIED",restoration_reason="executed restoration matches these archive bytes")
        else: value["restoration_reason"]=reason
    return value


RECEIPT_REQUIRED={"campaign_id","generated_at","pre_run_reference","post_run_reference","new_objects","modified_objects","retained_objects","missing_objects","unregistered_outputs","git_state","sync_state","anomalies","conservation_state","next_action"}
RECEIPT_LISTS={"new_objects","modified_objects","retained_objects","missing_objects","unregistered_outputs","anomalies"}
GIT_BLOCKING={"UNKNOWN","UNAVAILABLE","inaccessible","conflict","operation_in_progress","remote_unknown"}


def make_receipt(data: dict[str, Any]) -> dict[str, Any]:
    """Compute the status; a caller-supplied status is never trusted."""
    missing=sorted(k for k in RECEIPT_REQUIRED if data.get(k) in (None,""))
    reasons=[f"missing field: {k}" for k in missing]
    reasons+=[f"field is not a list: {k}" for k in sorted(RECEIPT_LISTS-set(missing)) if not isinstance(data[k],list)]
    reasons+=[f"{k} is not empty" for k in ("missing_objects","unregistered_outputs","anomalies") if data.get(k)]
    if data.get("conservation_state")!="VERIFIED": reasons.append(f"conservation is {data.get('conservation_state')}")
    if data.get("git_state") in GIT_BLOCKING: reasons.append(f"git state is {data['git_state']}")
    if data.get("sync_state") in {"UNKNOWN","REMOTE_UNKNOWN"}: reasons.append(f"sync state is {data['sync_state']}")
    for k in ("pre_run_reference","post_run_reference"):
        ref=data.get(k)
        if not ref: continue
        if not isinstance(ref,dict) or not ref.get("path") or not ref.get("sha256"): reasons.append(f"{k} has no path and digest"); continue
        p=Path(ref["path"])
        if not p.is_file(): reasons.append(f"{k} is absent")
        elif sha256(p)!=ref["sha256"]: reasons.append(f"{k} digest mismatch")
    return {**data,"schema":"lot04/receipt/1","status":"INCOMPLETE" if reasons else "COMPLETED","missing_required_fields":missing,"incomplete_reasons":reasons}


def campaign_receipt_data(post_path: str, next_action: str) -> dict[str, Any]:
    """Derive the receipt from POST-RUN evidence instead of hand-written claims."""
    post=load_json(post_path)
    if post.get("phase")!="POST-RUN": raise ValueError("receipt requires a POST-RUN snapshot")
    c=post["comparison"]; objects=post["registry"]["objects"]
    listed=sorted(set(post["new_ids"])|set(c["modified"])|set(c["retained"]))
    return {"campaign_id":post["campaign_id"],"run_id":post["run_id"],"generated_at":now(),"pre_run_reference":post["pre_run_reference"],"post_run_reference":reference(post_path),"new_objects":post["new_ids"],"modified_objects":c["modified"],"retained_objects":c["retained"],"missing_objects":c["missing"],"unregistered_outputs":post["unregistered_outputs"],"git_state":post["git_state"],"sync_state":post["sync_state"],"anomalies":[f"mission path absent at PRE-RUN: {x}" for x in post["absent_paths"]]+[f"not verifiable: {x}" for x in c["unverifiable"]],"conservation_state":"VERIFIED" if c["conservation_complete"] else "INCOMPLETE","fingerprints":{k:objects[k].get("sha256") for k in listed},"next_action":next_action}


def write_receipt(data: dict[str, Any], json_path: str, markdown_path: str) -> dict[str, Any]:
    receipt=make_receipt(data); save_json(json_path,receipt)
    def ref(k: str) -> str:
        v=receipt.get(k); return f"`{v.get('path')}` (SHA-256 `{v.get('sha256')}`)" if isinstance(v,dict) else f"`{v or 'UNKNOWN'}`"
    def count(k: str) -> str: return str(len(receipt[k])) if isinstance(receipt.get(k),list) else "UNKNOWN"
    lines=[f"# Reçu patrimonial — {receipt.get('campaign_id','UNKNOWN')}","",f"État : **{receipt['status']}**","",f"Référence PRE-RUN : {ref('pre_run_reference')}","",f"Référence POST-RUN : {ref('post_run_reference')}","", "## Objets", "",f"- Nouveaux : {count('new_objects')}",f"- Modifiés : {count('modified_objects')}",f"- Conservés : {count('retained_objects')}",f"- Absents : {count('missing_objects')}",f"- Non enregistrés : {count('unregistered_outputs')}","", "## Git et conservation", "",f"- Git : `{receipt.get('git_state','UNKNOWN')}`",f"- Synchronisation : `{receipt.get('sync_state','UNKNOWN')}`",f"- Conservation : `{receipt.get('conservation_state','UNKNOWN')}`",f"- Anomalies : {json.dumps(receipt.get('anomalies',[]),ensure_ascii=False)}",f"- Motifs d'incomplétude : {json.dumps(receipt['incomplete_reasons'],ensure_ascii=False)}",f"- Prochaine action : {receipt.get('next_action','UNKNOWN')}"]
    Path(markdown_path).parent.mkdir(parents=True,exist_ok=True); Path(markdown_path).write_text("\n".join(lines)+"\n",encoding="utf-8")
    return receipt


def emit(value: Any, human: bool) -> None:
    if human: print(json.dumps(value,ensure_ascii=False,indent=2))
    else: print(json.dumps(value,ensure_ascii=False,sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    default=Path(__file__).resolve().parents[1]/"patrimoine.json"
    ap=argparse.ArgumentParser(description="LOT04 local patrimonial registry; no automatic deletion or Git staging")
    ap.add_argument("--registry",default=str(default)); ap.add_argument("--human",action="store_true"); ap.add_argument("--dry-run",action="store_true",help="simulate: the registry and output files are not written")
    sub=ap.add_subparsers(dest="cmd",required=True)
    r=sub.add_parser("register"); r.add_argument("path"); r.add_argument("--category"); r.add_argument("--project"); r.add_argument("--provenance"); r.add_argument("--machine"); r.add_argument("--repository"); r.add_argument("--branch"); r.add_argument("--commit"); r.add_argument("--version"); r.add_argument("--id"); r.add_argument("--historical",action="store_true"); r.add_argument("--no-hash",action="store_true"); r.add_argument("--incremental",action="store_true",help="reuse a verified digest when size and mtime are unchanged")
    s=sub.add_parser("search");
    for k in ("id","name","project","category","machine","repository","branch","commit","sha256","version","relation","qualification","date","conservation","path"): s.add_argument("--"+k)
    sub.add_parser("duplicates"); sub.add_parser("verify"); sub.add_parser("export")
    snap=sub.add_parser("snapshot"); snap.add_argument("--output")
    rel=sub.add_parser("relation"); rel.add_argument("source"); rel.add_argument("target"); rel.add_argument("type",choices=sorted(RELATION_TYPES)); rel.add_argument("--status",choices=sorted(RELATION_STATES),default="DECLARED"); rel.add_argument("--provenance")
    rels=sub.add_parser("relations"); rels.add_argument("--id"); rels.add_argument("--type",choices=sorted(RELATION_TYPES)); rels.add_argument("--status",choices=sorted(RELATION_STATES))
    dec=sub.add_parser("declare-location"); dec.add_argument("id"); dec.add_argument("machine"); dec.add_argument("path"); dec.add_argument("--state",choices=sorted(DECLARABLE_STATES),default="REMOTE_DECLARED"); dec.add_argument("--location-type",choices=sorted(LOCATION_TYPES),default="unknown")
    imp=sub.add_parser("import"); imp.add_argument("export")
    g=sub.add_parser("git-status"); g.add_argument("repository"); g.add_argument("--path",help="report one file's state"); g.add_argument("--remote",action="store_true",help="query remotes; required to report SYNCED")
    a=sub.add_parser("archive-check"); a.add_argument("path"); a.add_argument("--manifest",action="store_true",help="list members"); a.add_argument("--restore-evidence",help="restore-check JSON output")
    inv=sub.add_parser("inventory"); inv.add_argument("path"); inv.add_argument("--recursive",action="store_true")
    c=sub.add_parser("classify"); c.add_argument("path"); c.add_argument("--category")
    loc=sub.add_parser("locate"); loc.add_argument("query")
    ver=sub.add_parser("versions"); ver.add_argument("id")
    cmp=sub.add_parser("compare"); cmp.add_argument("before"); cmp.add_argument("--after",help="second snapshot; default is the live registry, re-verified")
    pre=sub.add_parser("pre-run"); pre.add_argument("campaign"); pre.add_argument("repository"); pre.add_argument("--path",action="append",default=[]); pre.add_argument("--output",required=True)
    post=sub.add_parser("post-run"); post.add_argument("campaign"); post.add_argument("repository"); post.add_argument("--pre",required=True); post.add_argument("--output",required=True)
    restore=sub.add_parser("restore-check"); restore.add_argument("archive"); restore.add_argument("destination"); restore.add_argument("--output",required=True); restore.add_argument("--expected",help="JSON object: member path to source SHA-256")
    rec=sub.add_parser("receipt"); source=rec.add_mutually_exclusive_group(required=True); source.add_argument("--post",help="POST-RUN snapshot to derive the receipt from"); source.add_argument("--input",help="explicit receipt fields"); rec.add_argument("--next-action"); rec.add_argument("--json",required=True); rec.add_argument("--markdown",required=True)
    resume=sub.add_parser("resume"); resume.add_argument("checkpoint")
    args=ap.parse_args(argv); code=0
    try:
        reg=Registry(args.registry,dry_run=args.dry_run)
        if args.dry_run and args.cmd in ("pre-run","post-run","restore-check","receipt"):
            targets=[getattr(args,k) for k in ("output","destination","json","markdown") if getattr(args,k,None)]
            value={"dry_run":True,"command":args.cmd,"would_write":[str(Path(x).resolve()) for x in targets]}
        elif args.cmd=="register": value=reg.register(args.path,category=args.category,project=args.project,provenance=args.provenance,machine=args.machine,repository=args.repository,branch=args.branch,commit=args.commit,version=args.version,object_id=args.id,historical=args.historical,hash_content=not args.no_hash,incremental=args.incremental); reg.save()
        elif args.cmd=="search": value=reg.search(**{k:v for k,v in vars(args).items() if k in {"id","name","project","category","machine","repository","branch","commit","sha256","version","relation","qualification","date","conservation","path"} and v})
        elif args.cmd=="duplicates": value=reg.duplicates()
        elif args.cmd=="verify": value=reg.verify(); reg.save(); code=0 if value["complete"] else 1
        elif args.cmd=="export": value=reg.data
        elif args.cmd=="import": value=reg.import_data(load_json(args.export)); reg.save()
        elif args.cmd=="snapshot":
            value={"schema":"lot04/registry-snapshot/1","generated_at":now(),"registry":reg.data}
            if args.output and not args.dry_run: save_json(args.output,value)
        elif args.cmd=="relation": value=reg.relation(args.source,args.target,args.type,args.status,args.provenance); reg.save()
        elif args.cmd=="relations": value=reg.relations(args.id,args.type,args.status)
        elif args.cmd=="declare-location": value=reg.declare_location(args.id,args.machine,args.path,args.state,args.location_type); reg.save()
        elif args.cmd=="git-status":
            value=git_status(args.repository,args.remote); code=0 if value.get("complete") else 1
            if args.path: value=git_object_state(args.path,value)
        elif args.cmd=="archive-check":
            value=archive_check(args.path,args.restore_evidence)
            if not args.manifest: value["members"]=None if value["members"] is None else len(value["members"])
            code=0 if value["present"] and value["integrity"]!="CORRUPT" and (value["restoration_qualified"] or not args.restore_evidence) else 1
        elif args.cmd=="inventory":
            base=Path(args.path)
            if not base.exists(): raise FileNotFoundError(str(base))
            candidates=[base] if base.is_file() else base.rglob("*") if args.recursive else base.iterdir()
            own={os.path.normcase(str(reg.path.resolve())),os.path.normcase(str(reg.path.resolve())+".tmp")}
            rows=[reg.register(p,incremental=True) for p in sorted(candidates) if p.is_file() and ".git" not in p.parts and os.path.normcase(str(p.resolve())) not in own]
            reg.save(); value={"path":str(base.resolve()),"count":len(rows),"objects":rows,"scope":"explicit path only"}
        elif args.cmd=="classify":
            category,basis=classify(args.path,{"category":args.category}); value={"path":str(Path(args.path).resolve()),"category":category,"basis":basis}
        elif args.cmd=="locate": value=reg.locate(args.query); code=0 if value else 1
        elif args.cmd=="versions": value=reg.versions(args.id)
        elif args.cmd=="compare":
            before=load_json(args.before); before=before.get("registry",before)
            if args.after: after=load_json(args.after); reg.data=after.get("registry",after)
            else: reg.verify()
            value=reg.compare(before); code=0 if value["conservation_complete"] else 1
        elif args.cmd=="pre-run": value=pre_run(reg,args.campaign,args.repository,args.path,args.output); code=0 if value["git"].get("complete") and not value["absent_paths"] else 1
        elif args.cmd=="post-run": value=post_run(reg,args.pre,args.campaign,args.repository,args.output); code=0 if value["comparison"]["conservation_complete"] and not value["unregistered_outputs"] else 1
        elif args.cmd=="restore-check": value=restore_check(args.archive,args.destination,args.output,load_json(args.expected) if args.expected else None); code=0 if value["restoration_qualified"] else 1
        elif args.cmd=="receipt":
            data=campaign_receipt_data(args.post,args.next_action) if args.post else {**load_json(args.input),**({"next_action":args.next_action} if args.next_action else {})}
            value=write_receipt(data,args.json,args.markdown); code=0 if value["status"]=="COMPLETED" else 1
        elif args.cmd=="resume":
            p=Path(args.checkpoint); text=p.read_text(encoding="utf-8-sig") if p.is_file() else None
            value={"checkpoint":str(p.resolve()),"present":p.is_file(),"sha256":sha256(p) if p.is_file() else None,"status_tokens":sorted(set(re.findall(r"LOT\d+_[A-Z_]+(?:READY|REVIEW)[A-Z_]*",text or ""))),"contents":text}; code=0 if text else 1
        emit(value,args.human); return code
    except Exception as e:
        print(json.dumps({"error":type(e).__name__,"message":str(e)},ensure_ascii=False),file=sys.stderr); return 2

if __name__=="__main__": raise SystemExit(main())
