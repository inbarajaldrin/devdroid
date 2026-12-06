# Company worker transport fixtures

Synthetic identifiers; no live agent output or account data. Shapes follow
`plugins/session-tools/skills/ask/scripts/ask.py` (`persistent_claude_worker`,
`outcome`, `submitting`) and `scripts/codex/send_to_codex_session.py`
(`run_turn`, persistent metadata, `TARGET_BUSY`). Metadata and versioned outcome
are separate files; stdout alone does not prove acceptance. A started session
with unknown acceptance must survive a failed exit without automatic resend.

Tests replace the existing Agents dependency runner at the CLI boundary. They
must not run `/ask`, agents, browser tools, accounts or recruiter actions.

`transition-ask.py` is an external fixture CLI invoked through the real Agents
`message_runner` seam with the actual stock argv. It writes separate metadata
and outcome files. Optional inherited pipe descriptors pause it before either
file is written, allowing actual verified completion, an explicit actor
transition and another role's admission before the old transport reads its ACK.
The fixture has no provider client, account, browser or network capability.
