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

The tool supplies the guarded engine and receipt loop. Adapter publication and
durable scheduler admission are separate integrations; this interface alone
does not establish unknown-widget operability or admission across process death.
