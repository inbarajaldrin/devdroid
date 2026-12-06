# Detached stage source fixture

`apply.py` contains full, unchanged function ASTs captured from the code-only
source snapshot. Naming constants are explicit synthetic user data. The fatal
initializer proves that importing the original fixture is forbidden; generation
reads ASTs only. Structural fingerprints are portable across supported Python
unparsers; returned evidence hashes exact `ast.unparse` of the original nodes.

The tests invoke the actual pinned public OpenCLI command and generated isolated
Python interpreter, then inspect predicted mkdir/copy2 order and raw returns.
SHA/size and metadata references in these fixtures are declared DATA tokens,
not live-file byte or metadata attestations. The VM touches no host source,
destination or clock and never executes an effect prefix.

Covered cases include same canonical paths/aliases, equal bytes without metadata
refresh, differing bytes, missing observations after a predicted mkdir,
directory destinations, generic/company naming, original-source refresh,
explicit-argument bypass, unchanged raw lineage, full app_dir/slug/clock and
rel_career behavior. Missing/malformed facts and unknown bodies/imports/global
bindings withhold the new helper or refuse data, preserving the existing
selector when its own source closure remains valid.

No helper is retired. Parent-owned admission, actual bytes, immutable staging,
copy2 metadata semantics and complete source-refresh effects remain pending.
