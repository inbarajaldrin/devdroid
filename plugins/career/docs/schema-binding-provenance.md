# Schema binding provenance

A recognized function body is insufficient when its shared regex bindings have
changed. Schema recognition checks the regex members used by each detached
closure and follows import aliases through the existing helper compiler's
canonical import paths. Visible writes, module/function captures, containers,
eager defaults and annotations, class namespaces and active local call paths
cannot silently become pristine imports in the generated program. Inspection
walks AST data; it never imports an original module or invokes its functions.
Deferred annotations remain strings and do not capture regex objects.

Checks apply separately to the raw family, normalized definition, policy and
company lookup. A shared `re.sub` mutation changes Greenhouse's `norm_label`,
`greenhouse_fields`, their merge dependency and company normalization. That raw
bundle, policy and whole lookup capability remain pending: no command, emitted
files, verified proofs or accepted replacements advertise the altered closure.
Replaced global converters and opaque star imports also withhold dependent
claims. A typed unsupported result is not evidence of an operable capability.

Board-only `norm` or lookup drift does not disable the independent raw schema.
Safe alias calls and unrelated bindings remain supported. Components using a
separate source module are preserved; Workable can retain its own public reader
while its affected shared policy is omitted. An unrelated public regex member
write does not disable Ashby's raw compiled-pattern fetch, while changed
`re.sub` normalization cannot advertise its normalized parser or policy.

The guard checks visible bindings of the admitted source closure. Schema and
choice eligibility share the existing import-environment checker in
`site_helper_port.stdlib_shadowed`. It checks direct and package candidates for
every running-interpreter `all_suffixes()` entry, including source, sourceless
bytecode, native extensions and links. Candidates are neither resolved nor
loaded. A candidate with unrecognized bytes cannot become a pristine standard
library import in a detached helper. Schema checks also cover its explicitly
required regex global when a partial source snapshot omits the import.

The guard does not execute unknown initializers or introduce another parser or
loader. Choice keeps its existing opt-in and ordinary answer contract.
Source-node receipts retain the running interpreter's original-node unparse
SHA-256; source module hashes remain the staging protocol's responsibility.

Run the AST-only regression matrix:

```sh
python -m pytest -q plugins/career/tools/test_schema_binding_provenance.py
python -m pytest -q plugins/career/tools/test_schema_import_environment.py
```

These tests forbid subprocesses around rendering and port preparation. They
exercise capability withholding and accepted replacement metadata without
executing an original or generated schema program. Existing public runtime
fixtures are separate evidence and are not required by this matrix.
