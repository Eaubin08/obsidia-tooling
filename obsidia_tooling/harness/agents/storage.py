"""Stockage atomique LOT09 sous verrou exclusif avec identité de processus Windows."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import platform
import time
import uuid
from typing import Any, Callable


class StoreConflictError(RuntimeError):
    """Conflit de version optimiste."""


class StoreLockTimeout(TimeoutError):
    """Verrou de stockage non acquis dans le délai."""


class NoWrite:
    """Mutation sans écriture disque."""
    def __init__(self, result: Any):
        self.result = result


def canonical_hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def default_store() -> dict[str, Any]:
    return {
        "schema": "lot09/store/1",
        "engine_version": "1.0.0-lot09",
        "version": 0,
        "agents": {},
        "capabilities": {},
        "missions": {},
        "delegations": {},
        "workers": {},
        "checkpoints": {},
        "handoffs": {},
        "receipts": {},
        "journal": [],
    }


def machine_id() -> str:
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                val, _ = winreg.QueryValueEx(key, "MachineGuid")
                return "machineguid:" + str(val)
        except Exception:
            pass
    return "hostname:" + platform.node().lower()


def _process_identity(pid: int) -> str | None:
    if os.name != "nt" or pid <= 0:
        return None
    try:
        import ctypes
        class FILETIME(ctypes.Structure):
            _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]
        kernel = ctypes.windll.kernel32
        h = kernel.OpenProcess(0x1000, False, pid)
        if not h:
            return None
        try:
            c, e, k, u = FILETIME(), FILETIME(), FILETIME(), FILETIME()
            if not kernel.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                return None
            return f"{c.high:08x}{c.low:08x}"
        finally:
            kernel.CloseHandle(h)
    except Exception:
        return None


def _process_state(pid: int, expected_identity: str | None = None) -> str:
    if pid <= 0:
        return "UNKNOWN"
    if os.name == "nt":
        try:
            import ctypes
            STILL_ACTIVE = 259
            kernel = ctypes.windll.kernel32
            kernel.SetLastError(0)
            h = kernel.OpenProcess(0x1000, False, pid)
            if not h:
                return "TERMINATED" if kernel.GetLastError() == 87 else "UNKNOWN"
            try:
                code = ctypes.c_ulong()
                if not kernel.GetExitCodeProcess(h, ctypes.byref(code)):
                    return "UNKNOWN"
                if code.value != STILL_ACTIVE:
                    return "TERMINATED"
                if expected_identity:
                    actual = _process_identity(pid)
                    if not actual:
                        return "UNKNOWN"
                    if actual != expected_identity:
                        return "PID_REUSED"
                return "LIVE"
            finally:
                kernel.CloseHandle(h)
        except Exception:
            return "UNKNOWN"
    return "UNKNOWN"


def _lock_owner_payload() -> dict[str, Any]:
    pid = os.getpid()
    now = time.time()
    mid = machine_id()
    ident = _process_identity(pid)
    return {
        "machine_id": mid,
        "pid": pid,
        "process_created": ident,
        "owner_id": f"{mid}:{pid}:{ident}",
        "owner_token": uuid.uuid4().hex,
        "ts": now,
    }


def _is_lock_stale(lock_path: pathlib.Path) -> bool:
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
        if data.get("machine_id") and data.get("machine_id") != machine_id():
            return False
        pid = int(data["pid"])
        ident = data.get("process_created")
    except Exception:
        return False
    return _process_state(pid, ident) in {"TERMINATED", "PID_REUSED"}


def _reclaim_stale_lock(lock_path: pathlib.Path) -> bool:
    guard = lock_path.with_name(lock_path.name + ".reclaim")
    try:
        fd = os.open(str(guard), os.O_CREAT | os.O_EXCL | os.O_RDWR)
    except FileExistsError:
        return False
    try:
        os.write(fd, json.dumps(_lock_owner_payload()).encode("utf-8"))
        if lock_path.exists() and _is_lock_stale(lock_path):
            lock_path.unlink()
            return True
        return False
    finally:
        os.close(fd)
        try:
            guard.unlink(missing_ok=True)
        except OSError:
            pass


def _acquire_lock(lock_path: pathlib.Path, timeout: float = 5.0) -> int:
    deadline = time.monotonic() + timeout
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.write(fd, json.dumps(_lock_owner_payload()).encode("utf-8"))
            return fd
        except FileExistsError:
            if _is_lock_stale(lock_path) and _reclaim_stale_lock(lock_path):
                continue
            if time.monotonic() >= deadline:
                raise StoreLockTimeout(f"Timeout verrou {lock_path}")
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
    data = json.loads(store_path.read_text(encoding="utf-8"))
    base = default_store()
    for k, v in base.items():
        data.setdefault(k, v)
    return data


def atomic_write_json(target: pathlib.Path, data: dict[str, Any], fault_hook: Callable[[str], None] | None = None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    payload = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        if fault_hook:
            fault_hook("before_temp_write")
        with open(tmp, "wb") as fh:
            mid = max(1, len(payload) // 2)
            fh.write(payload[:mid])
            fh.flush()
            if fault_hook:
                fault_hook("during_temp_write")
            fh.write(payload[mid:])
            fh.flush()
            os.fsync(fh.fileno())
        if fault_hook:
            fault_hook("before_replace")
        os.replace(tmp, target)
        if fault_hook:
            fault_hook("after_replace")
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
    fault_hook: Callable[[str], None] | None = None,
) -> tuple[dict[str, Any], Any]:
    lock_path = store_path.with_suffix(store_path.suffix + ".lock")
    fd = _acquire_lock(lock_path, timeout=timeout)
    try:
        data = load_store(store_path)
        cur_ver = int(data.get("version", 0))
        if expected_version is not None and cur_ver != expected_version:
            raise StoreConflictError(f"Conflit version: attendu={expected_version}, courant={cur_ver}")
        res = mutator(data)
        if isinstance(res, NoWrite):
            return data, res.result
        data["version"] = cur_ver + 1
        atomic_write_json(store_path, data, fault_hook=fault_hook)
        return data, res
    finally:
        _release_lock(fd, lock_path)
