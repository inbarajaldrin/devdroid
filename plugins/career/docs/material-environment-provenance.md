# Material helper environment provenance

Function hashes alone do not prove their imported objects are unchanged. Another
name can refer to the same regex module, Path class, copy function, or datetime
binding and mutate it while every recognized helper body stays identical.

Material selection and stage recognition use the shared
`site_helper_port.canonical_environment_bound` AST visitor. Selection protects
regex and Path dependencies; staging also protects shutil and datetime. Imported
aliases, member writes/deletes, captures, containers, eager defaults/annotations,
class scopes, and active initializer calls cannot silently become pristine
imports. Builtin converter aliases are also protected in the expanded profile.
The default regex-only profile remains the schema reader's existing policy.

The expanded visitor proves only bounded static initialization: literal data,
the checked path layout, literal Path construction, and plain type annotations
on declared material helpers. It does not interpret opaque initializer code.
An opaque environment must instead match an explicitly admitted full module
through the existing `_module_binding` checker. The admitted environments are
the captured original module and the two inert material fixtures.

Only `SUBMIT_PERSON` and `SUBMIT_KINDS` assignment RHS values receive neutral
AST markers for this admission comparison, after the existing `ast.literal_eval`
and naming-type checks. Their actual values still drive emitted code, naming
data, and output. Imports, functions, decorators, defaults, calls, roots, and
other constants are never normalized or discarded. Unknown eager initialization
withholds the shared environment even if an unaffected function body still
matches its own hash.

Both gates reuse `stdlib_shadowed`, scanning the original source tree and actual
dependency families. Direct/package source, sourceless, native-extension, and
link candidates are inspected as metadata without loading them. Optional trusted
AST views affect `_module_binding` admission only; raw module hashes, returned
syntax evidence, and import-candidate checks retain the original source.

Canonical import inspection is separate from emitted-import permission. Neither
`_imports`, the pure compiler allowlist, nor runtime helper bodies gain filesystem
imports or execution permissions from this change.

The regression matrix forbids process, exec, and candidate-loader execution for
negative metadata cases. `environment-baseline.json` binds exact rendered and
prepared-port results for the existing e413 code-only snapshot on Python 3.12 and
3.14: material selection/staging, all five schema families, and LinkedIn/Workday
answer DATA remain identical
to the pre-correction outputs. The cache is explicitly selected, never newly
audited or copied. Existing generated data-command tests are separate evidence.

```sh
CAREER_MATERIAL_REVIEW_CACHE=/path/to/existing-code-only-cache \
CAREER_TEST_OPENCLI=/path/to/pinned/opencli \
python -m pytest -q plugins/career/tools/test_material_environment_provenance.py
```

These checks establish renderer eligibility and provenance only. Withheld
capabilities are not operability proof. No source helper is retired, no native
stage profile is widened, and cap4 destination/clock work remains separate.

Opaque initializer limits are explicit: eager IO defaults, stage-function
default mutations through aliases, and changed nonliteral APPLICATIONS setup
can withhold the shared material environment. Direct importable shadows affect
both selection and staging. A bare regular file named `datetime` has no import
suffix/package initializer and leaves pristine outputs identical. Statically
proved independent helper bodies still retain their existing per-operation
binding gates; literal naming data stays available.

Python 3.14 lazily loads its trusted AST unparser. The new test matrix initializes
that tool before installing loader prohibitions; original and candidate loaders,
processes, and execution remain prohibited inside the metadata checks.
