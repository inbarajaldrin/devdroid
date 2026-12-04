# devdroid

Everyday skills for Claude Code and Codex.

## Install

Paste this into Claude Code or Codex:

> What can I do with devdroid? Walk me through its onboarding process: https://github.com/inbarajaldrin/devdroid/blob/main/onboarding.md

### Manual install

In Claude Code, add the marketplace once, then install the plugins you want. Each plugin brings the skills listed after it:

```text
/plugin marketplace add inbarajaldrin/devdroid
/plugin install devdroid@devdroid         # /devdroid:update
/plugin install session-tools@devdroid    # /ask /browse-chat-history /fork-session /move-session /handoff /continue-from-handoff
/plugin install text@devdroid             # /text
/plugin install sign-in@devdroid          # /sign-in
/plugin install career@devdroid           # /jobs
/plugin install apple-docs@devdroid       # /apple-docs
/plugin install windows-docs@devdroid     # /windows-docs
/plugin install dev-tools@devdroid        # /difit /gitpass /timetravel /building-rules /live-fetch-skill-builder
/plugin install utils@devdroid            # /airdrop /capture-window
```

In Claude Code, installing a plugin also installs the plugins it needs: every plugin brings the devdroid core, text also brings session-tools, and career also brings sign-in and session-tools. Career’s later setup installs apple-docs for its iPhone app. Codex installs only the plugin you name, so add those alongside.

In Codex, install the core first, then the plugins you want:

```bash
codex plugin marketplace add inbarajaldrin/devdroid
codex plugin add devdroid@devdroid
codex plugin add session-tools@devdroid
codex plugin add text@devdroid
codex plugin add sign-in@devdroid
codex plugin add career@devdroid
codex plugin add apple-docs@devdroid
codex plugin add windows-docs@devdroid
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

**session-tools**: useful agent tools for orchestration across sessions and machines

- `/ask`: message or delegate work to Claude and Codex agents, in either direction and across your machines
- `/browse-chat-history`: search every past session (Claude Code, Codex, Cursor) on any of your machines, trace which agent changed a file and why, and recover a lost file
- `/move-session`: move a Claude or Codex session, with its subagents and working files, to another machine or another folder, and back
- `/fork-session`: branch a session from a chosen point, keeping the original
- `/handoff` and `/continue-from-handoff`: write a handoff note for a fresh agent, and pick up from it

**sign-in** · `/sign-in`: your agents use websites you sign in to

- read pages, search and export your data
- fill in forms, download files, click through multi-step flows
- submit, order or send when you ask for exactly that, otherwise with your go
- Gmail, Calendar, Drive and your other Google apps, within the permissions you approve

**text** · `/text`: your agents on WhatsApp

- message any agent from your phone, by swipe-replying or tagging it by name
- get told when work finishes, or when an agent needs you
- approve what agents want to send or do, with one tap
- add an agent to a WhatsApp group, with a role you give it
- agents can respond to people on your behalf
- see every running agent across your machines

**docs**: your agents build for Apple platforms and Windows using current official docs

- `/apple-docs`: build apps for iPhone, iPad, Mac, Apple Watch, Apple TV and Vision Pro; check which features your supported system versions have; package, sign and notarize Mac apps; build Safari extensions, new or ported from Chrome or Firefox
- `/windows-docs`: build Windows apps, tools and installers

**career** · `/jobs`: your agents help run your job search

- find openings at companies you choose
- prepare application answers from your resume for each role
- review each application with you before submitting and track the outcome

**dev-tools**

Tools for building software with agents, from reviewing a change to checking it before you commit.

**utils**

Send a file to your iPhone or iPad with AirDrop, and screenshot or record an app window in the background.

## Credits

See [NOTICES.md](NOTICES.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
