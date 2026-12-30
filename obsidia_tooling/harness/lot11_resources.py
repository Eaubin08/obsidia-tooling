"""Moteur de gestion dynamique des ressources LOT11 (aucune identité machine figée, aucune autorité métier)."""
from __future__ import annotations

import csv
import ctypes
import io
import os
import pathlib
import platform
import shutil
import socket
import subprocess
import sys
import uuid
from typing import Any

from .storage import load_store, mutate_store, utc_now

LOT11_ROOT = pathlib.Path(__file__).resolve().parent.parent

RUNTIME_CATALOG = {
    "LOT02": ("LOT02_REFERENTIEL_INTER_IA_20261229", "01_REFERENTIEL_CANONIQUE.md"),
    "LOT03": ("LOT03_DISCIPLINE_GIT_INTER_IA_20261229", "moteur/lot03_git.py"),
    "LOT04": ("LOT04_PATRIMOINE_INTER_IA_20261229", "moteur/lot04_registry.py"),
    "LOT05": ("LOT05_CHANTIERS_INTER_IA_20261229", "moteur/lot05_chantiers.py"),
    "LOT06": ("LOT06_PERSISTANCE_INTER_IA_20261229", "moteur/lot06_reprise.py"),
    "LOT07": ("LOT07_ROUTAGE_MODELES_INTER_IA_20261229", "moteur/lot07_routage.py"),
    "LOT07_BIS": ("LOT07_BIS_TELEMETRIE_INTER_IA_20261229", "moteur/telemetrie.py"),
    "LOT08_TER": ("LOT08_TER_CONSOLIDATION_20261229", "moteur/lot08_contexte.py"),
    "LOT09_BIS": ("LOT09_BIS_CORRECTIONS_20261230", "moteur/lot09_agents.py"),
    "LOT10_CONVERGENCE_FINALE": ("LOT10_CONVERGENCE_FINALE_20261230", "run_prequalification.py"),
}


def _windows_ram_mb() -> dict[str, Any]:
    if os.name != "nt":
        return {"total_mb": "UNKNOWN", "available_mb": "UNKNOWN"}
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return {
                "total_mb": round(stat.ullTotalPhys / (1024 * 1024), 1),
                "available_mb": round(stat.ullAvailPhys / (1024 * 1024), 1),
                "memory_load_pct": int(stat.dwMemoryLoad),
            }
    except Exception:
        pass
    return {"total_mb": "UNKNOWN", "available_mb": "UNKNOWN"}


def _gpu_info() -> dict[str, Any]:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return {"available": False, "status": "UNKNOWN", "devices": []}
    try:
        p = subprocess.run(
            [smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
        if p.returncode == 0 and p.stdout.strip():
            devs = []
            for line in p.stdout.strip().splitlines():
                parts = [x.strip() for x in line.split(",")]
                if len(parts) >= 3:
                    devs.append({"name": parts[0], "memory_total_mb": parts[1], "memory_free_mb": parts[2]})
            return {"available": bool(devs), "status": "OBSERVED", "devices": devs}
    except Exception:
        pass
    return {"available": False, "status": "UNKNOWN", "devices": []}


def probe_machine_resources(workspace_root: pathlib.Path | None = None) -> dict[str, Any]:
    root = (workspace_root or LOT11_ROOT).resolve()
    du = shutil.disk_usage(root)
    host = socket.gethostname() or platform.node() or "unknown-host"
    machine_id = f"MCH-{uuid.uuid5(uuid.NAMESPACE_DNS, host).hex[:12]}"
    return {
        "schema": "lot11/machine-declaration/1",
        "machine_id": machine_id,
        "hostname": host,
        "os": platform.system(),
        "release": platform.release(),
        "arch": platform.machine(),
        "cpu_count": os.cpu_count() or "UNKNOWN",
        "ram": _windows_ram_mb(),
        "gpu": _gpu_info(),
        "storage": {
            "path": str(root),
            "total_gb": round(du.total / (1024 ** 3), 2),
            "free_gb": round(du.free / (1024 ** 3), 2),
        },
        "observed_at": utc_now(),
        "authority_conferred": "NONE",
    }


def declare_machine(store_path: pathlib.Path, workspace_root: pathlib.Path | None = None) -> dict[str, Any]:
    info = probe_machine_resources(workspace_root)
    def _save(s: dict[str, Any]) -> dict[str, Any]:
        s["machines"][info["machine_id"]] = info
        return info
    return mutate_store(store_path, _save)


def observe_processes(limit: int = 40) -> dict[str, Any]:
    procs: list[dict[str, Any]] = []
    if os.name == "nt":
        try:
            p = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
            if p.returncode == 0:
                reader = csv.reader(io.StringIO(p.stdout))
                for row in reader:
                    if len(row) >= 5:
                        procs.append({"name": row[0], "pid": int(row[1]) if row[1].isdigit() else row[1], "session": row[2], "mem": row[4]})
        except Exception:
            pass
    return {
        "current_pid": os.getpid(),
        "observed_count": len(procs),
        "sample": procs[:limit],
        "observed_at": utc_now(),
    }


def discover_active_runtimes(workspace_root: pathlib.Path | None = None) -> dict[str, Any]:
    ws = (workspace_root or LOT11_ROOT.parent).resolve()
    runtimes: dict[str, Any] = {}
    for key, (folder, entry) in RUNTIME_CATALOG.items():
        ep = ws / folder / entry
        avail = ep.is_file()
        if not avail and key == "LOT10_CONVERGENCE_FINALE" and (LOT11_ROOT / entry).is_file():
            ep = LOT11_ROOT / entry
            avail = True
        runtimes[key] = {
            "folder": folder,
            "entry_point": str(ep),
            "available": avail,
        }
    return {
        "workspace_root": str(ws),
        "available_count": sum(1 for v in runtimes.values() if v["available"]),
        "total_count": len(runtimes),
        "runtimes": runtimes,
        "observed_at": utc_now(),
    }


def estimate_operation_resources(*, file_count: int, total_bytes: int, needs_ast: bool = True) -> dict[str, Any]:
    est_ram_mb = round(max(32.0, 24.0 + (total_bytes / (1024 * 1024)) * (4.0 if needs_ast else 1.5)), 2)
    est_sec = round(max(0.5, 0.2 + file_count * (0.015 if needs_ast else 0.004)), 2)
    return {
        "estimated_ram_mb": est_ram_mb,
        "estimated_duration_sec": est_sec,
        "estimated_disk_mb": round(max(1.0, (total_bytes / (1024 * 1024)) * 1.2), 2),
        "recommended_cpu_slots": 1,
    }


def enqueue_mission(
    store_path: pathlib.Path,
    *,
    mission_id: str,
    chantier_id: str,
    agent_id: str,
    priority: int = 50,
    dependencies: list[str] | None = None,
    cpu_slots: int = 1,
    ram_mb: float = 128.0,
    max_duration_sec: float = 300.0,
) -> dict[str, Any]:
    def _enq(s: dict[str, Any]) -> dict[str, Any]:
        item = {
            "mission_id": mission_id,
            "chantier_id": chantier_id,
            "agent_id": agent_id,
            "priority": priority,
            "dependencies": list(dependencies or []),
            "requested": {"cpu_slots": cpu_slots, "ram_mb": ram_mb, "max_duration_sec": max_duration_sec},
            "status": "QUEUED",
            "authority_conferred": "NONE",
            "enqueued_at": utc_now(),
        }
        s["mission_queue"][mission_id] = item
        return item
    return mutate_store(store_path, _enq)


def reserve_resources(
    store_path: pathlib.Path,
    *,
    chantier_id: str,
    mission_id: str,
    agent_id: str,
    cpu_slots: int = 1,
    ram_mb: float = 128.0,
    max_concurrent_per_chantier: int = 2,
    max_total_cpu_slots: int = 4,
    max_total_ram_mb: float = 2048.0,
) -> dict[str, Any]:
    """Réserve des ressources techniques sous verrou atomique (aucune autorité métier conférée)."""
    def _res(s: dict[str, Any]) -> dict[str, Any]:
        active = [r for r in s["reservations"].values() if r.get("status") == "RESERVED"]
        if any(r.get("mission_id") == mission_id for r in active):
            return {"ok": False, "reason": "mission_already_reserved", "authority_conferred": "NONE"}
        chantier_active = [r for r in active if r.get("chantier_id") == chantier_id]
        if len(chantier_active) >= max_concurrent_per_chantier:
            return {"ok": False, "reason": "chantier_concurrency_limit_reached", "authority_conferred": "NONE"}
        used_cpu = sum(int(r.get("cpu_slots", 0)) for r in active)
        used_ram = sum(float(r.get("ram_mb", 0.0)) for r in active)
        if used_cpu + cpu_slots > max_total_cpu_slots:
            return {"ok": False, "reason": "cpu_budget_exceeded", "authority_conferred": "NONE"}
        if used_ram + ram_mb > max_total_ram_mb:
            return {"ok": False, "reason": "ram_budget_exceeded", "authority_conferred": "NONE"}
        rid = f"RES-{mission_id}"
        rec = {
            "reservation_id": rid,
            "chantier_id": chantier_id,
            "mission_id": mission_id,
            "agent_id": agent_id,
            "cpu_slots": cpu_slots,
            "ram_mb": ram_mb,
            "status": "RESERVED",
            "authority_conferred": "NONE",
            "reserved_at": utc_now(),
        }
        s["reservations"][rid] = rec
        if mission_id in s["mission_queue"]:
            s["mission_queue"][mission_id]["status"] = "RESERVED"
        return {"ok": True, "reservation": rec, "authority_conferred": "NONE"}
    return mutate_store(store_path, _res)


def release_resources(store_path: pathlib.Path, *, reservation_id: str, final_status: str = "RELEASED") -> dict[str, Any]:
    def _rel(s: dict[str, Any]) -> dict[str, Any]:
        rec = s["reservations"].get(reservation_id)
        if not rec:
            return {"ok": False, "reason": "reservation_not_found"}
        rec["status"] = final_status
        rec["released_at"] = utc_now()
        mid = rec.get("mission_id")
        if mid and mid in s["mission_queue"]:
            s["mission_queue"][mid]["status"] = final_status
        return {"ok": True, "reservation": rec}
    return mutate_store(store_path, _rel)


def bind_process(
    store_path: pathlib.Path,
    *,
    pid: int,
    mission_id: str,
    agent_id: str,
    chantier_id: str,
    reservation_id: str,
) -> dict[str, Any]:
    def _bind(s: dict[str, Any]) -> dict[str, Any]:
        rec = {
            "pid": pid,
            "mission_id": mission_id,
            "agent_id": agent_id,
            "chantier_id": chantier_id,
            "reservation_id": reservation_id,
            "status": "RUNNING",
            "bound_at": utc_now(),
        }
        s["process_bindings"][str(pid)] = rec
        return rec
    return mutate_store(store_path, _bind)


def detect_interruptions_and_prepare_recovery(store_path: pathlib.Path) -> dict[str, Any]:
    """Détecte les réservations/processus orphelins sans perturber les processus actifs étrangers."""
    live_pids: set[int] = set()
    obs = observe_processes(limit=500)
    for p in obs["sample"]:
        if isinstance(p.get("pid"), int):
            live_pids.add(p["pid"])

    def _scan(s: dict[str, Any]) -> dict[str, Any]:
        interrupted: list[dict[str, Any]] = []
        for pid_str, b in s["process_bindings"].items():
            pid = int(pid_str)
            if b.get("status") == "RUNNING" and pid not in live_pids:
                b["status"] = "INTERRUPTED_DETECTED"
                b["detected_at"] = utc_now()
                inc = {
                    "pid": pid,
                    "mission_id": b.get("mission_id"),
                    "chantier_id": b.get("chantier_id"),
                    "reservation_id": b.get("reservation_id"),
                    "recovery_action": "RELEASE_OR_RECONCILE_VIA_LOT06",
                    "detected_at": utc_now(),
                }
                s["interruptions"][pid_str] = inc
                interrupted.append(inc)
        return {"interrupted_count": len(interrupted), "interrupted": interrupted}
    return mutate_store(store_path, _scan)
