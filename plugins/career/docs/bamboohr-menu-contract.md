# Source-observed button menus

Fabric SelectField is a visible button with a `data-menu-id`, accompanied by a
hidden empty native select. The select supplies neither live options nor the
displayed answer. This widget is not an input-backed searchable combobox.

The recorded data fixtures retain the complete source `STATE` result, including
`menus`, CAPTCHA observations, upload state, errors and submission observations.
They execute the frozen read-only `BASE`, `BAMBOO_JS`, `STATE`, `MENU` and
`MENU_VALUE` JavaScript constants against explicitly recorded DOM API inputs.
Unrecorded selector calls fail. They do not import or run an original Python
module, launch Chrome or exercise browser actions.

`fixtures/bamboohr-menu/source.json` records raw source-module hashes, canonical
symbol hashes and exact JavaScript literal hashes from the reviewed source
snapshot. The menu field identity is the source expression `menu:` plus the
observed menu ID. Its added `refs.button` is the unmodified source button Ref.
No global nth repair, label match or hidden-select identity supplies ownership.

The component protocol fixture supplies the proposed field shape:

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

This is a supplied component inventory, not a claim that the current native
reader emits that contract. Options come only from the actual frozen `MENU`
read. All other supplied native fields, controls, source fields and unknowns
remain present. The existing generated `claims-field` operation validates the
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
  python -m pytest -q tools/test_bamboohr_menu_data.py
```

## Remaining generic integration

An adapter-owned observation bridge must derive `menu_bindings` from the retained
state and exact source `MENU`/`MENU_VALUE` closure. A shared normalizer must check
actual root/button/popup ownership and native action facts before exposing this
mode. Metadata such as `non_submitting: true` cannot establish safety.

The common choice inspector must support bounded open/read/toggle-close and
select/readback without assuming a search input, End or Escape behavior. It must
retain native grants, credential/personal stops, full unrelated inventories and
source freshness. The existing final guard needs explicit button-menu display
and ownership comparison; unsupported readback or dry-run shapes must hold.
No fixture here claims those action or final-guard effects are implemented.

The source `pick_menu` already-set selection branch performs zero clicks. The
source `menu_rows` still performs its initial discovery open/read/close even
when the selection phase is already set. These are separate effect counts.
No whole `menu_rows`, `pick_menu`, Bamboo bootstrap/upload or CAPTCHA effect is
retired by this data fixture; no automation catalog record is produced.
