# CONTRIBUTING — Réutilisation et évolution inter-chantiers

Cet outil est mutualisé pour tous les chantiers Obsidia : Brody, World Physique Éducation, Universal World Graph, P1, Interface Rust, Mathématiques, PQC et Patrimoine global Obsidia.

## Règle d'indépendance

1. Ne jamais introduire d'import ou de constante métier propre à un seul chantier dans `obsidia_tooling/heritage.py`.
2. Chaque chantier conserve ses propres index JSON, racines (`runtime_roots`), extensions (`data_exts`) et données localement dans son dépôt.
3. Toute amélioration générique (ex. nouveaux analyseurs non-Python, comparaison AST étendue, reprise incrémentale) doit être :
   - implémentée dans `obsidia_tooling/`,
   - couverte par un test synthétique dans `tests/`,
   - documentée dans `CHANGELOG.md` et versionnée par tag (`v0.4.x` / `v0.5.0`).
4. Aucune donnée scientifique sensible, aucun corpus, aucun secret et aucun chemin personnel ne doit être commité dans `obsidia-tooling`.
