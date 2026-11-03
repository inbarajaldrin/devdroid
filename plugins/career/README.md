# Career

The career plugin gives you **/jobs**, a personal job search that starts from your resume. It scans the career pages of companies you choose, prepares one application at a time for your review, and tracks everything in a local website and an optional iPhone app. Nothing is submitted until you approve it.

When a site needs an account, you sign in yourself through /sign-in. WhatsApp updates through /text are optional. Your resume, answers and records stay in `~/.devdroid/career`, never in this plugin.

For contributors: the [jobs skill](skills/jobs/SKILL.md) routes requests to [examples](skills/jobs/examples/) and one [reference](skills/jobs/reference.md). The engine lives in `tools/`, and dependencies are declared in `dependencies.json`. `tools/career.py check` reports broken capabilities.

Verify from this directory:

```sh
uv run --with-requirements requirements-dev.txt python -m pytest tools -q
npm ci --prefix tools
node --test tools/*.test.mjs
```

Optional DOM tests require `CAREER_TEST_CHROME` and `CAREER_TEST_OPENCLI`: a dedicated temporary headless browser and stock parser/backend, with external routing blocked. No tests need a live account or phone. See [third-party notices](THIRD_PARTY_NOTICES.md).
