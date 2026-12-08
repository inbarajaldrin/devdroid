# Company worker context and effort

Checked on 2026-12-08 against installed Claude Code **2.1.339** (`claude --help`)
and the official docs:

- [Model configuration: set the auto-compact window](https://code.claude.com/docs/en/model-config.md#set-the-auto-compact-window)
- [Environment variables](https://code.claude.com/docs/en/env-vars.md)
- [Agent view and background sessions](https://code.claude.com/docs/en/agent-view.md)

No agent was launched for this check.

## What Claude Code offers

There is no option that sets a recognized model's context window to an exact
size. The closest real setting is the auto-compact window: how full the context
may get before Claude Code compacts the conversation. It can be set four ways;
the strongest wins:

1. `CLAUDE_CODE_AUTO_COMPACT_WINDOW` (a token count such as `400000`; a bare
   `400` means 400 tokens),
2. the `--autocompact 400k` flag,
3. a top-level `autoCompactWindow` setting in a higher settings scope, which beats
   a per-model `modelSettings` window saved in user settings,
4. `/autocompact`, saved per model in user settings.

Claude Code caps the window at the model's own context window, so 400k needs a
model with a 1M window (Opus 4.7 and later, Sonnet 5 and later, Haiku 5.5 and the
Fable models by default; Opus 4.6 and Sonnet 4.6 only as their `[1m]` variant).
On those models `auto` is already 400k and compacts near 367k tokens.
`CLAUDE_CODE_MAX_CONTEXT_TOKENS` only corrects gateway or custom model IDs and,
for recognized IDs, needs compaction switched off, so it is not used.
`CLAUDE_CODE_MAX_OUTPUT_TOKENS` limits output only.

Effort: `CLAUDE_CODE_EFFORT_LEVEL` (`low`, `medium`, `high`, `xhigh`, `max`)
takes precedence over `--effort`, `/effort` and saved `effortLevel`/`modelSettings`.

## How a worker is launched

/ask starts a named Claude worker with `claude --bg`. A background session runs
under Claude Code's supervisor. The docs list the few shell variables that reach
it (`PATH`, the provider choice, `ANTHROPIC_DEFAULT_*_MODEL`,
`CLAUDE_CODE_EXTRA_BODY`); an exported `CLAUDE_CODE_AUTO_COMPACT_WINDOW` is not
among them. /ask also passes `--effort` only to Codex, not to Claude. A person's
own saved per-model windows (for example `autoCompactWindow: 1000000` written by
`/autocompact 1M`) would otherwise apply.

The docs do say a background session reads the project settings of the folder it
runs in, including their `env` block. So `Agents` starts each new named Claude
session in its own private folder, `<identity state path>.home/`, holding
`.claude/settings.json`:

```json
{"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "400000", "CLAUDE_CODE_EFFORT_LEVEL": "<chosen effort>"},
 "autoCompactWindow": 400000,
 "permissions": {"additionalDirectories": ["<workspace>"]}}
```

The folder is saved with the session (`home` in its identity file) and reused
when the session is messaged again. A session started before this change keeps
the folder it was started in. The `env -u ... CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000`
prefix on the /ask call stays, in case the variable does reach the session. An
effort outside the five values above is refused (`ROLE_EFFORT`) for named Claude
sessions rather than dropped.

## The coordinator

The coordinator is the only other role /ask starts, and it must keep the
workspace as its working folder, so it gets no private folder. Its effort goes
into the workspace's local project settings instead, `.claude/settings.local.json`:

```json
{"effortLevel": "<chosen effort>"}
```

Local project settings outrank a level saved in user settings, including a
per-model `modelSettings` level saved by `/effort`, so a background session there
runs at the chosen effort. This is the `effortLevel` key, not
`CLAUDE_CODE_EFFORT_LEVEL` in an `env` block: the variable would also override
`--effort` for every other Claude started there, while the key leaves `--effort`
in charge, so the roles career starts with their own flag keep their effort. A
person who opens Claude in the workspace by hand starts at the coordinator's
effort unless they pick another. The key takes `low`, `medium`, `high` or
`xhigh`; `max` cannot be saved in settings, so with `max` career removes the key
it wrote and Claude uses the model's default. Career changes only the key it wrote
(recorded in `.private/coordinator-effort.json`) and keeps any other settings in
that file. The coordinator gets no 400k window setting; only company workers do.
A coordinator on another host (`host` in the coordinator setting) is unchanged.

Codex workers get no extra cap and no settings folder; /ask passes their model
and `--effort` to Codex directly.

## Configuration checks

`roles.context_configuration(selected_role)` validates the choice at configuration
time. Known `model_context_tokens` below 400000 raises `ROLE_CONTEXT_CAPACITY` and
needs an explicit model decision. Unknown capacity keeps the user's model choice
and reports `availability='unknown'`. The requested window is recorded; the
effective window of a live session is reported as `unobserved`, because career
never reads a running session's setting. A changed context choice holds an active
company session for an explicit transition; messaging a running process cannot
change its settings.

What was not checked: no Claude session was started, so the effective window was
not read back with `/autocompact` inside a real worker. To check one by hand,
`claude attach <session>` and run `/autocompact` with no value.
