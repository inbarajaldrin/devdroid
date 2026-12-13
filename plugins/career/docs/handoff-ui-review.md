# Handoff: Job Search UI review (2026-12-08)

The Codex agent `career-update` paused while it was halfway through the U1 to
U23 fixes. A Claude session picked the work up on the `career-update-path` branch,
committed the work the agent had left uncommitted, fixed the remaining
differences from the spec against Aldrin's imported data, and set up an inert
review instance. The switch-over checklist can carry on from here.

## Commits (after 30b8b93)

The Codex agent's uncommitted work, split into commits:

| Commit | What |
| --- | --- |
| 30442ba | The fifth tab is called Settings (web routes `#/settings`, with `#/you` and `careerapp://you` kept as aliases) |
| 752994f | One notice at a time in the top bar; a repeat of the same notice is ignored |
| 55f24a2 | Review shows agent text as plain text; Edit opens a box in place with Done, Undo and Rewrite (U17) |
| 7311d33 | No fit badges on job rows; waiting status coloured amber |
| 3e07f2a | Unsaved settings survive an unrelated refresh |
| 2335ac7 | Screen fixture sample answer without a repeated sentence |
| bf77909 | `review_workspace.py` and `serve.py --review-copy`: an inert review copy |

Fixes from the review against the real data:

| Commit | What |
| --- | --- |
| 080784a | Mod wording hooks restored on the rebuilt Jobs screen (`listings.search`, `listings.review`, `listings.empty`) |
| 27ad94f | Screen tests use the browser named by `CAREER_TEST_CHROME` |
| b4d0cf0 | Imported settings: a null `resume` means no resume (it used to raise a TypeError), and unquoted YAML keywords in screening rules (`true`, `40`) count as words. Both broke `/today` and Apply to N on Aldrin's data |
| b3a6539 | Questions: one card per company, with notes waiting for the agent inside it; dismissed items no longer show as waiting; long agent text shows five lines with Show all; only real sign-in items go under Sign-ins (the `site` topic also holds portfolio questions) |
| 0f83178 | Posting page: one plain status line (`Sent 4 Dec · confirmation received`, `Waiting on you: 2 questions` with Answer), Skip and Apply only while a posting is new, Skip outlined, `Open link ↗`, one line when duties were not parsed, back link on full-page screens |
| 5491ca5 | What was sent: no "Read before you submit" warnings and only one comment button |
| f3943a7 | Applied rows show only company events, not importer or agent log lines |
| de93edc | Home Sign in action styled as a link; a Jobs row shows company, location and pay on one line |
| f018e3c | Refresh button scrolls with the page instead of floating over content |
| 7748182 | Settings show Saved once, beside the form |

## Round 1 of Aldrin's review

| Commit | What |
| --- | --- |
| c48ce37 | Settings tab uses a gear icon |
| ede1a17 | Home paste bar: links pasted in the app use the `app` intake channel (allowed unless turned off), in-app validation, a half-typed link survives refreshes, one notice ("Added to Jobs" or "Already in Jobs"); a review copy records the link unchecked |
| ab65009 | Notices sit in a band over the top margin, so content never jumps |
| a578f02 | Wide screens (920px and up): left sidebar, list and detail side by side for Jobs, Applied and Questions (company list on the left, the chosen company's card on the right), 720px reading width elsewhere, chat as a side sheet that pushes content aside |
| 1d54a42, 99dbe25 | Questions cards and section labels follow mockup questions-v5 |
| 22862de | `markdown()` in app.js renders agent markdown from DOM nodes only (no innerHTML, links through safeUrl) in question context, conversation turns, notes, chat, comments and the saved posting text; form answers stay literal |
| 85ec797 | Full description unfolds in place on the posting page, with Show less |
| 7444e06 | One focus ring around the paste bar |
| b68f225, 9fe769c | Settings home rebuilt as mockup settings-v2 on-page controls; each control saves on its own |
| 2f0a39d | Settings home has no footer (WhatsApp connection and Continue setup removed at Aldrin's request); setup stays at `#/setup` |
| 12e809f | A pasted or forwarded job without details shows its link's site and "Getting details…" until the agent fills it in (display only) |

The wide-screen layout is on hold: Aldrin has more layout thoughts, so leave it as it is until he confirms.

## Tests

These suites passed together (239 tests) using Playwright's Chromium:
`test_job_search_web test_web_client test_client_parity test_client_views
test_base_web test_serve_web test_screens test_app_state test_daily_web
test_onboarding_web test_role_settings_web test_today_proposals_web
test_mods_web test_chat_read_web test_build_app test_phone_native
test_review_workspace test_workflow test_adapter_answers test_migration`.
Run them with `CAREER_TEST_CHROME` set to a Chromium inside the worktree (the
isolated test home refuses paths under `~/Library`), for example a clone at
`.scratchpad/claude-review/chromium/`.

## Review instance (not in git)

- Data: `~/.local/share/career-review/`, with `source/` (a copy of
  `~/Documents/Career`'s harness, applications, base and _templates) and
  `workspace/` (that copy imported by `review_workspace.py`). The live folder
  was never written to.
- Two edits apply to the copy only. Absolute paths in seven postings were
  pointed at the copy so the importer would accept them, and `settings.json`
  `resume` points at the copied `resume/legacy/_SEED-current-full-CV.tex` so
  Apply to N can be tried.
- Start with `~/.local/share/career-review/start.sh`. Stop with `stop.sh`,
  which also removes the tailnet mapping. `pair-code.sh` prints a one-use
  pairing link.
- Address: `http://127.0.0.1:7495/web/`. On the tailnet it is
  `https://aldrin-macbook-pro.tailbf40ef.ts.net:8495/web/`, served with
  `tailscale serve --https=8495`. The 8443 Funnel and other mappings are unchanged.

## Found during the review, not fixed

- The harness has no `settings.json`, so the import leaves `resume` and
  `daily_target` empty. On switch-over day, setup's CV step must run before
  Apply works, and the daily target has to be set again.
- Imported harness questions that ask "Approve this answer?" are choice
  questions with options such as "Approve as written". They show as options,
  not as the U17 draft with Edit. Changing that means converting the
  question data in `migration.py`.
- Some imported postings have wrong locations (for example "Robotics,
  Computer Science"). That is a data fix in the records.
- `renderToday`, `todayRow`, `summaryCard` and `companyCard` in `app.js` can
  no longer be reached. They are the last places that could show fit text.
- An iPhone review build was not made. It would need a separate bundle ID
  so it installs beside the paired app, a pairing route the review server
  allows (it refuses `/phone*`), and a phone deploy. Safari on the iPhone,
  over the tailnet address, already shows the same screens.

## Build to the switch-over (Claude lead, 2026-12-08)

Opus sub-agents worked in their own worktrees on `career-lead-<name>` branches.
Each branch was merged into `career-update-path` with `--no-ff`, so `git log --merges`
shows them. Verification ran against copies of the harness data, never the live folder.
No new tests were added (working rule of 2026-12-08).

| Merge | Branch | What |
| --- | --- | --- |
| 203422b | importer | Approve-draft questions become U17 drafts; degree-clause locations fixed; daily target, CV (`resume`, `resume_pdf`) and `--choices FILE` in the preview |
| 2978f59 | workers | One full agent per company; adapter folder, help and notes in each assignment; Claude workers' effort and 400k auto-compact window through a per-worker settings folder; Workers at once wired to the queue |
| 1c7e6d1 | schedule | Exact daily-run and mail times from Settings (timezone, DST, catch-up once); `--dry-run`/`--deadlines`; loadable Linux unit; Home's next run matches the watcher |
| a4e6882 | cv | CV facts read without a model and confirmed in setup; LaTeX conversion that compiles; Word CVs; TeX builds in dotted paths |
| bc4ce85 | followups | Replies on Home, Applied and the status line; reply drafts, calendar and assessment offers as Questions items; sending only on the current request |
| 641ee6d | mods | Mod interface v3 (wording on every screen, theme, layout slots, `job` and `deck` blocks, `posting.apply`); swipe mode as an example mod; phone alert routing and docs |
| 5a9bbdb | move | Full move proven on a copy (3,864 files accounted for); every posting and company bound to a site adapter; 07:00 Phoenix and once-a-day mail carried; runbook updated |
| 654c951 | engine | Real engine on local copies of the five check sites: Greenhouse and LinkedIn Easy Apply fill; reCAPTCHA badge, LinkedIn dialog and drawn-control fixes |
| 2522439 | switchprep | `docs/switch-over-day.md`, the day's ordered checklist and kit |
| 1afeb03 | reconcile | `dev` (signin-keystore) merged in, both sign-in entrances kept, checksums regenerated |
| 6cce28d | widgets | Popup selects (Workday "Select One", Indeed country), Workday knowledge in the converted adapter, "code ... sent" match bounded to 80 characters |
| 6a5d7f5 | polish | profile.yml keeps its comments; coordinator effort; alert wording; reviewer note under drafts; no Send card on answered follow-ups |
| 99a97d6 | dayready | Indeed's smartapply origin proved through the `indeed-apply` site; read-only widget captures and updated day checklist |

The lead review instance (`~/.local/share/career-review/`, port 7495) now serves
`workspace-2`, imported with the integrated importer and Aldrin's choices file.

## One tap, curation and clean Questions (Aldrin's live review, 2026-12-08)

| Commit | What |
| --- | --- |
| 2e9809f (merge curate) | Moved harness users keep one tap; `tools/curation.py` is the code part of curation (candidates, his rules, closed and duplicates, rank, size), called by the daily run's filter and curate stages; New for you shows only the batch; Home's "Apply to these N" |
| 5021a7e (merge qclean) | Old harness questions retire to private history; answers, approved wording and label rules move; `tools/question_recheck.py` re-checks each live application from its stored form and asks only what is still needed |
| 43af925 | Screens draw before the day's previews (/today) load |
| 47788ea (merge onetap) | One tap fills and submits: the tap's current request is bound to the filled and reviewed form, and anything open, flagged or personal holds; the 25-word draft hold stays in one tap unless `one_tap_drafts` is set to `reviewer` (held pending Aldrin); Meta's dial-code "Code" list is not a code prompt |
| 76c81e4 | A two-tap approval covers the run agent's posting notes it showed; reviewer posting warnings always hold |
| 17e7de1 | Held one-tap applications show in Ready to send with the hold's reason, never as "Submitting" |

The review copy (`workspace-4`) has a real curated batch of 100 from the filter and
curate stages, run with a no-tools `claude -p` run agent (Opus, medium) set in that copy
only, pending Aldrin's choice of the six roles.

## Aldrin's review, round 3 (2026-12-11)

| Merge | What |
| --- | --- |
| merge of career-lead-chatfix | Every chat message shows its delivery state (Sending, Delivered, Not delivered with a plain reason and Try again; an unset role links to Settings > Agents); a review copy says "Chat is off in this review copy" and keeps messages visible; importer `--choices answers` (his transportation answers and legal name); his choices block: daily run 09:00 America/Phoenix, mail once a day |
| b6dad88 (merge career-lead-qcontext) | `tools/question_context.py`: each question shows its role and location; what the profile answers becomes a pre-filled pick (degree mapped to the form's options, dates in the form's format); judgment questions get a context line and the drafter's suggestion with its reason; application labels open the posting (side pane on wide screens); sent items fold into "N waiting for the agent" and cards with only those sort last |

Existing tests that now fail because of these deliberate changes (left as they are, per the
no-test-edits rule): `test_job_search_web.py` (3: the folded waiting line and the Try again fold)
and `test_web_client.py::test_floating_chat_unread_attachment_keyboard_delivery_and_no_old_page`
(it expects the raw delivery error text; the chat now shows a plain reason).

The review copy `workspace-4` got the same Questions enrichment through
`~/.local/share/career-lead-qcontext/apply_to_copy.py --apply` (backup under
`.private/history/question-context-*`), keeping every answer he gave.

## Aldrin's review, round 4 (2026-12-13)

| Commit | What |
| --- | --- |
| merge of career-lead-r4ui | Fresh data never moves him (scroll, open sections, focused or dirty inputs, "N new, tap to show"); outbound links open in a new tab, also in the review copy and the iPhone shell (WKUIDelegate); Full description cleaned and rendered as headings, lists and paragraphs, or only "Open the posting" when nothing clean is left; Questions link to the job's own posting; tap the answer box to edit |
| ab665a9 (merge career-lead-r4data) | Experience questions show the posting's own required-experience list (the MERL cards showed a location line and a publications-only pick); location lines only on place questions; his round 4 answers in `--choices answers` |
| b09534b | `tools/chat_owner.py`: a review copy's chat reaches its registered owner session through that session's messaging socket, and nothing else; replies go in with `career.py chat --reply` |
| 2ef7b70 | An answer that failed to apply stays editable in the fold |
| 22fbf86 | Daily target 30 in his choices and the runbooks |
