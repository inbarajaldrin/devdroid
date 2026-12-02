<!-- Adapted from openai/codex-plugin-cc (Apache-2.0). -->
# Codex Worker Interface

Use the shared [worker brief guidance](prompting-guide.md).

- `codex exec - < prompt.txt` runs a one-shot worker; `ask.py --codex --start` starts
  a persistent thread.
- `-m` selects the model; reasoning effort uses the harness's configuration.
- `-o` saves the final reply; `--json` streams events; `--output-schema` constrains
  structured output, including `schemas/review-output.schema.json` for reviews.
- `codex review` reviews local git changes. Use `codex exec` with
  `prompts/adversarial-review.md` for a review with a custom brief.
- `codex exec resume <thread-id>` continues a one-shot worker; persistent threads receive
  follow-ups through `ask.py --codex --session <name-or-id> --prompt-file follow-up.txt`,
  adding `--steer` while a turn is active.
