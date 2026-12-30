"""Definitions of the six locally wired agents; registering is separate from granting authority."""
from pathlib import Path
import json
from .mission_execution import HANDLERS

def native_agent_definition(agent_id):
    op,caps,_=HANDLERS[agent_id]
    template=json.loads(Path(__file__).with_name("security_policy_agent.json").read_text(encoding="utf-8"))
    if agent_id=="ag-a0-security-policy-verifier":return template
    template["identite"]={"agent_id":agent_id,"nom":agent_id,"version":"native02-candidate","famille":"A0","role_canonique":"Local deterministic native handler"}
    template["mission"]={"objectif":f"Invoke {agent_id} through the guarded bus","criteres_acceptation":["actual_native_result","receipt_if_completed"]}
    template["capacites"]["capacites_autorisees"]=sorted(caps)
    template["capacites"]["mode_acces"]="READ_ONLY_OR_ISOLATED" if op=="lecture_fichier" else "EXPLICIT_AUTHORITY_REQUIRED"
    template["autorite"]["ecriture_autorisee"]=False  # definition itself does not grant writes
    template["runtime"]["runtime_id"]="tooling-native02-in-process"
    template["entrees"]["schema_entrees"]="tooling/native02/resource-path-and-params/1"
    return template

def native_handler_catalog():
    return [{"agent_id":aid,"required_operation":op,"required_capabilities":sorted(caps),"accepted_params":sorted(keys),"authority_conferred":"NONE","state":"WIRED_CANDIDATE"} for aid,(op,caps,keys) in HANDLERS.items()]
