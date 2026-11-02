# Contributing to devdroid

This document is the contract for **agents** and **humans** submitting PRs to `devdroid`. Read it end-to-end before touching anything.

`devdroid` is a curated platform — not every plugin or skill belongs here. The bar for inclusion is "the maintainer would actually use this every week." If you're unsure, open an issue first to align on scope before opening a PR.

## Repository layout (cheat sheet)

```
devdroid/
├── .claude-plugin/marketplace.json   # the marketplace manifest — touch this when adding/removing a bundled plugin
├── plugins/<name>/                   # each bundled plugin, self-contained
│   ├── .claude-plugin/plugin.json
│   ├── commands/  agents/  skills/  hooks/   (any subset)
│   ├── _notes/                       # incubation log + open PRDs (per-plugin context)
│   ├── CONTRIBUTING.md               # plugin-specific contributor notes (optional)
│   └── README.md
├── skills/<name>/                    # devdroid-level skills (not plugin-bound)
└── _pending/                         # architecture decisions awaiting human input — read before assuming
```

The `_notes/` folder is institutional: every plugin keeps its incubation log and open PRDs there. Don't touch another plugin's `_notes/` unless your PR's scope explicitly includes that plugin.

## Adding a new plugin

1. **Confirm the plugin belongs in devdroid.** Open an issue describing what it does and why the maintainer would daily-drive it. Wait for ack.
2. **Scaffold the plugin folder** at `plugins/<name>/`:
   - `.claude-plugin/plugin.json` (required) with `$schema`, `name`, `version` (`0.1.0` for new plugins), `description`, `author`, `license`.
   - `.claude-plugin/marketplace.json` (optional — only if the plugin is also independently distributable).
   - At least one of: `commands/`, `agents/`, `skills/`, `hooks/`.
   - `_notes/incubation-log.md` documenting decisions, open questions, fix list. Use the `incubate-plugin` skill if you're starting from scratch.
   - `README.md` with install command, usage, screenshots if applicable.
   - `LICENSE` (Apache-2.0 by default; if different, justify in the PR).
3. **Register the plugin** in `devdroid/.claude-plugin/marketplace.json` — add an entry with `name`, `source: "./plugins/<name>"`, `description`, `category`, `tags`.
4. **Verify install** locally: `claude plugin marketplace add /path/to/devdroid --scope user` then `claude plugin install <name>@devdroid --scope user`. The plugin must surface its slash commands in a fresh session.
5. **Run the plugin's verify gate** (the steps in its `_notes/prds/CONTEXT.md` if one exists, or the equivalent README "verify" section). All must pass.

## Adding a viewer skill to canvas

Canvas has its own contributor doc at `plugins/canvas/CONTRIBUTING.md`. Read it before submitting any canvas-related PR. Summary: each viewer skill is a folder under `plugins/canvas/skills/canvas-<format>/` with a `SKILL.md`, a `render.py` CLI, and templates. The output must be self-contained HTML that runs offline.

## Adding a skill to devdroid (not bound to a plugin)

1. Place under `skills/<name>/` with a `SKILL.md` index file.
2. Add to the top-level `.claude-plugin/plugin.json` `skills` array if it should ship in the devdroid plugin install (most should).
3. Run the per-skill validation cycle from the `incubate-skill` skill:
   - Read end-to-end
   - Invoke headlessly in Claude Code, Codex CLI, and Cursor
   - Prove dispatch via description-only prompts (the hardest gate)
   - Document locks in `_notes/incubation-log.md`
4. The skill must work in all three runtimes (Claude Code, Codex, Cursor) unless explicitly marked single-runtime in its `SKILL.md`.

## PR submission checklist

Before opening a PR:

- [ ] One concept per PR. Adding a plugin AND fixing a bug in another plugin = two PRs.
- [ ] PR title: `<plugin-name>: <terse summary>` for plugin work; `skills/<name>: <summary>` for skill work; `devdroid: <summary>` for marketplace/repo-level changes.
- [ ] PR body links to the `_notes/incubation-log.md` (or the relevant PRD) that describes the scope.
- [ ] If the change touches `.claude-plugin/marketplace.json`, verify the JSON validates and at least one plugin install succeeds against the new manifest.
- [ ] If the change touches a plugin's CLI, run the verify gate documented in that plugin's `_notes/prds/CONTEXT.md` (when present) or its README.
- [ ] No `Co-Authored-By` lines (this repo's convention — applies to both human commits and agent-authored ones).
- [ ] No commits authored by `Claude` / `Codex` / `Cursor` user accounts; the git author must be a real human (or the maintainer's bot account).
- [ ] If the PR introduces a non-obvious decision (e.g., choosing one transport mechanism over another), write it up under `_pending/<topic>.md` first; the PR can reference and resolve the pending note.

## Testing expectations

Each plugin has its own test surface — there's no global test runner. The marketplace-level smoke test is:

```bash
# From a clean shell, against a clean ~/.claude/plugins/cache/:
claude plugin marketplace add /path/to/devdroid --scope user
for p in canvas voice-mode replay-bash; do
  claude plugin install "$p@devdroid" --scope user
done
claude plugin list
# Each plugin must show "Status: ✔ enabled" at the user scope.
```

Per-plugin verify gates live in `plugins/<name>/_notes/prds/CONTEXT.md` (where present) or the README.

## What NOT to do

- **Don't add a plugin that duplicates an existing one.** If you want to extend, contribute to the existing plugin instead.
- **Don't bundle binaries or model weights in the repo.** Plugins fetch dependencies on first use.
- **Don't write "fallback" or "backwards-compat" code paths** that exist only to support older versions of the plugin. SemVer-bump and ship a clean cut.
- **Don't add automated migration scripts** for plugin renames or restructures. The user re-installs after a major version bump; that's the contract.
- **Don't touch `_pending/` files unless your PR resolves the question they pose.** Resolution = decision + PR that implements it + delete the `_pending/` file.

## Questions

Open an issue at the repo. The maintainer responds in the issue thread, not in PR comments — keeps the decision history in one place.
