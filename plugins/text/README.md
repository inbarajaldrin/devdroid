# text

Licensed under [Apache-2.0](LICENSE).

Talk with your agents and other people over WhatsApp. Each chat has its own rules for
which agent answers, who may wake it, and whether replies wait for your OK. Agents are
reached through session-tools `/ask`.

Offline proof (Node 22+, Python 3.10+, and the pinned Baileys test dependency):

```sh
# Prepare once outside the distributable (npm preparation needs network):
mkdir -p .scratchpad/sdk
cp text/engine/baileys/package*.json .scratchpad/sdk/
npm ci --prefix .scratchpad/sdk --ignore-scripts --no-audit --no-fund
# Tests themselves use no network, WhatsApp or phone:
node --test text/tests/*.test.cjs
```

Install session-tools `/ask` separately. The engine uses its documented lookup:
`ASK_SCRIPT`, a sibling ask skill, `CLAUDE_PLUGIN_ROOT`, user skills, then the
session-tools plugin registry or enclosing marketplace catalog. Setup
requires that dependency and records its path for the runtime; no `/ask` source is
copied into the plugin or runtime. `/ask` tests live beside that skill and run with
`python3 -m unittest discover -s <session-tools>/skills/ask/tests -p 'test_*.py'`.

The runtime source and dependency lock are in `engine/`. Installed dependencies and
account state belong only in the runtime destination, never in this plugin.
See [rules](skills/text/references/rules.md) and [operations](skills/text/references/operations.md).

Failures keep the original message and tell you the cause privately. Only proven
temporary transport failures retry on their own. Once the cause of any other failure
is fixed, the agent sends it again; you can also reply `resend`. `setup.cjs doctor` checks installed source, dependencies,
the engine and its macOS launchd or Linux systemd user service. `setup.cjs repair`
preserves customized source while repairing dependencies and staged service files.
Doctor is read-only. Repair reports held failures privately to the owner, releases
no held work, and activates no service.

Baileys is provided as an npm dependency under its MIT license:
[WhiskeySockets/Baileys](https://github.com/WhiskeySockets/Baileys).
Other dependencies carry their own licenses in their distributions. No third-party
implementation source is vendored in this plugin.

Tests call the real pinned Baileys ID generator. `TEXT_BAILEYS_PACKAGE` can point to
an already prepared Baileys package; no dependency is installed into the plugin.
