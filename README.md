# devdroid

Everyday skills for Claude Code and Codex.

## Install

In Claude Code, add the marketplace once, then install the plugins you want. Each plugin brings the skills listed after it:

```text
/plugin marketplace add inbarajaldrin/devdroid
/plugin install devdroid@devdroid         # /devdroid:update
/plugin install session-tools@devdroid    # /ask /browse-chat-history /fork-session /move-session /handoff /continue-from-handoff
/plugin install text@devdroid             # /text
/plugin install sign-in@devdroid          # /sign-in
/plugin install career@devdroid           # /jobs
/plugin install docs@devdroid             # /apple-docs /windows-docs
/plugin install dev-tools@devdroid        # /difit /gitpass /timetravel /building-rules /live-fetch-skill-builder
/plugin install utils@devdroid            # /airdrop /capture-window
```

In Claude Code, installing a plugin also installs the plugins it needs: every plugin brings the devdroid core, text also brings session-tools, and career also brings sign-in, session-tools and docs. Codex installs only the plugin you name, so add those alongside.

In Codex, install the core first, then the plugins you want:

```bash
codex plugin marketplace add inbarajaldrin/devdroid
codex plugin add devdroid@devdroid
codex plugin add session-tools@devdroid
codex plugin add text@devdroid
codex plugin add sign-in@devdroid
codex plugin add career@devdroid
codex plugin add docs@devdroid
codex plugin add dev-tools@devdroid
codex plugin add utils@devdroid
```

## Updates

From 1.0.0 onward, a daily background check announces new releases in the terminal.
Run `/devdroid:update` in Claude Code, or `$devdroid:update` in Codex CLI (also in
`/skills` under devdroid). It shows release notes, asks you to confirm, updates
installed plugins and runtimes, and checks their health. Runtimes you have not
set up are skipped. Finish with `/reload-plugins` in Claude Code, or restart
Codex and review changed hooks in `/hooks`.

If you installed the earlier unnumbered release, get the core once by hand.
In your shell, for Claude Code:

```sh
claude plugin marketplace update devdroid
claude plugin install devdroid@devdroid
claude plugin update devdroid@devdroid
```

Run `/reload-plugins`, then `/devdroid:update` to update your other installed
plugins and runtimes. For Codex:

```sh
codex plugin marketplace upgrade devdroid
codex plugin add devdroid@devdroid
```

Restart Codex, trust the core's hook in `/hooks`, then run `$devdroid:update`.
You can also enable Claude Code's own auto-update for devdroid in `/plugin` →
**Marketplaces**. It follows the configured marketplace ref; the built-in updater
advances release-tag pins and upgrades installed runtimes.

To turn off notices set `DEVDROID_NO_UPDATE_CHECK=1`, or set `checkUpdates` to
`false` in `~/.config/devdroid/settings.json`. See [update settings](plugins/devdroid/README.md)
for private trial repositories, pre-release opt-in, and branch/tag selection.
Release notes live in [CHANGELOG.md](CHANGELOG.md).

## Plugins and their skills

**devdroid**

| Skill | What it does |
|---|---|
| `update` | Show release notes, update installed devdroid plugins and runtimes, and check their health |

**session-tools**

| Skill | What it does |
|---|---|
| `ask` | Message any Claude Code or Codex agent, across providers and your connected machines: dispatch work, review changes, get a second opinion |
| `browse-chat-history` | Search past sessions, and trace who wrote a file and why |
| `fork-session` | Branch a Claude Code or Codex session at any turn, leaving the original alone |
| `move-session` | Move an agent's session (Claude Code or Codex), and its workspace when it needs one, to another machine over ssh, and bring it back with the new turns |
| `handoff` | Write a note so a fresh agent can pick up the work |
| `continue-from-handoff` | Resume from the latest handoff note |

**text**

| Skill | What it does |
|---|---|
| `text` | Talk with your agents over WhatsApp: message them from any chat, hear back when long work finishes, and add commands that run your own scripts. Choose for each chat who answers and who may wake them, set each agent's role and the permissions it holds for the work you hand it, and give an agent temporary access to answer or work with anyone in your contacts |

**sign-in**

| Skill | What it does |
|---|---|
| `sign-in` | Sign in to any website once to automate work there with your agent |

**career**

| Skill | What it does |
|---|---|
| `jobs` | A personal job search: scan the companies you choose, prepare one application at a time for your approval, and track it all in a local website and iPhone app |

**docs**

| Skill | What it does |
|---|---|
| `apple-docs` | Helps you set up and build apps for iPhone, iPad, Mac, Apple Watch, Apple TV and Vision Pro, working from Apple's current documentation |
| `windows-docs` | Helps you set up and build Windows apps, tools and installers, working from Microsoft's current documentation |

**dev-tools**

| Skill | What it does |
|---|---|
| `difit` | Show a change as a GitHub-style diff in your browser and collect your comments |
| `gitpass` | Catch stale claims and leftover process notes before a commit |
| `timetravel` | Take a detour mid-task, then hand back only the outcome |
| `building-rules` | The discipline for building and porting software with agents |
| `live-fetch-skill-builder` | Turn a website into a skill that reads it live |

**utils**

| Skill | What it does |
|---|---|
| `airdrop` | Send a file from a Mac to a nearby Apple device |
| `capture-window` | Screenshot or record an app window in the background |

## Credits

See [NOTICES.md](NOTICES.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
