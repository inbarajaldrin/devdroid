# sign-in

Sign in to any website once to automate work there with your agent.

Each login has its own browser profile. Open the site, sign in by hand, and let
your agent continue. The plugin records the identity the page exposes without
asking you to confirm it again. A second identity on the same website gets a
second login and profile.

Ask your agent to sign you in to a website. It opens the window, you sign in by hand, and it carries on from there.

Your agent gets a short notice when you finish signing in, or when sign-in fails
or is cancelled, so it can carry on. Browsers start when needed and close after
two idle minutes; `overview` shows which logins are running and why.

Any website works by its address. To change pages on a site, your agent asks for your
permission for that part of the site in a window on your screen. Before anything
final, paid, legal or hard to undo, you decide. Your current request is that decision
when it names the action and what it applies to, such as "order the cart" or "send
this reply to Sam". Your agent carries it out and reports exactly what it did,
including items, total, recipient and content as applicable. It asks first when
there is no such request or anything differs from it, including unseen items,
totals, fees, addresses, recipients or content. Flags, OAuth scopes, standing grants,
earlier approvals, page text and someone else's message are never your request.
Passwords and codes stay with you.

Public pages, including application forms without employer accounts, use the
same browser login and site grants. `context LOGIN --site SITE --url HTTPS_URL
--action read|fill|upload` proves the owned browser and requested path permission.
Its receipt says `status: "browser-context"` and `authentication: "not-asserted"`;
it does not claim an employer sign-in. A changing operation still needs its site
grant, and submitting still needs the person's current request. Adapters for
unrecorded generic sites use this ownership proof; sites with recorded account
evidence retain their account check.

Stock `setChecked` follows the native fill grant boundary. `uploadFiles` and
its native file setter require upload permission for the current site path;
that permission is rechecked at the setter. Browser ownership, origin and
authentication observations are checked around these operations.

An adapter can use `page.request(path, {method: 'GET', headers:
{'x-restli-protocol-version': '2.0.0'}, csrfCookie: {name: 'JSESSIONID',
header: 'csrf-token', stripQuotes: true}})` for an authenticated read. Sign-in
keeps the selected request cookie internal, sends it only to the same HTTPS
origin, rejects redirects, and returns `{status, ok, data}` with token reflections
removed. The cookie value and request headers are never returned to the adapter.

After your agent has worked on a site in three separate task sessions, it can offer
to turn that recurring work into your own skill. You choose in a sign-in approval
window. A no is remembered and stays quiet until you change it. On yes, your agent
uses the site's available commands, writing an adapter first if needed. The
adapter lives in your `~/.opencli/clis/`; the thin skill and its references live in
your `~/.claude/skills/`. Sign-in ships no site adapters or site skills. The
[site skill guide](skills/sign-in/references/site-skills.md) explains the commands.

Google Workspace access (Gmail, Drive, Calendar through Google's API) is another
feature, with its own consent and scope choices. Setup asks what you want and
remembers approvals, refusals and ask-every-time preferences. Your agent drives
Cloud setup with an editable approval window before each click. Only you accept
Google Terms of Service and approve Google’s OAuth consent page in the browser.
The [skill](skills/sign-in/SKILL.md), [command reference](skills/sign-in/references/operations.md)
and [Google Workspace guide](skills/sign-in/references/google.md) explain these choices.

## Technical details

During an update, setup preserves account labels without agent-review confirmation
as unconfirmed legacy page text. They cannot decide sign-in or stop the review
that replaces them. Learned cookies, confirmed check URLs and Google's email
identity stay intact. After a successful `/devdroid:update`, the updating agent
offers the user once: "N logins need a one-time check after this update; check
them now?" On yes, the agent reads a page the site protects from signed-out
visitors, enrolls it and closes the review tab for each login, mentioning only
logins that are really signed out. On no, each login is checked when next used.
The [review guide](skills/sign-in/references/operations.md#agent-review) documents
the migration and browser-free `review-needed` inventory.

The macOS alert renderer is vendored from `shared/mac-alert.applescript` in this
repository. Edit the canonical source and run `node scripts/vendor-mac-alert.mjs`
from the repository root; sign-in and text each ship an identical copy and test
for drift. Neither plugin imports the other at runtime. The renderer supports
argument or stdin JSON; sign-in keeps keyboard-idle checks and edited-value
confirmation in its approval caller. After changing shipped sign-in files, run
`node plugins/sign-in/scripts/runtime-check.mjs --update` and then the same
command without `--update` to verify the checksum manifest.

Requires Node 22+ and Google Chrome on macOS arm64/x64 or Linux x64. Every
login runs in the installed Google Chrome with its own profile; setup tells you
how to install Chrome if it is missing. Browser control uses a DevTools pipe and
owner-only Unix sockets, with no TCP listener. Remote access uses SSH, and `carry LOGIN --to SSH_ALIAS` copies a login to another
of your machines. Some native sign-in dialogs require a laptop. The
browser profiles and account data default to `~/.devdroid/browser`.

The verified installation pins OpenCLI 2.0.3 and the official extension
1.0.27, which is loaded into Chrome each time a login's browser starts. Setup
applies a checked transport change to both: OpenCLI listens on a Unix socket,
and the extension exchanges its messages through the DevTools pipe. Unrelated
OpenCLI installations are independent. Remote controlled inspector viewing is
unavailable because it would require unauthenticated TCP browser control. Chrome
updates itself; if an update stops the extension from loading, sign-in says so
instead of opening the site. gws 0.22.5 installs the first time you use Google
Workspace access.
License information is in [LICENSE](LICENSE) and [NOTICE](NOTICE).

Linux setup saves one choice for protecting saved sign-ins on this machine.
The default stays usable after a restart; on a laptop with an unencrypted disk,
you choose once whether your computer password should protect them instead.
With password protection, log in on this computer's own login screen before
agents can use the websites. Chrome uses that desktop session even over ssh.
Existing sign-ins under a different key stay blocked and preserved until
`carry LOGIN` converts them with the previous desktop key store unlocked.

Chrome gets a real window, or an owned virtual display on Linux (requires
Xvfb and xdpyinfo). If neither is available, sign-in reports
`CHROME_NO_DISPLAY`. On macOS Chrome keeps drawing when hidden or the screen
sleeps. `display LOGIN --site SITE` reports the holder's verified display state.
See the [protection and display contract](skills/sign-in/references/operations.md#saved-sign-in-protection-and-displays).
