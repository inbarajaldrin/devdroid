# Associate an observed intake posting

Forwarding a URL creates untrusted source data. It does not select a company,
request a fill, wake an agent or authorize submission. A saved onboarding
`tour.job` answer is also data: a person explicitly forwards that URL through
the normal intake entrance when they want to use it.

The existing add contract is unchanged:

```http
POST /api/intake
{"url":"https://platform.example.org/jobs/fresh","channel":"forwarded"}
```

The independently enabled channel returns `state: accepted` or `duplicate`
with `posting_id`. Retry the same original URL after an uncertain response.
Redirect and application URL deduplication use the existing intake rules; no
new action UUID is required. Newly forwarded records remain `untrusted: true`
and initially have no inferred company login or application adapter.

## Read detail, then choose routing

The additive Python interfaces are:

```python
shown = intake.detail(workflow, posting_id,
    adapter=chosen_discovery_adapter,
    arguments=[current_intake_url],
    adapter_company=chosen_discovery_layer)  # Optional.

# Present shown.observed and shown.companies as separate data. The person's
# explicit company/login/observed-URL-field choice then calls:
result = intake.associate(workflow, posting_id,
    detail_id=shown['id'], seen=shown['seen'],
    company_key=chosen_existing_company_key, site=chosen_company_login,
    application_url_field='external_url', by='web')
```

`detail` invokes the selected adapter's actual `detail` command, which must
declare `access: read`. Arguments must explicitly include the current intake URL
(or its original submitted URL); the module does not invent a platform query or
derive an identifier from a hostname. The command must return one observed object
or exactly one row, optionally in the existing `{ok: true, data: ...}` envelope.
An observed title is required. The selected application URL field must exist in
that row and contain a safe public HTTPS URL; no source field is guessed.

The private server capture at `.private/intake-details/ID.json` retains the
actual result and adapter knowledge, original record URL and digest, observed
row, and current configured company choices. `seen` seals that data. The source
read happens outside workspace locks, then record, knowledge and company choices
are checked again before the capture is saved. Its ID and digest identify data,
and cannot be used as a CurrentRequests action.

Association selects exactly one existing company row by its configured id/key
or exact name. The chosen `site` must equal that row's login. The row must declare
its application adapter. No company configuration is created or overwritten.
If company choices are missing, configure them through the existing personal
Targets/setup entrance before reading a new detail capture.

The discovery adapter and application adapter are independent. For example,
Handshake may supply a detail row while the person's chosen company uses a
different ATS adapter. The record's `adapter`, optional company/application
layers, `login` and `site` come only from that selected configured company.
The source's observed company label remains visible separately, including when
it differs from the person's selected row. A source label, brand, filename or
URL hostname cannot silently select ownership or sign-in routing.

The record retains its original intake `url`, `source` and `untrusted: true`.
Existing `source_evidence` is preserved; when absent, it records the actual
discovery adapter and observed row. `intake_association` separately retains the
detail reference, observed company, chosen row, discovery adapter, original
intake/apply URLs, explicitly chosen application URL field and personal surface.
The chosen URL becomes `posting.apply_url`. The record is `enriched` source data,
with no approval or prepared-file claim.

`intake.known_urls(record)` supplies the same recorded URL projection to detail
argument validation and the existing application-key/deduplication machinery.
It includes the current record/application URLs and only the fixed original
intake URLs and selected application URL from sealed association history.
Each new capture carries that complete derived alias data in its `seen` digest.
Reassociation retains the first original URLs and the prior validated association,
so `U → F1 → application A → application B` still recognizes `U` when a later
liveness check redirects it to `F2`. The add operation and its deduplication
algorithm are unchanged.

Association nodes have a closed schema and digest; new nodes also bind their
posting ID and prior node. The original closed association schema remains a valid
leaf. Malformed or changed evidence holds instead of supplying aliases. An extra
alias list, arbitrary source URL field, matching hostname or equal hash cannot
establish an alias. These are recorded identity data, never fill/submit authority.

## Public entrances

```sh
python career.py --home HOME intake detail POSTING_ID \
  --adapter DISCOVERY_ADAPTER --arguments-file arguments.json
python career.py --home HOME intake associate POSTING_ID \
  --detail-id CAPTURE_ID --seen CAPTURE_DIGEST \
  --company-key CONFIGURED_COMPANY_KEY --site CONFIGURED_LOGIN \
  --application-url-field external_url
```

`arguments.json` is the chosen argv array, such as `["https://platform.example.org/jobs/fresh"]`.
Association displays the capture and selection and requires a personal TTY
confirmation. It records `terminal-person`; JSON cannot supply a personal label.

Authenticated phone `/api` and web `/web/api` mounts expose:

```text
POST /intake/detail
{pid, adapter, arguments, adapter_company?}

POST /intake/associate
{pid, detail_id, seen, company_key, site, application_url_field}
```

Authentication precedes record/capture access and source invocation. Association
records the authenticated mount's `phone` or `web` origin. A contradictory `by`
value refuses. Both routes reject extra record, role, grant or completion payloads.
The existing `/intake` add route and phone retry behavior remain unchanged.

## Freshness and owned work

Association accepts only new/enriched, unattempted, unapproved intake records.
It rechecks the sealed capture, actual current record/URL, current source knowledge
and the selected company row before writing. It acquires sorted old/new canonical
company gates before workspace, application, record and request-journal gates.
Existing unsettled requests or active reservations refuse; an already owned
application cannot be silently retargeted. The operation neither calls an actor
nor dispatches work while holding those gates.

After association, the person can use the existing Today fill request, persistent
company worker and final-preview request. Those are separate actions. Association
proof is a data freshness check; it is not fill authority. An initial fill request
currently binds its URL, not every raw `source_evidence` version. Existing final
snapshot, URL and native request guards remain the authority boundary.

The data-only fixtures start with no postings, use public intake and the existing
personal Targets configuration entrance, execute an actual public OpenCLI detail
command and exercise both authenticated mounts and the CLI. They prove no native
fill or final browser effect. Native journey proof is coordinated separately.

```sh
python -m pytest -q -ra tools/test_intake_association.py
```

## Owned native journey fixture

`tools/test_fresh_url_native.py` contains two serial cases. Each starts with a
clean prepared home and explicitly configured interview choices. The caller
forwards its saved tour URL through public intake, reads the discovery adapter's
actual detail command, and personally associates the observed URL with an
existing company. Today and final-preview requests then drive the default
persistent company worker and the stock native browser engine. No posting is
seeded or manually enriched.

The fixture fulfills two synthetic HTTPS origins on its owned CDP target and
blocks other requests. Its employer adapter declares the hashed existing
`fixtures/native-reader.js`, which recognizes the fixture's positive receipt
only after all application fields disappear. A POST or click alone is not a
confirmation. The second case changes the actual URL after a fresh final request
and requires `WRONG_APPLICATION` with no POST.

Run only with the coordinated exclusive browser slot. Point
`CAREER_TOUR_PROOF_DIR` outside pytest's managed temporary directory to retain
actual API responses, work-request envelopes, company-session calls, adapter
files, private application evidence and intercepted requests. Retain the exact
test/helper, core and pinned dependency hashes before launching.

```sh
CAREER_TOUR_PROOF_DIR=/absolute/retained-proof \
  python -m pytest -q -ra tools/test_fresh_url_native.py
```

Only the source HTTP, sign-in grants, notification transport and model/process
boundaries are synthetic. These cases assert no employer authentication, live
service, model-service or personal application effect.
