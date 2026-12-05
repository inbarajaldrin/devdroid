# Company worker transport fixtures

Synthetic identifiers; no live agent output or account data. Shapes follow
`plugins/session-tools/skills/ask/scripts/ask.py` (`persistent_claude_worker`,
`outcome`, `submitting`) and `scripts/codex/send_to_codex_session.py`
(`run_turn`, persistent metadata, `TARGET_BUSY`). Metadata and versioned outcome
are separate files; stdout alone does not prove acceptance. A started session
with unknown acceptance must survive a failed exit without automatic resend.

Tests replace the existing Agents dependency runner at the CLI boundary. They
must not run `/ask`, agents, browser tools, accounts or recruiter actions.
