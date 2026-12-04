# Resume-led setup

Read the supplied resume locally, propose a profile and target roles/companies, and save what the person agrees to in chat. Unknown facts stay null. The YAML and JSON examples are shapes, never the person's answers.

First offer an existing folder or the default `~/.devdroid/career`. Retain an already saved workspace choice. To use an existing live harness, run `python3 tools/setup.py --workspace /path/to/Career --existing --marketplace devdroid` from the installed plugin, then use its `career.py list postings`, `list applications`, `list questions --open` and `check --offline`. Selection writes only a private pointer outside the harness. Read `list profile`, `list rulings` and `list writing`. Do not proceed with the workspace preparation, copied tools, services or resume setup below for that harness. See reference.md for the pending writer ownership decision.

From the installed plugin, prepare an owned workspace (use the person's registered marketplace name):

```sh
python3 tools/setup.py --workspace "$HOME/.devdroid/career" --marketplace devdroid
export CAREER_HOME="$HOME/.devdroid/career"
sh "$CAREER_HOME/scripts/setup.sh"
cd "$CAREER_HOME"
```

Dependencies install into the invoking agent's plugin host. Outside an agent session, use `--host claude` or `--host codex` when both CLIs are installed.

Retain the original resume there. Extract UTF-8 text as `resume.txt` and retain the chosen upload as `resume.pdf`. Ask once for the drafter and reviewer, separately: each is an agent plus model. Run `tools/career.py models` to offer installed CLI choices. Treat Claude, Codex and any configured agent command alike. Copy the example command templates and prompts into your workspace, then use the models you choose. Save each ruled JSON object with `career.py save --target '{"setting":"drafter"}' --value-file drafter.json` and the equivalent `reviewer` target. These choices do not inherit the coordinator’s provider.

Ask once whether the person wants WhatsApp notifications and where to send them. Recommend a dedicated career group; an existing chat is also valid. For an existing chat, save `notification_group: {id, name}` in settings first. Save `Enabled` or `Disabled` with target `{"setting":"notifications"}`. Enabling without a saved destination requests a new group through /text and adds the user’s configured accounts. Sends follow /text's permissions. App chat, Questions and Today remain available with notifications off. The choice is changeable in settings or chat.

If using the proposal worker:

```sh
.venv/bin/python tools/career.py setup "$CAREER_HOME/resume.txt"
```

It returns profile and targets JSON for chat. It creates no Questions and does not replace existing data. After the person rules, save the final JSON profile as `profile-decision.json`, targets as `targets-decision.json`, and the plain PDF path as `pdf-decision.txt`, then:

```sh
.venv/bin/python tools/career.py save --target '{"setup_object":"profile"}' --value-file profile-decision.json
.venv/bin/python tools/career.py save --target '{"setup_object":"targets"}' --value-file targets-decision.json
.venv/bin/python tools/career.py save --target '{"setting":"resume_pdf"}' --value-file pdf-decision.txt
.venv/bin/python tools/career.py check --offline
```

This records the person's chat answer without a second prompt. For deliberate later replacement use `{"setup_object":"profile","replace":true}`; additional `base_digest` protects against concurrent changes. Individual facts use targets such as `{"profile_key":"contact.email"}`. Questions supports the same targets. Do not rerun setup to erase corrections.

Save the current /ask coordinator as `{agent, session}` in settings. Save your chosen account as `account` and each company’s verified login as its `companies.yml` `login`. Enable `live_browser_writes` when the person asks to fill forms; each application still needs approval. Defaults support company scans and application assistance; WhatsApp stays off until chosen. Do not ask about other features up front. Dependency failures remain visible until fixed.

Configure Apple signing, paired phone and HTTPS origin using the reference. Run `check` with live checks authorized to verify sign-in and feeds. Services in `.private/services/` remain inactive until activated. No example company enters the inbox automatically.
