# Disposable application-form probes

Use this entrance only when the person has authorized specific public employer forms and the facts/files to fill. A probe records observations; it grants no submission, consent, account creation or CAPTCHA authority. Keep LinkedIn/Indeed or other login-required checks for the reviewed login handover. Stop at any challenge or personal action. Never seek a way around one.

Use sign-in's installed pinned OpenCLI and Chrome runtime. Set `SIGN_IN_SCRIPT` to its installed `scripts/sign-in.mjs`. Keep the real OS `HOME`. Choose a new private directory for each probe and fresh `probe-` login name. `probe.py` creates an accounts file and profile inside that directory, marks it disposable, and refuses personal or nonempty profiles. Disposable Chrome is headless with mock keychain and basic password storage. Never touch the user's keychain.

Set `OPENCLI_CONFIG_DIR`, `OPENCLI_CACHE_DIR` and `TMPDIR` to private directories outside the career workspace. Do not replace `HOME` or use an existing `jobs` context. When a separately installed private runtime is used, `SIGN_IN_HOME` names its root; it must have the same pins as the installed sign-in plugin. No second OpenCLI pin belongs in career.

From the installed career plugin:

```sh
python3 tools/probe.py --home "$PROBE_ROOT" --handle probe-example open "$AUTHORIZED_URL" --account probe-example
python3 tools/probe.py --home "$PROBE_ROOT" --handle probe-example read
python3 tools/probe.py --home "$PROBE_ROOT" --handle probe-example search-choice 'Exact field name' --query 'Search text'
python3 tools/probe.py --home "$PROBE_ROOT" --handle probe-example fill 'Exact field name' --kind combobox --value-file "$EXACT_OPTION_FILE"
python3 tools/probe.py --home "$PROBE_ROOT" --handle probe-example read
python3 tools/probe.py --home "$PROBE_ROOT" --handle probe-example capture
python3 tools/probe.py --home "$PROBE_ROOT" --handle probe-example close
node "$SIGN_IN_SCRIPT" --accounts "$PROBE_ROOT/.private/probe-accounts.json" bridge-down probe-example
```

Skip search for ordinary text, files, native selects or bounded Yes/No questions. Use the exact returned field type and option label: native button answers use `--kind radio`, not a `choose-option` CLI verb. Value-file contents are verbatim; an appended newline is a different option. For files, the contents name the explicitly chosen local file path. Every write compares the fresh field contract and read-back value; uploads also compare the actual browser File hash. Search buffers remain unanswered until an exact observed option is selected.

Always close the owned tab and stop its disposable bridge in cleanup, including failures. Do not close an unrelated browser or delete another control socket. Guest identity remains unverified, regular signed-in binding refuses it, and both preflight and submission are disabled even if a probe reaches the final review state.

Capture retains private field observations and light DOM; it is not a shadow-DOM recorder or a publishable fixture. Store it outside the repository. Reduce observations into minimal anonymous fixtures, removing personal values, tokens and URL queries before committing. Preserve the distinction between recorded anatomy, synthetic event behavior and live acceptance.

The signed-in workflow uses `career.py search-choice ID NAME --query QUERY` followed by normal `fill ID` preparation. It retains sign-in proof, active-application ownership, exact digests and personal approval. The guest probe is never a substitute for that workflow.
