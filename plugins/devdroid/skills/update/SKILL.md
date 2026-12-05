---
name: update
description: Update installed devdroid plugins and runtimes, showing release notes first, then checking health and restoring runtime backups on failure. Use for devdroid updates or an update-available notice.
---

Run `node <plugin>/scripts/update.mjs plan`, where `<plugin>` is two directories
above this skill's directory. This reads the current profile's installed plugins
and selected GitHub source, and saves a private plan. It changes no plugins or runtimes.

Show the user the installed and latest versions, source repository and ref,
release notes, and affected hosts. Explain that this updates every installed
devdroid plugin on those hosts and restarts installed text and sign-in runtimes;
absent runtimes are skipped. Ask them to confirm this concrete plan. Wait for
their reply before applying it.

When `career` is present, show its selected workspace, runtime provider and health command. Offer its workspace choice: keep the saved folder, point /jobs at an existing folder, or use `~/.devdroid/career`. Existing users keep their folder unless they choose a change; never reinitialize it. After a requested change, use the installed career `tools/setup.py --workspace PATH --existing` for an existing folder (omit `--existing` to prepare the default), then plan again with the selected `CAREER_HOME` or saved pointer. A conflicting `CAREER_HOME` overrides the pointer; use the person's selected path in the update environment.

For a harness, show the current writer ownership returned by career's Python policy and its offline health check. A read-only harness retains its existing writer until the person's planned switch-over; an enabled career writer keeps that ownership through updates. Do not stop or replace launchd tasks, the Gmail watcher, app server or browser as part of an update. Show `reorganisation` separately: an existing harness needs an explicitly approved reversible plan to move onto /jobs's structure, with user extensions outside plugin code. While destination layout and extension locations are pending, report that status and execute no migration. Workspace selection, writer ownership and plugin-update approval do not authorize that reorganisation. Follow career's [handover and rollback runbook](../../../career/docs/harness-switch-over.md) for a separately requested switch.

Career uses sign-in's pinned OpenCLI and Chrome. Offer login carry as a separate choice, never as part of applying the update: retain a shared `jobs` login if chosen, record all its sites, and follow sign-in's carrying guide. External Chrome for Testing profiles use an explicit source browser and `--offline`; this transfers cookies and page storage without visiting a site. Real carrying requires the person's separate decision about the live browser. No response to an offer is approval. A workspace selection authorizes no data migration or browser handover.

After confirmation, run:

```sh
node <plugin>/scripts/update.mjs apply --plan <planFile> --yes
```

Use `planFile` from the preview; quote paths. The updater invokes the available
Claude Code and Codex commands, uses each plugin's installer and doctor, and
retains a runtime backup. If it fails, report the exact diagnosis, rollback
result and recovery commands. A failed rollback needs the reported fix before
another update. Never turn a failed check into success or install an absent runtime.

On success report `all good on v<version>`, plus any skipped runtimes. When
sign-in is installed, `signInReview.count` reports how many logins have neither
learned sign-in cookie names, a site account check, nor a confirmed check URL.
If the count is positive, offer `signInReview.prompt` once:
"N logins need a one-time check after this update; check them now?"
Wait for the user's answer. On no, leave the logins for review when next used.
On yes, the updating agent checks each account/site in `signInReview.logins`
using sign-in's documented review: run `finish LOGIN --site SITE`, follow the
`needs-agent-review` command arrays to open and read, choose and read a page the
site protects from signed-out visitors, enroll that page with `--session
signin-review`, then close with `commands.close` even if review fails. The
agent performs the checks; the user does not run commands or confirm labels.
Mention to the user only logins the agent has inspected and found really signed
out. An unclear result requires the agent's investigation. Do not offer again
after a decline or report healthy logins individually. The inventory opens no
browsers and is not a signed-in verdict. Read sign-in's
[review guide](../../../sign-in/skills/sign-in/references/operations.md#agent-review)
from its installed plugin for the full command workflow.

End with
the returned reload instructions: `/reload-plugins` for Claude Code; restart the
Codex session and review changed hooks. There is no core doctor.

For disabling checks, private trials, source overrides or branch/tag selection,
read [the core plugin settings](../../README.md).
