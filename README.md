# devdroid

Everyday skills for Claude Code and Codex.

## Install

In Claude Code, add the marketplace once, then install the plugins you want. Each plugin brings the skills listed after it:

```text
/plugin marketplace add inbarajaldrin/devdroid
/plugin install session-tools@devdroid    # /ask /browse-chat-history /fork-session /move-session /handoff /continue-from-handoff
/plugin install text@devdroid             # /text
/plugin install sign-in@devdroid          # /sign-in
/plugin install career@devdroid           # /jobs
/plugin install docs@devdroid             # /apple-docs /windows-docs
/plugin install dev-tools@devdroid        # /difit /gitpass /timetravel /building-rules /live-fetch-skill-builder
/plugin install utils@devdroid            # /airdrop /capture-window
```

In Claude Code, installing a plugin also installs the plugins it needs: text brings session-tools, and career brings sign-in, session-tools and docs. Codex installs only the plugin you name, so add those alongside.

In Codex, the same plugins install the same way:

```bash
codex plugin marketplace add inbarajaldrin/devdroid
codex plugin add session-tools@devdroid
codex plugin add text@devdroid
codex plugin add sign-in@devdroid
codex plugin add career@devdroid
codex plugin add docs@devdroid
codex plugin add dev-tools@devdroid
codex plugin add utils@devdroid
```

## Plugins and their skills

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

## Deploying to a machine

`node tools/deploy.mjs [--host SSH_ALIAS] [--only sign-in,text,plugins]` deploys this checkout's sign-in runtime
and WhatsApp engines to the selected machine. Without `--host`, it updates local Claude Code devdroid
plugins from the registered marketplace. Remote deployment requires a clean local tree at HEAD. It
archives that commit for the runtimes and copies a git bundle of the same commit over SSH to the
devdroid marketplace checkout registered in that host's `~/.claude/plugins/known_marketplaces.json`.
The checkout must be a git repository with no local changes (including untracked files); refusal
leaves the remote checkout and runtimes unchanged. Checkout refuses conflicts with ignored local
files instead of overwriting them. Cleanliness is checked after marketplace refresh, before each
installed-plugin update and before success. Paths containing spaces are supported.
The plugin stage checks out the deployed commit detached, runs `claude plugin marketplace update devdroid`
and updates each installed `@devdroid` plugin. It reports the before/after commits for the host.
Plugins update before engine installation and restart, so the restarted engine resolves the new `/ask`;
a plugin failure stops the deployment before runtime changes. Failure reports include actual HEAD,
working-tree status and completed plugin updates; cleanup errors are appended to the primary failure.
The command verifies the installed session-tools source against the deployed commit, atomically
reconciles the automatic `~/.devdroid/ask/location.json` record with owner-only permissions, and uses
the daemon’s provider resolver to verify the resolved `/ask`. It combines the user manager environment,
unit `Environment=`, declared `EnvironmentFile=` files in order, and final `UnsetEnvironment=`
removals. Optional missing files are skipped; required unreadable files and unsupported contents
refuse verification without printing file values. File quoting follows
[systemd.exec](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html).
Only the required `askScript` setting reaches the resolver, over stdin; saved owner identifiers never
enter process arguments. Verification repeats after catch-up immediately before each engine restart.
An outdated override or mismatched installed provider refuses the deployment. Remote engine
restarts require this verification even when `--only text` omits plugin updates.
Sign-in is upgraded only where it is already installed; its first setup runs with the person at that machine.
Use `--only` to select the runtime or plugin stages you need.

Before any local or remote deployment stage, the command verifies that both
vendored macOS alert renderers match `shared/mac-alert.applescript` and that
sign-in's runtime checksum manifest covers its current files. A failed preflight
exits before SSH, copying, installation, service or plugin changes. Prepare and
commit changes with `node scripts/vendor-mac-alert.mjs` followed by
`node plugins/sign-in/scripts/runtime-check.mjs --update`. Check without deploying
with `node scripts/vendor-mac-alert.mjs --check` and
`node plugins/sign-in/scripts/runtime-check.mjs`.
