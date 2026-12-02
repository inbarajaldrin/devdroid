# Career

The career plugin gives you **/jobs**, a personal job search that starts from your resume. It scans the career pages of companies you choose, prepares one application at a time for your review, and tracks everything in a local website and an iPhone app.

When a site needs an account, you sign in yourself through /sign-in. You can also get updates on WhatsApp through /text. Your resume, answers and records are kept in your own folder, `~/.devdroid/career`, which is yours to change or extend.

Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Finding agent messaging

Career uses the vendored shared /ask reader: `ASK_SCRIPT`, then the owner-only
`~/.devdroid/ask/location.json`, then the session-tools install record in Claude's
or Codex's plugin registry (`CODEX_HOME` or `~/.codex`). An invalid override
refuses; stale automatic records fall through. Run a source checkout's
`python3 /absolute/path/to/ask.py --help` once to publish its location without
messaging an agent. Career does not search sibling skills or marketplace catalogs
for /ask.
