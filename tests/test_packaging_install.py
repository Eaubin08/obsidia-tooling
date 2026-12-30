"""Packaging & flat-layout discovery verification (distinct from functional tests)."""
from __future__ import annotations

import tomllib
from pathlib import Path

from setuptools import find_packages

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_pyproject_declares_only_obsidia_tooling_package() -> None:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    find_cfg = data["tool"]["setuptools"]["packages"]["find"]
    discovered = find_packages(
        where=str(REPO_ROOT),
        include=find_cfg["include"],
        exclude=find_cfg["exclude"],
    )
    assert discovered == ["obsidia_tooling"]
    assert data["project"]["version"] == "0.4.5"
