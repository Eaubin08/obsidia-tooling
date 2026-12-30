"""Synthetic self-contained demonstration of obsidia_tooling.heritage."""
from __future__ import annotations

import tempfile
from pathlib import Path

from obsidia_tooling.heritage import build_runtime_snapshot, copy_faithful_batch, scan_heritage_source


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "runtime_pkg").mkdir()
        (root / "runtime_pkg" / "engine.py").write_text("def run():\n    return 1\n", encoding="utf-8")
        (root / "archive_a").mkdir()
        (root / "archive_a" / "engine.py").write_text("def run():\r\n    return 1\r\n", encoding="utf-8")
        (root / "archive_a" / "helper.py").write_text("def help_fn():\n    return 2\n", encoding="utf-8")
        (root / "archive_a" / "corpus.json").write_text('{"items": [1, 2]}\n', encoding="utf-8")

        snap = build_runtime_snapshot(root=root, runtime_roots=("runtime_pkg",))
        report = scan_heritage_source("archive_a", root=root, runtime_roots=("runtime_pkg",), snapshot=snap)
        print("Scan counts:", report["counts"])
        res = copy_faithful_batch("archive_a", "runtime_pkg/restored", root=root, runtime_roots=("runtime_pkg",), snapshot=snap, index={"sources": {}})
        print("Copy result:", res)


if __name__ == "__main__":
    main()
