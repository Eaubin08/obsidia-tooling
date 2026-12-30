#!/usr/bin/env python3
"""Outil du référentiel inter-IA. Bibliothèque standard, aucun réseau.

  generer --racine DOSSIER [--sortie DOSSIER]   produit les adaptateurs (n'écrit jamais dans une configuration active)
  verifier FICHIER                              CONFORME | EN_RETARD | MODIFIE | ABSENT
  valider CONTRAT.json DOCUMENT.json            contrôle un document contre un contrat
  rendre REPRISE.json                           version Markdown d'une passation
  etat DEPOT                                    état Git en JSON, sans écrire dans le dépôt
  comparer PRE.json POST.json                   écarts entre deux états
  manifeste                                     recalcule 12_MANIFEST_SHA256.json
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SOURCE = BASE / "01_REFERENTIEL_CANONIQUE.md"
VERSION_ADAPTATEUR = "1"
CIBLES = {  # environnement -> fichier produit
    "claude-code": "claude/referentiel-ia.md",
    "claude-code-variante-b": "claude/CLAUDE.md",
    "codex": "codex/AGENTS.md",
    "agy": "agy/AGENTS.md",
}
BLOC = re.compile(r"<!-- REF-IA:DEBUT (?P<meta>[^\n]*) -->\n(?P<corps>.*?)\n<!-- REF-IA:FIN -->", re.S)


def sha(texte: str) -> str:
    return hashlib.sha256(texte.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def lire(chemin) -> str:
    return Path(chemin).read_text(encoding="utf-8-sig")


def ecrire(chemin: Path, texte: str) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8", newline="\n")


def socle() -> tuple[str, str]:
    texte = lire(SOURCE)
    version = re.search(r"^Version : (\d+\.\d+\.\d+)", texte, re.M).group(1)
    corps = texte.split("<!-- SOCLE:DEBUT -->\n", 1)[1].split("\n<!-- SOCLE:FIN -->", 1)[0]
    return version, corps


def generer(racine: str, sortie: Path) -> None:
    version, corps = socle()
    final = corps.replace("{{REF}}", racine.replace("\\", "/").rstrip("/"))
    for env, fichier in CIBLES.items():
        meta = (f"version={version} adaptateur={VERSION_ADAPTATEUR} env={env} machine={platform.node()} "
                f"date={dt.date.today()} socle={sha(corps)} corps={sha(final)}")
        ecrire(sortie / fichier, f"<!-- REF-IA:DEBUT {meta} -->\n{final}\n<!-- REF-IA:FIN -->\n")
        print(f"{env}: {sortie / fichier}")


def verifier(fichier) -> str:
    if not Path(fichier).is_file():
        return "ABSENT"
    m = BLOC.search(lire(fichier).replace("\r\n", "\n"))
    if not m:
        return "ABSENT"
    meta = dict(x.split("=", 1) for x in m["meta"].split() if "=" in x)
    if sha(m["corps"]) != meta.get("corps"):
        return "MODIFIE"
    return "CONFORME" if meta.get("socle") == sha(socle()[1]) else "EN_RETARD"


TYPES = {"string": str, "array": list, "object": dict, "boolean": bool, "integer": int, "number": (int, float), "null": type(None)}


def erreurs(s: dict, v, ou: str = "$") -> list[str]:
    """Sous-ensemble de JSON Schema utilisé par les contrats de ce dossier."""
    types = s.get("type")
    if types:
        types = types if isinstance(types, list) else [types]
        if not any(isinstance(v, TYPES[t]) and not (t in ("integer", "number") and isinstance(v, bool)) for t in types):
            return [f"{ou} : type attendu {'/'.join(types)}"]
    r = []
    if "enum" in s and v not in s["enum"]:
        r.append(f"{ou} : valeur non admise {v!r}")
    if isinstance(v, str):
        if len(v) < s.get("minLength", 0):
            r.append(f"{ou} : vide")
        if "pattern" in s and not re.search(s["pattern"], v):
            r.append(f"{ou} : forme invalide")
    if isinstance(v, list):
        if len(v) < s.get("minItems", 0):
            r.append(f"{ou} : liste trop courte")
        for i, x in enumerate(v):
            r += erreurs(s.get("items", {}), x, f"{ou}[{i}]")
    if isinstance(v, dict):
        props = s.get("properties", {})
        r += [f"{ou}.{k} : champ manquant" for k in s.get("required", []) if k not in v]
        if s.get("additionalProperties") is False:
            r += [f"{ou}.{k} : champ inconnu" for k in v if k not in props]
        for k, x in v.items():
            if k in props:
                r += erreurs(props[k], x, f"{ou}.{k}")
    for regle in s.get("allOf", []):
        if not erreurs(regle["if"], v, ou):
            r += erreurs(regle["then"], v, ou)
    return r


def rendre(d: dict) -> str:
    def liste(x) -> str:
        if not x:
            return "- (rien)\n"
        return "".join("- " + (" ; ".join(f"{k} : {w}" for k, w in e.items() if w not in (None, "")) if isinstance(e, dict) else str(e)) + "\n" for e in x)
    g = d["etat_actuel"]
    t = (f"# Passation : {d['chantier_id']}\n\n**Mission :** {d['mission']}\n\n**Objectif :** {d['objectif']}\n\n"
         f"**État :** {d['statut']} ({d['ecrit_le']}, {d['auteur']['environnement']}, {d['auteur'].get('modele') or 'modèle inconnu'})\n\n"
         f"**Dépôt :** `{g['depot']}`, branche `{g['branche']}`, HEAD `{g['head']}`\n\n**Prochaine action autorisée :** {d['prochaine_action']}\n")
    for titre, cle in (("Décisions validées", "decisions_validees"), ("Terminé", "taches_terminees"), ("Restant", "taches_restantes"),
                       ("Blocages", "blocages"), ("Dépendances", "dependances"), ("Fichiers modifiés", "fichiers_modifies"),
                       ("Nouveaux fichiers", "nouveaux_fichiers"), ("À lire", "fichiers_lus_pertinents"), ("Tests", "tests"),
                       ("Preuves", "preuves"), ("Rapports", "rapports"), ("Commits", "commits"), ("Tags", "tags")):
        t += f"\n## {titre}\n{liste(d.get(cle))}"
    return t


def etat(depot: str) -> dict:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")

    def git(*a) -> str:
        p = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.quotepath=false", "-C", depot, *a],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        return p.stdout.rstrip("\n") if p.returncode == 0 else ""

    if not git("rev-parse", "--git-dir"):
        raise SystemExit(f"pas un dépôt Git : {depot}")
    lignes = [x for x in git("status", "--porcelain", "-uall").split("\n") if x]
    remotes = {r: re.sub(r"//[^/@]*@", "//", git("remote", "get-url", r)) for r in git("remote").split()}
    compte = lambda s: len([x for x in s.split("\n") if x])
    return {
        "depot": str(Path(depot).resolve()), "releve_le": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "remotes": remotes, "branche": git("branch", "--show-current") or "(HEAD détaché)", "head": git("rev-parse", "HEAD"),
        "modifies": sorted(x[3:] for x in lignes if not x.startswith("??")), "non_suivis": sorted(x[3:] for x in lignes if x.startswith("??")),
        "stashs": compte(git("stash", "list")), "worktrees": sum(x.startswith("worktree ") for x in git("worktree", "list", "--porcelain").split("\n")),
        "tags": sorted(git("tag").split()),
        "commits_hors_references_distantes": compte(git("rev-list", "--branches", "--not", "--remotes")) if git("for-each-ref", "refs/remotes") else None,
        "avertissement": "Les références distantes locales ne prouvent pas l'état du serveur : utiliser git ls-remote.",
    }


def comparer(a: dict, b: dict) -> dict:
    neuf = lambda k: sorted(set(b[k]) - set(a[k]))
    return {"head_change": a["head"] != b["head"], "branche_changee": a["branche"] != b["branche"], "nouveaux_modifies": neuf("modifies"),
            "nouveaux_non_suivis": neuf("non_suivis"), "nouveaux_tags": neuf("tags"), "stashs_ajoutes": b["stashs"] - a["stashs"],
            "worktrees_ajoutes": b["worktrees"] - a["worktrees"], "deja_modifies_avant": a["modifies"], "deja_non_suivis_avant": a["non_suivis"]}


def manifeste() -> None:
    sortie = BASE / "12_MANIFEST_SHA256.json"
    f = [p for p in sorted(BASE.rglob("*")) if p.is_file() and p != sortie and "__pycache__" not in p.parts and "essais" not in p.parts]
    ecrire(sortie, json.dumps({"version_referentiel": socle()[0], "genere_le": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
           "algorithme": "SHA-256", "exclusions": ["12_MANIFEST_SHA256.json (lui-même)", "qualification/essais (fichiers témoins)"],
           "fichiers": [{"chemin": p.relative_to(BASE).as_posix(), "octets": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in f]},
           ensure_ascii=False, indent=2) + "\n")
    print(f"{len(f)} fichiers")


def main(a: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    opt = lambda n, d=None: a[a.index(n) + 1] if n in a else d
    aff = lambda x: print(json.dumps(x, ensure_ascii=False, indent=2))
    if a[:1] == ["generer"] and opt("--racine"):
        generer(opt("--racine"), Path(opt("--sortie", BASE / "adaptateurs")))
    elif a[:1] == ["verifier"] and len(a) == 2:
        r = verifier(a[1]); print(r); return 0 if r == "CONFORME" else 1
    elif a[:1] == ["valider"] and len(a) == 3:
        r = erreurs(json.loads(lire(a[1])), json.loads(lire(a[2]))); print("\n".join(r) or "VALIDE"); return 1 if r else 0
    elif a[:1] == ["rendre"] and len(a) == 2:
        print(rendre(json.loads(lire(a[1]))))
    elif a[:1] == ["etat"] and len(a) == 2:
        aff(etat(a[1]))
    elif a[:1] == ["comparer"] and len(a) == 3:
        aff(comparer(json.loads(lire(a[1])), json.loads(lire(a[2]))))
    elif a == ["manifeste"]:
        manifeste()
    else:
        print(__doc__); return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
