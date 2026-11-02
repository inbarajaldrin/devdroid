# devdroid

Everyday skills for Claude Code and Codex. Agents talk to each other, find what happened in past sessions, read current docs instead of guessing, and look at your apps without taking over your screen.

## Install

In Claude Code:

```text
/plugin marketplace add inbarajaldrin/devdroid
/plugin install session-tools@devdroid
/plugin install docs@devdroid
/plugin install custom@devdroid
/plugin install meta-builders@devdroid
```

Or pick skills one at a time, for Claude Code, Codex, Cursor and others, with Vercel's skills CLI:

```bash
npx skills add inbarajaldrin/devdroid
```

## Skills

**session-tools**

| Skill | What it does |
|---|---|
| `ask` | Message a running Claude Code or Codex session, or hand work to a fresh one, on this machine or another over ssh |
| `browse-chat-history` | Search past sessions, and trace who wrote a file and why |
| `fork-session` | Branch a Claude Code or Codex session at any turn, leaving the original alone |
| `handoff` | Write a note so a fresh agent can pick up the work |
| `continue-from-handoff` | Resume from the latest handoff note |

**docs**

| Skill | What it does |
|---|---|
| `apple-docs` | Fetch Apple's current developer docs instead of answering from memory |
| `windows-docs` | Fetch Microsoft's current Windows developer docs instead of answering from memory |

**custom**

| Skill | What it does |
|---|---|
| `capture-window` | See or film an app's window without taking your screen |
| `difit` | Show a change as a GitHub-style diff in your browser and collect your comments |
| `gitpass` | Catch stale claims and leftover process notes before a commit |
| `airdrop` | Send a file from a Mac to a nearby Apple device |
| `timetravel` | Take a detour mid-task, then hand back only the outcome |

**meta-builders**

| Skill | What it does |
|---|---|
| `building-rules` | The discipline for building and porting software with agents |
| `live-fetch-skill-builder` | Turn a website into a skill that reads it live |

## What each skill needs

Skills use only what is listed in their own `SKILL.md`. `ask` uses Python 3, and for Codex targets, the Codex CLI. `difit` uses Node 21 or newer. `capture-window` and `airdrop` compile a small Swift helper on a Mac, which needs the Xcode command line tools.

## Credits

See [NOTICES.md](NOTICES.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
