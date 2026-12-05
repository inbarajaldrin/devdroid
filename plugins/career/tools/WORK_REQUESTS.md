# Current request execution

`work_requests.execute(root, request_id, *, workflow_factory=None, queue=None)`
executes one existing opaque `CurrentRequests` ID. It returns a durable,
JSON-safe receipt. It never issues an ID, reconstructs authority from an older
ruling, starts another agent as a fallback, or retries an attempted application.

The default queue is the real `WorkerQueue`, using the worker's configured
count and per-site limit. `queue`, when supplied, is a constructor with the
same `root`, `action_callback`, and `workflow_factory` arguments. It is not a
preconfigured queue instance. `workflow_factory(application)` returns a
separate `Workflow(root, posting_id=application['id'])` for each application.
The default factory constructs exactly that Workflow. Fixture factories inject
external browser, agent and notification adapters into the real Workflow.

## Execution

- `fill`: validate the current pending selection, then dispatch `fill` only.
  Successful fills return `state: filled, needs_preview: true`. Pending personal
  review does not turn a two-tap fill into a failed application.
- `submit`: validate the exact request snapshot. Bind the application's owned
  active context, or dispatch `resume-approved` with the request's exact fill
  and review digests when that context is missing. Validate again and dispatch
  `submit` with the unchanged `current_request_id`.
- `apply`: fill, validate exact proposed content and material, then approve
  unchanged boxes and the exact fill using the current request's person source.
  New unanswered questions hold the application. Reviewer warnings/blocks hold
  when `review_policy.reviewer_flags` is true (default); the workflow and daily
  hold entrance retain the user's other review choices. Validate again and
  submit using the same ID. New or changed answers never acquire authority.

Only `Workflow.submit` claims submission authority and records submit intent.
The executor never claims a request ahead of the guarded final action. A claimed
request, existing attempt or uncertain outcome cannot reopen or re-submit.
One worker's refusal does not prevent unrelated queued applications completing.

Every new fill/review observation calls `onboarding.record_learning` before
automatic box decisions. Missing facts/open form questions and original
warning/block flags are recorded even when filling stops for an answer.
Observations for an application retain any previous true value on a later
fill. This writes only private learning state; it does not select one-tap mode
or change runtime role settings. An observation persistence error is visible
as `learning_error` and does not become an additional submission policy.

## Receipts and interruption

Files live under `.private/work-requests/<request_id>/`:

- `receipt.json` contains the request ID, intent, summary state, queue policy
  and ordered application receipts.
- `applications/<id>.json` records each application's phase before browser work
  and its observed result afterward.
- `.workflow.lock` prevents concurrent execution of the same request.

Application states are `filled`, `submitted`, `held`, `uncertain`, or
`cancelled`. Summary states are `completed`, `partial`, `held`, or `uncertain`.
Receipts contain typed error codes and generic instructions; dependency errors
and page contents are not copied into error messages.

A repeat call returns the existing receipt without constructing workflows or
running workers. After an interruption, unfinished work is marked held or
uncertain for inspection; it is never replayed. A new user action must issue a
new request. A corrupt receipt refuses execution instead of treating the ID
as unused. No receipt grants submission authority of its own.

From the repository root, run the fixture proof with:

```sh
python3 -m pytest plugins/career/tools/test_work_requests.py -q
```

The tests use the actual queue, request ledger, per-application Workflow,
approval gates and submission receipts, with external browser and agent
adapters replaced by fixtures. They do not contact employers, sign-in accounts,
messaging services or a phone.
