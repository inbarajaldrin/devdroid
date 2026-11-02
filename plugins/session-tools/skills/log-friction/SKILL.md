---
name: log-friction
description: Log a friction note for a skill that's struggling RIGHT NOW into the synced devdroid-staging inbox — invoked mid-session, on demand, the moment a custom skill mis-/under-triggers, gives unclear or broken instructions, or has a missing/broken bundled script. The lightweight, on-the-spot counterpart to the /handoff skill's end-of-session skill audit: it captures one piece of literal evidence while it's still fresh, without writing a full handoff.
argument-hint: "[skill name and/or what's going wrong — blank = infer from recent turns]"
allowed-tools: Bash, Read, Write
---

Capture friction with a custom skill **as it happens** and drop a feedback note into the
synced staging inbox at `~/Share/devdroid-staging/`. This is the mid-session, single-issue
version of what `/handoff` does in bulk at end-of-session — fire it the moment a skill
struggles so the *literal* evidence (exact command + exact error) is still in this transcript.

The destination is Syncthing-synced across the tailnet, so a note written on any host lands
on the Mac where the devdroid repo lives. **That folder's `CLAUDE.md` is the source of truth
for the note format — read it before writing** (`~/Share/devdroid-staging/CLAUDE.md`).

## What to do

1. **Identify the target.**
   - If `$ARGUMENTS` names a skill (and/or describes the problem), use that.
   - Otherwise infer from the recent turns which custom skill just struggled. If it's
     genuinely ambiguous (two skills in play), ask the user which one — don't guess.
   - Decide the note **type**:
     - **`UPDATE <skill>`** — friction with a skill that *exists* (the common case for this
       command). Mis-/under-triggering, unclear/bloated instructions, or a broken/missing
       bundled script.
     - **`NEW <name>`** — the friction is that *no skill covers* a repeatable, multi-step
       workflow you just had to do by hand. Use the `NEW` template from the folder's
       `CLAUDE.md` instead of the shape below.

2. **Gather LITERAL evidence from THIS conversation.** This is the whole point of logging
   mid-session — don't paraphrase. Pull the actual command(s) and the exact error output
   from the transcript into a fenced block. Then the cost (how many dead calls, what
   workaround unblocked it) and why it was confusing (what `SKILL.md` implied vs. what
   actually happened). Note the repro count if it failed more than once.

3. **Get the evidence session ID** — run `scripts/session-id.sh` (relative to this skill's
   directory). This is the escape hatch that lets a future triager replay full context via
   `/browse-chat-history`, so the note can stay lightweight. Always include it.

4. **Pick the filename:** `<skill-name>_<issue-slug>_<YYYYMMDD>.md` in
   `~/Share/devdroid-staging/`. `<issue-slug>` is a short kebab/snake hint at the problem
   (`cq-not-executable`, `search-context-drillin`). **One file per distinct issue** — if a
   note for this exact issue already exists today, don't append; either it's already filed,
   or pick a more specific slug for a genuinely different issue.

5. **Write the note.** For `UPDATE`, follow this shape (the folder's `CLAUDE.md` has the
   authoritative version + the `NEW` variant):

   ```markdown
   # stage-skill: UPDATE `<skill-name>`

   **staged:** YYYY-MM-DD · **by:** <user>+<model>
   **evidence session (Claude Code):** `<session-uuid>`
   (`/browse-chat-history` → pass this session id; e.g. `cq context <session> <turn>`)

   ## Friction observed (real, this session)
   <What failed, with LITERAL terminal evidence in a fenced block — the command(s) and the
   exact error output. Then the cost: dead calls, the workaround. Then why it's confusing:
   what SKILL.md implied vs. what actually happened. Repro count if >1.>

   ## Suggested fix (any one of these)
   1. **Best:** <primary fix>
   2. <alternative>
   3. <docs-only / fallback>

   ## Scope note
   <What worked fine this session, to bound the issue. Pointer: pick it up via
   `/stage-skill update <skill-name>` using this file as evidence.>
   ```

   Fill `by:` with the user + the model you're running as (e.g. `aldrin+opus`). Redact any
   secrets (API keys, passwords, PII) from the pasted evidence.

6. **Confirm in one or two lines** — print the note's path and a one-sentence summary of what
   you logged. Do **not** dump the full note body into chat; it's filed for later triage, not
   for reading back now. Then carry on with whatever the user was actually doing — logging
   friction is a side-quest, not a context switch.

## Notes

- This command does **not** triage or fix the skill — it just files evidence. The Mac
  maintainer promotes accumulated notes later via `/stage-skill update <skill>`.
- Sibling inbox `~/Share/fuzzydroid-staging/` exists for the fuzzydroid repo; default to
  `devdroid-staging` unless the friction is clearly about a fuzzydroid-scoped skill.
- If the user fires this but nothing actually went wrong with a skill (e.g. the struggle was
  a normal coding problem, not skill friction), say so and skip — don't manufacture a note.
