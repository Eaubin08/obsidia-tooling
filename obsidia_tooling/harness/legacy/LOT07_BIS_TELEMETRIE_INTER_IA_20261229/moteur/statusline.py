#!/usr/bin/env python3
"""Statusline Claude Code : une ligne compacte et une capture minimale. Ni réseau, ni appel IA, ni conversation."""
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
RULES = ROOT.parent / "LOT07_ROUTAGE_MODELES_INTER_IA_20261229" / "moteur" / "regles.json"


def settings() -> dict:
    out = {"write_interval_seconds": 30, "max_history_bytes": 262144, "max_sessions": 20}
    try: out.update(json.loads((ROOT / "moteur" / "telemetrie.json").read_text(encoding="utf-8")))
    except (OSError, ValueError): pass
    return out


def thresholds() -> tuple[float, float]:
    try: r = json.loads(RULES.read_text(encoding="utf-8")); return r["reserve_percent"], r["prepare_percent"]
    except (OSError, ValueError, KeyError): return 8, 25


def number(v, low=None, high=None):
    """Nombre fini et dans les bornes, sinon inconnu."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v: return None
    if (low is not None and v < low) or (high is not None and v > high): return None
    return v


def label(v, size=80):
    return v[:size] if isinstance(v, str) and re.fullmatch(r"[\w .\-\[\]():/]{1,200}", v) else None


def extract(data: dict) -> dict:
    """Liste blanche : tout ce qui n'est pas nommé ici est abandonné (chemins, noms de session, invites)."""
    cw, cost = data.get("context_window") or {}, data.get("cost") or {}
    usage = cw.get("current_usage") or {}
    windows = {}
    for key in ("five_hour", "seven_day"):
        w = (data.get("rate_limits") or {}).get(key) or {}
        used = number(w.get("used_percentage"), 0, 100)
        if used is not None: windows[key] = {"used_percentage": used, "resets_at": number(w.get("resets_at"), 0)}
    return {"session_id": label(data.get("session_id")), "version": label(data.get("version")),
            "model": {"id": label((data.get("model") or {}).get("id")), "display_name": label((data.get("model") or {}).get("display_name"))},
            "effort": label((data.get("effort") or {}).get("level")),
            "context": {"used_percentage": number(cw.get("used_percentage"), 0), "remaining_percentage": number(cw.get("remaining_percentage")),
                        "context_window_size": number(cw.get("context_window_size"), 0), "total_input_tokens": number(cw.get("total_input_tokens"), 0), "total_output_tokens": number(cw.get("total_output_tokens"), 0),
                        "current_usage": {k: number(usage.get(k), 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")} if usage else None},
            "cost_api_estimate_usd": number(cost.get("total_cost_usd"), 0), "duration_ms": number(cost.get("total_duration_ms"), 0),
            "rate_limits": windows, "top_level_fields": sorted(k for k in data if isinstance(k, str) and re.fullmatch(r"\w{1,40}", k))}


def state(windows: dict, now: float, reserve: float, prepare: float) -> str:
    """La fenêtre connue la plus défavorable l'emporte ; une fenêtre absente ou rechargée sans mesure reste inconnue."""
    remaining, unknown = [], False
    for key in ("five_hour", "seven_day"):
        w = windows.get(key)
        if not w or (w["resets_at"] and now >= w["resets_at"]): unknown = True
        else: remaining.append(100 - w["used_percentage"])
    if any(v <= 0 for v in remaining): return "EXHAUSTED"
    if any(v <= reserve for v in remaining): return "RESERVE_REACHED"
    if any(v <= prepare for v in remaining): return "PREPARE_HANDOFF"
    return "UNKNOWN" if unknown else "NORMAL"


def line(rec: dict, now: float) -> str:
    reserve, prepare = thresholds()
    model = rec["model"]["display_name"] or rec["model"]["id"] or "MODÈLE UNKNOWN"
    used = rec["context"]["used_percentage"]
    parts = [model + (f" · {rec['effort']}" if rec["effort"] else " · effort UNKNOWN"), "CTX UNKNOWN" if used is None else f"CTX {used:.0f}% utilisé"]
    for key, name in (("five_hour", "5H"), ("seven_day", "HEBDO")):
        w = rec["rate_limits"].get(key)
        if not w: parts.append(f"{name} UNKNOWN"); continue
        if w["resets_at"] and now >= w["resets_at"]: parts.append(f"{name} UNKNOWN (recharge non confirmée)"); continue
        when = ""
        if w["resets_at"]: when = " ↻" + dt.datetime.fromtimestamp(w["resets_at"]).strftime("%H:%M" if key == "five_hour" else "%d/%m %H:%M")
        parts.append(f"{name} reste {int(100 - w['used_percentage'])}%{when}")
    parts.append(state(rec["rate_limits"], now, reserve, prepare))
    return " | ".join(parts)


def atomic(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f: f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def capture(rec: dict, runtime: Path, now: float, active: float | None = None) -> bool:
    """Une capture par session. measured_at ne bouge que si l'API a répondu (quota ou usage nouveaux)."""
    cfg = settings(); sid = re.sub(r"[^\w\-]", "_", rec["session_id"] or "sans-session")[:64]
    path = runtime / "claude" / f"{sid}.json"
    signature = hashlib.sha256(json.dumps([rec["rate_limits"], rec["context"]["current_usage"]], sort_keys=True).encode()).hexdigest()
    try: old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): old = None
    iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
    stamp = iso(now)
    # À la première capture, l'âge des valeurs est celui de la dernière activité de la session, pas l'instant présent.
    first = iso(min(now, active)) if active else stamp
    body = {**rec, "schema": "lot07bis/claude-capture/1", "signature": signature, "measured_at": old["measured_at"] if old and old.get("signature") == signature else stamp if old else first}
    same = old is not None and {k: v for k, v in old.items() if k not in ("written_at", "written_epoch", "duration_ms")} == {k: v for k, v in body.items() if k != "duration_ms"}
    changed = old is None or old.get("signature") != signature or old.get("model") != rec["model"] or old.get("effort") != rec["effort"]
    if same or (not changed and now - old.get("written_epoch", 0) < cfg["write_interval_seconds"]): return False
    atomic(path, json.dumps({**body, "written_at": stamp, "written_epoch": now}, ensure_ascii=False, indent=1) + "\n")
    files = sorted((runtime / "claude").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for extra in files[cfg["max_sessions"]:]: extra.unlink(missing_ok=True)
    if not old or old.get("signature") != signature:
        history = runtime / "claude_historique.jsonl"
        row = json.dumps({"measured_at": body["measured_at"], "session_id": rec["session_id"], "model": rec["model"]["id"], "effort": rec["effort"], "rate_limits": rec["rate_limits"], "context_tokens": rec["context"]["total_input_tokens"]}) + "\n"
        previous = history.read_text(encoding="utf-8") if history.is_file() else ""
        rows = (previous + row).splitlines(keepends=True)
        while rows and sum(len(r.encode()) for r in rows) > cfg["max_history_bytes"]: rows.pop(0)
        atomic(history, "".join(rows))
    return True


def main() -> int:
    for s in (sys.stdin, sys.stdout): s.reconfigure(encoding="utf-8", errors="replace")
    try: data = json.loads(sys.stdin.read()); assert isinstance(data, dict)
    except (ValueError, AssertionError): print("TÉLÉMÉTRIE UNKNOWN (entrée illisible)"); return 0
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    rec = extract(data)
    print(line(rec, now))
    try: active = os.path.getmtime(data["transcript_path"])
    except (KeyError, TypeError, OSError, ValueError): active = None
    try: capture(rec, Path(os.environ.get("LOT07BIS_RUNTIME") or ROOT / "runtime"), now, active)
    except OSError: pass
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
