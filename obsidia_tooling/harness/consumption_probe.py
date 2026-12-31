"""Sonde de consommation générique (stdlib) : appels réels par module et arêtes appelant -> appelé.

Une capacité n'est « consommée » que si une fonction de son module est effectivement appelée
pendant l'exécution observée ; l'importabilité ne compte pas.
"""
from __future__ import annotations

import os
import pathlib
import sys
import threading
from collections import defaultdict
from typing import Any


class ConsumptionProbe:
    def __init__(self, roots: list[pathlib.Path]) -> None:
        self._roots = [os.path.normcase(os.path.realpath(str(r))) for r in roots]
        self._rels: dict[str, str | None] = {}
        self.context = "default"
        self.calls: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
        self.edges: dict[tuple[str, str], int] = defaultdict(int)
        self._lock = threading.Lock()

    def _rel(self, filename: str) -> str | None:
        if filename in self._rels:
            return self._rels[filename]
        norm = os.path.normcase(os.path.realpath(filename))
        out: str | None = None
        for root in self._roots:
            if norm.startswith(root + os.sep):
                out = os.path.relpath(norm, os.path.dirname(root)).replace("\\", "/")
                break
        self._rels[filename] = out
        return out

    def _callback(self, frame: Any, event: str, arg: Any) -> None:
        if event != "call":
            return
        code = frame.f_code
        name = code.co_name
        if name.startswith("<"):
            return
        rel = self._rel(code.co_filename)
        if rel is None:
            return
        self.calls[self.context][rel][name] += 1
        back = frame.f_back
        if back is not None:
            caller = self._rel(back.f_code.co_filename)
            if caller is not None and caller != rel:
                self.edges[(caller, rel)] += 1

    def start(self) -> None:
        sys.setprofile(self._callback)

    def stop(self) -> None:
        sys.setprofile(None)

    def report(self) -> dict[str, Any]:
        per_module: dict[str, int] = defaultdict(int)
        per_context: dict[str, dict[str, int]] = {}
        for ctx, mods in self.calls.items():
            per_context[ctx] = {}
            for mod, fns in mods.items():
                n = sum(fns.values())
                per_module[mod] += n
                per_context[ctx][mod] = n
        return {
            "schema": "consumption-probe/1",
            "module_call_counts": dict(sorted(per_module.items())),
            "per_context": per_context,
            "edges": [{"caller": c, "callee": e, "calls": n} for (c, e), n in sorted(self.edges.items())],
        }
