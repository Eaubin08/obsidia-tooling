# Limites connues (v0.4.0)

1. **Analyse syntaxique dépendante de Python** : `ast_structural_summary` et `classify_dependencies` utilisent `ast.parse` (Python uniquement). Les autres langages (Rust, C, etc.) sont traités par empreintes SHA-256 et inventaire de fichiers associés.
2. **Chemins et ROOT par défaut en CLI** : `heritage.py` conserve `ROOT = Path(__file__).resolve().parents[1]` et `BRODY_RUNTIME_ROOTS` comme valeurs par défaut héritées de `scripts/f10_rf_heritage_tool.py` ; pour un autre chantier, utiliser l'API Python avec `root=...`, `runtime_roots=...`, `data_exts=...`.
3. **Liens candidats non attestés** : `candidate_links` et `inter_pack_candidate_links` reposent sur une correspondance nominale définition → appel (`CANDIDATE_NOT_ATTESTED`) et ne remplacent pas une validation sémantique.
4. **Détection de renommage/déplacement** : si un fichier a été renommé sans modification de contenu, `norm_sha256` le détecte (`NORM_MATCH_IN_RUNTIME`) ; s'il a été à la fois renommé et modifié, il est classé `MISSING_FROM_RUNTIME`.
5. **Données associées dans `copy_faithful_batch`** : les fichiers non-Python (`data_entries`) sont inventoriés par taille et `sha256` mais ne sont pas dédupliqués contre `runtime_roots` avant copie (protégés uniquement par la garde anti-écrasement si la cible existe).
