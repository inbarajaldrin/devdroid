# Durable company admission

`WorkerQueue` combines existing kernel FD slots with durable company reservations
under the same workspace admission gate. The default remains three workspace
workers and one worker per explicit adapter site. Rows may include an explicit
nonempty `company_key`; these companies serialize across all sites, batches and
processes. Legacy rows keep their existing behavior with no inferred company.

A callable company agent can outlive the parent CLI. Neither a `/ask` ACK nor FD
loss closes its reservation. No PID, time limit, stale metadata or unlocked FD
proves the agent stopped. An active reservation keeps consuming workspace/site
capacity, excludes its company, and retains its captured policy barrier until the
parent records an actual verified terminal nonuncertain result.

## Parent integration

```python
from worker_queue import reserve_company, close_company, company_reservations

# In the parent's dispatch journal callback, inside an already acquired queue lease:
reservation = reserve_company(root, event['scope'])
# This must complete before CompanyWorkers starts /ask delivery.

# In the parent's verified result journal callback, for nonuncertain terminal work:
closed = close_company(root, event['scope'])

# Read-only crash reconciliation (includes active AND closed records):
records = company_reservations(root)
```

The normal queue callback signature stays unchanged. Its current live lease is
available internally on that callback's thread. `reserve_company` refuses outside
this lease, on a different root, on a legacy slot, or with a different explicit
company/site, application, action or opaque current request. The parent forwards
that exact request ID to `WorkerQueue.run`. The full original scope is persisted
unchanged. Admission `policy`
comes from the already owned slot, never current settings or capability fields.
The parent stores this reservation policy outside the execution capability.

`close_company` requires exact equality with the original full scope. It needs no
live parent FD: an actual guarded result may arrive from another process after
the parent exits. Repeated closes are idempotent. Repeated reserves of the same
scope/lease are idempotent, including after closure; closed work never reopens.
One live lease cannot reserve two active dispatches. These helpers grant no engine
or submission authority and do not validate the parent's work-receipt format.
Only the parent's actual result verifier may authorize its close callback.
Uncertain work retains an active reservation; a cancellation request alone does
not close it. An actual verified nonuncertain cancelled receipt may close it.

Before **every** actual engine attempt, the parent tool broker must require an
exact matching active reservation from `company_reservations(root)` together with
the current validated CompanyWorkers scope and CurrentRequests/posting guards.
A closed reservation or inventory entry alone grants no engine authority.

For a crash after reserve but before application-queued projection, read the
inventory and match exact request/application identity in the stored scope.
Inspect `CompanyWorkers.receipt(dispatch_id)` for that exact dispatch. Never
redispatch to discover its state. Inventory validates every active/closed record
through the same scanner as admission, returns copied original records and
creates no directory, lock or file. It never infers FD ownership or worker death.
The listing is a read-only collection of atomic records, not an execution claim.

## Persistence and accounting

Records are `.private/company-admission/<dispatch_id>.json`:

```json
{
  "version": 1,
  "state": "active",
  "scope": {
    "dispatch_id": "opaque-safe-filename",
    "current_request_id": "exact opaque request",
    "application_id": "exact application",
    "action": "fill",
    "company_key": "explicit owned key",
    "company_revision": "owned revision",
    "site": "explicit adapter",
    "selection": {}
  },
  "policy": {"count": 3, "per_site": 1},
  "slot_token": "00000000-0000-4000-8000-000000000001"
}
```

Closed records have `state: "closed"` and a nonempty `closed_at`. File identity is
literal dispatch identity, without slugging or guessing; unsafe filename
components refuse. Writes are atomic and sync the file and reservation directory.
Symlink paths/files, malformed scopes, unknown versions, opaque legacy records
and malformed closed records refuse admission/inventory. They are never assumed
to mean free capacity. Do not remove admission records to release busy work.

Legacy FD metadata remains strict version 1 (`version`, `site`, `count`,
`per_site`). Company FD metadata is strict version 2 with explicit `company_key`
and a generated UUID `slot_token`. The live FD and durable reservation count once
only when the token, company, site and captured policy all match. Matching tokens
with different ownership/policy refuse. Independent durable reservations count
separately; no company-name or legacy-FD guess merges them.

A verified result can close a reservation before ACK readback while its queue
callback still holds the FD. The closed reservation stops counting, but the live
FD continues counting until its callback finishes. Parent FD exit without closure
leaves the active durable reservation counted. Changed limits wait until all
active owners, durable or live, finish under their captured policy. Count zero
pauses new queue admission; existing owned work can close its reservation while
paused. Limits are refreshed before each candidate admission, including pending
work in a running batch. A pause holds those pending rows with `ROLE_DISABLED`
while old captured owners finish. Positive changes still wait for this durable
old-policy barrier after local callbacks drain. Waiting cancellation constructs
no workflow and sends no agent message.

## Fixture checks

`test_company_admission.py` uses real queue leases, files and child CLI processes
with synthetic scopes and callbacks. It checks crash/normal exit retention,
late closure with a live FD, cross-site same-company exclusion, strict token
joins, workspace/site counts, changed-policy barriers, captured policy after a
settings edit, count-zero pause, exact scope checks, invalid/symlink records and
read-only inventory. It launches no agent, account, browser or employer action.
Parent broker tests must exercise real queue reservation callbacks and the real
CompanyWorkers/Agents path with the external CLI boundary injected; fake
completion or copied reservation validators cannot replace that integration.
