# Source-stage material freshness

`Workflow.material_digest(record)` includes `source_stages` only for an explicit
`source-stage` choice in resume, portfolio or cover_letter and a concrete posting
record with its id. Each value comes from the existing
`application_materials.stage_fingerprint(workflow,record,role)` entrance.

Before preparation, the helper returns configuration/target intent. This does
not prove a source file, owned projection or ready material. After preparation,
it verifies the saved decision and its current source, installed closure and
owned object/projection relation. It does not rerun the selection VM, prepare,
copy, refresh metadata or advance a projection. Repeated digest reads therefore
do not change an owned preparation's identity or filesystem evidence.

`CurrentRequests.snapshot` and `validate` already consume the material digest.
Their existing comparison now covers the configured stage proof. Changed source
bytes/aliases, consumed negative observations, readsets and projections refuse
the old request without preparing replacement bytes or mutating its evidence.
Previously published objects remain unchanged.

Ordinary ready and source-policy choices retain the existing payload and
`source_policies` behavior; no empty `source_stages` key is inserted. Calls
without a concrete posting do not claim a stage proof.

Fixture proof:

```
CAREER_TEST_OPENCLI=/tmp/career-adapter-opencli/node_modules/@jackwener/opencli \
  /tmp/career-day-test-venv/bin/python -m pytest -q \
  plugins/career/tools/test_source_stage_workflow.py
```

These tests use the installed public OpenCLI entrance, full recognized fixture
source bodies, native temporary files, the real Workflow preparer/fill path and
CurrentRequests with a fixture browser. They use no Chrome or real accounts and
make no final-click, current-request schema, whole-helper retirement or catalog
claim. Native stage profile and admission limits remain in
[source-stage-native.md](source-stage-native.md).
