#!/usr/bin/env python3
"""Télémétrie native en lecture seule pour Claude Code, Codex et AGY, au format des contrats du LOT 07.

Ne lance aucun modèle. Ne lit que des champs nommés. La réserve est évaluée par le moteur LOT 07.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOT07 = ROOT.parent / "LOT07_ROUTAGE_MODELES_INTER_IA_20261229" / "moteur" / "lot07_routage.py"
from . import config_claude, statusline

PROVENANCE = ("NATIVE_VERIFIED", "NATIVE_OBSERVED", "DECLARED", "ESTIMATED", "STALE", "UNKNOWN")
TO_LOT07 = {"NATIVE_VERIFIED": "VERIFIED", "NATIVE_OBSERVED": "VERIFIED", "DECLARED": "DECLARED", "ESTIMATED": "ESTIMATED", "UNKNOWN": "UNKNOWN"}
FORBIDDEN_KEYS = {"cwd", "transcript_path", "prompt", "content", "message", "base_instructions", "session_name", "email", "access_token", "api_key", "refresh_token", "creator_account_id", "creator_user_id"}
SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_\-]{30,}|ya29\.[0-9A-Za-z_\-]{20,}|eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}|[\w.+-]+@[\w-]+\.[a-z]{2,})")
TAIL = 4 * 1024 * 1024


def lot07():
    if "lot07_engine" not in sys.modules:
        spec = importlib.util.spec_from_file_location("lot07_engine", LOT07); m = importlib.util.module_from_spec(spec); sys.modules["lot07_engine"] = m; spec.loader.exec_module(m)
    return sys.modules["lot07_engine"]


def now() -> dt.datetime: return dt.datetime.now(dt.timezone.utc)
def when(t: str) -> dt.datetime: return dt.datetime.fromisoformat(t.replace("Z", "+00:00"))
def iso(epoch: float) -> str: return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).isoformat()
def config() -> dict: return json.loads((ROOT / "moteur" / "telemetrie.json").read_text(encoding="utf-8"))


def observation(provider: str, kind: str, provenance: str, source: str, measured_at: str | None, confidence: str, **body: Any) -> dict[str, Any]:
    if provenance not in PROVENANCE: raise ValueError(f"provenance inconnue : {provenance}")
    return {"provider": provider, "environment": provider, "kind": kind, "provenance": provenance, "source": source, "measured_at": measured_at, "confidence": confidence, "session": body.pop("session", None), **body}


def freshness(o: dict[str, Any], limits: dict[str, int], at: dt.datetime | None = None) -> dict[str, Any]:
    """Une mesure ancienne ou dont la recharge est passée cesse d'être actuelle ; son origine est conservée."""
    at = at or now()
    if o["provenance"] == "UNKNOWN" or not o["measured_at"]: return {**o, "freshness": "UNKNOWN", "age_seconds": None}
    key = f"quota_{o['window']}" if o["kind"] == "quota" else o["kind"]
    age = (at - when(o["measured_at"])).total_seconds()
    reset = bool(o.get("reset_at")) and at >= when(o["reset_at"]) > when(o["measured_at"])
    if age <= limits.get(key, 900) and not reset: return {**o, "freshness": "FRESH", "age_seconds": int(age)}
    out = {**o, "provenance": "STALE", "original_provenance": o.get("original_provenance", o["provenance"]), "freshness": "STALE", "age_seconds": int(age)}
    if reset: out["note"] = "recharge annoncée, non confirmée"
    return out


def log_time(line: str, fallback: float) -> str:
    """Préfixe `IMMJJ HH:MM:SS` en heure locale ; l'année vient du fichier."""
    m = re.match(r"^[IWEF](\d\d)(\d\d) (\d\d):(\d\d):(\d\d)", line)
    if not m: return iso(fallback)
    month, day, h, mi, s = map(int, m.groups())
    try: return dt.datetime(dt.datetime.fromtimestamp(fallback).year, month, day, h, mi, s).astimezone(dt.timezone.utc).isoformat()
    except ValueError: return iso(fallback)


def tail_lines(path: Path) -> list[str]:
    with path.open("rb") as f:
        f.seek(0, 2); size = f.tell(); f.seek(max(0, size - TAIL)); data = f.read()
    return data.decode("utf-8", errors="replace").splitlines()


def newest(folder: Path, pattern: str, count: int) -> list[Path]:
    return sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)[:count]


def run(args: list[str]) -> str | None:
    exe = shutil.which(args[0])
    if not exe: return None
    try: r = subprocess.run([exe, *args[1:]], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired): return None
    return r.stdout if r.returncode == 0 else None


# --- Claude Code ------------------------------------------------------------------------

def transcript_models(home: Path, session: str) -> dict[str, str] | None:
    """Modèle porté par la dernière réponse de l'API : seuls les champs message.model et timestamp sont lus."""
    if not re.fullmatch(r"[\w\-]{8,64}", session or ""): return None
    for path in home.glob(f"projects/*/{session}.jsonl"):
        for raw in reversed(tail_lines(path)):
            if '"model"' not in raw or '"assistant"' not in raw: continue
            try: o = json.loads(raw)
            except ValueError: continue
            model = (o.get("message") or {}).get("model") if o.get("type") == "assistant" else None
            if model and model.startswith("claude-"): return {"model": model, "at": o.get("timestamp")}
    return None


def claude(runtime: Path, home: Path) -> list[dict[str, Any]]:
    """Une capture n'est native que si sa session a un transcript : une entrée d'essai reste DECLARED."""
    captures = []
    for path in sorted((runtime / "claude").glob("*.json")):
        try: c = json.loads(path.read_text(encoding="utf-8"))
        except ValueError: continue
        c["native"] = bool(re.fullmatch(r"[\w\-]{8,64}", c.get("session_id") or "")) and any(home.glob(f"projects/*/{c['session_id']}.jsonl"))
        captures.append(c)
    out = []
    for c in captures:
        kind, sid = ("NATIVE_VERIFIED" if c["native"] else "DECLARED"), c.get("session_id")
        reply = transcript_models(home, sid) if c["native"] else None
        out.append(observation("claude-code", "model", kind, "statusline", c["measured_at"], "session" if c["native"] else "essai", session=sid, session_model=c["model"]["id"], observed_model=reply["model"] if reply else None, observed_at=reply["at"] if reply else None, effort=c["effort"] or "UNKNOWN"))
        ctx = c["context"]
        out.append(observation("claude-code", "context", kind, "statusline", c["measured_at"], "session", session=sid, unit="tokens", used_percentage=ctx["used_percentage"], window_size=ctx["context_window_size"], input_tokens_last_call=ctx["total_input_tokens"], output_tokens_last_call=ctx["total_output_tokens"], current_usage=ctx["current_usage"], cost_api_estimate_usd=c["cost_api_estimate_usd"], duration_ms=c["duration_ms"]))
    for key, window in (("five_hour", "rolling_5h"), ("seven_day", "weekly")):
        rows = [(c, c["rate_limits"][key]) for c in captures if key in c.get("rate_limits", {}) and c["native"]] or [(c, c["rate_limits"][key]) for c in captures if key in c.get("rate_limits", {})]
        if not rows:
            out.append(observation("claude-code", "quota", "UNKNOWN", "statusline", None, "aucune", window=window, group="claude-code", remaining_pct=None, used_percentage=None, reset_at=None, unit="percent")); continue
        # Le quota est celui du compte : dans la fenêtre la plus récente, la consommation ne peut que croître.
        latest = max(w["resets_at"] or 0 for _, w in rows); same = [(c, w) for c, w in rows if (w["resets_at"] or 0) == latest]
        used = max(w["used_percentage"] for _, w in same); holders = [c for c, w in same if w["used_percentage"] == used]; best = max(holders, key=lambda c: when(c["measured_at"]))
        out.append(observation("claude-code", "quota", "NATIVE_VERIFIED" if best["native"] else "DECLARED", "statusline", best["measured_at"], "compte", session=best.get("session_id"), window=window, group="claude-code", used_percentage=used, remaining_pct=round(100 - used, 1), reset_at=iso(latest) if latest else None, unit="percent", sessions_concordantes=len(holders), sessions_en_retard=len(same) - len(holders)))
    return out


# --- Codex ------------------------------------------------------------------------------

def codex(home: Path, files: int = 6) -> list[dict[str, Any]]:
    """Champs lus : turn_context.model/effort et token_count.rate_limits. Aucune autre ligne n'est interprétée."""
    quota, models = None, []
    for path in newest(home / "sessions", "**/rollout-*.jsonl", files):
        turn = None
        for raw in tail_lines(path):
            if '"turn_context"' not in raw and '"rate_limits"' not in raw: continue
            try: o = json.loads(raw)
            except ValueError: continue
            p = o.get("payload") or {}
            if o.get("type") == "turn_context" and p.get("model"): turn = (o.get("timestamp"), p["model"], p.get("effort"))
            elif p.get("rate_limits") and o.get("timestamp") and (not quota or when(o["timestamp"]) > when(quota[0])): quota = (o["timestamp"], p["rate_limits"])
        if turn: models.append((path, turn))
    out = []
    for path, (at, model, effort) in models[:3]:
        out.append(observation("codex", "model", "NATIVE_OBSERVED", "journal de session : turn_context", at, "configuré pour le tour, non confirmé par le serveur", session=path.stem[-36:], session_model=model, observed_model=None, effort=effort or "UNKNOWN"))
    for key in ("primary", "secondary"):
        w = (quota[1].get(key) if quota else None) or {}
        minutes, used = w.get("window_minutes"), w.get("used_percent")
        window = {300: "rolling_5h", 10080: "weekly"}.get(minutes, "rolling_5h" if key == "primary" else "weekly")
        known = used is not None
        out.append(observation("codex", "quota", "NATIVE_OBSERVED" if known else "UNKNOWN", "journal de session : rate_limits", quota[0] if known else None, "journal" if known else "aucune", window=window, group="codex", window_minutes=minutes, used_percentage=used, remaining_pct=round(100 - used, 1) if known else None, reset_at=iso(w["resets_at"]) if known and w.get("resets_at") else None, unit="percent"))
    return out


# --- AGY --------------------------------------------------------------------------------

def agy(home: Path, usage_text: str | None, listing_text: str | None, logs: int = 15) -> list[dict[str, Any]]:
    at = now().isoformat(); out = []
    groups = []
    try: groups = json.loads(usage_text[usage_text.index("{"):usage_text.rindex("}") + 1])["command"]["data"]["groups"]
    except (ValueError, KeyError, TypeError, AttributeError): pass
    for g in groups:
        group = "gemini" if "Gemini" in g["name"] else "claude-gpt"
        for b in g["buckets"]:
            f = b.get("remaining_fraction")
            out.append(observation("agy", "quota", "NATIVE_VERIFIED" if f is not None else "UNKNOWN", "agy usage --json", at if f is not None else None, "interface", window={"weekly": "weekly", "5h": "rolling_5h"}.get(b.get("window"), "other"), group=group, group_name=g["name"], remaining_fraction=f, remaining_pct=round(100 * f, 1) if f is not None else None, used_percentage=None, reset_at=b.get("reset_time"), unit="fraction_remaining"))
    if not groups:
        out.append(observation("agy", "quota", "UNKNOWN", "agy usage --json", None, "aucune", window="weekly", group="gemini", remaining_pct=None, reset_at=None, unit="fraction_remaining"))
    listed = re.findall(r"^([a-z0-9.\-]+)\t", listing_text or "", re.M)
    if listed: out.append(observation("agy", "catalog", "NATIVE_VERIFIED", "agy models", at, "liste déclarée, ne prouve pas l'exécution", models=listed))
    try:
        configured = json.loads((home / "settings.json").read_text(encoding="utf-8-sig")).get("model")
    except (OSError, ValueError): configured = None
    sent, refused = None, None
    for path in sorted((home / "log").glob("*.log"), key=lambda p: p.stat().st_mtime)[-logs:]:
        modified = path.stat().st_mtime
        for raw in tail_lines(path):
            m = re.search(r'Propagating selected model override to backend: label="([\w .()\-]{1,60})"', raw)
            if m: sent = (log_time(raw, modified), m.group(1))
            if "HTTP 429" in raw and "quota reached" in raw.lower(): refused = (log_time(raw, modified), "Third-party" if "Third-party" in raw else "autre")
    if sent or configured:
        out.append(observation("agy", "model", "NATIVE_OBSERVED" if sent else "DECLARED", "journal CLI : sélection propagée" if sent else "settings.json", sent[0] if sent else at, "sélection de la CLI, écrite aussi sans appel au modèle" if sent else "configuré", session_model=sent[1] if sent else configured, configured_model=configured, observed_model=None, effort="inclus dans le libellé"))
    if refused:
        out.append(observation("agy", "warning", "NATIVE_OBSERVED", "journal CLI : HTTP 429", refused[0], "avertissement daté, pas une mesure", scope=refused[1], text="quota atteint à cette date"))
    return out


# --- Consolidation ----------------------------------------------------------------------

def collect(a: argparse.Namespace, providers: tuple[str, ...]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if "claude-code" in providers: rows += claude(Path(a.runtime), Path(a.claude_home))
    if "codex" in providers: rows += codex(Path(a.codex_home))
    if "agy" in providers:
        usage = Path(a.agy_usage).read_text(encoding="utf-8-sig") if a.agy_usage else run(["agy", "usage", "--json"])
        listing = Path(a.agy_models).read_text(encoding="utf-8-sig") if a.agy_models else run(["agy", "models"])
        found = agy(Path(a.agy_home), usage, listing)
        if a.agy_usage:
            for o in found:
                if o["kind"] == "quota" and o["provenance"] == "NATIVE_VERIFIED": o["provenance"] = "DECLARED"; o["source"] = "capture fournie"
        rows += found
    limits = config()["freshness_seconds"]
    return [freshness(o, limits) for o in rows]


def reserve(rows: list[dict[str, Any]], provider: str, group: str | None = None) -> dict[str, Any]:
    """Réserve évaluée par le moteur LOT 07, sur un registre en mémoire."""
    L = lot07(); d: dict[str, Any] = {"quotas": {}}
    for o in rows:
        if o["kind"] != "quota" or o["provider"] != provider or (group and o["group"] != group): continue
        L.quota_record(d, provider, o["group"], o["window"], o["remaining_pct"], TO_LOT07[o.get("original_provenance", o["provenance"])], o["source"], o["measured_at"] or now().isoformat(), o["reset_at"], window_minutes=o.get("window_minutes"))
    rules = json.loads((LOT07.parent / "regles.json").read_text(encoding="utf-8"))
    s = L.reserve_status(d, rules, provider, group)
    # Une fenêtre attendue mais absente empêche toute garantie, sans masquer une fenêtre bloquante.
    expected = {"rolling_5h", "weekly"}
    groups = {w["group"] for w in s["windows"]} or {group or provider}
    missing = sorted(f"{g}:{w}" for g in groups for w in expected - {x["window"] for x in s["windows"] if x["group"] == g})
    if missing:
        s["reserve_guaranteed"] = False
        if s["state"] in ("NORMAL",): s["state"] = "UNKNOWN"
    allowed = L.step_allowed(s["state"], "new")
    action = {"EXHAUSTED": "interrompre sûrement : checkpoint et passation", "RESERVE_REACHED": "aucune nouvelle étape : checkpoint et passation", "PREPARE_HANDOFF": "préparer la passation", "UNKNOWN": "réserve non garantie", "NORMAL": "continuer"}[s["state"]]
    return {**s, "missing_windows": missing, "new_step_allowed": allowed, "recommendation": action, "enforcement": "coopératif : rien n'arrête la session"}


def compare(rows: list[dict[str, Any]], requested: str | None, provider: str | None = None, session: str | None = None) -> dict[str, Any]:
    """Demandé contre observé. Sans réponse du serveur, la correspondance reste indéterminée."""
    out = []
    for o in rows:
        if o["kind"] != "model" or (provider and o["provider"] != provider) or (session and o["session"] != session): continue
        asked = requested or o.get("session_model")
        seen = o.get("observed_model")
        out.append({"provider": o["provider"], "session": o["session"], "requested": asked, "session_model": o.get("session_model"), "observed": seen or "UNKNOWN", "model_match": lot07().matches(asked, seen), "freshness": o["freshness"], "evidence": o["confidence"]})
    return {"comparisons": out, "divergences": sum(r["model_match"] is False for r in out), "unknown": sum(r["model_match"] is None for r in out)}


def verify(rows: list[dict[str, Any]]) -> dict[str, Any]:
    problems = []

    def walk(value: Any, path: str):
        if isinstance(value, dict):
            for k, v in value.items():
                if k in FORBIDDEN_KEYS: problems.append(f"champ interdit {path}.{k}")
                walk(v, f"{path}.{k}")
        elif isinstance(value, list):
            for i, v in enumerate(value): walk(v, f"{path}[{i}]")
        elif isinstance(value, str) and SECRET.search(value): problems.append(f"secret probable {path}")
    for i, o in enumerate(rows):
        walk(o, f"obs[{i}]")
        if o.get("provenance") not in PROVENANCE: problems.append(f"obs[{i}] : provenance inconnue")
        if o.get("provenance") == "UNKNOWN" and o.get("remaining_pct") is not None: problems.append(f"obs[{i}] : valeur sous provenance UNKNOWN")
        if o.get("kind") == "quota" and o.get("remaining_pct") is not None and not 0 <= o["remaining_pct"] <= 100: problems.append(f"obs[{i}] : pourcentage hors bornes")
    return {"valid": not problems, "problems": problems, "observations": len(rows)}


def lot07_import(a: argparse.Namespace, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Écrit les quotas connus dans un registre LOT 07 de cette passe, avec son moteur."""
    L = lot07(); st = L.Store(a.store, Path(a.store).with_name("chantiers.json"))
    known = [o for o in rows if o["kind"] == "quota" and o["remaining_pct"] is not None]

    def record(d):
        seen = {(q["provider"], q["group"], q["window"], q["measured_at"]) for q in d["quotas"].values()}
        added = [L.quota_record(d, o["provider"], o["group"], o["window"], o["remaining_pct"], TO_LOT07[o.get("original_provenance", o["provenance"])], o["source"], o["measured_at"], o["reset_at"])["id"] for o in known if (o["provider"], o["group"], o["window"], o["measured_at"]) not in seen]
        return {"id": "telemetrie", "added": added}
    result = st.mutate("quota-verify", "telemetrie", record)
    return {**result, "catalogue": L.model_refresh(st, "agy", "agy-models", a.agy_models) if a.agy_models else None}


def statusline_check(a: argparse.Namespace, rows: list[dict[str, Any]]) -> dict[str, Any]:
    probe = json.dumps({"session_id": "controle-synthetique", "model": {"id": "claude-test", "display_name": "Test"}, "context_window": {"used_percentage": 1}})
    import tempfile
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        r = subprocess.run([sys.executable, "-B", str(ROOT / "moteur" / "statusline.py")], input=probe, capture_output=True, text=True, encoding="utf-8", env={**__import__("os").environ, "LOT07BIS_RUNTIME": tmp}, timeout=30)
    level1 = r.returncode == 0 and "Test" in r.stdout and "5H UNKNOWN" in r.stdout
    try: level2 = config_claude.check(Path(a.settings), Path(a.backups))["statusline_est_la_notre"]
    except (OSError, ValueError, config_claude.Refused): level2 = False
    native = [o for o in rows if o["kind"] == "model" and o.get("original_provenance", o["provenance"]) == "NATIVE_VERIFIED"]
    return {"niveau_1_script_synthetique": level1, "niveau_2_configuration_installee": level2, "niveau_3_donnees_natives_recues": bool(native), "sessions_natives": len(native), "niveau_atteint": 3 if level1 and level2 and native else 2 if level1 and level2 else 1 if level1 else 0}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="telemetrie.py", description="Codes : 0 succès, 1 constat négatif, 2 refus ou erreur.")
    ap.add_argument("--runtime", default=str(ROOT / "runtime")); ap.add_argument("--claude-home", default=str(Path.home() / ".claude")); ap.add_argument("--codex-home", default=str(Path.home() / ".codex")); ap.add_argument("--agy-home", default=str(Path.home() / ".gemini" / "antigravity-cli"))
    ap.add_argument("--agy-usage", help="capture au lieu de la commande native"); ap.add_argument("--agy-models"); ap.add_argument("--settings", default=str(config_claude.USER_SETTINGS)); ap.add_argument("--backups", default=str(ROOT / "sauvegardes"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("telemetry-claude", "telemetry-codex", "telemetry-agy", "telemetry-all", "telemetry-verify", "telemetry-freshness", "statusline-check", "config-backup", "config-install", "config-restore", "config-check"): sub.add_parser(name)
    p = sub.add_parser("model-compare"); p.add_argument("--provider"); p.add_argument("--session"); p.add_argument("--requested")
    p = sub.add_parser("reserve-check"); p.add_argument("--provider", required=True, choices=["claude-code", "codex", "agy"]); p.add_argument("--group")
    p = sub.add_parser("lot07-import"); p.add_argument("--store", default=str(ROOT / "runtime" / "lot07" / "routage.json"))
    return ap


def execute(a: argparse.Namespace) -> tuple[Any, int]:
    c = a.cmd; settings, folder = Path(a.settings), Path(a.backups)
    if c == "config-backup": return config_claude.backup(settings, folder), 0
    if c == "config-install": return config_claude.install(settings, folder), 0
    if c == "config-restore": return config_claude.restore(settings, folder), 0
    if c == "config-check": v = config_claude.check(settings, folder); return v, 0 if v["statusline_est_la_notre"] else 1
    every = ("claude-code", "codex", "agy")
    if c in ("telemetry-claude", "telemetry-codex", "telemetry-agy"):
        rows = collect(a, ({"telemetry-claude": "claude-code", "telemetry-codex": "codex", "telemetry-agy": "agy"}[c],)); return rows, 0 if any(o["provenance"] != "UNKNOWN" for o in rows) else 1
    if c == "statusline-check": v = statusline_check(a, collect(a, ("claude-code",))); return v, 0 if v["niveau_atteint"] == 3 else 1
    rows = collect(a, (a.provider,) if getattr(a, "provider", None) else every)
    if c == "telemetry-all":
        groups = sorted({(o["provider"], o["group"]) for o in rows if o["kind"] == "quota"})
        return {"generated_at": now().isoformat(), "observations": rows, "reserve": {f"{p}|{g}": reserve(rows, p, g) for p, g in groups}}, 0
    if c == "telemetry-verify": v = verify(rows); return v, 0 if v["valid"] else 1
    if c == "telemetry-freshness":
        v = [{k: o.get(k) for k in ("provider", "kind", "group", "window", "session", "freshness", "age_seconds", "measured_at", "note")} for o in rows]; return v, 0 if all(o["freshness"] == "FRESH" for o in rows) else 1
    if c == "model-compare": v = compare(rows, a.requested, a.provider, a.session); return v, 1 if v["divergences"] else 0
    if c == "reserve-check": v = reserve(rows, a.provider, a.group); return v, 0 if v["new_step_allowed"] else 1
    return lot07_import(a, rows), 0


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"): s.reconfigure(encoding="utf-8", errors="replace")
    a = parser().parse_args(argv)
    try: value, code = execute(a); print(json.dumps(value, ensure_ascii=False, indent=2)); return code
    except Exception as e:
        print(json.dumps({"error": type(e).__name__, "message": str(e)}, ensure_ascii=False), file=sys.stderr); return 2


if __name__ == "__main__": raise SystemExit(main())
