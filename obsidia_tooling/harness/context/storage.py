"""Stockage atomique protégé par verrou inter-processus avec récupération de verrou obsolète (LOT 08 BIS)."""

from __future__ import annotations

import json
import os
import pathlib
import platform
import socket
import time
import uuid
from typing import Any, Callable


class StoreConflictError(RuntimeError):
    """Levée lorsque la version attendue du registre ne correspond pas."""


class StoreLockTimeout(TimeoutError):
    """Levée lorsque le verrou de fichier ne peut pas être acquis dans le délai."""


class NoWrite:
    """Résultat d'une mutation sous verrou qui doit laisser le store inchangé."""
    def __init__(self, result: Any):
        self.result = result


def default_store() -> dict[str, Any]:
    return {
        "schema": "lot08/store/2",
        "engine_version": "2.0.0-lot08bis",
        "version": 0,
        "active_chantier": "LOT08",
        "units": {},
        "index": {},
        "read_history": [],
        "terminal_outputs": {},
        "bundles": {},
        "deltas": {},
        "delta_registry": {"version": 0, "operations": {}, "journal": []},
        "contradictions": [],
        "journal": [],
    }


def _machine_id() -> str:
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\Microsoft\Cryptography") as key:
                value,_=winreg.QueryValueEx(key,"MachineGuid")
                return "machineguid:"+str(value)
        except Exception: pass
    return "hostname:"+platform.node().lower()


def _session_id(pid: int) -> int | None:
    if os.name!="nt": return None
    try:
        import ctypes
        val=ctypes.c_ulong()
        if ctypes.windll.kernel32.ProcessIdToSessionId(pid,ctypes.byref(val)): return int(val.value)
    except Exception: pass
    return None


def _lock_owner_payload() -> dict[str, Any]:
    pid=os.getpid();now=time.time()
    return {"machine_id":_machine_id(),"pid":pid,"process_created":_process_identity(pid),
            "session_id":_session_id(pid),"owner_id":f"{_machine_id()}:{pid}:{_process_identity(pid)}",
            "owner_token":uuid.uuid4().hex,"last_observation":now,"last_renewal":now,"ts":now}


def _renew_lock(fd: int, lock_path: pathlib.Path) -> bool:
    try:
        data=json.loads(lock_path.read_text(encoding="utf-8"))
        if data.get("pid")!=os.getpid() or data.get("process_created")!=_process_identity(os.getpid()): return False
        data["last_renewal"]=time.time();data["last_observation"]=data["last_renewal"];data["ts"]=data["last_renewal"]
        raw=json.dumps(data).encode("utf-8");os.lseek(fd,0,os.SEEK_SET);os.ftruncate(fd,0);os.write(fd,raw);os.fsync(fd);return True
    except Exception:return False


def _process_identity(pid: int) -> str | None:
    if os.name != "nt" or pid <= 0: return None
    try:
        import ctypes
        class FILETIME(ctypes.Structure):
            _fields_=[("low",ctypes.c_ulong),("high",ctypes.c_ulong)]
        kernel=ctypes.windll.kernel32; h=kernel.OpenProcess(0x1000,False,pid)
        if not h: return None
        try:
            created=FILETIME(); exited=FILETIME(); kernel_t=FILETIME(); user_t=FILETIME()
            if not kernel.GetProcessTimes(h,ctypes.byref(created),ctypes.byref(exited),ctypes.byref(kernel_t),ctypes.byref(user_t)): return None
            return f"{created.high:08x}{created.low:08x}"
        finally: kernel.CloseHandle(h)
    except Exception: return None


def _process_state(pid: int, expected_identity: str|None=None) -> str:
    if pid <= 0: return "UNKNOWN"
    if os.name == "nt":
        try:
            import ctypes
            STILL_ACTIVE=259; kernel=ctypes.windll.kernel32;kernel.SetLastError(0)
            h=kernel.OpenProcess(0x1000,False,pid)
            if not h: return "TERMINATED" if kernel.GetLastError()==87 else "UNKNOWN"
            try:
                code=ctypes.c_ulong()
                if not kernel.GetExitCodeProcess(h,ctypes.byref(code)):return "UNKNOWN"
                if code.value!=STILL_ACTIVE:return "TERMINATED"
                if expected_identity:
                    class FILETIME(ctypes.Structure): _fields_=[("low",ctypes.c_ulong),("high",ctypes.c_ulong)]
                    c=FILETIME();e=FILETIME();k=FILETIME();u=FILETIME()
                    if not kernel.GetProcessTimes(h,ctypes.byref(c),ctypes.byref(e),ctypes.byref(k),ctypes.byref(u)):return "UNKNOWN"
                    actual=f"{c.high:08x}{c.low:08x}"
                    if actual!=expected_identity:return "PID_REUSED"
                return "LIVE"
            finally: kernel.CloseHandle(h)
        except Exception:return "UNKNOWN"
    return "UNKNOWN"


def _is_pid_alive(pid: int) -> bool:
    return _process_state(pid) != "TERMINATED"


def _is_lock_stale(lock_path: pathlib.Path, stale_ttl: float) -> bool:
    try:
        raw=lock_path.read_text(encoding="utf-8").strip()
        if raw.startswith("{"):
            data=json.loads(raw);pid=int(data["pid"]);identity=data.get("process_created",data.get("process_identity"))
            if data.get("machine_id") and data.get("machine_id")!=_machine_id(): return False
        else:
            ps,ts=raw.split(":",1);pid=int(ps);float(ts);identity=None
    except Exception:return False
    return _process_state(pid,identity) in {"TERMINATED","PID_REUSED"}


def _reclaim_stale_lock(lock_path: pathlib.Path, stale_ttl: float) -> bool:
    guard=lock_path.with_name(lock_path.name+".reclaim")
    try:
        fd=os.open(str(guard),os.O_CREAT|os.O_EXCL|os.O_RDWR)
    except FileExistsError:
        return False
    try:
        os.write(fd,json.dumps(_lock_owner_payload()).encode("utf-8"))
        # Exactly one candidate rechecks and removes the stale file. TTL never grants ownership.
        if lock_path.exists() and _is_lock_stale(lock_path,stale_ttl):
            lock_path.unlink()
            return True
        return False
    finally:
        os.close(fd)
        try:guard.unlink(missing_ok=True)
        except OSError:pass


def _acquire_lock(lock_path: pathlib.Path, timeout: float = 5.0, stale_ttl: float = 30.0) -> int:
    deadline=time.monotonic()+timeout;lock_path.parent.mkdir(parents=True,exist_ok=True)
    while True:
        try:
            fd=os.open(str(lock_path),os.O_CREAT|os.O_EXCL|os.O_RDWR)
            body=_lock_owner_payload()
            os.write(fd,json.dumps(body).encode("utf-8"));return fd
        except FileExistsError:
            if _is_lock_stale(lock_path,stale_ttl) and _reclaim_stale_lock(lock_path,stale_ttl):continue
            if time.monotonic()>=deadline:raise StoreLockTimeout(f"Impossible d'acqu?rir le verrou {lock_path} sous {timeout}s")
            time.sleep(0.02)


def _release_lock(fd: int, lock_path: pathlib.Path) -> None:
    try:
        os.close(fd)
    finally:
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def load_store(store_path: pathlib.Path) -> dict[str, Any]:
    if not store_path.exists():
        return default_store()
    raw = store_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    base = default_store()
    for k, v in base.items():
        data.setdefault(k, v)
    return data


def atomic_write_json(target: pathlib.Path, data: dict[str, Any], fault_hook: Callable[[str], None] | None = None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    payload = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        if fault_hook: fault_hook("before_temp_write")
        with open(tmp, "wb") as fh:
            mid=max(1,len(payload)//2)
            fh.write(payload[:mid]); fh.flush()
            if fault_hook: fault_hook("during_temp_write")
            fh.write(payload[mid:]); fh.flush(); os.fsync(fh.fileno())
        if fault_hook: fault_hook("after_temp_write")
        if fault_hook: fault_hook("before_replace")
        os.replace(tmp, target)
        if fault_hook: fault_hook("after_replace")
        if fault_hook: fault_hook("before_journal_close")
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def mutate_store(
    store_path: pathlib.Path,
    mutator: Callable[[dict[str, Any]], Any],
    expected_version: int | None = None,
    timeout: float = 5.0,
    stale_ttl: float = 30.0,
    dry_run: bool = False,
    fault_hook: Callable[[str], None] | None = None,
) -> tuple[dict[str, Any], Any]:
    lock_path = store_path.with_suffix(store_path.suffix + ".lock")
    fd = _acquire_lock(lock_path, timeout=timeout, stale_ttl=stale_ttl)
    try:
        data = load_store(store_path)
        current_version = int(data.get("version", 0))
        if expected_version is not None and current_version != expected_version:
            raise StoreConflictError(
                f"Conflit de version: attendu={expected_version}, courant={current_version}"
            )
        result = mutator(data)
        if isinstance(result, NoWrite):
            return data, result.result
        if not dry_run:
            data["version"] = current_version + 1
            atomic_write_json(store_path, data, fault_hook=fault_hook)
        return data, result
    finally:
        _release_lock(fd, lock_path)
