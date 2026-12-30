# NATIVE-02: actual local A0 mission bus, candidate

NATIVE-01 must already be applied. Use a dedicated interpreter with cryptography
available (the existing optional harness-crypto extra). No installation, model call,
Git commit or push is performed automatically.

The historical LOT09 bus is ported into agents.runtime; its mission execution and
verification now call agents.mission_execution. Native LOT11/12/14 dispatchers are
ported as reusable implementation functions; they are not an authorization boundary.
The original native execution_boundary is adapted to the bundled LOT08 verifier,
the live policy and in-process dispatch. There is no child process for mission
execution. The sole supported mission entry is agents.mission_bus.execute_authorized.
It requires three distinct explicit control stores, a live authority, matching PRE,
bound context, capability and worker, plus the same gate contract as LOT10.
A permit and persistent execution claim are required. No receipt is issued for
a rejected/uncertain handler result. No automatic retry of a claimed effect.
Only six handlers are enabled (catalog.native_handler_catalog). Other A0 functions
are preserved but not yet admitted on this bus; A1/A2/A3 return HOLD, not a fake
success or provider request. Raw output is mode A only.

The mission entrees field must contain resource_path and optional params.
Each handler has explicit operation/capability/parameter requirements. The registry
and capability records must be registered before execution. native_agent_definition
provides candidate declaration data; it does not confer authority, register capabilities,
or mark a handler qualified. The authority must be external to these agents.
The security verifier uses actual policy and file SHA256 results, not the historical
SUCCESS placeholder. Integrity verification, phase checks, completeness, obligation
registration and raw IO are actual native calls.

This is not an OS sandbox, cryptographic trust service or proof of arbitrary Python
caller isolation. Trusted local control stores and code are prerequisites; private
Python functions are not a security boundary against a hostile interpreter.
Receipts bind actual result content, but not an external signature. Filesystem
race resistance and cross-store transactional crash recovery are not established.
An uncertain claim requires reconciliation; do not unlock/replay it automatically.
The two-process concurrency qualification uses separate interpreters with shared
stores and verifies one invocation and one durable obligation. It is not a WMI
negative-process proof; the path is deliberately in-process.
