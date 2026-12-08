# Career roles

The six Markdown files are the shipped recommendations. Every file contains YAML front matter followed by its prompt. `app`, `model` and `reasoning_effort` are deliberately unset: setup must ask and confirm all three for every enabled role. The canonical daily role is `run-agent`.

Your workspace `roles/<name>.md` overrides the shipped prompt and settings. Precedence is shipped defaults, legacy role selections, `settings.json.roles.<name>`, then your role file. Supported settings include `count`, `enabled` and `merged_into`. A count of zero disables a role. A merged role uses the target's prompt and settings. Additional role files work through the same API. A worker is one full agent per company: all of a company's approved roles go to the same agent, one after another. `worker.count` recommends 3 companies at once and `worker.per_site` recommends 1 per OpenCLI adapter site, shared across companies on that site; set another positive integer or null for unlimited site concurrency. These are recommendations you may change.

```yaml
---
app: codex
model: your-explicit-model
reasoning_effort: high
count: 3
per_site: 1
enabled: true
---
Your worker instructions.
```

`RoleCatalog(root).catalog()` returns the resolved roles and update notices; `get(name, require_ready=True)` refuses disabled or incomplete choices. `save(name, settings, prompt)` validates and saves an override. After presenting default-change notices, `acknowledge_defaults()` records the new default fingerprints in `.private/role-defaults.json`. Call it on setup to establish the first baseline. Updates never rewrite user role files. `generate_claude()` produces disposable definitions under `.private/generated-claude-agents/` from the same role sources.

`Orchestrator(root, agents=..., workflow_factory=..., action_callback=...).run_role('run-agent', context)` returns `{state, role, results}`. Disabled roles return `state: disabled` with no results; enabled roles run the configured count. Daily stage context can contain `stage`, `target` and `candidates`; the orchestrator passes it unchanged to the selected role. It never substitutes the curator or another model.

`WorkerQueue(root, action_callback=..., workflow_factory=...).run(applications, action='fill', current_request_id=...)` accepts dictionaries with unique `id` and explicit adapter `site`. The factory receives an independent application dictionary and must return a separate workflow per application. The action callback is `callback(workflow, application, *, action, current_request_id, cancel_event)`. It receives the exact opaque request ID supplied by the caller. Return values are reported in input order under `applications` with `completed`, `failed` or `cancelled` state. Failures are isolated; active workers finish cooperatively when the event is set, while pending work is cancelled. `cancel()` cancels this queue; an external `threading.Event` may instead be supplied to `run`.

The callback must use the normal guarded Workflow entrance. The queue cannot validate, mint or renew submit authority. Only the user's current request naming the applications can authorize submission of exactly the approved evidence. Passwords, codes, CAPTCHAs and bot checks remain outside agent actions.

`Orchestrator.event(kind, payload, current_request_id=...)` delivers to the permanent coordinator through `Agents.message`; it returns `queued` or `delivery_failed`, never silently retries. The caller retains event evidence and handles any retry explicitly.

The canonical setup shape is `settings.roles.<role> = {app, model, reasoning_effort, count, enabled, merged_into}`. Null app/model/effort fields remain incomplete until confirmed. `settings.coordinator` may be a permanent name string; alternatively set `settings.roles.coordinator.session_name`. The transport stores its resolved session privately and reuses that session through `/ask` with the chosen provider, model and effort. It never uses `--ensure` to infer an app. A failed first delivery keeps any started session ID and reports failure instead of starting a duplicate. Built-in transports require `/ask`'s typed acceptance receipt; custom `message_command` or `message_commands.<app>` templates must explicitly include `{model}` and `{reasoning_effort}` and their successful exit serves as their delivery acknowledgement.

`Agents.task` uses the configured `agent_commands` for all six roles. Templates accept `{app}`, `{model}`, `{reasoning_effort}`, `{output}`, `{root}` and `{role}`. Built-in Claude/Codex templates without an effort placeholder receive the corresponding explicit CLI flag. Custom apps must include the effort placeholder. Legacy workspace prompts and top-level selections remain readable, but missing effort is incomplete. `setup` uses the selected drafter app/model/effort. Field classification uses the worker prompt/app/model/effort with `operation: classify`; an explicitly configured auxiliary classifier prompt is appended for compatibility. Core validates the worker's classification JSON before updating field rules.

Worker `count` sizes the parallel application queue, one company at a time per worker; applications run through `work_requests.execute`, which dispatches each to its company's persistent agent. `run_role('worker', context)` invokes a single one-off worker task. Other role counts select the number of role executions. Every applying action still passes through the caller's guarded workflow callback.

Coordinator event delivery includes a trusted `Work-request argv prefix` naming the installed `tools/career.py`, workspace and `work-request` command. For an event carrying `current_request_id`, the default coordinator immediately appends that exact opaque ID as one argument and invokes the entrance once. The parent execution entrance owns queue dispatch and each application's Workflow guard. The coordinator neither re-approves an old ruling nor creates request authority; events without an ID cannot create an applying request.
