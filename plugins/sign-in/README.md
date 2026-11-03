# sign-in

Each website and identity has its own named login and persistent private profile.
Open it, let the person sign in by hand, then any agent can read through it after
the recorded identity check and the user's permission rule. Identity is recorded
automatically, without a confirmation interview. Generic sites need only an HTTPS
origin and clearly report lower-assurance page evidence. Browser processes start
on demand and close after the last work lease and a two-minute idle grace.
Node 22+, built-ins only;
the installed software is the pinned stock OpenCLI/browser layer and, if the person
opts into direct Google API access, pinned gws on first use.

```sh
node sign-in/scripts/sign-in.mjs --help
node sign-in/scripts/sign-in.mjs machine
node sign-in/scripts/sign-in.mjs --accounts sign-in/accounts.example.json list
node sign-in/scripts/test.mjs
node sign-in/scripts/mutation-check.mjs
node sign-in/scripts/runtime-check.mjs
```

The example is placeholders. `add-site [LOGIN] --site WORD --origin HTTPS_ORIGIN`
creates a new login; the default name is the site word. A second identity gets a
second name and profile. Existing single-site accounts keep working; legacy
multi-site profiles split only through `split ACCOUNT --keep SITE`, preserving
the chosen site's profile and creating empty profiles for the others.
The [skill](skills/sign-in/SKILL.md) states the idea; the
[command contract](skills/sign-in/references/operations.md) covers migration,
setup, private holders, daemon compatibility, persistent human sign-in, separate
identity checks, remote driving, expiring tunnels and human-only grants.
Setup first interviews the person about sites and optional Google API control, one
question at a time with a recommendation. The [Google contract](skills/sign-in/references/google.md)
covers a person-owned project/Desktop client, exact scopes and isolated account logins.
The human interview saves yes, no and ask-every-time rulings. Human change/revoke
routes manage them later. Page and API payloads are labelled untrusted data; private
client/OAuth leases cannot be read through another browser verb. Unverified Console
transitions stop pending human review. The test entrance isolates HOME and temporary
files inside the repository; direct `node --test tests/*.test.mjs` from this
plugin uses the same isolation and preserves an unresolved temporary path when
it resolves inside the repository. Login deadlines use an injected clock in tests;
loopback binding, caller death and tunnel expiry use explicit events. No live
account or installed browser is needed.

Pins: OpenCLI 2.0.2 and its complete npm integrity lock; Chrome for Testing
149.0.7827.22; official extension 1.0.26. Chrome archives use Google's pinned MD5
object checksum over HTTPS; extension uses SHA-256, npm uses SHA-512 integrity,
and runtime/installed files use SHA-256. Optional gws 0.22.5 official native release
archives use pinned SHA-256 and a verified file receipt. An existing byte-identical official
extension is reused in place. Setup never starts a browser or daemon.

Supported holders: macOS arm64/x64 and Linux x64. Display-free Linux uses new
headless Chrome and the inspect screencast; SSO/native dialogs require live
validation. Never hold accounts on a machine shared with other people.

Sources: [OpenCLI release](https://github.com/jackwener/OpenCLI/releases/tag/v2.0.2),
[Chrome for Testing](https://googlechromelabs.github.io/chrome-for-testing/),
[new headless Chrome](https://developer.chrome.com/docs/automation-and-testing/headless).
Retained published authentication logic is covered by [LICENSE](LICENSE) and
[NOTICE](NOTICE). No /ask, /text, real credentials or site-task automation is bundled.
OAuth state created by a person's later consent remains private on their machine.
