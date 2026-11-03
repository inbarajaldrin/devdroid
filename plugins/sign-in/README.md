# sign-in

Sign in to any website once, in its own login; your agents can then work there
for you without ever seeing your password.

Each login has its own browser profile. Open the site, sign in by hand, and let
your agent continue. The plugin records the identity the page exposes without
asking you to confirm it again. A second identity on the same website gets a
second login and profile. Your signed-in session stays private on your machine.

From this plugin's folder, replace the example origin with your website:

```sh
node scripts/sign-in.mjs setup
node scripts/sign-in.mjs add-site --site example --origin https://www.example.org --private-machine
node scripts/sign-in.mjs open example
# Sign in by hand in the window that opens.
node scripts/sign-in.mjs drive example -- browser --session example-read open https://www.example.org/
node scripts/sign-in.mjs drive example -- browser --session example-read extract
```

The calling agent receives a short notice when sign-in completes, fails or is
cancelled. `open example --notify NAME_OR_ID` chooses another recipient.
Notifications use the installed session-tools `/ask` script; `ASK_SCRIPT` can
specify its absolute path. If delivery fails, sign-in still completes and
`sign-in-status example` shows the notification result. It is never retried
automatically. No page content or identity values are included in notices.

Browsers start when needed and close after two idle minutes. Work in progress
keeps its browser open. `overview` shows which logins are running and why;
`doctor` checks the installation without opening a browser.

No website-specific code is needed for a generic login. Its identity check uses
the site's origin, visible account labels and recognizable sign-in states.
These checks are labelled lower assurance; they do not claim a personal identity
the page does not expose. Supported named identity checks can read more specific
account facts. Agents stop on a sign-in page, challenge or identity mismatch.
Browser reads run in the background. Changes on a website require your permission.

Optional Google API access has its own consent and scope choices. Setup asks
what you want and remembers approvals, refusals and ask-every-time preferences.
The [skill](skills/sign-in/SKILL.md), [command reference](skills/sign-in/references/operations.md)
and [Google API guide](skills/sign-in/references/google.md) explain these choices.

## Technical details

Requires Node 22+ on macOS arm64/x64 or Linux x64. Keep logins on a private
machine; remote access uses SSH. Some native sign-in dialogs require a laptop.
The browser profile and account data default to `~/.devdroid/browser`.

The verified installation pins OpenCLI 2.0.2, Chrome for Testing 149.0.7827.22
and the official extension 1.0.26. Optional gws 0.22.5 installs on first API use.
Setup verifies downloads and runtime checksums, preserves account data, and
does not start a browser or daemon. License information is in [LICENSE](LICENSE)
and [NOTICE](NOTICE).

```sh
node scripts/sign-in.mjs --help
node scripts/test.mjs
node scripts/mutation-check.mjs
node scripts/runtime-check.mjs
```

Tests use isolated files and fixtures; no signed-in browser is required.
