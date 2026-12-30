"""Moteur LOT25 — Surveillance persistante, heartbeats et notifications autorisées."""
from __future__ import annotations

import pathlib
import shutil
import time
from typing import Any

from .storage import load_store, mutate_store, utc_now


def record_heartbeat(
    store_path: pathlib.Path,
    *,
    mission_id: str,
    state: str,
    progress_pct: float,
    pid_alive: bool | None = None,
) -> dict[str, Any]:
    now_epoch = time.time()

    def _update(data: dict[str, Any]) -> dict[str, Any]:
        missions = data.setdefault("missions", {})
        missions[mission_id] = {
            "mission_id": mission_id,
            "state": state,
            "progress_pct": progress_pct,
            "pid_alive": pid_alive,
            "last_heartbeat_epoch": now_epoch,
            "last_heartbeat_utc": utc_now(),
        }
        return missions[mission_id]

    return mutate_store(store_path, _update)


def evaluate_mission_health(
    store_path: pathlib.Path,
    *,
    mission_id: str,
    stale_after_seconds: float = 60.0,
    now_epoch: float | None = None,
) -> dict[str, Any]:
    """Distingue signal absent (STALE_SIGNAL_UNCONFIRMED) d'un arrêt confirmé (CONFIRMED_STOPPED)."""
    data = load_store(store_path)
    m = data.get("missions", {}).get(mission_id)
    if not m:
        return {"mission_id": mission_id, "health": "UNKNOWN"}
    now = time.time() if now_epoch is None else now_epoch
    age = now - float(m.get("last_heartbeat_epoch", now))
    if m.get("pid_alive") is False:
        health = "CONFIRMED_STOPPED"
    elif age > stale_after_seconds:
        health = "STALE_SIGNAL_UNCONFIRMED"
    else:
        health = "ALIVE"
    return {"mission_id": mission_id, "health": health, "signal_age_s": round(age, 3), "state": m.get("state")}


def observe_disk_usage(root: pathlib.Path) -> dict[str, Any]:
    usage = shutil.disk_usage(root)
    return {"total_bytes": usage.total, "used_bytes": usage.used, "free_bytes": usage.free}


def build_github_notification_payload(*, mission_id: str, status: str, summary: str, workflow: str) -> dict[str, Any]:
    return {
        "schema": "lot25/github-notification/1",
        "workflow": workflow,
        "mission_id": mission_id,
        "status": status,
        "summary": summary,
        "created_at": utc_now(),
    }
