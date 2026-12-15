# devdroid updates

In Claude Code run `/devdroid:update`. In Codex CLI use `$devdroid:update` (or
select **devdroid → update** in `/skills`). The preview shows release notes and
the repository/ref before asking to apply. Its installed version is the oldest
installed plugin's, `unnumbered` while any plugin is from the unnumbered release,
so the notes cover every newer release up to the latest. Node 22+ is required.
Both hosts can load `hooks/hooks.json`; Codex requires you to trust the hook in
`/hooks` before it runs.

Session start shows the notice saved by the last check, then starts the next
check in the background, so a newly found release appears at a later session
start. The check uses a five-second
HTTP timeout (seven seconds for `gh`) and checks at most once a day per source,
channel, ref and installed version, including failed attempts. A newer version
produces one terminal notice. Other outcomes and errors stay silent. Requests
go only to GitHub for repository release/file metadata; no chat, account data or
machine identifiers are sent. The cache is `${XDG_CACHE_HOME:-~/.cache}/devdroid`.

Settings live in `${XDG_CONFIG_HOME:-~/.config}/devdroid/settings.json`:

```json
{
  "checkUpdates": true,
  "channel": "stable"
}
```

| Setting | Environment override | Meaning |
|---|---|---|
| `checkUpdates: false` | `DEVDROID_NO_UPDATE_CHECK=1` | Disable background checks; explicit updates still work |
| `channel: "stable"` | `DEVDROID_UPDATE_CHANNEL=stable` | Full GitHub releases only (default) |
| `channel: "prerelease"` | `DEVDROID_UPDATE_CHANNEL=prerelease` | Include pre-releases; choose the highest semver among the 100 most recent releases |
| `source: "owner/private-repo"` | `DEVDROID_UPDATE_SOURCE=owner/private-repo` | Use this GitHub repository for checks and updates |
| `ref: "candidate"` | `DEVDROID_UPDATE_REF=candidate` | Read that branch/tag's core manifest and CHANGELOG instead of release discovery |

Environment variables override saved settings. Without a source override the
repository comes from the registered devdroid marketplace source, including
forks and private trial repositories. Ref selection is explicit; a pre-release
version at a ref also requires the pre-release channel. Remove `ref` to return
to release discovery. Remove `source` to use the registered marketplace again.
An update registers the chosen repository with both hosts. To switch back to
the public repository after a private trial, choose its source explicitly;
clearing the override alone keeps the repository currently registered.

Public repositories need no authentication. Private ones accept `GH_TOKEN` or
`GITHUB_TOKEN` in the environment, or fall back to the existing `gh auth login`.
Tokens travel only in HTTP headers; they are never saved, printed or passed in
arguments. Missing access is silent in the background check; an explicit update
names the missing authentication and the fix. Git fetches by the host CLIs use
their own existing git credentials; `gh auth setup-git` can configure those.

The updater pins each marketplace to the reviewed release tag (or selected ref)
where each app declares it: Claude Code's `settings.json` and Codex's
`config.toml`. It then updates installed plugins in both available hosts and
upgrades only installed runtimes. A later `/devdroid:update` advances that pin. Claude Code's own auto-update
follows the registered ref; a fixed tag stays fixed until the updater advances it.
User, project and local Claude installs keep their scopes; project updates run
from their recorded directory. Managed installs can be refused by host policy.
Disabled plugins stay disabled; Codex's add command re-enables its target, so
the updater restores that plugin's disabled flag in its user config.

An installed `docs` plugin becomes `apple-docs` on macOS, `windows-docs` on
Windows, or both on Linux. The preview notes the migration. Replacements keep
the original scope and disabled setting; `docs` is removed only after the
replacements are verified. Codex stops listing `docs` once the marketplace no
longer offers it; the updater finds it by its `config.toml` entry and cached copy.

Text upgrades use `setup.cjs install --upgrade` once per account, retaining
configuration, rules, live message state and credentials. Sign-in uses its
`setup` upgrade, keeping login profiles. The updater quiesces owned runtimes,
backs up their code, install receipts, sign-in account metadata and text service definitions, upgrades,
restarts, then runs text/sign-in doctors and career's own doctor once career is
set up (its workspace has `settings.json`); a career not yet set up is reported
as skipped. Plugins without a doctor need no extra command. Busy sign-in logins
refuse an update until their work ends. Login browsers reopen on their next use.

On failure the updater restores all captured runtime backups, starts the prior
runtimes and checks their health. It reports any rollback failure separately,
the retained backup location, and commands to put plugins back on the previous
tag. Plugin updates already completed stay installed until those commands are
run. When the installed release has no tag in the marketplace's repository (the
unnumbered release and 0.1.0 have none), an update from it says to fix the
reported problem and run the update again. `last-update.json` and
`backups/<timestamp>/receipt.json` in the cache record the outcome and saved
paths; retain them until the update is verified. If a process is interrupted,
inspect that receipt and the `update.lock` before removing the lock and retrying. Sign-in account metadata is restored with its
runtime so setup's schema migrations roll back together. Browser profiles and
message journals stay outside the restored snapshots.

After success, the updating agent reports how many sign-in logins lack learned
cookies, a site account check or a confirmed check URL, and offers the user once:
"N logins need a one-time check after this update; check them now?" On yes, the
agent follows sign-in's review, reads and enrolls a page protected from signed-out
visitors, then closes each review tab. Only logins really signed out are mentioned
to the user. On no, they are checked when next used.

Finish with `/reload-plugins` in Claude Code, or restart Codex. Updated Codex
hooks need another trust review. See [contributing](../../docs/CONTRIBUTING.md)
for a private trial before publishing.
