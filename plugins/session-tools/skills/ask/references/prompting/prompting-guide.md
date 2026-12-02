<!-- Adapted from openai/codex-plugin-cc (Apache-2.0). -->
# Worker Briefs

Brief either worker like a capable colleague joining the project without its history.
Give it the goal, context and authority it needs to finish the work.

- State the task, what done looks like and why it matters.
- Give relevant paths, measured facts and constraints with their reasons. Distinguish
  evidence from hypotheses; ask the worker to read before making claims and verify its result.
- State the scope of existing authorization, including where it may write. A review-only
  brief stays read-only; a request to fix findings authorizes those fixes. Actions affecting
  other people keep the owner's approval. Never ask a worker to enter passwords or codes
  or expose secrets.
- Let the worker choose its method and continue authorized work. Ask for clarification when
  missing information changes correctness or authority, rather than for routine choices.
- Describe the output you need: result, evidence and anything left unresolved. For long
  tasks, ask for brief progress updates and durable state so work can survive compaction.
- Keep the brief as short as the task allows. Use headings or consistent XML tags for long
  material, and examples when they clarify the desired output. Use steps when order matters.

Both harnesses use this guidance. Their command interfaces are described in
[Claude](claude-prompting-guide.md) and [Codex](gpt-prompting-guide.md).
Optional [blocks](prompt-blocks.md), [recipes](prompt-recipes.md) and
[anti-patterns](prompt-antipatterns.md) apply to either worker.
