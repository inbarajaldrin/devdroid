# text

Talk with your agents over WhatsApp: message them from any chat, hear back when long work
finishes, and add commands that run your own scripts. Choose for each chat who answers, who
may wake them and whether replies wait for your OK; set each agent's role and the permissions
it holds for the work you hand it; and give an agent temporary access to answer or work with
anyone in your contacts.

/text reaches your agents through `/ask`, so install session-tools as well. The
[rules](skills/text/references/rules.md) and [operations](skills/text/references/operations.md)
references describe chat rules, commands and setup.

## Technical details

Requires Node 22+ and Python 3.10+. Account state lives in `~/.devdroid/text`.

The `/usage` macOS alerts use the repository's canonical
`shared/mac-alert.applescript`, vendored locally as `scripts/usage-alert.applescript`.
After editing the canonical source, run `node scripts/vendor-mac-alert.mjs` from
the repository root. Both plugins test that their copies match; each installed
plugin uses only its own copy. Forms support clickable details, labelled fields,
Edit shortcuts, a default Done button and distinct timeout and Cancel replies.

## License

Apache-2.0, see [LICENSE](LICENSE). Baileys is an npm dependency under its MIT license:
[WhiskeySockets/Baileys](https://github.com/WhiskeySockets/Baileys). Other dependencies carry
their own licenses in their distributions.
