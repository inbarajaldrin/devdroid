# Google Workspace module

This folder owns Google API commands, account metadata and rulings, the active
Google Account reader, OAuth status observation, Console locations and handoffs,
and the pinned gws installation. The public CLI is `scripts/sign-in.mjs`; `lib/accounts.mjs` validates the accounts format.

The plugin's `extensions.mjs` composes this shipped module. The engine calls its
identity, account, CLI, private-control and browser-lifecycle hooks without naming
a website. There is one module and no connector discovery or installation API.
Runtime checksums cover this folder and the composition file, and both initial
installation and runtime upgrades include them.

Unknown identity kinds refuse without rewriting the account. Explicitly retired
kinds listed in the skill's migration data still become generic and require fresh
recording. A missing Google identity implementation cannot downgrade a login.

Credential storage remains machine-local under
`SIGN_IN_HOME/google/accounts/<hash>/`. The hash is SHA-256 of the JSON array
`[canonical(accountsFile), loginName, machineId]`; the source module's location is
not part of it. Moving this implementation requires no accounts or credential
migration. Copying an accounts file to a different path for a proof changes its
hash: any existing credential home must be copied to the scratch file's computed
home explicitly. Browser carry never includes API clients, tokens or keys.

From the plugin folder:

```sh
node --test tests/*.test.mjs
node scripts/mutation-check.mjs
node scripts/runtime-check.mjs
```

The mutation entrance checks the same seven guards: OAuth endpoint, scopes,
admin output, browser identity, environment isolation, Console location after an
action, and concurrent metadata edits. Its implementation lives in this folder.

The [owner-present project proof](owner-project-test.md) covers Console and OAuth
steps that cannot be verified with a fake service. Do not run it unattended.
