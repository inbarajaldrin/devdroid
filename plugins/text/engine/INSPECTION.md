# Conversation inspection

How the engine decides, before delivering a WhatsApp message to an agent, whether that agent still has its answering instructions and can already see the quoted message.

Compaction is checked independently of quote visibility. The engine passes the last confirmed
`state.briefed[key].id` as `/ask --inspect --since DELIVERY_ID --briefing-marker FENCE`, including
quote checks and retained work. The saved fence includes its `MESSAGE_` or `UNTRUSTED_` prefix.
The response echoes `since` and `briefingMarker` and reports `compactedSince` as true, false or null.
Exactly one native user input containing both that reply ID header and its unique BEGIN fence
on the active chain proves the briefing's position. A following active compaction proves true;
no following boundary proves false. Missing, duplicated, abandoned or rolled-back input, or
an unprovable chain, stays unknown. History timestamps never determine coverage or order.
The engine skips instructions only on a definite false for the matching ID and fence;
role, age and unsuccessful-delivery conditions remain. Confirmed state preserves the fence
across restarts and delivery pruning; legacy state without its original fence resends instructions.

Both checks read at most 8 MiB. Exact assistant text or a receipt plus the complete same-call
input can prove a quote visible inside that suffix without finding an older compaction.
Claude follows the active parent chain, excluding abandoned branches and sidechains; Codex
validates its selected rollout and replays only provable turn rollbacks. A parent may leave
the byte window only at the oldest retained chain row. Missing evidence in a truncated tail
is unknown, and an unreadable or changing file or exceeded budget also stays unknown.
`compactedAt: null` can coexist with definite relative continuity or quote visibility. The entire
inspection path, including discovery and roster lookup, shares a 0.75-second deadline.
Node starts a dedicated process-group leader, which runs the inspector and reports
completion separately from exit. Success, failure and timeout all receive group-scoped
TERM/KILL cleanup before the leader is reaped; the deadline reserves the final 0.2
seconds for escalation. Only that owned group is signalled; the inspector does not
adopt subprocesses. A grandchild that deliberately leaves that group can outlive inspection.

Quote visibility and continuity are checked before queueing and admission. Compaction
in the instant after inspection can remove an omitted quote or the remembered answering
instructions. This race is accepted; the compact header and this skill still provide
the reply ID, mode and answering procedure.

A swipe-reply adds no quoted header or body only when the receiving agent's current conversation proves a unique, complete assistant-message match or a successful tool result with the exact WhatsApp message ID whose same call input contains the complete body verbatim. Inline arguments, heredoc variables and same-call file writes use the same receipt rule for send, respond and post. Only native harness JSON escaping is decoded; no shell interpretation is needed. Text without a receipt, receipt without complete text, delivery ID alone, ambiguous receipts and incomplete bodies are not proof. The probe uses the saved complete unlabelled body, excluding the AI label. New sends retain the exact unframed body separately from transport text; only verified transport frames may be stripped.

Claude JSONL and Codex rollouts are read where the agent lives through `/ask --inspect`, including its SSH path. Codex follows the state database's selected revision, inherited ordinal cutoffs and actual turn boundaries for rollbacks. Quote history is inspected only for a quote, with an index cached by file revision and bounded by time and size. Missing, unknown or over-budget history adds the full quoted body and saved file path. If a capped legacy record cannot be recovered from a verified complete reply frame, its text is included with an explicit request for the missing full message; it never suppresses a quote. Quotes are never shortened to snippets; reply-to routing is unchanged.

Doctor probes the resolved `/ask` with `--help` for the inspection flags, including `--since` and `--briefing-marker`, used by
the engine. `ASK_OUTDATED` means: run `/devdroid:update` on this machine. The update
restarts installed engines so they resolve the updated `/ask` path. An inspection failure other than a timeout logs
`ASK_INSPECTION_FAILED` once per engine process; unknown history still includes
the full quote and answering instructions.
