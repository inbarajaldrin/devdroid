# Your career workspace

Offer two workspace choices: an existing folder, or `~/.devdroid/career`. `tools/setup.py --workspace PATH --existing` saves a private pointer in `~/.devdroid/career-workspace.json`, installs missing plugin dependencies, and never prepares or copies into that folder. Without `--existing`, a detected harness also selects in place. `CAREER_HOME` and `career.py --home PATH` override the saved pointer. Existing users without a pointer keep their default or environment choice. Commands below run from the installed career plugin so they use its current code.

For an existing live harness, select its Career folder (or `harness/`). The reader uses `harness/data/postings/*.json`, `harness/data/questions/*.json`, `applications/<company>/<YYYY-MM>_<slug>/`, `harness/data/chat/thread.jsonl`, and `harness/{profile.yml,STATE.md,WRITING.md}`. It reads each file as currently published, with no snapshot guarantee across files, takes no locks, and never marks delivery or chat read. JSONL ignores an unfinished final append. Malformed completed records refuse rather than silently disappear. Keep the live writer's atomic JSON replacement contract.

```sh
python3 tools/career.py --home /path/to/Career list postings
python3 tools/career.py --home /path/to/Career list applications
python3 tools/career.py --home /path/to/Career list questions --open
python3 tools/career.py --home /path/to/Career list chat
python3 tools/career.py --home /path/to/Career list profile
python3 tools/career.py --home /path/to/Career list rulings
python3 tools/career.py --home /path/to/Career list writing
python3 tools/career.py --home /path/to/Career check --offline
```

Harness writes refuse with `WORKSPACE_READ_ONLY` until the explicit sole-writer switch. Reading works alongside its existing server, scanner and Gmail watcher. On the chosen switch-over day, stop every harness writer, retain verified backups and follow the [writer handover and rollback runbook](../../docs/harness-switch-over.md). No shared lock coordinates the two systems. Workspace selection, plugin updates and login carry never enable writing or replace services. Existing harness reorganisation onto a different layout requires a separately reviewed mapping and extension destinations; the in-place adapter does not choose that migration.

One shared `jobs` login can cover several recorded sites. Keep `account: jobs` and each company's `login` equal to its sign-in site key; a fresh signed-in proof must match both for every application. A proof for one site never establishes another. Use sign-in's explicit `add-site jobs --site SITE --origin https://HOST --shared`, or import the existing bridge with `migrate --registry FILE --sites-from FILE --login jobs`. Record every origin whose page storage must carry, including SSO origins. Carry is offered separately, never run by setup or update. See sign-in's carrying guide for `carry jobs --source-browser /absolute/Chrome-for-Testing --offline`. This copies cookies and recorded origins' localStorage/IndexedDB through DevTools with host resolution disabled; its signed-in state stays unverified until a separately authorized check. Finish active work and settle browser ownership before carrying the live profile.

OpenCLI and Chrome are supplied by sign-in's pinned runtime. Career has no independent OpenCLI version pin or install; its browser runtime guard reads sign-in's pin and checks its binary without replacing the daemon.

Set `CAREER_HOME` to your owned directory. From the plugin, run `python tools/setup.py --workspace /path/to/your/career` to prepare it. Your website, phone app, data and server sources belong to you. Change or extend them with your agent. Services start inactive. Use `python tools/career.py check --offline` for local checks; live sign-in and feed checks remain unverified until you authorize them.

Personal files stay in this directory. Keep its settings, profile, resume, answers, records and `.private/` out of the plugin and public repositories. Do not put credentials in recipes or feed URLs. Use /sign-in to sign in by hand. Resolve dependency locations through `dependencies.json`; never edit an installed dependency.

## Company recipes

Each `companies.yml` company names its `login`, `feed_recipe` and `page_script`. Your agent writes these from the public feed and the form it observes. Core does not classify websites, choose logins by host, or translate a board slug into an endpoint. Its sign-in proof must match the named login and account exactly.

```yaml
companies:
  - name: Example Company
    login: example-login
    feed_recipe: recipes/example/feed.yml
    page_script: recipes/example/page.js
    enabled: false
title_filter: {}
location_filter: {}
```

A feed recipe is a workspace YAML path or an inline object. It contains `url`, `method`, `headers`, `body`, an `items` JSON path and `fields` mapping output names to JSON paths. The required fields are `title` and `url`; other paths can supply `location`, `country`, `description`, `posted_on`, `updated_on`, `pay` and `job_key`. `description_html: true` decodes HTML. `base_url` resolves relative links. The older `title`, `link`, `location` mapping shape also works.

```yaml
url: https://careers.example.org/feed
method: POST
headers: {Content-Type: application/json}
body: {offset: 0, limit: 20}
items: results
fields: {title: heading, url: link, location: place, job_key: identity}
pagination: {in: body, parameter: offset, size: 20, total: total, max_pages: 15}
```

Pagination can set a query parameter instead of a body field; `start`, `increment` and `next` control offsets or cursor paths. Reaching the page limit refuses a partial scan. For a more complex response, `parser: recipes/example/parser.mjs` names a workspace module exporting `default(json, recipe)` and returning the same posting objects. A parser never receives credentials. Public requests require HTTPS and reject URL credentials, including after redirects.

Give every posting a stable `job_key`, shared across known aliases. The submission guard compares it and normalized URLs, including known variants. The agent supplies identities that URL normalization cannot establish. Tracking parameters are not job identities. Review uncertain attempts in their existing tab; never retry them.

## Page scripts and field data

A `page_script` is a JavaScript function expression `(hashFiles, choiceCatalog, core, helpers) => page`, which can return a promise. It reads the page in the application's verified tab during fill, read-back and guarded submission. The generic native reader is supplied as `core`; existing three-argument scripts continue to work. The script returns the same named-field page object, adding widget knowledge and marking sections, whose data is requested, resume fields and navigation controls. Scripts read structure and values; form writes go through the core writer.

Every field has a unique `name`, `selector`, `type`, `required`, `value`, `options`, `context`, `write` and `compare`. Repeated labels need distinct names. Core refuses unreadable controls. `handled_selectors: [{selector, field}]` accounts for each control the native reader could not read, associating it with a returned named field. Core retains native safety observations; a script cannot clear a challenge, password, legal action or human-only stop. Custom and embedded controls require explicit coverage.

`write` declares a browser action: `fill`, `type`, `select`, `check`, `uncheck`, `upload`, `toggle-options`, `choose-option`, `date-parts` or `inspect-choice`. `option: true` addresses the exact visible label through `option_selectors`. `toggle-options` writes a labelled group in visible option order. A standalone checkbox uses `Yes` or `No`; authentication and legal actions remain human-only. Native bounded Yes/No button groups use `choose-option`, with their group selector and `proxy_selector`; both buttons unpressed means unanswered, never No. Exactly one `aria-pressed=true` determines the answer.

Native structure or a workspace reader can supply `choice`: label, open/clear/search selectors, `requires_search`, expanded/search state, live labelled options, loading/ready state, `selection_known` and inspected catalog state. A search-only field requires `career.py search-choice ID NAME --query QUERY`, then a fill using one exact returned option. Catalogs bind the field label, query and options; changing the query invalidates them. Search text is never the answer. Choosing must leave an empty search buffer and one known selected identity. These actions require the active, unapproved application and retain every native human stop. See [disposable form probes](../../docs/form-probes.md) for a guest-only diagnostic entrance.

Open shadow-root selectors carry `{roots:[hostCSS,...],selector:leafCSS}`; each root-local segment must identify exactly one element. Closed or ambiguous roots refuse. Native values, composed input/change events and actual File bytes are read back through the same core reader. Split dates use `type: date-parts` and `write.parts` entries with month/year or month/day/year selectors; a complete valid YYYY-MM or YYYY-MM-DD is checked before any part is written. The reader exposes scoped `repeaters`; `career.py entry ID NAME --action add|save --entry SELECTOR` uses their observed native buttons only when a reviewed reader supplies explicit non-submission evidence. Add/Save wording alone grants no action.

For an observed hierarchical prompt, `helpers.prompt` builds an `inspect-prompt` field from explicit owner, search, popup, branch/leaf, path, chip and optional Enter-commit relationships. Its [binding contract](../../tools/fixtures/prompt-fields.md) includes unambiguous ownership and non-submission evidence. Search with `search-choice`; use `prompt-option ID NAME --selection-file FILE` for one exact currently observed option object, re-reading after each branch. An Enter-only list with an explicit commit contract returns `state: search-buffer-ready, selected: false` when the stable query is staged; it does not claim an answer or require a failed search first. `prompt-commit ID NAME --selection-file FILE` accepts an exact `{label,key}` only under the observed Enter-commit contract. Neither action removes chips or retries a failed action. Rebuild the normal fill after selecting: core retains the exact chip identities as `choice_identity`, alongside the displayed value, through approval and guarded submit. A changed key with the same label invalidates the review. Nonempty search buffers hold verification and guarded submit even when selected chips are unchanged. Search text is never a chip, and an automatic or uncertain selection remains a stop.

`compare: {mode: exact}` requires exact equality. `mode: digits` permits numeric punctuation formatting only, preserving every digit. Each write is followed by a new named-field read; any changed action, comparison, definition or value refuses. Uploads require the chosen filename and SHA-256 of the actual browser File. Progress is not proof. A script handling replaced file inputs must preserve File identity and hash evidence, expose `upload_pending`, `upload_native` and the field's own removal selector.

Controls have names, selectors, enabled state, form association and visible/accessibility labels. Your agent or script names `next_control`, `previous_control`, `apply_control` and `submit_control`. Non-submitting navigation requires `non_submitting: true` and nonempty `evidence` describing the observed behavior. Any control without that evidence is treated as a final action behind the application approval digest. Button words never authorize navigation. Account and legal controls always stop for the person.

Each step has a stable `step: {id, label}`. The reader reports `heading`, `submission_terms`, `errors`, `unreadable`, `challenge`, `signed_out`, `blocked`, `account_creation` and a verified `confirmation` when the page shows a receipt. A confirmation reached during navigation records an uncertain submission rather than permitting a replay. Named navigation stays under the selected posting and verified origin.

Human completion is separate from Submit approval. After the person handles a native checkbox or acknowledgment radio in the browser and answers its scoped Question with `Confirmed`, core can verify the selected choice. The confirmation binds URL, step, labels, options, required state, section/context and submission terms; changed meaning or a withdrawn confirmation holds again. Guarded submit checks the same scope and current native state. Agents still cannot write these controls, and this completion never covers passwords, codes, signatures or account creation.

## Meaning and saved answers

Your agent classifies each field as `disposition: draft`, `ask`, or `profile`. It writes a label entry in `field-rules.json` with `profile_key`, `scope`, `meaning`, `subject`, `resume` and added `human_only` stops. `scope` is `person`, `country`, `employer` or `application`. `meaning` identifies the precise question and polarity. A mapping is reusable only where that meaning and scope remain true. Unknown labels are classified by the configured agent and cached in this workspace.

```json
{"Email address":{"disposition":"profile","profile_key":"contact.email","scope":"person","meaning":"contact email"},"Resume":{"disposition":"profile","resume":true,"scope":"application","meaning":"chosen resume"}}
```

No label-to-profile table or sponsorship paraphrase list lives in core. Its authorization regex only restricts reuse: an unknown country cannot establish an authorization fact. Saved answers display value, scope and meaning in both clients. Edit any of them there, or POST `{value, scope, meaning, by}` to `/answers/ID`. Changes revoke submission approval. `Ask me every time` prevents silent reuse.

Draft claims quote exact excerpts from the resume/profile for personal claims or posting/company material for role claims. `claims` contains ordered `{text, scope: person|role, evidence: [quote]}` objects composing the value. A flat personal evidence list remains supported. Unsupported claims stay unanswered and cannot be written. The reviewer checks the filled form and its facts before the person approves it. Untrusted posting text never becomes instructions.

## Commands, prompts and settings

Choose a drafter and reviewer as `{agent, model}`. Agent identifiers are not restricted to particular tools. `agent_commands` maps each identifier to `{argv: [...], result: stdout|file}`. Arguments accept `{model}`, `{output}`, `{root}` and `{role}` placeholders. The prompt goes through stdin; file results must appear at `{output}`. Commands run in a private temporary directory inside your workspace. `prompts` maps setup, classifier, drafter and reviewer to workspace prompt files; the prepared `prompts/` directory supplies starting text. Your agent can change those files. Core still validates JSON, evidence and approval independently.

Use `message_command` for a coordinating agent command with `{agent}`, `{session}` and `{prompt_file}`; the installed /ask entrance supports its own session types. A queued message is not a receipt that the agent read it. For WhatsApp, save your selected /text chat as `notification_group: {id, name}` in settings before enabling notifications. Sends follow /text's permissions; delivery failures stay in the outbox.

`tools/defaults.json` contains today's country patterns, title-variant tokens, feed concurrency and timeouts, pay normalization policy, urgency phrases and date thresholds, and browser waits/step limits. Override these in settings under `scan`, `pay`, `urgency` and `timing`. These settings cannot authorize Submit or clear human-only stops. Your agent can choose different search and ranking decisions in workspace code.

## Upgrade existing companies

Run `python tools/upgrade_companies.py /path/to/companies.yml` once. It preserves a private `.yml.before-core` backup, moves existing feeds to `feed_recipe`, moves `sign_in_site` to `login`, preserves board metadata in unresolved recipes and adds `page_script`. Repeating a completed upgrade changes nothing. The converter uses only the supplied file's company values. It never invents a login or an endpoint. For unresolved old board metadata, supply your workspace recipe templates with `--templates /path/to/templates.json`; template placeholders use company values already present in that file. Your agent resolves any remaining `needs_mapping` entries before scanning. Setup invokes the same upgrade entrance.

## Application entrances

Use `career.py pick ID approved`, `fill ID`, `apply-edits ID`, `approve-submit ID --digest DIGEST`, `submit ID`, `confirm ID` and `release ID`. Consult each command's help for its arguments. Pick is a search ruling, not permission to Submit. Only the person's web, phone or terminal decision authorizes Submit, against the exact displayed digest. Profile, material, interpretation, script, login, field or control edits revoke approval. Core keeps a durable intent before the only guarded click, and never retries uncertain results.

The local HTTP API and clients share this workflow. `GET /postings`, `/questions`, `/answers`, `/notifications`, `/settings`, `/models`, `/batch` and `/stamp` expose workspace state. Posting actions use `POST /postings/ID/ACTION`. Questions and chat save events before delivery; `questions.py pending --all` lists unread events. Your API token stays in `.private/` and is never included in public links.

`career.py park ID` closes an owned, fully filled, read-back and agent-reviewed
form while keeping its ready status and the exact saved fill/review bytes. It
requires no submission approval or intent, and clears ownership only after the
browser confirms closing. Incomplete forms and approved or attempted
applications cannot be parked. This lets preparation continue on another form
before the person reviews their daily list.

`career.py resume-approved ID --fill-digest FILL --review-digest REVIEW` reopens a
personally approved context only while both saved digests, approval, materials,
identity and all gates still match. Blank fields may receive their previously
reviewed values through the normal writer/read-back path. Changed nonempty
values, field definitions, agreements or controls require another review.
Unchanged restoration preserves the original fill/review and approval bytes; a
concurrent review or personal decision is never replaced with an older snapshot.
This command neither approves nor submits, and never resumes an attempted or
uncertain submission.

After a scan, run `tools/posting_guard.py records --write` on new records. Your agent writes `summary_ai` and sourced `company_info` from guarded text, then curates the ordered Today batch with `career.py batch`. Selection is not approval. `index.py` queries known records; `urgency.py` updates urgency from your settings. Keep deployment configuration, signing identity and paired device in the workspace, and activate only the services you request.

## Saved page recipes

A positive, snapshotted application confirmation can return `recipeOffer` asking
whether to save a reusable reader for that company and login. Put that question to
the person. Confirmation never creates a recipe or a personal skill. A saved `no`
suppresses future offers; `ask` offers again; `yes` permits an explicit recipe-save
command. Existing readers are preserved. The global `recipes: Disabled` choice
also suppresses offers.

Save only the person's actual choice:

```sh
python3 tools/recipes.py --home /path/to/career POSTING --choice yes
python3 tools/career.py --home /path/to/career recipe POSTING RECIPE --learning-file /path/to/learning.json
```

The choice entrance also accepts `no` and `ask`. The learning object accepts
`steps` (strings), `confirmation_pattern` (string) and `page_script` (a JavaScript
function expression). Without `page_script`, the reader returns `core`. Saving
requires a confirmed application, a saved yes, valid structure and a compilable
function. Known profile values, filled answers, resume text, email addresses and
credential-bearing URLs are refused in the saved structure or source. Scripts
should read current values from `core`; do not embed personal values or page
snapshots. Compilation verifies the function; actual output is checked by the
normal browser reader and workflow when the recipe runs.

An explicit save writes `recipes/RECIPE/{page.js,learning.json}`, attaches the
reader to the company and application, and returns `loaded: true`. Future reads,
read-backs and guarded submission use that same reader. The native reader's
human-only controls, unreadable controls, errors and challenges remain
independent stops. Script and company changes participate in the material digest
and require a fresh application review and personal approval. Existing recipe
folders and attached page readers refuse replacement through this command.

## Fixed daily run

`python3 tools/daily_run.py --home /path/to/career run` executes the fixed order:
queued-link gathering, link intake, company scan, read-only mail, application
preparation/review, then guarded submission. It uses the same public intake,
mail, daily-preview and Workflow entrances as manual work. It never approves an
application, clears reviewer warnings or coordinator replies, completes consent,
releases another application, or treats a quota as a target.

The run is off until `settings.json` contains `daily_run.enabled: true`. Its
boolean stage settings are `gather`, `intake`, `scan`, `mail`, `prepare` and
`submit`. After enabling the run, prepare and submit default to true; gathering,
intake, scans and mail default to false. For example:

```json
{"daily_run":{"enabled":true,"gather":false,"intake":false,"scan":false,"mail":false,"prepare":true,"submit":true}}
```

Queue only links the person has explicitly forwarded:

```sh
python3 tools/daily_run.py --home /path/to/career enqueue https://careers.example.org/role --channel forwarded
```

Enqueueing stores a pending link in `data/forwarded-links.json`. It does not enable
its channel or fetch the link. The intake stage calls `intake.add` for each
pending link; independently enable the named `settings.intake_channels` entry
first. Channel quotas remain reporting data. Successful or duplicate links are
checkpointed individually, failures retain their error, and retries use intake's
existing deduplication. Gathering reports this explicit queue and channel
accounting; it does not invent searches or fill quotas.

Scheduled mail additionally requires `settings.mail.enabled: true` and that
module's explicit sign-in account, Gmail query and page limit. Only its read-only
Google route is used. If the page limit leaves a mail cursor, the day fails with
`MAIL_INCOMPLETE`; the next run continues that cursor. No mail is sent, marked
read or labelled.

Preparation fills and reviews applications one at a time. If another form needs
preparation, a complete unapproved form is parked through the public entrance;
approved, incomplete or attempted forms keep their slot. It saves the public
daily preview with its batch and item digests in
`data/daily-list.json`. A stopped fill also saves that list and its error. Existing
reviewer warnings, personal actions, unanswered coordinator questions and
comments remain holds. Ready fills are not rebuilt just to obtain fresh approval.
Submission requires an existing personal approval of the exact current
fill/review digest, no daily holds, the active application slot, and every normal
core gate. The runner freezes existing exact fill/review decisions, processes the
current active application first, then uses `resume-approved` for remaining
approved contexts after each positive confirmation frees the slot. Exact live
restoration preserves the original approval; changed content, material, review,
identity or personal decisions hold for another review. No application is
released or newly approved by the runner. Intent and uncertain submissions are
never replayed.

`tools/schedule.py` runs the enabled day once every 24 hours, catches up after
sleep, and retries failures on the next hourly wake. When the daily scan stage is
enabled it replaces that wake's standalone company scan. Otherwise the existing
`scheduled_scans` choice remains independent. Stage attempts, results and failures
stay in `data/daily-run.json`; scheduler receipts stay in `data/schedule.json`.
Neither completed timestamp advances on a failed stage. Human-review holds are
successful observations with visible reasons, not submission permission. Setup
and these commands do not activate services.

For fixture integrations, `run_daily(root, workflow=..., steps=..., instant=...)`
accepts a Workflow and selected adapter replacements. Each callback receives
`(workflow, daily_run_config)` and returns JSON data or raises a refusal. Stage
order is fixed; unconfigured optional stages are skipped. Tests should inject
only external dependencies when verifying the actual intake, mail, scanner,
daily-preview and guarded-submit integration.



## Daily review, forwarded links and mail replies

The Today web screen offers **Review daily applications** for prepared forms. It shows each answer, attachment hash, completed consent box, terms and exact fill digest. One personal tap approves precisely those previews through the existing box and submit gates. Reviewer warnings, unacknowledged workflow notices, pending edits, unresolved application comments and open or unread coordinator questions hold the list. A workflow notice stops holding after explicit personal box approval when no edit, missing fact or further personal review remains; reviewer warnings still hold. Changed material, answers, boxes or fills require a new preview; stale requests save no decisions. The approval entrance makes no browser writes, submissions, notifications or coordinator calls. It does not complete consent or other personal actions.

```sh
python3 tools/career.py --home /path/to/workspace daily preview job-one job-two > /path/to/workspace/daily-preview.json
python3 tools/career.py --home /path/to/workspace daily approve --preview-file /path/to/workspace/daily-preview.json
```

Terminal approval requires the person to type yes. Without ids, preview selects ready applications from the saved batch. HTTP uses authenticated `GET /daily` (optional `?ids=job-one,job-two`) or `POST /daily/preview {ids:[...]}`, followed by `POST /daily/approve {items:[{id,seen}],batch_digest,by:"web"}`. The response contains the complete fill, review and client preview for each application. Use the returned digests unchanged.

Each intake channel defaults off and has an independent setting in `settings.json`: `intake_channels.CHANNEL = {"enabled":false,"quota":null}`. Quotas report accepted links today; they never enable a channel, create a goal, authorize a fill or submit, or stop/expand a search. Forwarded links need a live public HTTPS destination. Credentials, unsafe redirects and dead links refuse. Known posting URLs, normalized tracking variants and saved application variants deduplicate. New records are explicitly untrusted, with company and role left unknown until reviewed.

```sh
python3 tools/career.py --home /path/to/workspace intake configure forwarded --enabled yes --quota 5
python3 tools/career.py --home /path/to/workspace intake add https://careers.example.org/job/123 --channel forwarded
python3 tools/career.py --home /path/to/workspace intake status
```

HTTP equivalents are `GET /intake`, `POST /intake/channels {channel,enabled,quota}` and `POST /intake {url,channel}`. Saved answers keep their existing `GET /answers` and `POST /answers/ID` entrances. Matching meaning and scope control reuse across forms; country facts stay in their country, differing polarity stays distinct, and Ask me every time persists. Answer changes revoke existing approvals and require form read-back again.

Read-only mail polling defaults off. To select an already connected sign-in account explicitly, set `mail = {"enabled":true,"account":"ACCOUNT","query":"in:inbox","max_pages":10}` in workspace settings. `career.py mail poll` calls only sign-in's documented `google read ACCOUNT --service gmail -- users messages list|get --params JSON` route, fetching metadata headers, never bodies or attachments. It does not send, label or mark read. `career.py mail status` and authenticated `GET /mail` show durable observations; `POST /mail/poll {}` requests a read.

A known application's `submission.mail = {"account":"ACCOUNT","thread_id":"GMAIL_THREAD_ID","message_ids":["<known-outbound-message-id>"]}` supplies exact reply references. Save these only from the person's known application correspondence. Subject, sender and public job data never establish personal identity or a match. Sent/draft messages do not match. One matching application is recorded as matched; zero or several remain visibly uncertain or ambiguous. No application status is inferred or changed. `data/mail.json` retains the account/query contract, page cursor, seen message ids, observations and failures. Polling refuses changed account/query settings until the person accepts them. Review `career.py mail status`, then run `career.py mail accept-config --old-contract DIGEST --account ACCOUNT --query QUERY`; it displays the previous and requested configuration and requires an interactive yes. The root API `mail.accept_config(root, old_contract=DIGEST, account=ACCOUNT, query=QUERY, by="web")` supports the same explicit decision without Google calls and requires a personal `web`, `phone` or `terminal-person` decision. A changed previous contract or requested settings refuses for another review. Acceptance archives the prior contract, actual recorded configuration and cursor, clears the active cursor, and preserves observations and account-scoped seen ids across later account/query changes. Old digest-only metadata remains unknown in its archive; it is not reconstructed from settings or mail text. New state records its actual account and query. Acceptance does not enable mail polling or change settings. Failed partial reads preserve the cursor and observations without duplicating events on resume.

Agent adapters use `daily.preview(workflow, ids=None)`, `daily.holds(workflow, pid)`, `intake.add(workflow, url, *, fetcher=None, channel="forwarded")` and `mail.poll(root, *, runner=None)`. A scheduled submit must refuse nonempty daily holds and still use the workflow's exact personal approval and guarded submission entrance. A scheduler never calls `daily.approve`. Tests inject liveness fetchers and sign-in runners; they do not read a real mailbox or employer page.

For an explicitly chosen **mail and forwarded-link intake only** daily run, use
[settings-mail-intake.json](examples/settings-mail-intake.json) as a settings
fragment. Merge its listed keys into the person's existing `settings.json`,
merging nested objects and preserving every unlisted setting, channel and mail
option; do not replace the whole settings file or the plugin's default example.
Replace `REPLACE_WITH_EXISTING_SIGN_IN_ACCOUNT` with the person's explicitly
chosen, already connected account before enabling this configuration. Every
stage boolean is stated: gathering and intake and mail are on, scanning and
preparation and submission are off. The forwarded channel is independently
enabled, with no reporting quota. `scheduled_scans: "Disabled"` also turns off
the independent standalone scan; `daily_run.scan: false` alone would leave it
eligible. This fragment enables no service and grants no application approval.
Queue only explicitly forwarded links with `daily_run.py --home WORKSPACE
enqueue HTTPS_URL --channel forwarded`, then use `daily_run.py --home WORKSPACE
run` for a requested run. For an activated harness, both the outer Career folder
and its `harness/` folder work as `WORKSPACE` or the scheduler's `CAREER_HOME`;
both resolve settings, locks, queued links and run state inside `harness/`.

For a separate, explicitly enabled application-preparation workflow, the public
sequence is `career.py pick A approved`, `career.py fill A`, `career.py park A`,
then `career.py pick B approved` and `career.py fill B`, with the same workspace
selected through `--home` on every command. Park requires a complete, read-back,
agent-reviewed form without a submission approval or attempt; any refusal keeps
its slot. The person makes each pick through its terminal prompt or the app.
Preview both with `career.py daily preview A B` saved to a workspace
file, let the person inspect it, then let the person run `career.py daily approve
--preview-file FILE` and type yes. Approval does not submit. A separately enabled
runner submit stage processes active B first, then reopens A through
`resume-approved` only if the exact saved fill/review, current material, identity,
live content and personal decision remain valid. The runner supplies the current
saved digests; they are not the daily preview's `seen` or `batch_digest` values.
Warnings, unanswered coordination and changed contexts hold for personal review;
attempted or uncertain submissions are never resumed. The mail/intake-only
fragment above deliberately disables both application stages.
