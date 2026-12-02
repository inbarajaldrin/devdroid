---
name: update
description: Update installed devdroid plugins and runtimes, showing release notes first, then checking health and restoring runtime backups on failure. Use for devdroid updates or an update-available notice.
---

Run `node <plugin>/scripts/update.mjs plan`, where `<plugin>` is two directories
above this skill's directory. This reads the current profile's installed plugins
and selected GitHub source, and saves a private plan. It changes no plugins or runtimes.

Show the person the installed and latest versions, source repository and ref,
release notes, and affected hosts. Explain that this updates every installed
devdroid plugin on those hosts and restarts installed text and sign-in runtimes;
absent runtimes are skipped. Ask them to confirm this concrete plan. Wait for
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

On success report `all good on v<version>`, plus any skipped runtimes. End with
the returned reload instructions: `/reload-plugins` for Claude Code; restart the
Codex session and review changed hooks. There is no core doctor.

For disabling checks, private trials, source overrides or branch/tag selection,
read [the core plugin settings](../../README.md).
