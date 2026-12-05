# Application workers

`WorkerQueue(root, action_callback=..., workflow_factory=...).run(...)` schedules
applications through the configured worker role. The default is three workers,
with one worker on each explicit adapter site. `roles.worker.count` changes the
total; `roles.worker.per_site` accepts a positive integer or `null` for unlimited
same-site work. User role files and merged roles retain their existing precedence.

Limits apply across independent current-request queues and CLI processes using
the same workspace. Separate workspaces have separate capacity. Admission occurs
before constructing the application's workflow. A busy site's pending work does
not prevent another eligible site from taking a free slot.

The workspace's `.private/worker-slots/` contains scheduling metadata and kernel
locks. An active worker holds its slot file open and exclusively locked through
its callback. Unlocked slots are reusable regardless of old metadata. For work
without a durable reservation, capacity is released when the last owning
descriptor closes, including after a crash.
Slots are not inherited across exec. A callback that forks without exec can
retain capacity until its descendant closes the inherited descriptor; the queue
does not free a potentially running descendant's slot. Release does not replay the interrupted
application. Existing request receipts still determine whether that application
needs inspection. Slot files must not be removed while workers are running.

Each batch snapshots its resolved count and per-site limits. A queue with different
limits waits until current slot owners finish before using the changed policy.
Running actions are not interrupted by a configuration change. There is no
arrival-order guarantee between independent queues.

Cancellation stops admission and workflow construction for waiting applications.
Running callbacks receive the existing cancellation event and finish cooperatively.
Exceptions close their FD slots and remain isolated in application receipts.
Active durable company reservations continue to consume capacity until the
parent verifies terminal work and closes them. Waiting
uses checked lock attempts and cancellation events; it creates no browser, agent
session or submission grant.

The opaque `current_request_id` is forwarded unchanged to the action callback.
The queue does not interpret or create authority. `work_requests.execute` remains
the public request-execution entrance and retains its no-replay and uncertain
outcome rules.

`test_worker_queue.py` exercises simultaneous queues, adjustable site limits,
configuration changes, cancellation and separate-process normal/crash release.
`test_work_requests.py` checks the same queue inside real request execution with
fixture workflows. These checks do not perform employer-site actions.

Rows may include an explicit `company_key` for company serialization across
sites and processes. [Durable company admission](company-admission.md) documents
reservation callbacks, token-based FD deduplication, crash reconciliation and
read-only inventory. A company agent ACK or parent FD exit does not release its
active durable reservation.
