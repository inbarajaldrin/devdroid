<!-- Adapted from openai/codex-plugin-cc (Apache-2.0). -->
# Result Handling Guide

When presenting another agent's output (a Claude or Codex worker) to the user:

- Preserve the verdict, summary, findings, and next steps structure.
- For review output, present findings first and keep them ordered by severity.
- Use the file paths and line numbers exactly as the worker reports them.
- Preserve evidence boundaries. If the worker marked something as an inference, uncertainty, or follow-up question, keep that distinction.
- Preserve output sections when the prompt asked for them, such as observed facts, inferences, open questions, touched files, or next steps.
- If there are no findings, say that explicitly and keep the residual-risk note brief.
- If the worker made edits, say so explicitly and list the touched files.
- When a worker fails or returns incomplete or malformed output, report what failed and preserve uncertainty. Continue the user's authorized task yourself or through a worker when possible; stop when completion needs input or permission the user has not provided.
- A failed invocation supplies no worker verdict. If you continue independently within the user's scope, identify your own findings and evidence.
- A review-only request authorizes reporting findings. Fix findings when the user's task already authorizes those fixes; ask before expanding that scope. Actions affecting other people still need the owner's approval.
- Include actionable error details without exposing secrets; do not invent missing results.
- If setup or authentication is required, tell the user to run `claude auth login` (Claude) or `codex login` (Codex) and do not improvise alternate auth flows.
