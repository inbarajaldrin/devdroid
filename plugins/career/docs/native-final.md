# Native final capability boundary

`native_final.resolve_final(browser, context, dry_run=...)` resolves the built-in
`ApplicationFinalCapability`. Only a contextless dry run returns `None`. Unknown
explicit `kind` values refuse with `FINAL_KIND` before constructing an application
owner. Legacy application context bytes are unchanged; extra application metadata
is not stripped to manufacture a matching context.

The capability delegates to the existing `Workflow` and `CurrentRequests`:

| Method | Existing checks, in order |
| --- | --- |
| `validate_context()` | Validate pending/claimed request; compare exact submit context; on a real final, require its recorded submit intent |
| `validate_approved(approved)` | Compare the exact saved last step, then verify saved-file evidence across all saved rows |
| `pre_execute(url)` | Validate request; compare application schema; validate again; check the current gate |
| `before_dispatch(browser_lease)` | Validate request; check gate; consume the actual claimed native action once |

The constructor retains the existing posting/browser match and the exact owner
objects. This is a closed engine-owned resolver, with no callback registration,
caller-provided authorizer or JSON authority implementation.

`OpenCLIBrowser._submission_guard` calls these four methods at its existing check
points. The serialized comparisons, reader, owned lease, display checks, adapter
route, receipt validation and single `submit-page.js` guard remain the same path.
The capability does not issue a request, claim it, create intent, click, confirm
submission or finish a request. `Workflow.submit` retains claim, intent and
confirmation; `CurrentRequests` retains its application-specific ledger.

There is no assessment implementation in this extraction. A future assessment
capability must be explicitly added by the engine and validate a real typed
assessment target and its own exact current request. It must use this same native
guard, without fabricating a posting or registering another DOM final path.

`test_native_final.py` exercises real saved workflow evidence and CurrentRequests
with fixture browser identity, including request states, intent, stale comparisons,
schema failure ordering, late questions and one-time consumption. Existing native
guard tests supply the browser-level comparison and single-click proof.
