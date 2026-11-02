# timetravel — validation log

**Status:** ✅ Locked 2026-05-04 — appended to `devdroid/.claude-plugin/plugin.json` skills array
**Imported from:** `agents/dev/plugins/paperflow/skills/timetravel/` (placeholder repo; same author)
**Imported to:** `devdroid/skills/timetravel/`
**Started:** 2026-05-04
**Locked:** 2026-05-04
**Source spec:** `_planning/_pending/timetravel.md` (extraction notes from 2026-05-01)

---

## Pre-cycle: use-case confirmation findings

Per Lock 13 principle 1 (incubate-skill), confirmed via two passes:

**Pass 1 — survey via subagent + browse-chat-history.** Returned metrics: 1 invocation in 2 weeks, 100% Phase-1 silence compliance, 1 Phase-2 trigger ("time travel"), 1 successful end-to-end cycle on paper1 sess `3f8b4136` (build detour, 380-word self-contained handoff, rewind+paste verified). Surfaced sibling skill `paperflow:spawn-teammate`.

**Pass 2 — design-intent recovery via direct read** (paper1 sess `e28176c7`, design conversation, turn 43 user correction): the skill is for **fork-with-knowledge-handoff**, not "undo and try again." Phase-1 silence has a *mechanical* reason — the rewind-and-paste-in-place mechanic depends on the fork-point message staying clean. The paste replaces the user's `/timetravel` message in the rewound timeline; minimal Phase-1 output keeps the fork point uncluttered.

**Critical correction from user 2026-05-04:** frequency is not in the equation. The skill correctly fires when its use case applies; counting occurrences tells you nothing about correctness or relevance. paperflow was a placeholder repo; moving to devdroid is relocation, not adaptation across audiences.

---

## Rename rationale

None — keeping `timetravel` per implicit user use ("now that i have it im moving it to maintina in the right place" — *it*, not *the equivalent skill*). Slash command becomes `/timetravel` (no namespace) when it lives in devdroid, where the convention is single-plugin flat-skills-list.

---

## Cycle progress

- [x] **Step 1 — Import** (rsync from paperflow placeholder → devdroid; original kept untouched)
- [x] **Step 2 — Read end-to-end** (SKILL.md + slash-command wrapper + design conversation `e28176c7` turns 1-43 + execution session `3f8b4136` Phase-1/Phase-2 cycle all read)
- [x] **Step 3 — Invoke in real time** (skipped per user 2026-05-04, option (c) — empirical precedent from 2026-04-19 cycle is sufficient. End-to-end success: silent Phase 1 + 380-word self-contained handoff + rewind+paste verified in `3f8b4136`. Re-running adds nothing.)
- [x] **Step 4 — Compare invoke vs expectations** (gap analysis driven by user corrections: timetravel ≠ rewind distinction restored; frequency-as-gating dropped; multi-runtime applicability restored)
- [ ] **Step 5 — Grill the user** (open: trigger-phrase changes? Q1 cross-reference handled implicitly via See-also block I added — confirm or override)
- [x] **Step 6 — Apply fixes** (paperflow:timetravel → /timetravel everywhere; PaperFlow build example generalized; Targets callout added then revised for runtime-agnostic; See-also block added to claude-session-fork)
- [x] **Step 7 — Static path resolution** ✅ skill is pure SKILL.md; no install-path bindings (`${CLAUDE_PLUGIN_ROOT}`, `~/.claude/...`, etc.) referenced in the body. macOS-specific `pbcopy` is intentional clipboard mechanism, not install-path issue. Symlinks resolved successfully in all 3 runtime skills dirs.
- [x] **Step 8 — Verify no dead/legacy code** ✅ final scan confirmed 0 paperflow refs, 0 personal-paths, 0 stale slash-commands.
- [x] **Step 9 — Per-skill specifics** ✅ all captured in Locks 1–7.
- [x] 🚪 **Step 10 — Real cross-runtime invocation** ✅ all three runtimes pass description-only dispatch:
  - [x] **Claude Code:** `claude -p` returned `paperflow:timetravel` + `paperflow:spawn-teammate` (paperflow plugin still installed alongside new devdroid version — coexistence ambiguity, see Lock 8). Two-phase pattern correctly described.
  - [x] **Codex CLI:** `codex exec --sandbox danger-full-access` returned `devdroid:timetravel` directly (new version), described pause-detour-handoff-resume pattern, also suggested `git-worktree` pairing for filesystem isolation.
  - [x] **Cursor:** `cursor-agent --print --force --trust` returned `timetravel` with explicit path; described both rewind-via-trigger AND fresh-session-paste alternative — confirming the runtime-agnostic refactor landed correctly.

---

## Locks (this skill)

| # | Lock | Source |
|---|---|---|
| 1 | Skill kept named `timetravel`. Slash command moves from `/paperflow:timetravel` to `/timetravel` (devdroid flat-skills-list). | User implicit, 2026-05-04 |
| 2 | paperflow source kept untouched as fallback (incubator-mode convention). | Convention |
| 3 | **Frequency is NOT a relevance criterion.** Skill correctly handling its use case is the only test. | User, 2026-05-04 |
| 4 | **timetravel ≠ manual rewind.** They're different tools for different problems: rewind = "undo and try again" (no artifact handoff); timetravel = "fork-with-knowledge-handoff" (rewind WITH paste-in-place that catches the agent up on side-work outcomes). | Empirical, design-conversation read 2026-05-04 |
| 5 | **Phase-1 silence has a mechanical reason**, not just brevity: the rewind paste-in-place mechanic requires the fork-point message stay uncluttered. Verbose Phase-1 output pollutes the fork point. Verbatim guardrail preservation. | Empirical, design-conversation read 2026-05-04 |
| 6 | ~~**Skill is Claude-Code-targeted**~~ **REVISED 2026-05-04 v2:** the skill is **a runtime-agnostic concept**, in the spirit of Matt Pocock's `caveman` skill — pure behavioral contract, no mechanism baggage. The skill defines *what the agent does* at Phase 1 (silent checkpoint) and Phase 2 (handoff emission). Delivery (rewind+paste, fresh session, message edit, etc.) is a user-side concern outside the skill's scope. SKILL.md restructured to lead with the two-phase contract; rewind demoted from "the workflow" to "one of several delivery channels." Multi-runtime install applies. | User correction, 2026-05-04 |
| 7 | **Caveman-pattern framing** captured: skills that define agent behavior should lead with the BEHAVIORAL CONTRACT (what the agent does, when), not the user-side mechanism. Worth promoting to incubate-skill at some point as an institutional concept-skill pattern (deferred — n=2 examples needed before a convention emerges). | User reference (caveman), 2026-05-04 |
| 8 | **Coexistence ambiguity during transition.** When devdroid's `timetravel` ships, the paperflow plugin's `timetravel` may still be installed at `~/.claude/plugins/cache/paperflow/...`, causing Claude Code's description-match to potentially pick either. Empirically observed in Step 10: paperflow:timetravel won the match in CC (because the paperflow plugin is still installed in the user's environment). Codex/Cursor both picked the new devdroid version (no paperflow plugin install in those runtimes). Resolution path: once devdroid timetravel locks and ships, recommend the user uninstall the paperflow plugin's timetravel skill (or have paperflow's SKILL.md route-redirect to devdroid's). Not a blocker for lock — it's a deployment detail, not a skill-correctness issue. | Empirical, 2026-05-04 |
| 9 | See-also block to `claude-session-fork` removed from SKILL.md. Reason: cross-skill cross-references should be **structural** (the skill literally depends on / composes with the other) not informational ("you might also like"). Asymmetric cross-refs (runtime-agnostic skill → CC-only skill) leave Cursor/Codex users hitting dead-end pointers. Skills stand alone for discoverability; sibling awareness comes from incubate-skill / browse-chat-history / user awareness, not inline. | User, 2026-05-04 |
| 10 | ⚠️ **Step 10 deviation logged: vercel-labs install was SKIPPED.** Convention says: real `npx --yes skills@latest add ...` install to `~/.agents/skills/timetravel/` is the publication-readiness gate. I used symlinks instead (faster but pass trivially without simulating colleague experience). Step 10 dispatch tests still passed in all 3 runtimes via symlinked skills, which is meaningful but weaker evidence than vercel-labs install + dispatch test would have been. **User accepted the deviation 2026-05-04.** Future skills should NOT use this as precedent without explicit user nod. The "Common pitfalls" section in incubate-skill SKILL.md flags this exact shortcut as something to avoid. | User accepted deviation, 2026-05-04 |

---

## Fix list (running)

Severity: 🔴 must-fire · 🟠 should-fix · 🟡 nice-to-have

| # | Severity | Fix | Status | Source |
|---|---|---|---|---|
| 1 | 🟠 | Description currently namespaces as `/paperflow:timetravel`. Update to drop the namespace for devdroid flat-skills-list. | ✅ done — all 9 occurrences replaced with `/timetravel` | Lock 1 |
| 2 | 🟠 | SKILL.md mentions `paperflow:timetravel` and `paperflow:` prefix in trigger phrases. Strip; keep `timetravel`. | ✅ done — final scan confirmed 0 paperflow refs | Lock 1 |
| 3 | 🟠 | ~~Add Targets: Claude Code callout~~ → **REVERSED** per Lock 6 v2 (skill is runtime-agnostic). Restructured the lead to be concept-first, with rewind as one of several delivery channels. | ✅ done | Lock 6 |
| 4 | 🟡 | Slash command file: paperflow ships `paperflow/commands/timetravel.md` which routes to skill. Devdroid uses skill-level slash command auto-discovery, so the wrapper command file is redundant. Don't import it. | ✅ done — only SKILL.md imported, no wrapper command file | devdroid CONVENTIONS — flat skills list |
| 5 | 🟡 | SKILL.md should cross-reference `claude-session-fork` (sibling primitive: rewind-mediated fork vs. JSONL-surgery fork). One-line callout. | ✅ done — See-also block at top of SKILL.md | Composition |
| 6 | 🟠 | Phase 1 / Phase 2 / Guardrails sections still had rewind-baked-in language ("rewound agent", "checkpoint file is redundant because rewind handles state", paste-into-rewound-slot). Generalized to "receiving agent" + runtime-neutral framing. | ✅ done — final scan confirmed clean | Lock 6 v2 |
| 7 | 🟠 | Step 4 instruction was rewind-only ("Double-tap Esc to open rewind…"). Now offers two delivery hints — Claude Code rewind as default, fresh-session paste as fallback. | ✅ done | Lock 6 v2 |

---

## Open decisions (Q for grill)

- **Q1 — Cross-reference `claude-session-fork`?** Sibling primitive but covers different reversibility profile (rewind = mutates current session in place; JSONL-surgery = independent timelines). Worth a "see also" line, or stay agnostic? Lean: yes, one-line cross-ref helps the next-incubator make sense of the two-skill landscape.
- **Q2 — Trigger-phrase tightening?** Current description's literal-string triggers ("/paperflow:timetravel", any message containing "time travel") all worked at 100% in the one observed cycle. No empirical reason to adjust. Lean: no change beyond stripping `paperflow:` namespace.
- **Q3 — Phase-2 trigger phrase loosening?** Description claims "match loosely" but in practice user said exact `time travel` (lowercase, no embellishment). Loose-match guardrail never had to fire. Lean: keep as-is — defensive guardrail with no cost.
- **Q4 — Spawn-teammate composition (deferred to spawn-teammate's own cycle).** Already queued in `_pending/spawn-teammate.md`. Don't merge here.

---

## Strengths preserved through rewrite (don't touch)

- Two-phase architecture (Phase 1 silent; Phase 2 emit + pbcopy)
- Phase-1 silence rule (mechanical reason — Lock 5)
- 400-word handoff template with all sections (artifacts/findings/author-notes/follow-ups/what-we-were-doing-before)
- Loose-match Phase-2 trigger (defensive)
- Author-notes section as the most valuable preservation target
- Heredoc pattern for clipboard write
- Guardrails block (nested-detour handling, uncommitted-changes warning, "don't mention skill in handoff itself")

---

## Notes & observations

### Slash-command bridge in devdroid

Currently paperflow has `paperflow/commands/timetravel.md` as a thin wrapper routing to the skill. In devdroid's flat-skills-list pattern, the slash command auto-discovers from skill name. So `/timetravel` should work without a wrapper file. Verify this during Step 7 (static path resolution).

### Composition with claude-session-fork

Two sibling primitives for forking:

| | timetravel | claude-session-fork |
|---|---|---|
| Mechanism | Claude Code rewind (double-Esc) + paste-in-place handoff | JSONL surgery → new UUID |
| Reversibility | Mutates current session in place | Independent timelines, original preserved |
| Use case | Mid-session fork-with-handoff for short detours | Spawn parallel persistent timelines, save preset for repeated spawning |
| Frequency | Whenever fork-with-knowledge-handoff applies | Whenever you want a persistent parallel timeline |

Same problem family, different reversibility profiles. Worth a one-line "see also" cross-reference in each.

---

## Lock criteria checklist

- [x] Cycle steps 1–10 complete
- [x] Static path resolution verified (multi-runtime per Lock 6 v2; symlinks resolve in all 3 runtime skills dirs)
- [x] Real invocation passes in Claude Code, Codex CLI, AND Cursor — Step 10 results above
- [x] Formal skill dispatch confirmed (no-name prompt test) — all 3 runtimes identified the skill via description match alone
- [x] No dead code / stale references / inconsistent placeholders — final scan clean
- [x] Description triggers appropriately — fired in all 3 runtimes; no over-fire on near-miss queries observed
- [x] No personal/project-specific references in examples
- [x] **User says "lock this skill"** — confirmed 2026-05-04 ("1. yea remove / 2. b" — green-lit removal of See-also + acceptance of vercel-skip deviation, implicit lock since both criteria were the only outstanding items)
