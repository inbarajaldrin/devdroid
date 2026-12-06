# Current policy references for source staging

Saved source-stage verification checks two independent inputs: the source AST's
actual reads, and the current references declared by an enabled material policy.
An argument fast path may leave `resume_source` unread by the source function;
that does not remove a configured `distinct_from` dependency.

Preparation and verification use one stage-policy view. Only declared references
are resolved. Exact record-link/origin associations, admitted virtual lookups and
validated owned projections supply native identities. Unresolved links and
unbound virtual namespaces hold visibly. Other physical references keep the
existing core resolver semantics. No inverse prefix, filename or equal-byte
identity inference is used, and the actual record remains unchanged.

A linked origin is checked against the source literal's resolved canonical
origin using the same association validator as ordinary source selection.
Equal bytes do not establish that association. An active alias may be relative
when its source literal has an admitted absolute identity. A relative or missing
source literal without a saved resolver proof is a visible
`SOURCE_MATERIAL_CHANGED` hold; the policy view does not duplicate the source's
CAREER/HARNESS/CWD resolution order or execute a selection VM to guess it.

The existing `_constraints` evaluates both the saved full staging body's actual
input and the owned output. This matters when B has bytes equal to an existing
object copied from A: the object's historical alias remains A, while an exclusion
of the current input B must still apply. The shared selected-path helper retains
the existing record, ready-choice and global-resume precedence for `resume`.

For enabled, nonempty `distinct_from`, a verified fingerprint includes
`policy_references` containing only the declared raw current values. The mapped
policy view is private to validation. Changing even a still-allowed declared
reference changes the current-request material digest. No empty key is added
for disabled policies or policies without declared references. Source read
telemetry and original object policy identities remain unchanged.

Policy reference observations and constraint IO finish before the final source
and named-association checks. Validation does not run the selection VM, prepare
another object, advance a projection or rewrite a current request. These changes
do not establish final-click, whole-helper retirement or catalog completeness.

Fixture command (public OpenCLI plus native temporary files, no Chrome):

```
CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
  /tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_source_stage_current_policy.py
```
