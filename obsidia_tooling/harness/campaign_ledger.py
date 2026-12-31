"""Moteur de campagne temporisée générique (stdlib) : budget disque, grand livre idempotent, reprise.

- Le grand livre ledger.jsonl est append-only ; une paire (cycle, mission) déjà inscrite n'est jamais ré-exécutée.
- campaign_state.json (écriture atomique) permet la reprise après interruption du processus.
- Un état RUNNING trouvé au démarrage = interruption détectée (compteur `interruptions`).
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import time
from typing import Any, Callable

MissionFn = Callable[[dict[str, Any]], dict[str, Any]]


def dir_size_bytes(path: pathlib.Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def atomic_write_json(path: pathlib.Path, obj: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _load_done(ledger: pathlib.Path) -> set[tuple[int, str]]:
    done: set[tuple[int, str]] = set()
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
                done.add((int(e["cycle"]), str(e["mission"])))
            except (ValueError, KeyError):
                continue
    return done


def run_timed_campaign(
    *,
    camp_dir: pathlib.Path,
    duration_seconds: float,
    tick_seconds: float,
    max_disk_bytes: int,
    missions: list[tuple[str, MissionFn]],
    missions_per_cycle: int = 4,
    campaign_id: str = "CAMP",
    progress: Callable[[str], None] | None = print,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    camp_dir.mkdir(parents=True, exist_ok=True)
    state_p = camp_dir / "campaign_state.json"
    ledger_p = camp_dir / "ledger.jsonl"
    scratch_root = camp_dir / "scratch"

    if state_p.exists():
        state = json.loads(state_p.read_text(encoding="utf-8"))
        if state["status"] != "RUNNING":
            return state
        state["interruptions"] += 1
        state["runs"] += 1
    else:
        state = {"schema": "campaign-ledger/1", "campaign_id": campaign_id, "duration_seconds": duration_seconds,
                 "elapsed_active_s": 0.0, "next_cycle": 1, "status": "RUNNING", "interruptions": 0, "runs": 1,
                 "missions_run": 0, "passed": 0, "failed": 0, "disk_peak_bytes": 0}
    atomic_write_json(state_p, state)
    done = _load_done(ledger_p)
    n = len(missions)

    while state["elapsed_active_s"] < duration_seconds:
        if (camp_dir / "STOP").exists():
            state["status"] = "STOPPED_BY_REQUEST"
            break
        cycle = state["next_cycle"]
        t_cycle = clock()
        scratch = scratch_root / f"cycle_{cycle:05d}"
        scratch.mkdir(parents=True, exist_ok=True)
        picked = [missions[(cycle * missions_per_cycle + i) % n] for i in range(min(missions_per_cycle, n))]
        for name, fn in picked:
            if (cycle, name) in done:
                continue
            t0 = clock()
            try:
                res = fn({"cycle": cycle, "scratch": scratch, "camp_dir": camp_dir})
                ok = bool(res.get("ok"))
            except Exception as exc:  # une mission en échec ne tue jamais la campagne
                res, ok = {"ok": False, "exception": f"{type(exc).__name__}: {exc}"[:300]}, False
            entry = {"cycle": cycle, "mission": name, "ok": ok, "duration_s": round(clock() - t0, 4),
                     "details": json.loads(json.dumps(res, default=str))}
            line = json.dumps(entry, ensure_ascii=False)
            if len(line) > 6000:
                entry["details"] = {"truncated": True, "ok": ok, "original_bytes": len(line)}
                line = json.dumps(entry, ensure_ascii=False)
            with ledger_p.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            done.add((cycle, name))
            state["missions_run"] += 1
            state["passed" if ok else "failed"] += 1
        size = dir_size_bytes(camp_dir)
        shutil.rmtree(scratch, ignore_errors=True)
        state["disk_peak_bytes"] = max(state["disk_peak_bytes"], size)
        state["next_cycle"] = cycle + 1
        state["elapsed_active_s"] += clock() - t_cycle
        atomic_write_json(state_p, state)
        if progress:
            progress(f"[{time.strftime('%H:%M:%S')}] cycle={cycle} missions={state['missions_run']} pass={state['passed']} fail={state['failed']} "
                     f"elapsed={state['elapsed_active_s']:.0f}/{duration_seconds:.0f}s disk={size/1048576:.2f}MB interruptions={state['interruptions']}")
        if size > max_disk_bytes:
            state["status"] = "DISK_BUDGET_EXCEEDED"
            break
        slept = 0.0
        while slept < tick_seconds and state["elapsed_active_s"] + slept < duration_seconds and not (camp_dir / "STOP").exists():
            step = min(1.0, tick_seconds - slept)
            sleep(step)
            slept += step
        state["elapsed_active_s"] += slept
        atomic_write_json(state_p, state)
    else:
        state["status"] = "COMPLETED"
    if state["status"] == "RUNNING":
        state["status"] = "COMPLETED"
    shutil.rmtree(scratch_root, ignore_errors=True)
    atomic_write_json(state_p, state)
    return state
