# Company agent tool

A company assignment stays active after `/ask` accepts it and after an engine
attempt returns. The full agent can inspect a hold, learn, and intentionally
make another attempt. It finishes the assignment only after examining the real
engine receipt. Agent prose cannot substitute for that receipt.

Use the exact argument prefix and dispatch ID in the assignment:

```sh
python career.py --home WORKSPACE company-work DISPATCH_ID
python career.py --home WORKSPACE company-work DISPATCH_ID --operation receipt
python career.py --home WORKSPACE company-work DISPATCH_ID --attempt-nonce NEW_NONCE
python career.py --home WORKSPACE company-work DISPATCH_ID --operation finish --result-file result.json
```

The result file contains the latest engine attempt's nonce and optional notes
and OpenCLI command suggestions:

```json
{"attempt_nonce":"initial","notes":[],"opencli_commands":[]}
```

An attempt nonce identifies one intentional engine invocation. Reusing it reads
its original receipt. An interrupted invocation remains uncertain and blocks
further attempts. A safe held invocation keeps the current fill request pending
until the agent finishes; it can be followed by a separately named invocation
after its cause is resolved. A submit attempt still consumes the person's exact
current request at the existing guarded browser boundary, independently of the
agent's assignment and notes.

Finishing rechecks the actual receipt, exact company scope and current filled
snapshot. It records notes as data and closes the pending request from the
verified result. It never executes command suggestions or publishes adapter
changes. A confirmed submit is verified against the actual completed request
and application confirmation. Uncertain outcomes retain company ownership.

`work_requests.execute` dispatches through this full-agent loop. It reserves
company/site capacity before sending the assignment and retains it until a
verified nonuncertain result closes the reservation. Every engine attempt
rechecks the exact active reservation. A transport acknowledgement alone does
not finish the request or release capacity. Count-zero pauses new admission;
already owned work follows the role's active-work policy.

After parent process death, repeated request execution reconciles the durable
dispatch and reservation without sending another assignment or invoking the
engine. A queued agent remains active. An interrupted tool or uncertain delivery
retains its admission and needs inspection. Actual finish can close scheduling
after a lost reply without repeating browser work.

These request/transport/engine fixtures prove the owned lifecycle. They do not
establish arbitrary unknown-widget operability or publish adapter suggestions.
