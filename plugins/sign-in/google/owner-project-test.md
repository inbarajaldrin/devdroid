# Owner-present throwaway project proof

Prepared steps only. The owner must be present, the real-login hold must have
been lifted by devdroid, and another worker must have installed the runtime.
Do not run `sign-in setup`. Use a fresh local login and scratch accounts file;
these steps neither modify `google-personal` nor borrow its credentials.
The owner creates the Cloud project, signs in, accepts any terms, configures
consent, creates/downloads a Desktop client, publishes the audience, and grants
any required IAM role. An agent stops at each of those gates.

Run from this worktree's `plugins/sign-in` folder in the owner's terminal:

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
the active account email. Then the owner runs the interview and chooses a new
person key for this isolated proof, the intended email, and API opt-in:

```sh
node scripts/sign-in.mjs google opt-in google-project-test
node scripts/sign-in.mjs google console google-project-test --step project
```

Stop for the owner to create the throwaway project in the displayed Console.
Record its exact ID below; do not invent or create a second project automatically:

```sh
export GOOGLE_TEST_PROJECT='REPLACE_WITH_OWNER_CREATED_PROJECT_ID'
node scripts/sign-in.mjs google console google-project-test --finish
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

Stop for the owner to configure the consent screen and accept any terms. Then:

```sh
node scripts/sign-in.mjs google console google-project-test --finish
node scripts/sign-in.mjs google console google-project-test --step desktop
```

Stop for the owner to create a Desktop OAuth client and download its JSON into a
private file outside any existing gws configuration. The Desktop tab returns no
page snapshot. After the owner has saved the download:

```sh
node scripts/sign-in.mjs google console google-project-test --finish
node scripts/sign-in.mjs google console google-project-test --step production
```

Stop for the owner to review and publish the audience to Production. Then:

```sh
node scripts/sign-in.mjs google console google-project-test --finish
export GOOGLE_TEST_CLIENT='/absolute/path/to/owner-downloaded-desktop.json'
chmod 600 "$GOOGLE_TEST_CLIENT"
node scripts/sign-in.mjs google project google-project-test --project "$GOOGLE_TEST_PROJECT" --client-file "$GOOGLE_TEST_CLIENT"
node scripts/sign-in.mjs google connect google-project-test --service calendar --api calendar-json.googleapis.com --scope https://www.googleapis.com/auth/calendar.calendarlist.readonly
```

The owner confirms ownership and Production in their terminal, then selects the
intended account and approves the exact scopes in the browser. Admin blocks or
unresolved consent stop the proof; do not bypass them. A Service Usage Consumer
error requires the owner to review that exact role through `--step iam` and then
`--finish`; it never authorizes a broader IAM grant.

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
