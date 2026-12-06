# Historical company result recovery

`CompanyWorkers.recover_result` is a backend entrance for the trusted parent to
reconcile an existing actual terminal outcome after execution preferences became
stale. It does not grant new scope, admission, observation, learning, provider
operation, engine attempt or submission. It is not an agent company-work
operation. Parent public person routes and the actual broker verifier remain
separate integrations.

```python
# Parent holds its existing engine-attempt gate and has verified the person's
# exact recovery plan. It provides an actual proof verifier, not model output.
saved = workers.receipt(dispatch_id)
final = workers.recover_result(saved['scope'], result,
                               verify_recovery=verify_actual_terminal)
# Parent closes only the exact matching reservation after durable verification
# and result projection; the sidecar never closes admission itself.
```

`verify_recovery(scope, result)` is a trusted callback selected by the parent. It
receives deep copies of the exact saved scope and result, and must return the
actual terminal work receipt as a dict. Allowed observed states are `filled`,
`submitted`, `completed`, `held`, `cancelled`. The sidecar maps filled/submitted
to completed in its assignment record, preserving the original work receipt.
A boolean, prose, incomplete receipt, unknown state or `uncertain` refuses with
`COMPANY_RESULT_UNVERIFIED`. The callback is the actual evidence authority; a
dict's shape alone does not prove a terminal outcome. Never pass through the
agent's claim as the verifier's return value.

The parent must own all of these checks before returning that receipt:

- The engine-attempt gate is held, no engine is in flight, and the latest exact
  actual receipt belongs to this scope, nonce, request, application and action.
- Fresh settings-loaded Workflow material verification and fill/review/current
  request snapshot proof still match the historical filled outcome, or the exact
  actual confirmed submission receipt proves the final action. Read stored
  material receipts and current bytes; do not prepare or regenerate anything.
- Request membership, cancellation, supersession and final-action state are
  resolved correctly. A historical result cannot make an old request current or
  restore cancelled tool permission.
- The exact active durable reservation and captured admission policy still
  belong to this scope, and the parent has actual person confirmation of its
  exact recovery plan. The callback may refuse any stale or unsettled proof.

The parent acquires the engine gate before entering this sidecar method. The
verifier runs under the existing company gate and must not reenter CompanyWorkers.
It performs no native IO, Ask dispatch or engine work. A callback exception
retains ownership; a typed parent refusal retains its code in the saved record.

The sidecar requires every saved opaque scope field to match exactly, the same
active company owner, the same private epoch for version 2 records, and the
current owned record's exact company key/revision and site before and after the
parent verifier. These checks do not promise atomicity with external record
edits after verification. It skips ONLY the
current execution-preference comparison for this historical terminal check.
The actor selection, semantic snapshot, epoch, name, session and captured scope
are not rewritten. No preference migration, new context configuration, browser
grant, approval clearing or Questions/Q6 resolution is implied. Ordinary
`record_result`, `_live`, dispatch and tool scope retain their existing gates.

Both result entrances use the SAME result validation, journal and pointer-release
implementation. The event remains `result` with exact `scope`, input `result`
and actual `work_receipt`. The actual result is persisted and the synchronous
parent journal callback completes before the company active pointer clears.
Failed projection preserves the active pointer and actual receipt. Both ordinary
`record_result` and recovery refuse a recorded `COMPANY_JOURNAL_CALLBACK` before
duplicate-result handling; repeating ordinary finish cannot close admission or
replay the callback.
A previously recorded terminal result with an uncleared active pointer gives
`COMPANY_RESULT_RECORDED` for inspection, not an assumed projection success.

Closed or replaced scopes have no active recovery authority:
`COMPANY_SCOPE_INACTIVE` refuses another recovery. Read `receipt` to reconcile
a lost reply; it does not issue fresh terminal authority or modify a newer
active pointer. Ordinary `record_result` retains its existing idempotent duplicate
and conflicting-result behavior. Parent reservation/result projection recovery
after an already recorded terminal result requires its own actual inspection;
the sidecar does not assume the missing publication step succeeded.

Unknown ACK without an actual terminal result stays uncertain and owned.
An uncertain actual receipt also stays uncertain across refused recovery; a
later independently verified nonuncertain actual outcome can reconcile it.
No path resends the assignment, repeats a nonce, infers completion from FD/PID
loss, releases a reservation or creates submit authority. A stale filled proof
returns held with its precise material/snapshot refusal and retains the actual
historical engine receipt for inspection. It is not reported ready.

## Fixture proof

```sh
python -m pytest -q plugins/career/tools/test_company_recovery.py \
  plugins/career/tools/test_company_transitions.py \
  plugins/career/tools/test_company_workers.py plugins/career/tools/test_company_work.py
```

Use a disposable environment with the declared development requirements.
Fixtures exercise both providers, exact scope/epoch/company/site refusals,
missing/uncertain proof, parent refusals, result journal failure, known terminal
inspection and unchanged ordinary result gates. The actual CompanyWork engine
and its existing actual-receipt verifier are exercised with local browser/CLI
doubles: changed preferences can reconcile a proven filled receipt; changed
actual source bytes hold it without extra engine calls, writes or submission.
The external stock-shaped CLI fixture also delays old metadata until after
historical recovery, explicit transition and newer role admission. These prove
the sidecar seam, not parent public person routing or the complete production
recovery verifier. No Chrome, provider agent, account, network or original source
Career execution is used.
