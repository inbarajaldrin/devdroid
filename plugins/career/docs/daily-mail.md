# Scheduled discovery and mail

A scheduled run finds jobs, filters duplicates and closed applications, curates
Today, reads mail and records a daily summary. Application work begins with the
user's current request through the coordinator. There is no prepare, fill,
approve or submit stage in the scheduled runner. Old settings with
`prepare: true` or `submit: true` cannot execute those actions.

## Settings and receipts

All stage flags are explicit booleans under `daily_run`; omitted flags are off.
The fixed order is `gather`, `intake`, `scan`, `filter`, `curate`, `mail`, `remind`.
`daily_run.enabled` enables the runner. Curation requires an explicit `target`:
a nonnegative integer, or `null` when the user chooses no target. Zero selects no
jobs; there is no implicit cap. Optional `intake_channels.CHANNEL.quota` reports
links accepted today independently for that channel and does not constrain the
daily target, discovery, filling or submission.

`daily_run` and `mail` each accept `interval_seconds` (positive integer, daily
when omitted), `retry_seconds` (positive integer, at most an hour by default),
`timezone` (IANA; this computer's zone when omitted), and optional `at` (`HH:MM`,
daily intervals only). With `at`, wakes run once per elapsed local schedule slot
and catch up once when the machine wakes; a time saved after today's slot first
runs at its next occurrence. Calendar days follow the chosen timezone across DST.
The wake frequency must be frequent enough for the user's chosen cadence.
Neither command installs a service or writes the user's actual preferences.

`mail.enabled`, an already connected sign-in `mail.account`, and the user's
`mail.query` configure the read-only route. The default query excludes sent and
draft messages. `mail.max_pages` bounds work per invocation (1–100 pages,
default 10); remaining pages retain their cursor for another invocation.
`mail.immediate_categories` is an explicitly selected list from `interview`,
`assessment`, `needs_answer`, `rejection`, `viewed`, `update`, `confirmation`; an omitted list
selects no immediate pings. Notification delivery uses the existing notification
setting and destination. No message is sent during setup or import.

`python3 tools/daily_run.py --home WORKSPACE run` starts a requested run;
`python3 tools/schedule.py` wakes due tasks. Run and mail intervals are independent.
With Check mail off, the run's mail stage reads nothing and the run carries on.
A mail check performed during a run also satisfies the independent mail wake,
including partial or failed checks, so a wake never checks mail twice. Failures
and pending pages retry at the mail retry cadence even when discovery runs more
often. A standalone company scan remains controlled by `scheduled_scans` and
`scan` cadence settings; an enabled daily scan replaces the standalone task.

State files:

| Path | Contents |
| --- | --- |
| `data/forwarded-links.json` | Queued links and per-link checkpoints |
| `data/daily-candidates.json` | Eligible IDs and exclusion reasons |
| `data/today.json` | Ranked roles, summaries, company context and chosen target |
| `data/daily-summary.json` | One summary and notification receipt per local day |
| `data/daily-run.json` | Stage attempts, results, failures and prior run history |
| `data/schedule.json` | Independent scheduling completion/failure timestamps |
| `.private/mail.json` | Mail contract, seen IDs, page cursor, read window and observations |

Completion timestamps do not advance on failure. Summary publication is
checkpointed before notification delivery; uncertain delivery stays visible and
is never automatically replayed. Summary mail is ordered with interviews,
assessments and items needing answers first, then rejections, viewed notices,
other updates and application receipts.
Category hints come from untrusted subject/snippet text and change no application
status or authority. Bodies and attachments are not fetched. Reply drafting,
sending, calendar work and assessments follow the user's requests; the scheduled
reader has no reply/send command.

## Role and callback interface

`run_daily(root, workflow=None, steps=None, instant=None)` accepts selected
callback replacements with `(workflow, config) -> JSON data`. `config` includes
the chosen settings and `_instant`, an ISO scheduling timestamp. Replacements
cannot add stages. A callback refusal or failed receipt stops the day and keeps
its prior completion timestamp. `instant` must be timezone-aware.

Default `gather`, `filter` and `curate` use the concrete role entrance
`Orchestrator(root, settings=...).run_role('run-agent', context)`. The context has
`stage`, `target`, `candidates` and `output_contract`. Configured model, reasoning
effort, count, disabled roles and merged roles are honored. No fallback agent is
chosen. Each result inside the role's `results` list follows its stage contract:

| Stage | Result |
| --- | --- |
| `gather` | `{ "links": [{ "url": "https://...", "channel": "search" }] }` |
| `filter` | `{ "ids": ["id-from-candidates"] }` |
| `curate` | `{ "items": [{ "id": "id-from-candidates", "summary": "...", "company_info": "..." }] }` |

Gathered links enter the same durable queue as forwarded links. Their channel
must be independently enabled for intake. Code removes closed, attempted and
duplicate postings before asking the run agent for relevance judgments. Multiple
role results are combined in result order, with duplicate IDs removed; curation
then applies the chosen target. Unknown IDs and malformed results refuse rather
than publish a false success. A disabled run agent keeps code-filtered candidates
and leaves existing Today content unchanged without inventing summaries.

## Mail import and recovery

`mail.import_watcher(root, watcher_path, account=ACCOUNT, query=None)` reads a
watcher snapshot and writes only to the destination root. Run it during migration
on the staged destination. The actual harness schema is:

```json
{
  "announced": {
    "handled-id": {"at":"2026-12-01T00:00:00Z","class":"Assessment","records":["job-one"],"question":null}
  },
  "last_ok":"2026-12-03T04:05:06Z",
  "last_run":"2026-12-03T04:06:07Z"
}
```

The entire source record, including unknown extension fields, stays in
`watcher`; `watcher_import` identifies that exact import. Announced IDs become
account-scoped seen IDs, `last_ok` becomes the read-window checkpoint and last
completed time, and `last_run` becomes the last observed poll time. The explicit
`watcher_account` scopes exact legacy `replies[].thread_id` references from
imported postings; changing mailboxes cannot reuse those account-less references. There is no
invented Gmail page token. Repeating the same import preserves any newer cursor;
a different import or existing mail state refuses replacement. The source is
never changed. Malformed or timezone-free timestamps refuse; a watcher with no successful
checkpoint falls back to the oldest open application.

An existing `data/mail.json` is read without mutation until the next state write
creates `.private/mail.json`, preserving the old file and all unknown metadata.
An active old page token keeps its original query until that pass completes.
New users start at their oldest known open application's submission/applied date.
Harness `submission.clicked_at` and `confirmed_at` are supported alongside
`attempted_at` and `applied_at`.
After a complete pass, the checkpoint advances to the poll's start time; a
one-second overlap plus account-scoped seen IDs prevents boundary loss and
repeat observations. Partial failures retain the same read window and page token.

`mail.poll(root, runner=None, instant=None, notifier=None)` calls only sign-in's
`google read ACCOUNT --service gmail -- users messages list|get --params JSON`
route. The injected runner has the same command/output contract as
`integrations.run`; `notifier(text, kind='mail')` supports fixture notification
delivery. `mail.status(root)` reads progress without writes;
`mail.summary(root, since=None)` returns prioritized observations.

Mailbox or query changes use `mail.accept_config(root, old_contract=...,
account=..., query=..., by=SOURCE)`. Both the old contract and requested settings
must match the displayed change. Prior position is archived; observations and
account-scoped IDs remain intact. The audit source may name an agent acting on
the user's request. Polling enablement and settings are unchanged.

## Fixture verification

Run from the repository root with a Python environment containing the project's
test dependencies:

```sh
python -m pytest -q plugins/career/tools/test_daily_run.py plugins/career/tools/test_mail_release.py plugins/career/tools/test_mail_config.py plugins/career/tools/test_intake_mail.py
```

These tests import the shared `isolated_home` guard. They use disposable accounts,
watcher snapshots, metadata and dependencies. They cover import, backfill, cursor
advance, partial failures, independent cadences, DST, summary ordering and the
absence of scheduled application actions. They do not verify a live mailbox,
employer site, service installation or phone deployment.
# Chosen search sources

The gather stage reads `settings.sources`. Each entry is a chosen adapter name (for example `linkedin`) or an object with `name`, `adapter`, optional `enabled`, `company`, `channel` and `cadence`. It does not discover or enable other installed adapters. The adapter owns saved query strings and notes; `SiteAdapters.describe(...).searches` supplies each query's command arguments. A source with an explicit manual capability is reported as manual. Missing adapters, missing queries and failed configured searches return a typed refusal.

Search results pass through the enabled intake channel (default `search`), its liveness check and deduplication. Observed title, company, location and description remain untrusted evidence for filtering and curation; they cannot set a posting's status, login or approval. Disabled intake channels perform no source search. Quotas remain independent and do not enable channels.

Per-source attempts and completion are saved in `.private/search-sources.json`. A source's `cadence` uses the shared scheduler interval object; preserved `source_cadence.platforms` also accepts `daily`, `hourly`, `weekly` or `every N days|hours|weeks`. Failed or interrupted reads use the scheduler retry interval. Changing saved queries gives them a new checkpoint. Source choices and notes, profile, company targets and preserved cadence are included in the configured run agent's stage context. The runner never fills or submits an application.
