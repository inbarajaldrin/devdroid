# Finding /ask

Plugins install independently. Each consumer vendors `ask_location.py` and calls
`locate_ask()` (Python) or `locateAsk(env)` from `ask-location.cjs` (Node, using
`python3`). Neither reader imports another plugin or executes the provider.

Lookup stops at the first existing absolute script path:

1. `ASK_SCRIPT`. An invalid explicit override refuses with `ASK_MISSING`; it does
   not fall through. Career maps that error to `DEPENDENCY_MISSING`.
2. `$HOME/.devdroid/ask/location.json`, an owner-only regular file containing
   `{"version":1,"script":"/absolute/path/to/ask.py"}`. A stale, malformed,
   unsupported, symlinked or non-private record falls through.
3. The `session-tools@<marketplace>` installation in
   `$HOME/.claude/plugins/installed_plugins.json`, then
   `${CODEX_HOME:-$HOME/.codex}/plugins/installed_plugins.json`. Both list and
   single-object entries with an absolute `installPath` are accepted. Invalid
   records and missing installations are ignored.

`ask.py` publishes its own resolved path at startup, including `--help`, using
atomic replacement. The directory is `0700`, the file is `0600`, and a symlinked
or foreign-owned `ask` directory refuses publication. An override never changes
what the provider publishes. Importing the module does not publish anything.
To register a source checkout without messaging an agent, run
`python3 /absolute/path/to/ask.py --help`. Installation records allow consumers
to find a newly installed provider before its first run.

Readers do not walk checkouts, marketplace catalogs, sibling skills or user
skill folders. For an unregistered source checkout, run it once or set
`ASK_SCRIPT`. Consumers never write the location record.

Edit the canonical sources in `shared/`, then run
`node scripts/vendor-ask-location.mjs` and
`node plugins/sign-in/scripts/runtime-check.mjs --update`.
`node scripts/vendor-ask-location.mjs --check` verifies all copies. The plugin
test suites enforce byte-for-byte synchronization. Remote probes embed the
vendored reader so they use the same contract without a cross-plugin import.
