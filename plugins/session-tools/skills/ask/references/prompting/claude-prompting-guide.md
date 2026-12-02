# Claude Worker Interface

Use the shared [worker brief guidance](prompting-guide.md).

- `claude -p < prompt.txt` runs a one-shot worker; `ask.py --start` starts a persistent session.
- `--append-system-prompt` adds a role without replacing Claude Code's system prompt.
- `--model` and `--effort` select the model and effort.
- `--output-format json` produces JSON; `--json-schema` constrains structured output.
- `claude -p --resume <session-id>` continues a print worker; persistent sessions receive
  follow-ups through `ask.py --session <name-or-id> --prompt-file follow-up.txt`.
