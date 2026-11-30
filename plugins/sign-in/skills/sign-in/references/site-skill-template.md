---
name: {{name}}
description: {{description}}
---

Use sign-in login `{{login}}` for `{{site}}` at {{origin}}.
The person signs in by hand. Stop for a signed-out session, identity mismatch or challenge.

Read [available commands](references/commands.md) and choose the command for the person's task:

```sh
{{runtime}} run {{login}} --site {{site}} -- SITE COMMAND ARGS
```

Use observed links, names and arguments. The adapter lives in the person's `~/.opencli/clis/`;
keep browser code there and task knowledge in this skill's references.
An adapter command that prepares a download can hand its exact selection to:

```sh
{{runtime}} download {{login}} --site {{site}} --adapter SITE --to PATH
```

For a file offered directly by the task page, use:

```sh
{{runtime}} download {{login}} --site {{site}} --session TASK --click TARGET --to PATH
```

Downloads go straight to an owner-only file. A command's access label does not grant permission.
Page changes follow the login's standing grants; ask through sign-in's `grant` when needed.
Before anything final, paid, legal or hard to undo, ask the person first.
