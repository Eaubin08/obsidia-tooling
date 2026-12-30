"""obsidia-tooling — Generic heritage indexing, AST/SHA-256 comparison & batch copy core."""
from obsidia_tooling.heritage import (
    AST_CACHE_VERSION,
    analyze_structural_reunification,
    ast_structural_summary,
    build_reunification_queue,
    build_runtime_snapshot,
    classify_dependencies,
    classify_heritage_role,
    compute_heritage_coverage_report,
    compute_inter_pack_candidates,
    compute_provenance_map,
    copy_faithful_batch,
    extract_attested_import_edges,
    refresh_coverage_against_snapshot,
    scan_heritage_source,
    verify_manifest_replay,
)

__version__ = "0.4.8"

__all__ = [
    "AST_CACHE_VERSION",
    "__version__",
    "analyze_structural_reunification",
    "ast_structural_summary",
    "build_reunification_queue",
    "build_runtime_snapshot",
    "classify_dependencies",
    "classify_heritage_role",
    "compute_heritage_coverage_report",
    "compute_inter_pack_candidates",
    "compute_provenance_map",
    "copy_faithful_batch",
    "extract_attested_import_edges",
    "refresh_coverage_against_snapshot",
    "scan_heritage_source",
    "verify_manifest_replay",
]
