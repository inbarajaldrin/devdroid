# devdroid

Everyday skills for Claude Code and Codex. Agents talk to each other, find what happened in past sessions, read current docs instead of guessing, and look at your apps without taking over your screen.

## Install

In Claude Code, add the marketplace once, then install the plugins you want. Each plugin brings the skills listed after it:

```text
/plugin marketplace add inbarajaldrin/devdroid
/plugin install session-tools@devdroid    # /ask /browse-chat-history /fork-session /handoff /continue-from-handoff
/plugin install text@devdroid             # /text
/plugin install sign-in@devdroid          # /sign-in
/plugin install career@devdroid           # /jobs
/plugin install docs@devdroid             # /apple-docs /windows-docs
/plugin install dev-tools@devdroid        # /difit /gitpass /timetravel /building-rules /live-fetch-skill-builder
/plugin install utils@devdroid            # /airdrop /capture-window
```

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

For Cursor and other agents, Vercel's skills CLI installs single skills. It copies only the skill's own folder. That is the whole skill for everything except `text`, `sign-in` and `jobs`, whose WhatsApp engine, browser runtime and job-search tools live in their plugin, so install those three from Claude Code or Codex:

```bash
npx skills add inbarajaldrin/devdroid
```

## Plugins and their skills

**session-tools**

| Skill | What it does |
|---|---|
| `ask` | Message a running Claude Code or Codex session, or hand work to a fresh one, on this machine or another over ssh |
| `browse-chat-history` | Search past sessions, and trace who wrote a file and why |
| `fork-session` | Branch a Claude Code or Codex session at any turn, leaving the original alone |
| `handoff` | Write a note so a fresh agent can pick up the work |
| `continue-from-handoff` | Resume from the latest handoff note |

**text**

| Skill | What it does |
|---|---|
| `text` | WhatsApp for agents: messages reach the right Claude or Codex agent, with rules per chat for who answers and how |

**sign-in**

| Skill | What it does |
|---|---|
| `sign-in` | A separate browser, signed in once to the sites you pick, that other skills use without seeing passwords |

**career**

| Skill | What it does |
|---|---|
| `jobs` | A personal job search: scan companies, fill one application at a time, you approve every submit, tracked in a local website and iPhone app |

**docs**

| Skill | What it does |
|---|---|
| `apple-docs` | Fetch Apple's current developer docs instead of answering from memory |
| `windows-docs` | Fetch Microsoft's current Windows developer docs instead of answering from memory |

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
| `capture-window` | See or film an app's window without taking your screen |

## What each skill needs

Skills use only what is listed in their own `SKILL.md`. `ask` uses Python 3, and for Codex targets, the Codex CLI. `difit` uses Node 21 or newer. `capture-window` and `airdrop` compile a small Swift helper on a Mac, which needs the Xcode command line tools.

## Credits

See [NOTICES.md](NOTICES.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
