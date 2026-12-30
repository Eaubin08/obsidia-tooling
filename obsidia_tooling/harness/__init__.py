"""Reusable native Harness components. Explicit imports; no execution on import."""
from importlib import import_module

_MODULES = {'referentiel': 'legacy.LOT02_REFERENTIEL_INTER_IA_20261229.outils.referentiel', 'git': 'legacy.LOT03_DISCIPLINE_GIT_INTER_IA_20261229.moteur.lot03_git', 'patrimony': 'legacy.LOT04_PATRIMOINE_INTER_IA_20261229.moteur.lot04_registry', 'projects': 'legacy.LOT05_CHANTIERS_INTER_IA_20261229.moteur.lot05_chantiers', 'persistence': 'legacy.LOT06_PERSISTANCE_INTER_IA_20261229.moteur.lot06_reprise', 'routing': 'legacy.LOT07_ROUTAGE_MODELES_INTER_IA_20261229.moteur.lot07_routage', 'telemetry': 'legacy.LOT07_BIS_TELEMETRIE_INTER_IA_20261229.moteur.telemetrie'}
def __getattr__(name):
    if name not in _MODULES:
        raise AttributeError(name)
    mod = import_module("." + _MODULES[name], __name__)
    globals()[name] = mod
    return mod
