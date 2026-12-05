# Resume-led, resumable setup

Use the installed plugin's current tools. Keep data in `~/.devdroid/career`. For an existing user, `/devdroid:update` previews and confirms the reorganisation before backup, move, login carry, service handover and health checks; a failed move rolls back. Keep an existing harness read-only until its planned switch-over. Workspace selection alone grants no handover or migration. Non-job projects remain outside the career data home.

The public onboarding entrance works without models, browser sessions or services:

```sh
python3 tools/onboarding.py --home "$HOME/.devdroid/career" plan
python3 tools/onboarding.py --home "$HOME/.devdroid/career" answer intake_resume --answers-file /tmp/career-intake.json --revision 0
```

Show the plan's current questions one at a time and collect their answers. The answer file is a JSON object containing exactly that step's listed fields. The first answer has this shape (replace every example choice with the person's answers):

```json
{"resume":"resume/original.pdf","update_resume":true,"convert_latex":false,"all_upfront":false}
```

Store the resume path as supplied; this interview does not read, copy or convert the file. Read the resume locally through the setup agent, propose profile facts and save approved material through the existing profile/settings entrances. `plan` is read-only. `answer` saves one step, returns the next plan and increments its revision. Pass the revision you displayed to reject concurrent stale answers. Saved progress is `.private/onboarding.json`; restart with `plan` after a reload. Plans are interview proposals, never submission approval or verification that a tour succeeded.

## Intake and eleven steps

First ask about the resume (including updating and LaTeX), then role types, then companies. Empty company preferences are fine. Explain that they may configure everything before trying a job, or take the guided application after targets.

1. **CV curation.** Present as-is, LaTeX, one master, role versions and per-application agent tailoring with trade-offs. None is selected silently. Keep originals, sources, PDFs and versions in `resume/`.
2. **Profile facts.** Seed from the CV and confirm corrections. Ask generic work authorization questions appropriate to relevant countries: permit, visa, sponsorship or other local facts. Unknown facts stay null; no country-specific visa list is built in.
3. **Voice and claims.** Ask about tone, preferred framing, approved wording and how the agent should support claims. Keep writing preferences in `writing.md`, saved answers in `answers/`.
4. **Targets.** Confirm roles, companies, locations and filters. Then ask: "Want to try submitting to one job to see how it works?"

The guided application uses one CV and starts on the web. Accept a job link or find one when requested. Confirm app, model and reasoning effort for all six roles before starting; the `tour_job` answer includes those explicit choices. Ask only what the form needs, show the filled form and uploaded file, then wait for the current request naming that application to submit. Record `tour_result` only after the actual workflow returns; the onboarding record is not submission proof. If they skip or postpone the tour, continue setup when they choose. After the guided application ask whether to continue steps 5–11. A no pauses the same flow and can later be answered yes. For `all_upfront: true`, the tour is offered after all eleven steps.

5. **Sources.** Ask which company pages, boards, feeds or forwarded links to use. All search and application site knowledge lives in OpenCLI adapters at `~/.opencli/clis/<site>/`, including help and notes. Sign-in carries sites into one `jobs` login. Explain each site's fill grant/ask and the separate current-request requirement for submit.
6. **Volume.** Recommend setting a daily target for motivation; let the person choose the number or leave it unset.
7. **Review policy.** Start with two taps. Explain one tap (approve Today to fill and submit) and two taps (approve to fill, then inspect and approve to submit). Offer one tap when the last N fills needed no new answers and no reviewer flagged anything, recommending N=10; allow an earlier explicit request. Vague or unknown answers are still asked. Recommend three parallel workers and at most one on a site at once; both counts are adjustable. Recommend a review of each new application using the full evidence, screenshots and actual uploaded file, with a different model if desired; re-review re-fills when drafted text changed. Counts, review frequency, disabled or merged roles and prompts are all configurable. Explicitly confirm all six role choices again if they changed since the tour.
8. **Notifications.** Ask where updates should go and what pings immediately. If they choose WhatsApp, save the selected /text destination before enabling; delivery follows /text's permissions.
9. **Daily run.** Recommend one run at the person's selected time and time zone, with one summary a day; let them choose frequency. It finds, filters, deduplicates, removes closed postings, curates a Today batch sized to the target, checks mail and reminds. Applying follows their current request.
10. **Mail watching.** Ask frequency, urgent categories, drafting, calendar and assessment preferences. Existing users retain already-handled message ids and watcher position. New users read back to their oldest known open application. Record and surface replies with interviews, assessments and answer-needed items at the top. Reply sends need a current request; other assistance follows their choices.
11. **Phone app.** Offer now or later. Reuse Apple signing and a paired device if available; otherwise use apple-docs to set them up at that point. The phone is a thin native shell with server-driven screens. Web and phone switch together for an existing user; defer handover until the shell is ready.

## Role choices and applying proposals

For `tour_job.roles` and `review_policy.roles`, use all six canonical role keys: `coordinator`, `run-agent`, `worker`, `drafter`, `reviewer`, `curator`. Each value has exactly this shape, with explicitly confirmed answers:

```json
{"app":"codex","model":"USER_CHOSEN_MODEL","reasoning_effort":"USER_CHOSEN_EFFORT","count":1,"confirmed":true}
```

`effort` is accepted as an input alias and emitted as `reasoning_effort`. Count 0 disables a role; do not silently choose app, model or effort even for a disabled role. The user can merge roles by choosing shared settings and prompts. Their `roles/<role>.md` YAML frontmatter and prompt override the shipped defaults for Claude and Codex alike. The `agent_commands` settings run whichever app they chose. Generated Claude definitions, when requested, come from those same role files.

The interview intentionally saves proposals separately from active settings. Read `saved_answers`, `role_choices`, `review_mode` and `learning_window`; explicitly confirm configuration, then use the normal public settings/profile/role save entrances to apply the decisions. Role choices go in `settings.roles` or the user's role override files; the top-level `coordinator` remains the permanent session identity. An absent volume answer is unanswered; a saved `daily_target: null` means the person explicitly chose no target. Run and mail scheduling remain unconfirmed until answered. Do not replace an existing settings file with the examples. The output always has `submission_authority: false`. Review-mode preferences never create a current request to submit.

Keep services inactive while configuring. Run `tools/career.py check --offline` first; live sign-in and feed checks remain unverified until separately run. Activate the requested host services, offer remote access as needed and check the web app before phone setup. Read [the reference](../reference.md) for storage, API and adapter contracts.
