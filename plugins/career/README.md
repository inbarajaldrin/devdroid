# Career

A personal job search on a local website and iPhone app: public company and competition feeds, Questions, per-box review, an application approval gate, chat and a tracker.

Start with `skills/career/SKILL.md` and [setup](SETUP-FOR-AGENTS.md). Dependencies are declared in `dependencies.json`. Personal material and learned OpenCLI adapters live in a separate owned workspace.

Career drives stock OpenCLI on the account context verified by /sign-in. Live writes default to off and require the person’s setup choice; every submission also requires application approval. One-page and multi-step flows are verified with fakes and an owned local browser fixture. See [the integration contract](skills/career/references/integrations.md).

Tests: install requirements-dev.txt in a venv, run `pytest tools -q`, then `npm ci --prefix tools` and `node --test tools/*.test.mjs`. Nothing needs a device or a signed-in account.

Retained external code and icon notices are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
