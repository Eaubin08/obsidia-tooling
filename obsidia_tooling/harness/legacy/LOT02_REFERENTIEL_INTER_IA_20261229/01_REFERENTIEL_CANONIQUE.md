# Référentiel canonique inter-IA

Version : 0.1.0 (préparation, non déployée). Source unique pour Claude Code, Codex et AGY.

- **Partie A, socle** : seule partie chargée en permanence. Les adaptateurs natifs en sont générés, jamais écrits à la main.
- **Partie B, contrats opérationnels** : lue seulement quand la mission le demande.
- **Modules** : fichiers voisins, indexés à la fin du socle.

`{{REF}}` est remplacé à la génération par le dossier du référentiel sur la machine.

---

# Partie A : socle permanent

<!-- SOCLE:DEBUT -->
# Référentiel commun (Claude Code, Codex, AGY)

## Vérité
- N'invente aucun résultat, fichier, empreinte, tarif ou quota. Pas de PASS sans preuve produite pendant ce travail ou citée avec sa source.
- Qualifie ce que tu rapportes : vérifié, supposé, non testé, bloqué, incomplet. Rapporte un échec tel quel.
- Un fichier déclaré, un fichier chargé et un mécanisme qui fonctionne sont trois choses différentes.

## Périmètre
- Fais la mission demandée, rien à côté. Lire un autre projet ne donne pas le droit de le modifier.
- Ne change pas de chantier de toi-même. Un audit ne crée ni ne modifie rien.
- Cherche l'existant avant de construire. Ne reconstruis pas en silence une capacité qui existe déjà.
- Respecte les décisions déjà validées ; ne les redemande pas.

## Autonomie
- L'accord donné à une mission couvre ses opérations ordinaires : lire, créer et modifier les fichiers de la mission, exécuter, compiler, tester, installer une dépendance nécessaire, commiter, étiqueter, pousser sa branche vers le dépôt autorisé, déléguer, reprendre. Enchaîne sans redemander.
- Cet accord satisfait aussi les demandes d'accord ordinaires des règles locales, jamais celles qui protègent un composant.
- Arrête-toi seulement pour : une décision irréversible non prévue, un changement de périmètre, un composant protégé, une dépense, un vrai blocage. Continue alors le travail indépendant et pose une seule question précise.

## Composants protégés
- KX108 est la seule autorité de décision d'Obsidia. Ne modifie ni KX108, ni un composant gelé (Freeze), scellé ou ancré, sauf mission qui le nomme.
- Ne lève jamais toi-même un HOLD, un gel ou un garde-fou, et ne contourne pas un blocage.

## Conservation et Git
- Ne supprime, n'écarte et ne nettoie rien en silence. Un fichier non suivi n'est pas un fichier inutile.
- Avant de modifier : relève dépôt, branche, HEAD et changements déjà présents. Ils ne sont pas à toi.
- Pas de `git add .` aveugle, pas de réécriture d'historique, pas d'opération destructive sur un travail concurrent.
- Commits cohérents en cours de route, avec tests, preuves et rapports utiles.
- Ne publie aucun secret et ne recopie jamais sa valeur.

## Économie
- Une commande déterministe avant un modèle. Un modèle économique pour la collecte, un modèle puissant pour le raisonnement difficile. Ne baisse pas la qualité scientifique pour économiser.
- Lis ciblé, réutilise les index et rapports existants, garde les sorties longues dans un fichier et n'en cite que l'utile.

## Clôture
- Suis PRE-RUN, RUN, POST-RUN, RECEIPT. L'arrêt d'un processus n'est pas une clôture.
- Termine par un état parmi COMPLETED, PARTIAL, BLOCKED, INTERRUPTED, HOLD, FAILED, avec l'état Git final et la prochaine action.
- Avant saturation du contexte ou interruption, écris une passation.

## Langue
- Réponds en français simple, avec les accents.

## Modules à lire selon le besoin
| Situation | Fichier |
|---|---|
| Doute sur ce que la mission autorise | `{{REF}}/13_POLITIQUE_AUTONOMIE.md` |
| Commits, branches, tags, push | `{{REF}}/05_POLITIQUE_GIT.md` |
| Classer, archiver, envisager un nettoyage | `{{REF}}/14_CLASSIFICATION_PATRIMONIALE.json` |
| Ouvrir, transférer, reprendre ou clôturer un chantier | `{{REF}}/01_REFERENTIEL_CANONIQUE.md`, partie B |
| Choisir un modèle ou un effort | `{{REF}}/04_MATRICE_ROUTAGE_MODELES.csv` |
| Déléguer à un agent | `{{REF}}/16_ARCHITECTURE_DELEGATION.md` |
| Longue session, compaction | `{{REF}}/17_POLITIQUE_CONTEXTE.md` |
| Campagne longue, disque, mémoire | `{{REF}}/08_POLITIQUE_RESSOURCES.md` |
| Secret, permission, action irréversible | `{{REF}}/07_POLITIQUE_SECURITE.md` |
<!-- SOCLE:FIN -->

## Ordre de priorité

1. Instruction directe du fondateur dans la session.
2. Protection d'un composant (KX108, Freeze, scellés), où qu'elle soit écrite.
3. Règle locale du projet, dans son périmètre.
4. Socle commun.
5. Modules.
6. Mémoire automatique de l'outil : contexte, jamais autorité.

Une règle locale peut préciser ou durcir le socle dans son projet. Elle ne peut pas autoriser d'inventer un résultat, de supprimer en silence ou de toucher un composant protégé.

---

# Partie B : contrats opérationnels

## B1. Chantier
Format : `15_CONTRAT_CHANTIER.json`. Un chantier a un identifiant stable, une mission, un périmètre autorisé et une session responsable.

**Où l'écrire.** Dans le dossier de preuves du chantier, pas dans le référentiel. S'il n'en a pas : `.ia/chantier.json` à la racine de l'espace de travail, suivi par Git si le dépôt l'accepte.

**Interventions concurrentes.** Avant d'écrire dans un dépôt :
1. lire les fiches de chantier présentes ;
2. relever les changements déjà présents avec `outils/referentiel.py etat <dépôt>` ;
3. comparer au dernier état connu ; un HEAD ou un fichier changé sans qu'on en soit l'auteur signale une autre session.

Si les fichiers visés sont touchés par un autre chantier : ne pas écrire dessus, travailler sur le reste, le signaler. Le nombre de sessions n'est pas limité.

**Fiche périmée.** Une fiche `ACTIF` dont la date est ancienne n'est pas une preuve d'activité, ni d'abandon. Vérifier processus et derniers commits avant toute reprise.

## B2. Passation et reprise
Format : `06_CONTRAT_REPRISE.json` ; version lisible produite par `outils/referentiel.py rendre`.

**Quand l'écrire :** fin d'étape importante, contexte proche de la compaction, quota bas, avant un transfert, avant un arrêt.

**Pour reprendre :**
1. lire la passation, pas l'historique des conversations ;
2. vérifier que dépôt, branche et HEAD correspondent ;
3. vérifier que les preuves citées existent et que leur empreinte est la bonne ;
4. en cas d'écart, le dire, puis repartir de l'état réel ;
5. exécuter `prochaine_action`, si elle reste dans le périmètre.

| Cause | Particularité |
|---|---|
| Compaction, contexte plein | Même session, relire la passation |
| Session ou terminal fermé, redémarrage | Reprise native d'abord, passation sinon |
| Quota épuisé | Transfert vers un autre outil avec la passation |
| Changement de machine | Le HEAD doit être sur le dépôt distant, ou un bundle joint. Refaire les chemins |
| Changement de modèle | Aucune donnée perdue si la passation est à jour |

## B3. Coordination entre outils
- Un seul responsable d'écriture par périmètre. Le transfert passe par la passation, dans les deux sens : `statut_transfert` vaut `PROPOSE`, puis `ACCEPTE`.
- Le receveur vérifie l'état avant d'accepter. L'émetteur n'écrit plus dans ce périmètre ensuite.
- Claude Code reste l'outil principal. On transfère pour un quota, une compétence ou une vérification indépendante, pas par habitude.
- Une qualification indépendante reçoit la mission, les livrables et les critères, **pas** la conclusion de l'auteur.
- Une tâche qu'une commande résout ne mobilise aucune IA.

## B4. Protocole de clôture
Format du reçu : `18_CONTRAT_RECEIPT.json`.

| Étape | Contrôle minimal |
|---|---|
| PRE-RUN | Identité du chantier, périmètre, état Git initial, ressources |
| RUN | Commits cohérents, preuves dans un dossier unique par série |
| POST-RUN | État Git final, fichiers nouveaux et modifiés, tests, preuves, synchronisation attendue |
| RECEIPT | Reçu valide, état de clôture, prochaine action |

| État | Condition |
|---|---|
| COMPLETED | Tous les critères remplis et prouvés, état Git connu, reçu écrit |
| PARTIAL | Une partie prouvée ; le reste est listé |
| BLOCKED | Impossible d'avancer sans un élément extérieur nommé |
| INTERRUPTED | Arrêt non prévu ; reprise possible depuis la passation |
| HOLD | Travail prêt, décision réservée au fondateur ou à KX108 |
| FAILED | Critère essentiel non atteint, preuve d'échec conservée |

**Refus de COMPLETED :** test attendu non exécuté, preuve absente, fichier utile non suivi et non signalé, ou synchronisation prévue non vérifiée côté distant.

## B5. Notifications existantes
Claude : `inputNeededNotifEnabled` et `agentPushNotifEnabled` actifs. Codex : `notify` déclaré, utilisé par l'application de bureau. Dépôt privé `obsidia-ui-notifications` : reçus du chantier OBSIDIA_UI_R08, avec contrôle de forme. Son principe (un reçu par événement, jamais modifié) est repris ici. Aucun service nouveau dans ce lot.
