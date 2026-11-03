# Career

The career plugin provides **/jobs**: a resume-led job search with public company scans, a local website, an iPhone app, scoped answer reuse, application review and deploy-when-away. The person approves every application before submit.

Start at [the jobs skill](skills/jobs/SKILL.md). Its request table routes to complete [examples](skills/jobs/examples/) and one [reference](skills/jobs/reference.md). Personal material and customizations live in `~/.devdroid/career`, never in this plugin. Chat answers count; Questions is another answer surface. `tools/career.py check` reports broken capabilities.

The engine lives in `tools/`; editable website and iPhone skeletons live once in the skill's examples and are copied into the person's workspace by setup. Dependencies are declared in `dependencies.json`. Browser operations use stock OpenCLI on the /sign-in verified context. WhatsApp is optional and uses only a dedicated career group through /text; agent work uses /ask. Drafting and review each have their own saved agent and model.

Verify from this directory:

```sh
uv run --with-requirements requirements-dev.txt python -m pytest tools -q
npm ci --prefix tools
node --test tools/*.test.mjs
```

Optional DOM tests require `CAREER_TEST_CHROME` and `CAREER_TEST_OPENCLI`: a dedicated temporary headless browser and stock parser/backend, with external routing blocked. No tests need a live account or phone. See [third-party notices](THIRD_PARTY_NOTICES.md).
