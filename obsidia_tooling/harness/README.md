# Harness native integration 01 (candidate, version Tooling unchanged)

The native functions live in the existing obsidia_tooling package; no separate deployment.
All native source hashes and transformed hashes are in native_provenance.json.
Use explicit workspace/store paths; do not use historical CLI defaults (which can target
package directories), or install native provider settings. Historical contract files are
bundled for local use, not asserted to be universal policies.

Public import examples:
    from obsidia_tooling import harness
    from obsidia_tooling.harness import lot12_scheduler, lot12_obligations, lot11_resources
    from obsidia_tooling.harness.context import context_core
    from obsidia_tooling.harness.agents import contracts
    harness.projects.Store(...)  # explicit path
    harness.persistence.Store(...)  # explicit persistence and project paths

LOT02–07: native sibling layout retained; actual registration/persistence/routing,
Git inventory, patrimony and telemetry freshness tested locally. Legacy dynamic
loads retain their original semantics. Provider configuration changes and live
quota collection are not enabled automatically or qualified here.
LOT08 context and LOT09 contracts/storage are in separate namespaces, not merged
with the LOT10 store. LOT09 mission runtime and in-process bridge are wired for six A0 handlers through
the native02 boundary. Native03 adds persistent workflow orchestration of those
handlers; other imported agents are not thereby granted execution authority.
LOT10 native policy, scopes, contracts, persistent anti-replay, lab crypto and
permit primitives are imported. These are not a universal OS enforcement boundary.
Crypto is optional; install the harness-crypto extra in a dedicated environment
only if needed. No production trust infrastructure is claimed.
LOT11 resource booking is a logical reservation, not OS resource enforcement.
LOT12 scheduling, obligations (92 titles, not scientific definitions), guard
and space classification preserve their native behavior. Not an OS sandbox.
LOT14 native optimizer A-F is adapted and qualified by native04. Projections are
lossy views, not evidence. Diagnostic output and protected/unknown artifact types
retain raw context; the local result contains raw text and its UTF-8 SHA-256.
No actual LLM transport is performed. RTK C/D are optional, require explicit local
binary and pinned SHA-256; absent or rejected output falls back to native.
RTK binary itself is not shipped or independently executed in this qualification.
A0 read-only missions permit A/B/E/F; C/D require a separate explicit external
execution policy and are not enabled at the guarded mission boundary. LOT01 source absent from transfer.
Historical variants are preserved outside package; not promoted automatically.
No provider LLM calls or production operations performed by the tests.
This is a candidate, not an authorized release.


Native03 runtime:
    python -B -m obsidia_tooling.harness.self_exploitation --request WORKFLOW.json --create --max-steps 1
    python -B -m obsidia_tooling.harness.self_exploitation --request WORKFLOW.json

WORKFLOW.json contains exactly workspace_root, state_path, plan, lot09_store,
lot10_store, context_store. plan contains workflow_id, chantier_id,
mandate_allowed_natures, steps. Each step contains id, depends_on, local_phase,
operation_nature, request. request is an already authorized native02 request,
without workspace/control-store paths (shared at top level). Existing LOT10
chantier phase is checked before each dispatch; no phase is advanced. Plan and
state paths are bound to this workspace. Completed steps are checked against
their persisted LOT09 receipt/proof on restart. A claim is durable before
dispatch. Uncertain or refused steps block subsequent runs; no automatic replay.
CLI codes: 0 complete, 3 cooperative pause, 2 HOLD.
The workflow is not a new independent runtime or a full port of the historical
18-step lab scenario. It does not yet orchestrate all heritage copy functions,
resource reservations, learning or all historical A0 handlers. The phase check
is not an atomic transaction with concurrent external phase changes, and local
trusted stores are a prerequisite (not a tamper-resistant security boundary).
