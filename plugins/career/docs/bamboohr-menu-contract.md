# Source-observed button menus

Fabric SelectField is a visible button with a `data-menu-id`, accompanied by a
hidden empty native select. The select supplies neither live options nor the
displayed answer. This widget is not an input-backed searchable combobox.

The recorded data fixtures retain the complete source `STATE` result, including
`menus`, CAPTCHA observations, upload state, errors and submission observations.
They execute the frozen read-only `BASE`, `BAMBOO_JS`, `STATE`, `MENU` and
`MENU_VALUE` JavaScript constants against explicitly recorded DOM API inputs.
The component additionally reads the exact `FIELDS` closure, including the
`BASE += ...` addition that defines `MAXLEN`. Its recorded element model has a
limited selector grammar; unsupported syntax fails. These tests do not import or
run an original Python module, launch Chrome or exercise native browser actions.

`fixtures/bamboohr-menu/source.json` records raw source-module hashes, canonical
symbol hashes and exact JavaScript literal hashes from the reviewed source
snapshot. The menu field identity is the source expression `menu:` plus the
observed menu ID. Its added `refs.button` is the unmodified source button Ref.
No global nth repair, label match or hidden-select identity supplies ownership.

The generic normalizer exposes this field shape for a validated menu binding:

```json
{
  "type": "select",
  "selector": "<exact observed button>",
  "write": {"command": "inspect-choice"},
  "compare": {"mode": "exact"},
  "choice": {
    "kind": "button-menu",
    "open_selector": "<same exact button>",
    "requires_search": false
  }
}
```

The data-only fixture supplies a component inventory; the component suite also
executes the real source observation transform and shared normalizer against
recorded DOM inputs. Options come from the exact source `MENU` read. All other
supplied native fields, controls, source fields and unknowns remain present.
The existing generated `claims-field` operation validates the
button Ref against the complete supplied inventory through `_native_fid`.
The existing Bamboo answer resolver then chooses the highest completed degree
from those observed options. An in-progress doctorate cannot replace a completed
master's degree, and an unopened menu supplies no invented option list.

The public OpenCLI data fixture installs the existing generated resolver with
its complete executable file hashes. Changed Python or JavaScript bytes refuse
through the installed descriptor. Successful source ownership or answer data
does not authorize a write or clear an unrelated unknown or credential control.

```sh
CAREER_TEST_OPENCLI=/absolute/path/to/the/pinned/opencli/package \
  python -m pytest -q tools/test_bamboohr_menu_data.py tools/test_button_menu_component.py
```

## Generic implementation and supported shape

The converter's private observation transform composes the exact source
`MENU`/`MENU_VALUE` functions with the complete read prelude. It checks their
literal hashes, the complete `BASE` and `FIELDS` closure and the source
`menu_rows` AST. The existing `_module_binding` gate first checks the complete
parsed `apply_bamboohr`, `form_page` and `bamboohr_page` environments against
the reviewed source and inert fixture shapes. Changed imports, aliases,
defaults, captures or later definitions withhold this optional transform even
when the first matching function and JavaScript literals are unchanged.
Unrecognized closures receive no invented binding. Without a transform,
`_page_program` retains its original output bytes. The installed reader remains
bound to its manifest hash; no menu wrapper is retired.

`site-state.js` validates each source button Ref, widget root, label, actual form,
popup ID and item containment. It creates a `select` with the existing
`inspect-choice` action and `choice.kind = button-menu`. The empty hidden select
is never its value or option source. A source-owned placeholder mapping and the
stable owner become its `choice_identity`, which the existing workflow records
and compares. Other field and control inventories remain intact.

The first supported shape is a single light-DOM native `button` with native
type `button`, inside its observed widget/form, controlling one menu or listbox
by an observed attribute-to-ID relationship. Items must also be unique native
buttons with menuitem/menuitemradio/option roles. Missing type, submission
actions, ambiguous references, disabled controls, custom item actions and rooted
action variants hold. A metadata boolean such as `non_submitting: true` supplies
no permission or native action evidence.

The common inspector uses the existing `_field`, `_command`, grant and settle
paths. Each action rechecks native DOM facts and then issues one stock click.
It opens and observes stable current items, selects one exact observed label or
closes through the same owned toggle, and checks fresh readback. It assumes no
search input, End or Escape behavior. Unrelated fields, controls, source
observations, credentials and unknowns retain their safety checks. A changed
owner cannot receive a speculative cleanup click. A refusal does not assert
rollback of a preceding UI effect.

One existing `_lease_view` captures the whole menu operation: reads, grants,
native validation, stock commands, settling and cleanup. Its existing runner
checks the parent lease before and after every process boundary. An instance-bound
command implementation is rebound to that same view so it uses the captured
runner and destination. A validator reply cannot retarget a subsequent click.
Only the checked choice cache is handed back after success; a failed view cannot
overwrite the parent's changed lease or publish its cache. A recorded earlier
owned click remains an effect even when subsequent work holds.

Closed-menu caching requires a still-present popup whose complete item identities
and labels can be rechecked. An unmounted popup or changed item set is not a
verified cached list. The same guarded-submit expression independently checks
the native button's displayed value, form, label, popup owner and complete
options. Unsupported closed-menu or dry-run shapes return
`BUTTON_MENU_UNPROVEN`; changed facts refuse. Existing current-request validation,
approval digests and final authority are unchanged.

The component suite runs that production inspector and guarded-submit expression
on recorded inputs. Click/grant transports, mutation notifications and layout
are component stand-ins. Its dry-run results are not native browser, event,
current-request or employer proof. Native positive/preflight and adversarial
tracers require a separately allocated serial browser run.

The component's shallow browser views share one external page world while
keeping independent lease snapshots. This models shared DOM state; it does
not change the frozen external lease or AST-binding probe bodies. The bounded
correction suite exercises the actual `_command` argument/envelope path with a
recorded runner, plus late module-binding changes. Its optional original-source
check reads only an explicitly supplied, hash-checked cached snapshot; no
original Python or emitted reader is executed by that AST-only check.

```sh
CAREER_BAMBOO_CODE_CACHE_ROOT=/absolute/path/to/the/reviewed/e4137aec/snapshot \
  python -m pytest -q tools/test_button_menu_corrections.py
```

Without that explicit cache path, only the original-source check is skipped;
the synthetic component and inert-source regressions still run. The cache is
never discovered from a personal workspace or current directory.

The source `pick_menu` already-set selection branch performs zero clicks. The
source `menu_rows` still performs its initial discovery open/read/close even
when the selection phase is already set. These are separate effect counts.
No whole `menu_rows`, `pick_menu`, Bamboo bootstrap/upload or CAPTCHA effect is
retired by this data fixture; no automation catalog record is produced.
