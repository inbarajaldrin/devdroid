# Normalized public definition fixtures

`source-schema --public-core URL --helper core-schema --input JSON` uses the
same public readers as the original helper entrances. It uses no account or
browser. The injected publicFetch fixture records every request; no test calls
an employer or imports a source module.

The input is an object with `url` and optional `record_url`, `board`, and
`page_fields`. `record_url` is the caller's already resolved application URL;
the command never finds it in a workspace. Greenhouse uses it only if the first
URL has no board/job reference. Ashby uses it after a failed first fetch.
Custom-domain Greenhouse links need the explicit board token. Missing references
are unavailable, and never trigger a guessed endpoint.

An available result has the complete normalized definition, including required
fields absent from the page. Its fields contain `key`, `label`, `required`,
string `options`, and an optional `ats_type`. They contain no native selectors
or write proof. `unavailable` means a supported definition could not be read;
`unsupported` means no recognized normalized definition is offered. Both use
`fields:null`. An explicitly read empty definition uses `available` with `[]`.
SmartRecruiters' one-click routing helper is unsupported as a definition.

Without observed page fields, `api_only` is null. With a Greenhouse or Ashby page
read, `api_only` contains the normalized unmatched definitions, and `page_fields`
and `merge` expose the legacy merge on a copy. Greenhouse matches key first,
then normalized label, and copies API options only into an empty option field
of an option-capable kind. Ashby matches exact keys, updates required/blank
label/ATS type, and appends absent definitions as `kind:unknown`, with no native
selector. Neither result supplies authority to fill or submit.

The additional Python fixtures are AST data with an import-time tripwire.
Only recognized selected parser definitions are emitted into the isolated
stdlib parser. The Ashby prefill definition gates its merge branch but is
never emitted or retired as a whole helper. Generic field identity, complete
step coverage, required-gap checks and final guards belong to the core caller.
