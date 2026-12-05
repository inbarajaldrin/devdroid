# Worker context configuration

`roles.context_configuration(selected)` is the single pure validator for company
worker context capacity. `company_workers.context_configuration` re-exports the
same function, preserving its existing public import and dispatch behavior.

For an explicitly selected Claude worker, known `model_context_tokens` below
400000 refuses with `ROLE_CONTEXT_CAPACITY`. The optional capacity must be a
positive integer or `None`; invalid evidence refuses with `ROLE_CONTEXT_CONFIG`.
The model name is never used to infer capacity or select a replacement model.

Unknown capacity keeps the user's choice and returns `availability: "unknown"`.
The requested/configured auto-compact threshold is 400000, while effective tokens
remain `None` and effective availability remains `unobserved`. Configured intent
is not evidence that the runtime has observed or achieved that context window.
Known sufficient capacity reports `supported`, with the same unobserved effective
state. The returned environment is configuration data; this function never changes
the process environment or starts an agent.

Codex has no added context cap, no Claude context environment and `not-applicable`
metadata. Other apps remain valid role choices at the role-configuration layer;
the existing company-dispatch provider boundary still validates supported apps.

## Explicit role edits

`RoleCatalog.save` and explicitly confirmed `RoleCatalog.configure` validate the
proposed effective worker before creating/updating a default-observation baseline
or writing a role file. This applies when the worker itself or any member of its
active merge chain changes. Validation uses the normal role-file, settings and
merged-role resolution, rather than inspecting just the edited row.

An affected, complete and enabled Claude/Codex worker adds `worker_context` to the
save/configure response. This is observation/configuration metadata, not stored
role settings. The chosen app, model, effort, prompt and capacity remain unchanged.
Unrelated role edits do not revalidate an existing worker's capacity. Disabled or
incomplete effective workers skip this capacity check; pre-existing generic role
shape, merge-cycle and configure-readiness validation remains in place.

Read-only `get`/`catalog` inspection does not acquire a new capacity restriction,
initialize a baseline, invoke a model or write anything. It remains possible to
inspect and repair a previously configured worker with insufficient capacity.

## Pure validation of staged configuration

The existing onboarding transaction can validate its proposed state without
writing it or copying the capacity rules:

```python
from roles import RoleCatalog

metadata = RoleCatalog(home).validate_worker_context(
    changed_roles=['worker', 'company-runner'],
    settings=complete_staged_settings,
    overrides={
        'worker': {'settings': pending_worker_front_matter,
                   'prompt': pending_worker_prompt},
        'company-runner': {'settings': pending_runner_front_matter,
                           'prompt': pending_runner_prompt},
    },
)
```

`settings` is the complete staged settings object, not a partial update. `overrides`
contains full front matter plus prompt text for each pending role file. Supply
these overrides when those files will change: existing user role files otherwise
retain their normal precedence over settings. The method clones the proposal;
it does not mutate the catalog, input dictionaries or workspace, and acquires no
lock. It can run under the caller's existing configuration lock.

The same staging facility is available for any role:

```python
staged = RoleCatalog(home).staged(settings=complete_staged_settings,
                                overrides=pending_role_files)
drafter = staged.get('drafter', require_ready=True)
```

`staged` returns a deep independent catalog with the same normal role resolution,
including pending merged-role targets, file precedence and prompts. Pending role
files appear as overrides in that view. It does not validate worker capacity or
other roles' readiness. The worker validator delegates to this facility, so a
configuration transaction can use the same staged snapshot when checking its
CV proposal's drafter choices and configured command digest. It must not validate
only the current disk role and then apply different choices in that transaction.

`changed_roles=None` checks the effective worker. A supplied collection limits the
check to changes on its active dependency chain; an empty collection skips it.
The result is context metadata or `None` when no capacity check applies. It never
selects a model, changes effort or count, generates a prompt, launches a worker,
or claims effective runtime capacity.

Fixture proof:

```sh
python -m pytest -q tools/test_role_context_configuration.py tools/test_roles.py tools/test_company_workers.py tools/test_role_default_lifecycle.py
```

These tests use synthetic settings and the existing fixture transport. No agent,
browser or service is started, and no queue or workflow policy is changed.
