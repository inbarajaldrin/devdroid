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

## Versioned releases

`VERSION` is the release version. Each Claude manifest carries it once; the
marketplace entries carry none. Codex manifests are generated from the Claude
manifests. Use `node tools/release.mjs bump 1.1.0` to change every manifest and
refresh the affected sign-in checksum. Pre-release semver such as `1.1.0-test.1`
is supported. `node tools/release.mjs check` and the core tests fail on drift.

A release consists of a version bump, a user-facing entry at the top of
`CHANGELOG.md`, one clean release commit on `main`, its `v<version>` git tag,
and a GitHub release containing that changelog entry. Prepare the commit through
normal review; keep its tree identical to the candidate tested below. Check:

```sh
node tools/release.mjs check
python3 tools/sync_codex.py --check
node scripts/vendor-mac-alert.mjs --check
node plugins/sign-in/scripts/runtime-check.mjs
node --test plugins/devdroid/tests/*.cjs
claude plugin validate .
for plugin in plugins/*/.claude-plugin/plugin.json; do
  claude plugin validate "${plugin%/.claude-plugin/plugin.json}"
done
```

Run the remaining suites below for every release. Confirm `git status --short`
is empty and you are on `main` before tagging. The following publishing steps
are performed by the owner, after review and a private trial:

```sh
mkdir -p .scratchpad
node tools/release.mjs notes 1.0.0 > .scratchpad/release-notes.md
git tag -a v1.0.0 -m "devdroid v1.0.0"
git push origin main v1.0.0
gh release create v1.0.0 --title "devdroid v1.0.0" --notes-file .scratchpad/release-notes.md
```

Replace 1.0.0 with the prepared version. Claude Code's `plugin tag` command
creates separate `<plugin>--v<version>` tags used for dependency version-range
resolution. This repository uses bare dependencies and one repository release
`v<version>`; no per-plugin tags are needed for this update path.

### Try a release before publishing it

Use a separate **private GitHub repository** for trials. The owner creates it;
no test tags or pre-releases go to the public repository. GitHub's pre-release
flag works with a final-version tag, which lets the identical candidate commit
be released publicly later. For example, use `v1.0.0` in the private repo with
`--prerelease`, and the same tag in the public repo with a full release. This
avoids changing the tested manifests to remove a semver suffix. Suffix versions
such as `1.0.1-test.1` are also supported for trial-only builds.

1. Put an older core-equipped baseline on a `baseline` branch of the private
   repo. For the first release there is no older numbered public baseline:
   make a disposable private clone, run `node tools/release.mjs bump 0.0.0-test.0`,
   and commit that baseline only there. Give it the private tag `v0.0.0-test.0`
   so the rollback commands can select it. Keep the actual release candidate intact.
2. Use a separate OS account, or a temporary `HOME` with separate `CODEX_HOME`,
   `CLAUDE_CONFIG_DIR`, and XDG directories. A HOME-only profile leaves runtimes
   uninstalled; use a separate OS account to exercise its user services. Give
   that profile git read access with its own credentials (`gh auth login` and
   `gh auth setup-git`, or an existing noninteractive git credential).
3. In the clean Claude Code profile run `/plugin marketplace add OWNER/PRIVATE-REPO#baseline`
   and `/plugin install devdroid@devdroid`, plus the plugins to test. The unpinned
   form is `/plugin marketplace add OWNER/PRIVATE-REPO`. In Codex use
   `codex plugin marketplace add OWNER/PRIVATE-REPO --ref baseline`, then
   `codex plugin add devdroid@devdroid` before other plugins.
4. Set `DEVDROID_UPDATE_SOURCE=OWNER/PRIVATE-REPO` and
   `DEVDROID_UPDATE_CHANNEL=prerelease` in that profile (or the `source` and
   `channel` settings in its `~/.config/devdroid/settings.json`). Leave
   `DEVDROID_UPDATE_REF` unset to test release discovery. Authenticate API reads
   with that profile's `gh` login or `GH_TOKEN`/`GITHUB_TOKEN`; do not put tokens
   into settings, command arguments or files in the repo. Trust the core hook
   in Codex's `/hooks`.
5. Generate the candidate notes with `node tools/release.mjs notes 1.0.0 > .scratchpad/release-notes.md`
   (create `.scratchpad` first). From the clean candidate commit, push **only to the private repo**:
   `git push PRIVATE-GIT-URL HEAD:refs/heads/candidate HEAD:refs/tags/v1.0.0`.
   Publish there with `gh release create v1.0.0 --repo OWNER/PRIVATE-REPO --prerelease --target candidate --notes-file .scratchpad/release-notes.md`.
6. Start a new session to see the update notice. A prior check is cached for a
   day, including errors; to force the trial's next check remove only that
   test profile's `~/.cache/devdroid/update.json`. Run `/devdroid:update` (Codex:
   `$devdroid:update`), review the private repository/ref and notes, confirm,
   then verify the doctors and reload instructions. To test a moving branch
   instead, set `DEVDROID_UPDATE_REF=candidate`; a fixed tag also works.
7. Remove the disposable profile after testing (remove any services while
   still logged into its separate OS account). Publish the identical candidate
   commit to the public repo's `main`, with its full tag and GitHub release,
   using the release steps above. Private baseline and trial-only commits stay
   in the private repo.

The public default uses the marketplace's own GitHub source and full releases
only; normal users never receive private trial notices. Claude Code background
marketplace auto-update cannot prompt for private git credentials and may fail
silently, so test the manual `/devdroid:update` path. After an update, the
marketplace is pinned to the reviewed ref; the next core update advances it.

## Maintainer deployment

`tools/deploy.mjs` deploys a working checkout to your own machines.
Run `node tools/deploy.mjs [--host SSH_ALIAS] [--only sign-in,text,plugins]`.
Preflight: `node scripts/vendor-mac-alert.mjs --check` and
`node plugins/sign-in/scripts/runtime-check.mjs`.
It refuses stale vendored files/checksums, a dirty remote-deploy source, changed
marketplace checkouts, ignored-file conflicts, and an unverified ask provider or
service environment. Marketplace users use `/devdroid:update`.

## Setup conversations

A skill that needs the user's choices asks them as a short interview: one question at a time, each with a recommendation, resolving one decision before the next, and never asking what the machine or saved choices already answer. This follows Matt Pocock's [`grill-me`](https://github.com/mattpocock/skills/tree/main/skills/productivity/grill-me) skill.

## Tests

Tests are one way to prove a change works, not the default. Prefer no new test over a bad one.

Add a test only when it protects one of three things: behavior users rely on, a bug that actually happened, or a safety boundary (secrets, passwords and codes, permissions, messages to other people, their data, commands that reach the user's other machines, and never touching the user's real state). Two checks decide whether a test earns its place:

- **The two-edit rule.** Imagine breaking the behavior: the test must fail. Imagine changing only the internals: the test must still pass. Keep a test that catches the first edit and survives the second; rewrite or delete the rest.
- **Able to fail.** A test must have been seen to fail on a broken version of what it guards. A check you have never seen fail proves nothing.

Prefer one test that covers a behavior end to end over many narrow ones. For refusals, keep one test per refusal the caller handles differently, asserting its code, not its message. Never write tests to reach a coverage number.

Some checks belong elsewhere: a rule about how code is written becomes a lint or a check script, not a test that reads source text; a design preference becomes a written decision; many orderings of one state machine become one small model checked for every ordering. Remove tests a change makes obsolete.

Cheap tests run on every change; expensive ones (real browsers across every login, full simulations, the whole suite set) run once per release candidate.

These principles follow pstack's testing skills ([cursor/plugins, `pstack/skills`](https://github.com/cursor/plugins/tree/main/pstack/skills): `principle-test-behavior-not-implementation`, `tdd`, `principle-prove-it-works` and `create-formal-verification-skill`), including the two-edit rule and able-to-fail.

Every suite runs in disposable homes set up by `test-support/` before any test code loads, and fails if it reads or writes the real home. Fake only what would reach real accounts, services, other machines or the network; local Chrome, a disposable OpenCLI install, native macOS tools and real git repositories in temporary folders are fine.

## Release test commands

The plain suite commands bootstrap disposable homes through `test-support/`.
Sign-in and career discover installed Chrome and install their pinned OpenCLI
in disposable test homes; browser tests use throwaway profiles. The macOS alert
renderer and capture-window suites exercise native tools on supported systems.
No suite needs a signed-in account. Only the core plugin's tests restrict PATH
to their own CLI fixtures and block external network calls; their GitHub
responses are injected.

```sh
TEXT_BAILEYS_PACKAGE=/path/to/node_modules/baileys node --test plugins/text/tests/*.cjs
uv run -q --with pytest python -m pytest -q plugins/session-tools/skills/ask/tests
uv run -q --with pytest python -m pytest -q plugins/session-tools/skills/move-session/tests
node --test plugins/sign-in/tests/*.test.mjs
(cd plugins/career/tools && uv run -q --with pytest --with-requirements ../requirements.txt python -m pytest -q)
python3 -B -m unittest discover -s plugins/utils/skills/capture-window/tests
node --test plugins/devdroid/tests/*.cjs
uv run -q --with pytest python -m pytest -q plugins/session-tools/skills/browse-chat-history/tests
uv run -q --with pytest python -m pytest -q plugins/session-tools/skills/fork-session/tests
```

Text's image tests need Pillow on the Python PATH. The Baileys dependency is an
explicit read-only input: after `/text` is installed, the pinned copy is at
`~/.devdroid/text/runtime/engine/baileys/node_modules/baileys`; tests patch disposable copies. See
[`test-support/README.md`](../test-support/README.md) for isolation details.

# Plugin notes

Details moved out of the plugin READMEs, for people changing these plugins.

## docs

Live-fetch checks and agent verification instructions are in the
[Apple docs test guide](../plugins/docs/skills/apple-docs/tests/README.md) and
[Windows docs test guide](../plugins/docs/skills/windows-docs/tests/README.md).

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

### Shared macOS alerts

The `/usage` macOS alerts use the repository's canonical
`shared/mac-alert.applescript`, vendored in text as `plugins/text/scripts/usage-alert.applescript`.
After editing the canonical source, run `node scripts/vendor-mac-alert.mjs` from
the repository root. Both plugins test that their copies match; each installed
plugin uses only its own copy. Forms support clickable details, labelled fields,
Edit shortcuts, a default Done button and distinct timeout and Cancel replies.

### Conversation inspection

Compaction is checked independently of quote visibility. The engine passes the last confirmed
`state.briefed[key].id` as `/ask --inspect --since DELIVERY_ID --briefing-marker FENCE`, including
quote checks and retained work. The saved fence includes its `MESSAGE_` or `UNTRUSTED_` prefix.
The response echoes `since` and `briefingMarker` and reports `compactedSince` as true, false or null.
Exactly one native user input containing both that reply ID header and its unique BEGIN fence
on the active chain proves the briefing's position. A following active compaction proves true;
no following boundary proves false. Missing, duplicated, abandoned or rolled-back input, or
an unprovable chain, stays unknown. History timestamps never determine coverage or order.
The engine skips instructions only on a definite false for the matching ID and fence;
role, age and unsuccessful-delivery conditions remain. Confirmed state preserves the fence
across restarts and delivery pruning; legacy state without its original fence resends instructions.

Both checks read at most 8 MiB. Exact assistant text or a receipt plus the complete same-call
input can prove a quote visible inside that suffix without finding an older compaction.
Claude follows the active parent chain, excluding abandoned branches and sidechains; Codex
validates its selected rollout and replays only provable turn rollbacks. A parent may leave
the byte window only at the oldest retained chain row. Missing evidence in a truncated tail
is unknown, and an unreadable or changing file or exceeded budget also stays unknown.
`compactedAt: null` can coexist with definite relative continuity or quote visibility. The entire
inspection path, including discovery and roster lookup, shares a 0.75-second deadline.
Node starts a dedicated process-group leader, which runs the inspector and reports
completion separately from exit. Success, failure and timeout all receive group-scoped
TERM/KILL cleanup before the leader is reaped; the deadline reserves the final 0.2
seconds for escalation. Only that owned group is signalled; the inspector does not
adopt subprocesses. A grandchild that deliberately leaves that group can outlive inspection.

Quote visibility and continuity are checked before queueing and admission. Compaction
in the instant after inspection can remove an omitted quote or the remembered answering
instructions. This race is accepted; the compact header and this skill still provide
the reply ID, mode and answering procedure.

A swipe-reply adds no quoted header or body only when the receiving agent's current conversation proves a unique, complete assistant-message match or a successful tool result with the exact WhatsApp message ID whose same call input contains the complete body verbatim. Inline arguments, heredoc variables and same-call file writes use the same receipt rule for send, respond and post. Only native harness JSON escaping is decoded; no shell interpretation is needed. Text without a receipt, receipt without complete text, delivery ID alone, ambiguous receipts and incomplete bodies are not proof. The probe uses the saved complete unlabelled body, excluding the AI label. New sends retain the exact unframed body separately from transport text; only verified transport frames may be stripped.

Claude JSONL and Codex rollouts are read where the agent lives through `/ask --inspect`, including its SSH path. Codex follows the state database's selected revision, inherited ordinal cutoffs and actual turn boundaries for rollbacks. Quote history is inspected only for a quote, with an index cached by file revision and bounded by time and size. Missing, unknown or over-budget history adds the full quoted body and saved file path. If a capped legacy record cannot be recovered from a verified complete reply frame, its text is included with an explicit request for the missing full message; it never suppresses a quote. Quotes are never shortened to snippets; reply-to routing is unchanged.

Doctor probes the resolved `/ask` with `--help` for the inspection flags, including `--since` and `--briefing-marker`, used by
the engine. `ASK_OUTDATED` means: run `/devdroid:update` on this machine. The update
restarts installed engines so they resolve the updated `/ask` path. An inspection failure other than a timeout logs
`ASK_INSPECTION_FAILED` once per engine process; unknown history still includes
the full quote and answering instructions.

### Running the tests

The tests use no network, WhatsApp account or phone. Prepare the pinned Baileys test
dependency once (this step needs the network):

```sh
mkdir -p .scratchpad/sdk
cp plugins/text/engine/baileys/package*.json .scratchpad/sdk/
npm ci --prefix .scratchpad/sdk --ignore-scripts --no-audit --no-fund
TEXT_BAILEYS_PACKAGE="$PWD/.scratchpad/sdk/node_modules/baileys" node --test plugins/text/tests/*.cjs
```

`TEXT_BAILEYS_PACKAGE` can point to an already prepared Baileys package instead. `/ask`
tests live beside that skill:
`uv run -q --with pytest python -m pytest -q plugins/session-tools/skills/ask/tests`.

## sign-in

```sh
node plugins/sign-in/scripts/sign-in.mjs --help
node --test plugins/sign-in/tests/*.test.mjs
node plugins/sign-in/scripts/mutation-check.mjs
node plugins/sign-in/scripts/runtime-check.mjs
```

Sign-in notices go through the installed session-tools `/ask` script (`ASK_SCRIPT`
sets its path); `open LOGIN --notify NAME_OR_ID` picks another recipient, and
`sign-in-status LOGIN` shows whether the notice was delivered. A generic login's
identity check uses the site's origin, visible account labels and recognizable
sign-in states, and is labelled lower assurance. Google Workspace separately
checks the active account email. `doctor` checks the installation without opening a browser.

Tests use isolated files and fixtures; no signed-in browser is required.

## career

The [jobs skill](../plugins/career/skills/jobs/SKILL.md) routes requests to its examples and reference. The engine lives in `plugins/career/tools/`, and dependencies are declared in `plugins/career/dependencies.json`. `tools/career.py check`, run from the career plugin, reports anything that is not working.

### Running the tests

From `plugins/career/tools`:

```sh
npm ci --ignore-scripts --no-audit --no-fund
uv run -q --with pytest --with-requirements ../requirements.txt python -m pytest -q
node --test *.test.mjs
```

The plain Python suite discovers Chrome and prepares sign-in's pinned OpenCLI in a disposable home. `CAREER_TEST_CHROME` and `CAREER_TEST_OPENCLI` can select those test dependencies explicitly. Browser form tests use throwaway profiles and block external network routing; unavailable dependencies produce explicit skips. Tests use invented data and injected dependencies. No test needs a live account or phone.
