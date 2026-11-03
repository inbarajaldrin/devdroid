<!-- Adapted from openai/codex-plugin-cc (Apache-2.0). -->
# GPT Result Handling Guide

When presenting GPT output to the user:

- Preserve the verdict, summary, findings, and next steps structure.
- For review output, present findings first and keep them ordered by severity.
- Use the file paths and line numbers exactly as GPT reports them.
- Preserve evidence boundaries. If GPT marked something as an inference, uncertainty, or follow-up question, keep that distinction.
- Preserve output sections when the prompt asked for them, such as observed facts, inferences, open questions, touched files, or next steps.
- If there are no findings, say that explicitly and keep the residual-risk note brief.
- If GPT made edits (write mode), say so explicitly and list the touched files.
- For task delegation, do not turn a failed or incomplete GPT run into a Claude-side implementation attempt. Report the failure and stop.
- If GPT was never successfully invoked (codex exec failed), do not generate a substitute answer.
- CRITICAL: After presenting review findings, STOP. Do not make any code changes. Do not fix any issues. You MUST explicitly ask the user which issues, if any, they want fixed before touching a single file. Auto-applying fixes from a review is strictly forbidden, even if the fix is obvious.
- If the output is malformed or the run failed, include the most actionable stderr lines and stop there instead of guessing.
- If setup or authentication is required, tell the user to run `codex login` and do not improvise alternate auth flows.
