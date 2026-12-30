"""Registre des obligations patrimoniales (92 catégories), propriétaires natifs et complétude de clôture."""
from __future__ import annotations

import pathlib
from typing import Any

from .storage import mutate_store, utc_now

COMPLETENESS_STATES = (
    "ATTENDU",
    "LOCALISE",
    "RESTAURE",
    "PRESERVE",
    "RACCORDE",
    "EXECUTE",
    "CONSOMME",
    "QUALIFIE",
    "STABILISE",
    "MANQUANT",
    "DIFFERE",
    "EXCLU_JUSTIFIE",
)

# Grille extensible des 92 catégories scientifiques historiques (CAT01..CAT92)
SCIENTIFIC_CATEGORIES_92: dict[str, str] = {
    "CAT01": "Principes", "CAT02": "Lois", "CAT03": "Théories", "CAT04": "Formules",
    "CAT05": "Algorithmes", "CAT06": "Méthodes", "CAT07": "Protocoles", "CAT08": "Primitives",
    "CAT09": "Invariants", "CAT10": "Contraintes", "CAT11": "Préconditions", "CAT12": "Contrats",
    "CAT13": "Sous-contrats", "CAT14": "Familles", "CAT15": "Sous-familles", "CAT16": "Profils",
    "CAT17": "Dimensions", "CAT18": "Cellules individuelles", "CAT19": "Cellules croisées", "CAT20": "Séries",
    "CAT21": "Profondeurs", "CAT22": "Matrices", "CAT23": "Tenseurs et vecteurs d'état à rechercher", "CAT24": "Produits cartésiens contraints",
    "CAT25": "Produits croisés AB", "CAT26": "Produits croisés ABC", "CAT27": "Compositions récursives", "CAT28": "Graphes de dépendances",
    "CAT29": "Graphes AST", "CAT30": "Graphes sémantiques", "CAT31": "Graphes relationnels", "CAT32": "Graphes de scènes",
    "CAT33": "Topologies", "CAT34": "Signatures", "CAT35": "Nœuds", "CAT36": "Arêtes",
    "CAT37": "Relations typées", "CAT38": "Hiérarchies", "CAT39": "Scopes", "CAT40": "Offsets",
    "CAT41": "Spans", "CAT42": "Coordonnées", "CAT43": "Oracles indépendants", "CAT44": "Oracles croisés",
    "CAT45": "Oracles locaux", "CAT46": "Oracles relationnels", "CAT47": "Oracles d'invariance", "CAT48": "Oracles métamorphiques",
    "CAT49": "Producteurs", "CAT50": "Projections", "CAT51": "Consommateurs", "CAT52": "Composeurs",
    "CAT53": "Évaluateurs", "CAT54": "Entrées / sorties", "CAT55": "Métriques relationnelles", "CAT56": "Métriques multidimensionnelles",
    "CAT57": "Métriques topologiques", "CAT58": "Métriques différentielles", "CAT59": "Métriques thermodynamiques", "CAT60": "Métriques de diversité",
    "CAT61": "Métriques de nouveauté", "CAT62": "Fonctions de coût", "CAT63": "Marges de sécurité", "CAT64": "Fonctions de Lyapunov",
    "CAT65": "Balances", "CAT66": "Calibrateurs", "CAT67": "Transformations", "CAT68": "Ablations",
    "CAT69": "Régressions", "CAT70": "Contre-exemples", "CAT71": "Résidus", "CAT72": "Ambiguïtés",
    "CAT73": "Incompatibilités", "CAT74": "Générateurs", "CAT75": "Corpus indépendants", "CAT76": "Généalogies",
    "CAT77": "Provenances", "CAT78": "Expériences", "CAT79": "Preuves", "CAT80": "Réutilisation",
    "CAT81": "Adaptation", "CAT82": "Composition", "CAT83": "Dérivation", "CAT84": "Invention",
    "CAT85": "Transfert", "CAT86": "Généralisation", "CAT87": "Découverte", "CAT88": "Hypothèses",
    "CAT89": "Représentations symboliques", "CAT90": "Espaces multidimensionnels", "CAT91": "Structures fractales", "CAT92": "Espaces d'état",
}
HISTORICAL_CATEGORIES_92 = list(SCIENTIFIC_CATEGORIES_92.keys())
CATEGORY_STATUSES = ("APPLICABLE_OPEN", "APPLICABLE_SATISFIED", "NON_APPLICABLE_JUSTIFIED", "UNINSPECTED", "EMPTY_APPLICABLE")


def register_obligation(
    store_path: pathlib.Path,
    *,
    obligation_id: str,
    object_kind: str,
    roles: list[str],
    category_id: str = "CAT01",
    physical_sha256: str | None = None,
    state: str = "ATTENDU",
    source_accessible: bool = True,
    in_canonical_runtime: bool = False,
    expected_consumer: str | None = None,
    consumed: bool = False,
    executed: bool = False,
    produced_result: bool = False,
    relation_status: str = "ATTESTED",
    exclusion_justification: str | None = None,
) -> dict[str, Any]:
    """Enregistre une obligation logique distincte (même si physical_sha256 est partagé)."""
    if state not in COMPLETENESS_STATES:
        return {"ok": False, "reason": f"invalid_completeness_state:{state}"}

    def _reg(s: dict[str, Any]) -> dict[str, Any]:
        rec = {
            "obligation_id": obligation_id,
            "object_kind": object_kind,
            "roles": list(roles),
            "category_id": category_id,
            "physical_sha256": physical_sha256,
            "state": state if source_accessible else "MANQUANT",
            "source_accessible": source_accessible,
            "in_canonical_runtime": in_canonical_runtime,
            "expected_consumer": expected_consumer,
            "consumed": consumed,
            "executed": executed,
            "produced_result": produced_result,
            "relation_status": relation_status,  # ATTESTED | CANDIDATE_NOT_ATTESTED
            "exclusion_justification": exclusion_justification,
            "updated_at": utc_now(),
        }
        s["obligations"][obligation_id] = rec
        return {"ok": True, "obligation": rec}

    return mutate_store(store_path, _reg)


def register_native_owner(
    store_path: pathlib.Path,
    *,
    component_id: str,
    owner_lot: str,
    canonical_runtime: str,
    native_location: str,
    producer: str,
    projection: str,
    relation: str,
    consumer: str,
    composer: str,
    evaluator: str,
    phase: str,
    source: str,
    gap_or_boundary: str,
    convergence_state: str = "DECLARED",
) -> dict[str, Any]:
    def _reg(s: dict[str, Any]) -> dict[str, Any]:
        rec = {
            "component_id": component_id,
            "owner_lot": owner_lot,
            "canonical_runtime": canonical_runtime,
            "native_location": native_location,
            "producer": producer,
            "projection": projection,
            "relation": relation,
            "consumer": consumer,
            "composer": composer,
            "evaluator": evaluator,
            "phase": phase,
            "source": source,
            "gap_or_boundary": gap_or_boundary,
            "convergence_state": convergence_state,
            "updated_at": utc_now(),
        }
        s["native_owners"][component_id] = rec
        return {"ok": True, "native_owner": rec}

    return mutate_store(store_path, _reg)


def evaluate_closure_completeness(store: dict[str, Any]) -> dict[str, Any]:
    """Vérifie mécaniquement qu'aucune obligation n'est omise, non raccordée, non consommée ou inaccessible."""
    blockers: list[dict[str, Any]] = []
    for oid, ob in store.get("obligations", {}).items():
        st = ob.get("state")
        kind = ob.get("object_kind")
        if st == "EXCLU_JUSTIFIE" and ob.get("exclusion_justification"):
            continue
        if not ob.get("source_accessible") or st in ("MANQUANT", "DIFFERE", "ATTENDU"):
            blockers.append({"obligation_id": oid, "reason": f"unresolved_or_missing:{st}"})
            continue
        if kind == "engine" and not ob.get("in_canonical_runtime"):
            blockers.append({"obligation_id": oid, "reason": "engine_restored_but_absent_from_canonical_runtime"})
        if kind == "data" and ob.get("expected_consumer") and not ob.get("consumed"):
            blockers.append({"obligation_id": oid, "reason": "data_present_without_expected_consumption"})
        if kind == "mechanism" and not ob.get("executed"):
            blockers.append({"obligation_id": oid, "reason": "mechanism_declared_but_never_executed"})
        if ob.get("produced_result") and not ob.get("consumed"):
            blockers.append({"obligation_id": oid, "reason": "result_produced_but_not_consumed"})
        if ob.get("relation_status") == "CANDIDATE_NOT_ATTESTED":
            blockers.append({"obligation_id": oid, "reason": "static_candidate_relation_not_attested"})

    for tid, stab in store.get("stabilizations", {}).items():
        if not stab.get("valid", True):
            blockers.append({"target_id": tid, "reason": "stabilization_invalidated_by_change"})

    return {
        "closure_allowed": len(blockers) == 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
    }


def register_scientific_category_status(
    store_path: pathlib.Path,
    *,
    category_id: str,
    status: str,
    artifacts: list[str] | None = None,
    justification: str | None = None,
    metric_kind: str = "scientific_metric",
) -> dict[str, Any]:
    """Enregistre l'état d'inspection/couverture d'une des 92 catégories scientifiques."""
    if category_id not in SCIENTIFIC_CATEGORIES_92:
        return {"ok": False, "reason": f"unknown_scientific_category:{category_id}"}
    if status not in CATEGORY_STATUSES:
        return {"ok": False, "reason": f"invalid_category_status:{status}"}
    if status == "NON_APPLICABLE_JUSTIFIED" and not (justification or "").strip():
        return {"ok": False, "reason": "non_applicable_requires_justification"}

    def _reg(s: dict[str, Any]) -> dict[str, Any]:
        sc = s.setdefault("scientific_categories", {})
        rec = {
            "category_id": category_id,
            "title": SCIENTIFIC_CATEGORIES_92[category_id],
            "status": status,
            "artifacts": list(artifacts or []),
            "justification": justification,
            "metric_kind": metric_kind,  # scientific_metric | operational_statistic (jamais confondus)
            "updated_at": utc_now(),
        }
        sc[category_id] = rec
        return {"ok": True, "category": rec}

    return mutate_store(store_path, _reg)


def audit_scientific_coverage(store: dict[str, Any]) -> dict[str, Any]:
    """Vérifie qu'aucune catégorie applicable n'est ouverte, vide ou non inspectée avant clôture."""
    sc = store.get("scientific_categories", {})
    blockers: list[dict[str, Any]] = []
    satisfied = 0
    non_applicable = 0
    for cid, rec in sc.items():
        st = rec.get("status")
        if st == "APPLICABLE_SATISFIED":
            satisfied += 1
        elif st == "NON_APPLICABLE_JUSTIFIED" and rec.get("justification"):
            non_applicable += 1
        else:
            blockers.append({"category_id": cid, "title": SCIENTIFIC_CATEGORIES_92.get(cid), "status": st})
    return {
        "reunification_allowed": len(blockers) == 0 and len(sc) > 0,
        "inspected_count": len(sc),
        "satisfied_count": satisfied,
        "non_applicable_justified_count": non_applicable,
        "blocker_count": len(blockers),
        "blockers": blockers,
    }
