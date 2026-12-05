# Company worker context configuration

Verified on 2026-12-05 against installed Claude Code **2.1.337** using
`claude --version` and `claude --help`. Help advertises
`--autocompact <auto|tokens>` (at least 100k tokens), `--model` and `--effort`.
No agent was launched for this check.

Official sources fetched over HTTPS:

- [Model configuration](https://code.claude.com/docs/en/model-config.md#set-the-auto-compact-window)
- [Environment variables](https://code.claude.com/docs/en/env-vars.md)
- [CLI reference](https://code.claude.com/docs/en/cli-reference.md)

The supported scripted setting is `CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000`.
The environment variable takes precedence over the CLI flag and saved settings.
Claude Code caps the configured auto-compact window at the model's context
capacity. A 200k model cannot gain 400k context from this setting. Current docs
say compaction for the 400k window occurs near 367k tokens; the window reserves
room for operation. Idle compaction can occur sooner. This is a compaction
configuration, not a guarantee that the provider exposes an exactly 400k context
window or that every request stays under 400k tokens.

`CLAUDE_CODE_MAX_OUTPUT_TOKENS` limits generated output and is unrelated to
context capacity. `CLAUDE_CODE_MAX_CONTEXT_TOKENS` corrects capacity assumptions
for gateway/custom model IDs; for recognized model IDs it requires disabling
compaction, so it is not a substitute for the requested bounded compaction
window. No output-token variable, invented CLI context flag, or disabled
compaction is used by company workers.

The parent calls `context_configuration(selected_role)` during explicit role
configuration. Known selected capacity below 400k raises `ROLE_CONTEXT_CAPACITY`
and needs an explicit provider/model decision. Unknown custom-model capacity
stays typed `availability='unknown'`; the user's model choice remains unchanged.
Requested launch configuration and unobserved effective runtime availability are
recorded separately. No hard provider limit is claimed. A callable named Claude
session must receive this environment at startup and preserve it when reopened.
Passing environment to an already running process alone does not reconfigure
that process; stale context choices hold pending an explicit transition.

Codex company workers receive no additional context cap. Neither model names
nor effort levels are chosen by this module.

These are documentation and installed-help checks, not an authenticated provider
capacity check or a live worker test. The fixture suite uses no accounts,
network, browser, recruiter actions, or live agent launches.
