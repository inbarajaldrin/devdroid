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
absent runtimes are skipped. Include the planned replacement of `docs` with
`apple-docs` on macOS, `windows-docs` on Windows, or both on Linux when present.
Ask them to confirm this concrete plan. Wait for
their reply before applying it.

After confirmation, run:

```sh
node <plugin>/scripts/update.mjs apply --plan <planFile> --yes
```

Use `planFile` from the preview; quote paths. The updater invokes the available
Claude Code and Codex commands, uses each plugin's installer and doctor, and
retains a runtime backup. If it fails, report the exact diagnosis, rollback
result and recovery commands. A failed rollback needs the reported fix before
another update. Never turn a failed check into success or install an absent runtime.

On success report the returned `message` (`all good on v<version>`, or the login
extension migrations that need attention from `signInMigrations`), plus anything
skipped (absent runtimes, a career not yet set up). When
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

After a successful update, if `~/.devdroid/onboarding/progress.json` does not exist, this
user has never been through onboarding: continue with onboarding's "From an update"
section. If it exists, compare its `shown.plugins` and `shown.tours` with the plugin
sections and tours in `onboarding.md`; when any are missing, continue with onboarding's
"New since last time" section. Otherwise show nothing more. Read `onboarding.md` from the devdroid marketplace checkout (`claude plugin
marketplace list` or `codex plugin marketplace list` shows its root), else from
https://github.com/inbarajaldrin/devdroid/blob/main/onboarding.md. Each item shows once;
the progress file records what was shown.

End with
the returned reload instructions: `/reload-plugins` for Claude Code; restart the
Codex session and review changed hooks. There is no core doctor.

For disabling checks, private trials, source overrides or branch/tag selection,
read [the core plugin settings](../../README.md).
