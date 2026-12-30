"""Stockage JSON atomique avec verrouillage Windows/POSIX et journalisation sûre pour LOT10."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Iterator

if os.name == "nt":
    import msvcrt
else:
    import fcntl


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def default_store() -> dict[str, Any]:
    return {
        "schema": "lot10/security-store/1",
        "version": 0,
        "updated_at": utc_now(),
        "identities": {},
        "authorizations": {},
        "provenances": {},
        "trust_references": {},
        "ephemeral_public_keys": {},
        "consumed_nonces": {},
        "security_events": [],
        "incidents": {},
        "checkpoints": {},
        "receipts": {},
        "machines": {},
        "runtimes": {},
        "mission_queue": {},
        "reservations": {},
        "process_bindings": {},
        "campaigns": {},
        "interruptions": {},
        "chantiers": {},
        "local_nodes": {},
        "obligations": {},
        "native_owners": {},
        "deferred_anomalies": [],
        "stabilizations": {},
        "consumed_operations": {},
        "effect_records": [],
    }


def _acquire_file_lock(fh: Any) -> None:
    if os.name == "nt":
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release_file_lock(fh: Any) -> None:
    try:
        if os.name == "nt":
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


@contextmanager
def store_lock(store_path: pathlib.Path, timeout_sec: float = 10.0) -> Iterator[None]:
    store_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = store_path.with_suffix(store_path.suffix + ".lock")
    deadline = time.monotonic() + timeout_sec
    fh = open(lock_path, "a+b")
    try:
        while True:
            try:
                _acquire_file_lock(fh)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"store_lock_timeout:{lock_path}")
                time.sleep(0.02)
        yield
    finally:
        _release_file_lock(fh)
        fh.close()


def atomic_write_json(path: pathlib.Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def load_store(store_path: pathlib.Path) -> dict[str, Any]:
    if not store_path.exists():
        return default_store()
    raw = store_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("schema") != "lot10/security-store/1":
        raise ValueError("corrupted_or_invalid_store_schema")
    return data


def mutate_store(
    store_path: pathlib.Path,
    fn: Callable[[dict[str, Any]], Any],
    *,
    timeout_sec: float = 10.0,
) -> Any:
    with store_lock(store_path, timeout_sec=timeout_sec):
        store = load_store(store_path)
        result = fn(store)
        store["version"] = int(store.get("version", 0)) + 1
        store["updated_at"] = utc_now()
        atomic_write_json(store_path, store)
        return result


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def configure_utf8_stdio() -> None:
    """Configure stdin/stdout/stderr en UTF-8 sans modifier les variables globales du système."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def utf8_subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Construit un environnement local UTF-8 pour les sous-processus Python/CLI."""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env
