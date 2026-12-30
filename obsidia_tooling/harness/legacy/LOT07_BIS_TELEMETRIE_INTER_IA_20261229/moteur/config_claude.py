"""Sauvegarde, ajout ciblé de la clé statusLine et restauration contrôlée d'un fichier de réglages Claude Code."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USER_SETTINGS = Path.home() / ".claude" / "settings.json"


class Refused(Exception):
    pass


def sha(b: bytes) -> str: return hashlib.sha256(b).hexdigest()


def parse(b: bytes) -> dict:
    d = json.loads(b.decode("utf-8-sig"))
    if not isinstance(d, dict): raise Refused("réglages : objet JSON attendu")
    return d


def command() -> str:
    """Chemins à barres obliques entre guillemets : Git Bash interprète les barres inverses."""
    return f'"{Path(sys.executable).as_posix()}" -B "{(ROOT / "moteur" / "statusline.py").as_posix()}"'


def replace(path: Path, new: bytes, expected: str):
    """Remplacement atomique, refusé si le fichier a changé depuis sa lecture."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f: f.write(new)
        if sha(path.read_bytes()) != expected: raise Refused("modification concurrente des réglages : rien n'est écrit")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def backup(path: Path, folder: Path) -> dict:
    raw = path.read_bytes(); data = parse(raw); digest = sha(raw); folder.mkdir(parents=True, exist_ok=True)
    copy = folder / f"{path.name}.{digest[:12]}.sauvegarde"
    if not copy.exists(): copy.write_bytes(raw)
    if sha(copy.read_bytes()) != digest: raise Refused("sauvegarde différente de l'original")
    return {"source": str(path), "copie": str(copy), "sha256": digest, "octets": len(raw), "json_valide": True, "cles": list(data), "statusline_presente": "statusLine" in data, "le": dt.datetime.now(dt.timezone.utc).isoformat()}


def manifest(folder: Path) -> Path: return folder / "installation.json"


def install(path: Path, folder: Path, cmd: str | None = None) -> dict:
    saved = backup(path, folder); raw = path.read_bytes(); data = parse(raw)
    if sha(raw) != saved["sha256"]: raise Refused("modification concurrente des réglages : rien n'est écrit")
    if "statusLine" in data: raise Refused("une statusline existe déjà : l'intégrer à la main, rien n'est remplacé")
    value = {"type": "command", "command": cmd or command()}
    text = raw.decode("utf-8"); start = text.index("{") + 1
    nl = "\r\n" if "\r\n" in text else "\n"
    m = re.search(r'\n([ \t]+)"', text); indent = m.group(1) if m else "  "
    block = f'{nl}{indent}"statusLine": {json.dumps(value, ensure_ascii=False)}' + ("," if data else "")
    new = (text[:start] + block + text[start:]).encode("utf-8")
    if parse(new) != {**data, "statusLine": value}: raise Refused("l'insertion changerait autre chose que statusLine")
    replace(path, new, saved["sha256"])
    info = {**saved, "insertion": block, "valeur": value, "sha256_apres": sha(new), "autres_cles_inchangees": True}
    manifest(folder).write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return info


def check(path: Path, folder: Path) -> dict:
    """Constate la divergence entre le fichier actuel et l'installation."""
    info = json.loads(manifest(folder).read_text(encoding="utf-8")); raw = path.read_bytes(); data = parse(raw)
    ours = data.get("statusLine") == info["valeur"]
    state = "INSTALLEE" if sha(raw) == info["sha256_apres"] else "MODIFIEE_DEPUIS" if ours else "STATUSLINE_REMPLACEE" if "statusLine" in data else "ABSENTE"
    return {"etat": state, "statusline_est_la_notre": ours, "sha256_actuel": sha(raw)}


def restore(path: Path, folder: Path) -> dict:
    """Retire seulement notre clé. Les changements ultérieurs sont conservés ; la copie n'écrase jamais le fichier."""
    info = json.loads(manifest(folder).read_text(encoding="utf-8")); raw = path.read_bytes(); current = parse(raw); now = check(path, folder)
    if not now["statusline_est_la_notre"]: raise Refused(f"restauration refusée ({now['etat']}) : la statusline n'est plus celle installée")
    text = raw.decode("utf-8")
    want = {k: v for k, v in current.items() if k != "statusLine"}
    new = text.replace(info["insertion"], "", 1).encode("utf-8") if info["insertion"] in text else None
    if new is None or parse(new) != want:
        new = (json.dumps(want, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    replace(path, new, sha(raw))
    return {"restaure": True, "identique_a_l_original": sha(new) == info["sha256"], "changements_ulterieurs_conserves": sha(raw) != info["sha256_apres"]}
