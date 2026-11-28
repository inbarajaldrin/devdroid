# Owner-present throwaway project proof

Prepared steps only. The owner must be present, the real-login hold must have
been lifted by devdroid, and another worker must have installed the runtime.
Do not run `sign-in setup`. Use a fresh local login and scratch accounts file;
these steps neither modify `google-personal` nor borrow its credentials.
The agent drives Cloud setup and asks in one native approval window before each
click, with editable values in that window. The owner alone signs in, accepts
Google Terms of Service (a legal agreement in their name), and approves Google’s
OAuth consent page in the browser. No terminal answers are needed.

The agent runs commands from this worktree's `plugins/sign-in` folder:

```sh
export SIGN_IN_HOME="$PWD/../../.scratchpad/google-owner-project-test"
mkdir -p "$SIGN_IN_HOME"
chmod 700 "$SIGN_IN_HOME"
cp -R "$HOME/.devdroid/browser/opencli" "$SIGN_IN_HOME/opencli"
cp -R "$HOME/.devdroid/browser/opencli-extension" "$SIGN_IN_HOME/opencli-extension"
node scripts/sign-in.mjs add-site google-project-test --site google --origin https://accounts.google.com --private-machine
```

The copies above contain only installed code, not login profiles or API credentials.
Configure the module's identity reader on this scratch login and allocate a free
bridge port before signing in:

```sh
node --input-type=module <<'JS'
import {accountsPath,load,validate} from './lib/accounts.mjs';
import {atomicJSON} from './lib/core.mjs';
import net from 'node:net';
const file=accountsPath(),data=load(file);
data.accounts['google-project-test'].sites.google.identity={
  kind:'google',url:'https://myaccount.google.com/',expected:{}
};
const server=net.createServer();
await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
data.accounts['google-project-test'].bridge.port=server.address().port;
await new Promise(resolve=>server.close(resolve));
validate(data);atomicJSON(file,data);
JS
node scripts/sign-in.mjs open google-project-test --plain
```

Stop for the owner to sign in and click Done. The completed handoff must record
the active account email. Then the agent runs opt-in; the owner confirms in the native window. The recorded
sign-in supplies the email and person key:

```sh
node scripts/sign-in.mjs google opt-in google-project-test
node scripts/sign-in.mjs google console google-project-test --step project
```

The agent runs `google console google-project-test --step project --click Create`.
The owner edits the prefilled project name and clicks Create in the pop-up. If
the text changed, a field-less window offers Use typed / Use proposed / Cancel.
A fast answer reopens the window with the proposal restored. Record
Google’s derived ID from the result below. If an owned project already exists,
record that project instead; do not create another one:

```sh
export GOOGLE_TEST_PROJECT='REPLACE_WITH_OWNER_CREATED_PROJECT_ID'
node scripts/sign-in.mjs google project google-project-test --project "$GOOGLE_TEST_PROJECT"
node scripts/sign-in.mjs google console google-project-test --step api --api calendar-json.googleapis.com
node scripts/sign-in.mjs google console google-project-test --step api --api calendar-json.googleapis.com --click Enable
```

Inspect the result after the API action. If the Console changes to an unsupported
path, stop: the action may have succeeded. The owner checks it and uses `--finish`
before the next step. Never retry an unresolved action automatically.

```sh
node scripts/sign-in.mjs google console google-project-test --step consent
```

Get started is a link from `/auth/overview` to `/auth/overview/create`. The agent
uses the same consent step through App Information (App name and User support
email, then Next), Audience (External/Internal, then Next), and Contact Information
(Text field for emails, then Next; Enter commits the address chip). The agent
prepares fields with `--field NAME --value TEXT`; `--click NAME` offers editable
values and approval before filling or clicking. The fourth stage, Finish, asks
for Google API Services: User Data Policy; the owner completes that legal
agreement in the browser. Its own reading link appears in the handoff and the
Done/Cancel pop-up; Done completes the handoff, while Cancel leaves it waiting.
Create on an earlier stage cannot skip it. If Google asks for terms,
the person reads the page-provided link and accepts them in the browser, then
clicks Done. Use `console --finish` only to recover a handoff left waiting.
Then:

```sh
node scripts/sign-in.mjs google console google-project-test --step desktop
```

The Desktop step opens `/auth/clients/create`. The agent uses Application type,
Desktop app, then Create. Before Create, optionally prepare `Name`; it remains
editable in that approval window. `--click "Download JSON"` asks once and saves
the download privately, mode 600; only its path comes back. An unrecognised
download is retained in the private take folder, never sent to normal Downloads.
A keeper holds deny mode after capture; a new private capture reopens downloading
only into its own private folder. Never inspect its
contents. The Desktop tab returns no snapshot. Then:

```sh
node scripts/sign-in.mjs google console google-project-test --step production
```

The agent clicks `Publish app` and `Confirm`, each after its own approval window.
Then:

```sh
export GOOGLE_TEST_CLIENT='/absolute/path/to/agent-captured-desktop.json'
chmod 600 "$GOOGLE_TEST_CLIENT"
node scripts/sign-in.mjs google project google-project-test --project "$GOOGLE_TEST_PROJECT" --client-file "$GOOGLE_TEST_CLIENT"
node scripts/sign-in.mjs google connect google-project-test --service calendar --api calendar-json.googleapis.com --scope https://www.googleapis.com/auth/calendar.calendarlist.readonly
```

The owner confirms ownership and Production in a pop-up, then selects the
intended account and approves the exact scopes in the browser. Admin blocks or
unresolved consent stop the proof; do not bypass them. A Service Usage Consumer
error lets the agent use `--step iam`, `Grant access`, the proven account and
Service Usage Consumer, then `Save`. Each click asks on screen; broader roles refuse.

After successful consent, print status and a count without returning calendar
names. These wrappers invoke this worktree's public CLI:

```sh
node scripts/sign-in.mjs google check google-project-test --service calendar | node --input-type=module -e '
let text="";for await(const chunk of process.stdin)text+=chunk;
const r=JSON.parse(text);if(!r.ok)throw Error(r.code);
console.log(JSON.stringify({status:r.data.status,service:r.data.service,scopes:r.data.scopes.length}));'
node scripts/sign-in.mjs google read google-project-test --service calendar -- calendarList list --params '{"maxResults":3}' | node --input-type=module -e '
let text="";for await(const chunk of process.stdin)text+=chunk;
const r=JSON.parse(text);if(!r.ok)throw Error(r.code);
console.log(JSON.stringify({calendarCount:(r.data.data.items||[]).length}));'
```

Record the check outcome, read count, and any refusal code. The owner separately
reviews revoking consent and deleting the throwaway Cloud project when finished;
cleanup is a human action. No Cloud project has been created by preparing this
procedure.
