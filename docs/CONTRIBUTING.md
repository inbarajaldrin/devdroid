# Contributing

Skills live in `plugins/<plugin>/skills/<skill>/`. Each has a `SKILL.md` and whatever it needs beside it, such as `scripts/`, `references/` and `tests/`.

Before opening a pull request:

1. Keep `SKILL.md` short. State the idea, and put detail in references.
2. Keep the frontmatter `description` to 1024 characters or fewer.
3. Run the skill's tests, and `claude plugin validate .` from the repository root. After changing a `plugin.json` or the marketplace, run `python3 tools/sync_codex.py`.
4. Writable state belongs in `~/.devdroid/<skill>/`, never inside the skill.
5. Put no personal data, hostnames or private paths in anything committed.
6. Code kept from another project carries its license and notice, and gets an entry in `NOTICES.md`.

The working rules for building here are in `plugins/dev-tools/skills/building-rules/SKILL.md`.

# Plugin notes

Details moved out of the plugin READMEs, for people changing these plugins.

## text

Requires Node 22+ and Python 3.10+. The runtime source and its dependency lock are in
`engine/`; setup installs dependencies and keeps account state in the runtime folder,
`~/.devdroid/text`. `/ask` is found through `ASK_SCRIPT`, then the location `/ask` publishes in
`~/.devdroid/ask/location.json` whenever it runs, then the Claude Code or Codex plugin
install record; setup records the path it finds.

`setup.cjs doctor` checks the installed source, dependencies, the engine and its macOS
launchd or Linux systemd user service without changing anything. `setup.cjs repair` keeps
your customized source while repairing dependencies and staged service files; it reports
held failures to you and starts no service.

### Running the tests

The tests use no network, WhatsApp account or phone. Prepare the pinned Baileys test
dependency once (this step needs the network):

```sh
mkdir -p .scratchpad/sdk
cp text/engine/baileys/package*.json .scratchpad/sdk/
npm ci --prefix .scratchpad/sdk --ignore-scripts --no-audit --no-fund
node --test text/tests/*.test.cjs
```

`TEXT_BAILEYS_PACKAGE` can point to an already prepared Baileys package instead. `/ask`
tests live beside that skill:
`python3 -m unittest discover -s <session-tools>/skills/ask/tests -p 'test_*.py'`.

## sign-in

```sh
node scripts/sign-in.mjs --help
node scripts/test.mjs
node scripts/mutation-check.mjs
node scripts/runtime-check.mjs
```

Sign-in notices go through the installed session-tools `/ask` script (`ASK_SCRIPT`
sets its path); `open LOGIN --notify NAME_OR_ID` picks another recipient, and
`sign-in-status LOGIN` shows whether the notice was delivered. A generic login's
identity check uses the site's origin, visible account labels and recognizable
sign-in states, and is labelled lower assurance. Google Workspace separately
checks the active account email. `doctor` checks the installation without opening a browser.

Tests use isolated files and fixtures; no signed-in browser is required.

## career

The [jobs skill](skills/jobs/SKILL.md) routes requests to [examples](skills/jobs/examples/) and one [reference](skills/jobs/reference.md). The engine lives in `tools/`, and dependencies are declared in `dependencies.json`. `tools/career.py check` reports anything that is not working.

### Running the tests

From this directory:

```sh
uv run --with-requirements requirements-dev.txt python -m pytest tools -q
npm ci --prefix tools
node --test tools/*.test.mjs
```

Browser form tests also run when `CAREER_TEST_CHROME` and `CAREER_TEST_OPENCLI` point to a temporary headless browser and the stock OpenCLI parser; those tests block external network routing. No test needs a live account or phone.
