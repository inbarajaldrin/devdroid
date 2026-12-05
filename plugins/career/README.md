# Career

**/jobs** runs a personal job search from your resume: find and curate openings, prepare applications with your chosen agents, review and submit when you ask, then track replies. Start on the web; the iPhone app is offered later.

Setup starts with your resume (including whether to update it or convert to LaTeX), role interests and target companies. It then walks eleven steps in order: CV curation, profile facts, voice and claims, targets, sources, volume, review policy, notifications, daily run, mail watching and phone app. After targets, try one guided application, then choose whether to continue setup. You can also configure everything before the first application.

Your CV strategy, searches, volume, review process, agent roles and notifications are your choice. Everyone starts with two taps: approve to fill, then approve the filled application to submit. One tap is offered when the last N filled applications needed no new answers and had no reviewer flags (N starts at 10 and is adjustable), or sooner when you ask. Every submission needs your current request naming those applications; a standing permission cannot submit. Passwords, codes, CAPTCHA and bot checks stay with you.

Your profile, resume, answers, writing preferences, settings, role overrides, records and app mods live in `~/.devdroid/career`. Site commands and knowledge live in OpenCLI adapters under `~/.opencli/clis/<site>/`, and job sites share one sign-in login named `jobs`. The plugin supplies the workflow, role defaults and neutral apps. Updates refresh the base while preserving your own files and overrides.

Read [SETUP-FOR-AGENTS.md](SETUP-FOR-AGENTS.md), [the jobs skill](skills/jobs/SKILL.md) and [the reference](skills/jobs/reference.md). Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Finding agent messaging

Career uses the vendored shared /ask reader: `ASK_SCRIPT`, then the owner-only
`~/.devdroid/ask/location.json`, then the session-tools install record in Claude's
or Codex's plugin registry (`CODEX_HOME` or `~/.codex`). An invalid override
refuses; stale automatic records fall through. Run a source checkout's
`python3 /absolute/path/to/ask.py --help` once to publish its location without
messaging an agent. Career does not search sibling skills or marketplace catalogs
for /ask.
