# obsidia-tooling

Outillage transversal Obsidia d'indexation patrimoniale persistante, de comparaison SHA-256 (brut + normalisé CRLF/BOM), d'analyse AST, de traçabilité multi-campagnes et de restitution fidèle par lots.

**Provenance exacte :** extrait fidèlement depuis `scripts/f10_rf_heritage_tool.py` du chantier Brody (`obsidia/x138-native-convergence-20261215`), commits `021cd0a3` (V1) → `11d784ad` (V2) → `daa4e416` (V3) → `af90ea97` / `8b509554` / `6fd454da` / `26970ca2` (V4 enrichie).

## Couches et indépendance

- **Noyau générique réutilisable** : `obsidia_tooling/heritage.py` (Python >= 3.10, bibliothèque standard uniquement, zéro dépendance métier Brody).
- **Configuration spécifique chantier** : voir `examples/brody_f10_rf_config.json` (à adapter localement par chaque chantier via `root`, `runtime_roots`, `data_exts`, `index_path`).
- **Schéma d'index persistant** : `schemas/heritage_index_v4.schema.json`.
- **Tests & démo synthétiques** : `tests/test_heritage_tool.py`, `examples/synthetic_demo.py`.

## Installation

```bash
pip install git+https://github.com/Eaubin08/obsidia-tooling.git@v0.4.0
```

Ou en mode développement local :

```bash
git clone https://github.com/Eaubin08/obsidia-tooling.git
cd obsidia-tooling
pip install -e ".[dev]"
```

## Utilisation

### CLI (dépôt configuré)

```bash
python -m obsidia_tooling.heritage scan <source_rel>
python -m obsidia_tooling.heritage copy <source_rel> <dest_rel>
python -m obsidia_tooling.heritage batch-copy <src1>=<dst1> <src2>=<dst2>
```

### API Python (racines et formats configurables par chantier)

```python
from pathlib import Path
from obsidia_tooling.heritage import build_runtime_snapshot, scan_heritage_source

root = Path(".")
snap = build_runtime_snapshot(root=root, runtime_roots=("src", "lib"))
report = scan_heritage_source(
    "archives/legacy_pack",
    root=root,
    runtime_roots=("src", "lib"),
    data_exts={".json", ".csv", ".sqlite", ".mat"},
    snapshot=snap,
)
print(report["counts"])
```
