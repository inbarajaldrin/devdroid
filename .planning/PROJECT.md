# devdroid

## What This Is

`devdroid` is the user's living daily-driver Claude Code platform — a curated marketplace
of skills and plugins (own + recommended upstream) plus the satellite repos those skills
depend on. Designed to be installed by the user across machines and shared with colleagues
in one `/plugin marketplace add` step. Continuously evolving — never "done."

It is **not** a finite-deliverable project. It is the user's personal-product platform for
Claude Code workflows, in the same spirit that dotfiles are a personal-product platform
for shell environments.

## Core Value

**A single command sets up the user's complete Claude Code workflow on a new machine or for a
new colleague.** Everything else is optional polish — if `/plugin marketplace add inbarajaldrin/devdroid`
plus a few `/plugin install` calls reproduces the user's daily-driver setup, the project succeeds.

## Requirements

### Validated

<!-- Shipped and confirmed valuable. -->

(None yet — first migrations pending)

### Active

<!-- Current in-flight work. New items added as discoveries surface. Never closes. -->

**Marketplace + organization:**
- [ ] devdroid repo exists with marketplace.json listing own plugins
- [ ] README with one-command install + sectioned upstream recommendations
- [ ] Each plugin has its own README + license inheritance pattern

**Own plugins (bundled into devdroid):**
- [ ] `devtools` plugin bundling 5+ daily-use skills (browse-chat-history, docs-skill-builder, claude-session-repair, local-plugin-setup, ask-gpt + future)
- [ ] `element-registry` standalone plugin (post-meta-skill refactor)
- [ ] Apple skills bundled (apple-dev-docs, free-tier-ios-signing, ios-sim-ui-inspection) — pending separate analysis pass
- [ ] Web/scraping bucket including scrapfly-docs

**Satellite repos referenced from devdroid:**
- [ ] `voice-mode` repo — unified Claude+Codex voice plugin (replaces claude-voice + codex-voice)
- [ ] `replay-bash` repo — re-execute past Bash commands from session JSONL
- [ ] `element-registry` repo (if extracted from devdroid bundle)

**Skills to author:**
- [ ] `ask-claude` — twin of ask-gpt, invokes Claude CLI from any agent
- [ ] `element-registry-discover` — append discovered patterns to element-registry references
- [ ] `forms-bridge` — decoupled chat UI: agent posts forms, user answers in any UI
- [ ] `discoveries-log` — cross-cutting knowledge capture (debugging methods, conversion tricks, workflow patterns); inspired by browser-harness self-improving pattern
- [ ] `versioning-strategy` — research-grounded skill for picking/applying version schemes; replaces ad-hoc bumps

**Skills to refactor:**
- [ ] `element-registry` — meta-skill refactor (drop framework-specific bias, keep ideology + discovered-only gotchas)
- [ ] `browse-chat-history` — drop stale peekaboo tip, optional progressive-disclosure refactor
- [ ] `claude-session-repair` — path portability + upstream-fix-status check
- [ ] `local-plugin-setup` — slash-command-first updates + backport fuzzydroid lessons
- [ ] `ask-gpt` — drop PaperFlow bias + parameterize model

**Skills to extract from paperflow:**
- [ ] `timetravel` — detour checkpoint pattern, generalized
- [ ] `spawn-teammate` — fresh-context teammate spawning, generalized

**Skills already imported / shipped:**
- [ ] `grill-me` (installed via skills CLI from mattpocock/skills) — keep, document in onboarding
- [ ] `docs-skill-builder` review pass (gold-standard, polish only — update cross-skill refs after fuzzydroid)

**Continuous evolution work:**
- [ ] Onboarding flow that walks new colleagues through install (decide: README + commands, or interactive skill)
- [ ] Updates to existing skills as new gotchas / patterns are discovered
- [ ] Capture new daily-driver tools as the user builds them
- [ ] Retire skills as they become obsolete or absorbed into larger plugins

### Out of Scope

<!-- Genuinely rejected, with reasoning. Per user directive: nothing here is "deferred-but-eventually" — that goes in Active. Out of Scope is for things that will never be in this project. -->

- **Forking other people's plugins** — recommend upstream via README; never proxy through marketplace.json
- **Becoming a multi-user platform** — this is one user's daily-driver setup, sharing is a side effect not a primary product

## Context

**The user's existing toolkit (sources to consolidate):**
- ~10 user-authored skills in `~/.claude/skills/` (browse-chat-history, docs-skill-builder, element-registry, ask-gpt, claude-session-repair, local-plugin-setup, etc.)
- Existing user repos to absorb / refactor: `agents/dev/cli-app/claude-voice`, `agents/dev/cli-app/codex-voice`, `agents/dev/cli-app/agents-chat`
- Existing planning artifacts: `agents/dev/plugins/_planning/_pending/` (15 task specs + CLAUDE.md + interactive HTML staging zone) — survives this project's start
- Sibling shipped repo: `agents/dev/plugins/fuzzydroid` (robotics marketplace, v0.2.0 with `fusion` + `robodocs` plugins; lessons from that build inform devdroid conventions)

**Patterns drawn from prior community work:**
- `anthropics/claude-plugins-official` — Anthropic's own multi-repo split pattern (this project mirrors it)
- `mattpocock/skills` — Matt Pocock-style explicit `skills` array in plugin.json
- `obra/superpowers` — cross-runtime sibling-plugin pattern (`.claude-plugin/` + `.codex-plugin/`)
- `browser-harness` (active local clone) — self-improving append pattern, where the agent files knowledge as it discovers it (drives the `discoveries-log` skill design)

**The user's daily workflow this serves:**
- Cross-domain dev (robotics + iOS + web + docs + plugins + research)
- Heavy Claude Code usage with multiple parallel sessions
- Multiple AI agents (Claude Code, Codex CLI, sometimes Gemini)
- Sharing setups with colleagues regularly enough that "follow these install steps" is friction

## Constraints

- **GitHub account**: stay personal (`inbarajaldrin/`), not a new org. Org migration possible later via `gh repo transfer` (non-destructive).
- **Tech stack**: Python (matches existing claude-voice / codex-voice / agents-chat / browse-chat-history). Avoid Node/TypeScript for own work unless an integration requires it.
- **Plugin pattern**: thin slash commands + heavy CLI. Plugin = trigger surface; CLI = work. No `*-setup` skills that duplicate CLI subcommands.
- **License**: Apache-2.0 (matches fuzzydroid). One LICENSE per plugin folder OR documented inheritance.
- **Distribution**: support both `/plugin install` (Claude Code native) AND `npx skills add` (vercel-labs CLI) where it makes sense per skill.
- **Versioning**: SemVer for libraries, ZeroVer for early-stage plugins, CalVer where rapid iteration warrants — formal scheme picking handled by `versioning-strategy` skill once authored.
- **No backwards-compatibility heroics**: when a plugin renames or restructures, it's a major version bump; existing users re-install rather than auto-migration.
- **No silent decisions**: when architecture choices are unclear, write a `_pending/<topic>.md` task spec rather than guessing. The `_pending/` folder pattern is institutional.

## Key Decisions

| Decision | Rationale | Outcome |
|---|---|---|
| Multi-repo (sibling repos under personal account) over monorepo | Matches Anthropic's own pattern (claude-plugins-official, skills, knowledge-work-plugins as siblings); each repo has independent versioning lifecycle | ✓ Good (validated by fuzzydroid pattern) |
| devdroid is "colleague onboarding kit," not personal-organization tool | User explicitly framed it that way; changes shape of marketplace.json (no proxying upstream) and README (sectioned install commands) | — Pending |
| Marketplace.json ships own plugins ONLY; upstream plugins recommended via README | Cleaner ethics (don't fork others' work); colleagues add `claude-plugins-official` themselves with one extra command | — Pending |
| Plugin pattern: 3 slash commands + Python CLI; CLI does the work | Discovered via fuzzydroid; honored in claude-voice's existing shape; codified during voice-mode planning pushback | — Pending |
| Skill names inside plugins drop redundant suffixes (e.g., `lerobot` not `lerobot-docs` inside `robodocs:`) | Trigger ergonomics — `/robodocs:lerobot` reads cleaner than `/robodocs:lerobot-docs` | ✓ Good (shipped in fuzzydroid v0.2.0) |
| Plugin names must be globally unique per user (no `docs`, no generic words) | Plugin name is global namespace token in install set; collisions break dual-install | ✓ Good (drove `robodocs` over `docs`) |
| README split: marketplace-wide reqs at root; plugin-specific reqs in each plugin's README | Scales as plugin count grows; matches Anthropic + Matt Pocock convention | ✓ Good (shipped in fuzzydroid) |
| `_planning/_pending/` is the pre-implementation staging area | One `.md` per skill task; CLAUDE.md as resume context; HTML staging zone for visual structure decisions | ✓ Good (used to scope this entire project) |
| `discoveries-log` and `element-registry-discover` may share underlying mechanism | Both are append-only structured-capture skills; element-registry-discover could be a thin wrapper around discoveries-log:capture with fixed `domain: element-registry` | — Pending |
| The "skills written by the harness, not by you" pattern (browser-harness) is the model for capture skills | Knowledge capture works only if it's a side effect of using the agent, not a chore. Drives passive proactive Mode 3 design in discoveries-log. | — Pending |
| versioning-strategy is a real research-driven skill, not just a small utility | GSD's current ad-hoc versioning is wrong; need to codify SemVer/CalVer/ZeroVer/PEP 440 conventions properly to replace it | — Pending |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active (this happens *constantly* in this project — it's the point)
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

**Special note for this project:** "completion" is not a goal. Milestones are organizational
markers ("ship devdroid v0.1.0," "ship discoveries-log v1.0," "complete element-registry refactor")
not finish lines. The Active list is expected to never empty.

---
*Last updated: 2026-05-02 after initialization*
