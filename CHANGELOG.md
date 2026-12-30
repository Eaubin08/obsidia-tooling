# CHANGELOG — obsidia-tooling

Toutes les versions ci-dessous proviennent fidèlement de `scripts/f10_rf_heritage_tool.py` sur la branche `obsidia/x138-native-convergence-20261215`.

## [v0.4.2] — Classification des rôles & filtrage configurable non-destructif
- Ajout de `classify_heritage_role` (`PROJECT_SOURCE`, `THIRD_PARTY_ENV`, `CACHE_OR_GENERATED`, `INSTALLER`, `HARNESS_OR_TEST`, `HISTORICAL_DATA`) et `role_counts` dans `scan_heritage_source`.
- Ajout de `exclude_roles` dans `copy_faithful_batch` (`skipped_filtered`) tout en conservant la provenance complète dans `py_entries` et `provenance_by_norm_sha` sans suppression.

## [v0.4.1] — Hotfix packaging setuptools
- Déclaration explicite de `[tool.setuptools.packages.find]` (`include = ["obsidia_tooling*"]`) dans `pyproject.toml` pour corriger l'erreur `Multiple top-level packages discovered in a flat-layout: ['schemas', 'obsidia_tooling']`.
- `schemas/heritage_index_v4.schema.json` conservé comme ressource documentaire externe au package Python.
- Ajout du test de packaging `tests/test_packaging_install.py` et `.gitignore`.

## [v0.4.0] — V4 enrichie (provenance `af90ea97`, `8b509554`, `6fd454da`, `26970ca2`)
- `af90ea97` (V4) : actualisation en direct du snapshot pendant `batch-copy` (`_register_in_snapshot`), invalidation versionnée du cache AST (`AST_CACHE_VERSION = 4`), cartographie inter-packs (`compute_inter_pack_candidates`, marquée `CANDIDATE_NOT_ATTESTED`), suivi de reprise (`completed_batches`), garde création `__init__.py` si `copied_py > 0`.
- `8b509554` : filtrage `__pycache__` et gestion `OSError` / `PermissionError` dans `build_runtime_snapshot()` avec recensement explicite dans `snap["unreadable"]`.
- `6fd454da` : préservation de toutes les appartenances multi-campagnes via `compute_provenance_map()` (`provenance_by_norm_sha`).
- `26970ca2` : ajout de `.mat` à `BRODY_DATA_EXTS`.

## [V3] — `daa4e416`
- Snapshot unique partagé sur `batch-copy`, cache incrémental `mtime_ns` + `size`, résolution `classify_dependencies` (`resolved_internal`, `external_stdlib`, `unresolved`), liens intra-source `candidate_links`.

## [V2] — `11d784ad`
- Empreinte normalisée complémentaire `norm_sha256` (CRLF/LF et BOM), parcours `ast.walk` complet (`imports` conditionnels + `calls`), garde anti-écrasement (`refused_overwrite`), mesure `scan_elapsed_ms` / `elapsed_ms`.

## [V1] — `021cd0a3`
- Première version persistante hors runtime : `build_runtime_snapshot`, `scan_heritage_source`, `update_persistent_index`, `copy_faithful_batch` et index `F10_RF_HERITAGE_INDEX_V1`.
