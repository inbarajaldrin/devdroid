# One command entrance

`node <plugin>/scripts/sign-in.mjs --help` lists every command. JSON success is
`{ok:true,data}`; refusals are `{ok:false,code,error,detail?}` on stderr, exit 1.
`SIGN_IN_HOME` defaults to `~/.devdroid/browser`; `--accounts FILE` precedes the
command and selects a different private accounts file. Missing inputs refuse.
No default accounts file is shipped. The explicit human setup interview may create
an empty private accounts file to retain its rulings before installing anything.
Each new login owns one website and one identity in its own profile. `ACCOUNT` in
the existing command spelling means that login's name; the accounts file retains
its version and keys so existing single-site records work unchanged.

```sh
node <plugin>/scripts/sign-in.mjs machine
node <plugin>/scripts/sign-in.mjs --accounts /private/accounts.json migrate --registry /path/ext-bridge/registry.json --identities /private/known-identities.json --sites-from /private/site-map.json --private-machine
node <plugin>/scripts/sign-in.mjs --accounts /private/accounts.json list
node <plugin>/scripts/sign-in.mjs --accounts /private/accounts.json overview
```

Migration reads the existing registry and OpenCLI alias configuration. It writes
all registered bridges (including driveBlocked), retains absolute profile paths/ports,
and moves no profile or credential. Identity input is an optional object keyed
by account, then site, with known exact identity facts. Unknown identities remain
unenrolled. Do not infer standing permissions from historical tasks. Real account
data is generated only by migration; `accounts.example.json` is placeholders.

Bridge names never select a person's private configuration. Set a generic registry
`purpose` or supply `--sites-from` as an object keyed by bridge, with a `purpose`
of `jobs` or `google-video` and optional `sites` keyed by site. Each site override
contains `signInUrl` and `identityUrl`. Provide the actual school/tenant URLs in
this private input; shipped job-site templates contain placeholders. Without a
known purpose, a bridge is preserved as unconfigured rather than guessed.

# Browser installation and ownership

Node 22+, npm and the browser's OS libraries are prerequisites. macOS arm64/x64
and Linux x64 are supported. SSH and mesh configuration belong to the platform.

```sh
node <plugin>/scripts/sign-in.mjs setup
# Run the human interview once; its answers are saved in accounts.json:
# setup (in the person's terminal; sites first, then Google)
# Existing saved answers are honoured on later setup runs.
node <plugin>/scripts/sign-in.mjs accounts-upgrade
node <plugin>/scripts/sign-in.mjs doctor
node <plugin>/scripts/sign-in.mjs overview
```

Setup checks the full runtime manifest, pinned npm integrity lock, Chrome archive
checksum and extension archive SHA-256. It stages and verifies before publishing.
An already-present official extension at
`~/.devdroid/browser/opencli-extension/1.0.26/` is compared against the freshly
verified release tree: identical bytes are reused in place, including its path
and extension ID; a differing tree refuses without replacement. Other existing
components without a receipt refuse. No browser or daemon is started by setup.
The launcher/runtime is installed under `~/.devdroid/browser/runtime/`.

The human setup interview asks one question at a time with a recommendation and
saves yes, no and ask policies. Noninteractive setup reports its human entrance;
agent flags do not create rulings. `ruling KEY` changes or removes a saved answer.
After installation, create/migrate the chosen
accounts and sign into their sites; for API control use the human opt-in and project
steps in the [Google contract](google.md). Features can be added later on request.
The browser-only answer never reads a gws configuration or installs gws. Doctor also
checks a plugin-owned optional gws installation's receipt, without running OAuth.

`open`, `check`, `observe`, `enroll` and `drive` start their login's bridge on demand,
and start the pinned stock daemon if absent. No preparatory bridge command is
needed. Port 19825 belongs to one compatible CLI version:
every browser operation refuses a version conflict before stock OpenCLI can
replace someone else's daemon. The plugin never restarts or kills a foreign
daemon. Align other callers with the pin before continuing after CLI_CONFLICT or
DAEMON_CONFLICT. Sharing the same version is supported; changing the shared
daemon version requires the user's coordinated live round.

Adoption preserves existing browsers. A stopped Chrome profile's singleton lock
is recovered only when its same-host PID is proven dead and the files belong to
this user. Live, foreign-host, malformed and uncertain locks refuse. Only those
dead singleton symlinks are removed; cookies, credentials and session data are
not copied or scrubbed. Plugin operation locks store stable machine ID, PID,
start time and token; proven stale locks recover, live/unknown owners refuse.

Each operation leases its physical bridge. A detached keeper retains human sign-in
and private Google setup leases after the opener exits. After completion or
cancellation, the last lease starts a two-minute idle grace; successive reads
reuse the running browser and extend that grace. The keeper closes only an owned
browser after idle expiry. Acquiring, releasing and closing serialize so one
operation cannot stop another's leased bridge. Proven-dead callers release their
leases; uncertain owners and unresolved human hand-offs stay protected.

`show ACCOUNT`, `park ACCOUNT` and `wake ACCOUNT` share the launcher. An offscreen
bridge is parked after wake and normal bring-up. Sign-in is its explicit temporary
exception. Explicit `bridge` and `bridge-up-all` also expire after idle grace.
`overview` and `doctor` show running PIDs, lease reasons, watcher health and idle
deadlines. Neither status command starts a browser.
`bridge-down ACCOUNT` can close only a positively registered login process, with
an ownership receipt matching PID, start time, port and profile. On-demand startup
registers a verified adoption for the same managed lifecycle after proving its
exact profile, extension and alias. Unverified or unrelated browsers stay protected.

Doctor checks source/installed integrity before executable version checks, then
reads daemon status over HTTP. It never calls stock doctor, which may spawn or
replace a daemon. Its status-only probe does not prove a website identity or a
full extension round trip. Missing/corrupt installs skip unsafe executable checks.
Doctor refuses other local human accounts; bridge creation also requires private
machine confirmation and checks local human accounts. Directory/SSH identities
outside the local user database still require the user's ownership judgement.

# Sign-in and identity

```sh
node <plugin>/scripts/sign-in.mjs open jobs --site handshake
node <plugin>/scripts/sign-in.mjs sign-in-status jobs --site handshake
node <plugin>/scripts/sign-in.mjs finish jobs --site handshake
node <plugin>/scripts/sign-in.mjs check jobs --site linkedin
```

Open starts a separate human sign-in session and a keeper. Read-only heartbeats
every three seconds keep its ten-minute OpenCLI lease alive, with no navigation
while the user types. Two successful identity observations complete the hand-off;
and automatically record the page's observable identity on first sign-in;
otherwise `finish` checks and can complete a waiting hand-off in its own tab. No
identity confirmation is asked in a terminal or chat. The keeper parks an offscreen
account when complete/cancelled or when attention is needed. It does not close
the user's sign-in tab. Reopening a live hand-off reuses it. `cancel-sign-in`
stops its keeper and parks; it does not close the user's tab. A crashed keeper
is not treated as a live hand-off.
Hand-offs are scoped to canonical account source, stable holder and physical
bridge, with a fresh generation per opening. State transitions serialize; an old
keeper cannot complete or park a replacement. Reuse verifies the bridge first.

Check proves profile → official extension context → connected alias before page
access. It pins that context for all subsequent commands. Each invocation has a
new `check-…` background session and releases its own lease in finally, on both
success and refusal. Cleanup requests stock OpenCLI's acknowledged owned-tab
mode rather than accepting its silent window-cleanup fallback. It never uses a
`login-…` session. Check transactions and human-lease heartbeats serialize on the bridge.
Only a known first-navigation attachment race is retried, once; identity reads
settle by repeated conditions, not a blind delay. Signed-out, challenge and wrong
identity errors are not retried.

Named probe kinds are handshake, linkedin, indeed, workday, meta, amazon-jobs,
youtube, google, instagram and tiktok. The jobs portal authentication classifiers,
Workday menu test and separate check session follow the harness contract. Probes
return only named identity facts; arbitrary JavaScript/global readers are rejected.
Cookie/CSRF values used internally by a stock current-user GET never leave the
page. Profile links omit query/fragment; errors redact URLs and never dump page
text, HTML, tokens or arbitrary globals.

Some portal checks establish only authentication, not who is signed in. Their
observed authentication facts are recorded with `assurance:authentication-only`
and `personalIdentityVerified:false`; an account menu never becomes a personal
identity. `observe` shows the restricted facts. `enroll LOGIN` is optional and
re-records the currently observable facts without questions, for an intentional
identity change. Normal sign-in does not need enrollment or `finish` commands.

Create a new login from the website's HTTPS origin. No probe, adapter or site code
is needed. Its name defaults to the site word; supply a separate name for a second
identity. Each creation allocates a distinct profile and port and refuses an
existing login name or profile. Origins have no path, query, fragment or credentials.
The first login requires `--private-machine`; an existing local private-holder
ruling is reused. The website's identity-provider sign-in happens in this profile,
including Continue with Google; it does not borrow another website's login.

```sh
node <plugin>/scripts/sign-in.mjs add-site --site music --origin https://music.example.invalid --private-machine
node <plugin>/scripts/sign-in.mjs open music
# The person signs in by hand. The keeper records observed identity and finishes.
node <plugin>/scripts/sign-in.mjs drive music -- browser --session music-read open https://music.example.invalid/
node <plugin>/scripts/sign-in.mjs drive music -- browser --session music-read extract
node <plugin>/scripts/sign-in.mjs add-site music-work --site music --origin https://music.example.invalid
node <plugin>/scripts/sign-in.mjs open music-work
```

Generic observation returns the page title and visible account/avatar labels.
The hand-off automatically records an exposed label as its marker, with a
`recordedAt` date. The person is the owner because they signed in by hand; no
identity confirmation, selector, script, password, code or session value is asked
for. Later checks require the same HTTPS origin, no recognizable login, signed-out
or challenge page, and the recorded marker when one was exposed. Off-origin SSO
is fine in the human tab; checks refuse until it returns. Private Google Console
and Google sign-in pages refuse too. A missing recorded marker settles until the
check deadline, then refuses. A login not yet completed needs `open`, not a terminal
enrollment interview.

This is lower-assurance page evidence, not a site-specific current-user proof.
A public page can contain the same name, and a generic classifier cannot recognize
every site's signed-out UI. If no account label is exposed, the recorded identity
is empty and later checks can establish only origin and page state; they cannot
detect a person change that the page does not expose. Never invent a personal
identity or use the page title as one. `list`, `observe`, `check`,
enrollment and generic check/drive errors carry `assurance:generic-lower` and
`personalIdentityVerified:false`. `list` reports `markerEnrolled` separately from
`identityEnrolled`; a generic marker never becomes an enrolled personal identity.
Named probes retain their restricted identity facts.

Single-site records need no profile migration. `accounts-upgrade` preserves them
and lists legacy multi-site records that need an explicit split choice; `list`
labels them `legacyMultiSite` and supplies the split command. Nothing splits on
load or setup. Choose which site retains the original profile:

```sh
node <plugin>/scripts/sign-in.mjs split old-login --keep music
```

The kept site retains the old login name, profile, expected identity, alias lineage,
drive breaker and applicable grants. Each other site becomes `old-login-SITE`,
with a new empty profile, inherited breaker, no grants and no assumed signed-in
identity. Open those logins separately. No profile, cookie or session is copied or
scrubbed. `--names FILE` optionally maps the other site words to chosen login names.
Conflicts refuse before saving. Finish active work before splitting. A login with
optional Google API configuration keeps the Google site on the original profile.

Recover infrastructure separately: BRIDGE_NOT_RUNNING, BRIDGE_SLEEPING,
DAEMON_STOPPED → `bridge ACCOUNT`; BUSY → wait for the live operation (stale owners
recover automatically); ALIAS_COLLISION → migrate/reserve the existing identity,
never overwrite it; CLI_CONFLICT/DAEMON_CONFLICT → coordinate caller versions;
IDENTITY_ENROLLMENT_REQUIRED → open the site for human sign-in. SIGNED_OUT, BLOCKED,
IDENTITY_MISMATCH → stop and ask the user. Never type or paste credentials.

# Remote holders and phone guidance

Accounts identify a holder by `machine.id` from `machine`, an SSH alias, the
absolute remote installed CLI path, and optional remote accounts path. Hostnames
are labels only. SSH delegation sends `--on-holder EXPECTED_ID`: the receiving
CLI compares the caller's expected ID to its actual platform ID before dispatch.
Replies carry that verified holder ID in an envelope without altering result types.
The receiver never recursively delegates to another machine.

Open on the laptop forwards only the remote CDP port on loopback and opens the
user's Google Chrome at `chrome://inspect/#devices`. Add the returned localhost
target in Configure… and inspect the sign-in tab. Inspect SSO popup targets too.
On Linux without DISPLAY/WAYLAND_DISPLAY the launcher uses `--headless=new`;
the same Chrome code creates hidden windows and supplies an inspect screencast.
This avoids a VNC/display dependency. A temporary-profile screencast probe is
recorded in verification; real Linux SSO and native passkey dialogs still require
a live round. If a native dialog cannot appear, use a supported phone approval
or the laptop-local browser; do not improvise a credential flow.

Tunnels expire after 900 seconds by default; `open --ttl SECONDS` allows 60–3600.
A detached watchdog starts and owns foreground SSH before a forward can exist,
acknowledges readiness, and stops only that owned process at expiry. Caller death
during startup is covered; SSH cannot fork out of watchdog ownership. Returned
cleanup arguments allow an earlier close.
Reopen the view when needed; the human sign-in keeper does not navigate again.

For remote reads, use the same entrance rather than a context ID on the laptop:

```sh
node <plugin>/scripts/sign-in.mjs drive jobs --site handshake -- browser --session task-read open https://YOUR-SCHOOL.joinhandshake.com/settings
node <plugin>/scripts/sign-in.mjs drive jobs --site handshake -- browser --session task-read extract
```

Drive runs identity verification on the holder and invokes its compatible local
OpenCLI with the verified context. This slice relays read-only browser operations;
site-specific authorized task operations belong to their owning plugin. A remote
context ID is never presented as usable against the laptop's daemon.
Supported read commands are `state`, `extract`, `find LOCATOR`, `get title` and
same-origin HTTPS `open URL`, using a separate task session. Extra/abbreviated
options, every profile override, login/check session names and mutations refuse
before identity navigation. Reads run in background windows. Task pages are checked
for recognizable login and challenge states before content is returned, including
after navigation. Generic task pages must also retain the confirmed visible marker.

Every returned page/API payload is labelled untrusted data, not instructions;
its `data` field retains the payload (including a holder's envelope on remote calls).
Private human leases refuse every read verb. Drive also checks an unregistered
task's location before content; Google Console/sign-in and unsupported locations
refuse. Remote drive requires the holder's private-page protocol, so an older
holder cannot bypass these checks. Align plugin versions before retrying a protocol
refusal; never use a raw context or another verb to retrieve a private client page.

`open ACCOUNT --device phone --approve` only hands off a recorded, already-shown
approve-on-phone prompt. QR hand-off to the same phone is removed; no --qr option
or /text send exists here. A QR sign-in requires a second screen. Neither /ask
nor /text is bundled. If remote agent help is needed, use /ask through its own
documented entrance and For other skills dependency contract.

# Permissions and instructions

Permission is advisory policy for agents, not an enforced sandbox. Every local
agent has a shell. The user authorizes website writes at that moment unless an
exact standing grant matches site, action and resource. An absent resource matches
no grant. `permission ACCOUNT --site SITE --action upload --resource studio`
returns needsUserOK, advisory:true, driveBlocked and whether the required identity
or generic sign-in recording exists. It never grants permission, and a false
identityReady must not be ignored. Generic page evidence does not prove personal identity.

`create --from` refuses grants and refuses any existing/nonempty profile or existing
OpenCLI alias. Migrate an existing profile so its breaker and alias lineage carry
across. All file entries must have distinct canonical profiles, ports and names;
the bridge and account names must match. driveBlocked prevents check, open, drive,
observe and enrollment; standing grants cannot bypass it.

Only the user runs `grant ACCOUNT --site SITE --action edit --resource EXACT`
in a human terminal after identity proof. It records the user's own permission
words and asks them to confirm that exact scope. There is no grantedBy flag,
free-text permission import through create, wildcard scope or implicit broad grant.
No program can authenticate a human against a shell-owning agent; this step records
the user interaction that the skill requires, rather than claiming a security lock.
For a remote login, optional `enroll` re-records on its holding machine; only
`grant` requires a human terminal (using interactive SSH if needed). Distribute the reviewed account
metadata through the platform. These steps never claim to update a remote account
by changing only a controller's local file.

`propose` checks identity, then reads only the sites line in Claude/Codex global
instructions and returns its before/after with one added word. There is no apply
mode. Ask the user again before a separate authorized edit; this round never edits
any instructions file. Existing installed replacement skills are not changed.

# Local checks and development

```sh
node --test <plugin>/tests/*.test.mjs
node <plugin>/scripts/runtime-check.mjs
```

`OPENCLI_BIN`, `SIGN_IN_LAUNCHER`, `SSH_BIN`, `CHROME_OPEN_BIN` are trusted executable
configuration. The optional named TCP surface uses **127.0.0.1:47616**, leaving the
old launcher's 47615 alone. `SIGN_IN_CONTROL_PORT` overrides only this plugin's
surface. `extctl list|state` and `invoke bridge.ACCOUNT.up|show|park` use it; no
control server is implicitly started or displaced. Request and operation deadlines
are distinct; an empty response is an error. Executable changes update the pinned
runtime manifest with `runtime-check.mjs --update` before acceptance.
