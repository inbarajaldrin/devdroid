# Native text-limit attribute precondition

The public conditional fill can restrict its existing write with an exact
engine-observed packet:

```python
browser.fill(name, value, kind, only_if_empty=True,
             expected_text_limit=field['text_limit'])
```

```text
{version:1, maxlength:{present:BOOLEAN, raw:STRING|null, property:INTEGER}}
```

The packet has exactly these keys and strict Python integer/boolean types.
The integer property must be exactly representable as a safe JSON number;
actual native maxlength properties satisfy this without conversion.
Missing attribute retains `present:false, raw:null` and its actual DOM property.
Present attributes retain their raw string, including empty, zero, malformed or
negative literals; the DOM property is read independently, never parsed from it.
No counter, source threshold, trimming or length-fitting rule is inferred.

One shared read-only `dom.textLimit` supplies the native reader and the existing
Root action. The action checks actual Q6/type safety, the exact attribute packet
and raw-value CAS immediately before its existing native setter. No async work,
alternate writer or new permission entrance is introduced. The expected packet
is frozen before conditional lease IO. Default calls omit the precondition.

An explicit expected packet requires `only_if_empty is True`. Null, booleans,
extra keys and malformed nested values are not omission. `TEXT_LIMIT_CHANGED`
is a negative pre-setter receipt only for this requested precondition. A raised
transport exception carrying that code cannot certify zero effects. A lost ACK,
post-setter error or changed readback remains uncertain and is never retried.
Every negative Root ACK must have exactly `{verified:false, code:STRING}` with
an actual boolean false. A missing/invalid verified member or extra fields cannot
certify a precondition refusal, even when its code names one. Such malformed
replies become `ROOT_ACTION_FAILED`; the setter may already have run. The same
closed negative format applies to the existing Root code family.
Code-bearing replies are negative-envelope candidates; a contradictory
`verified:true` reply carrying a code is malformed too. Genuine positive Root
receipts have no code member and retain their existing verification path.

The component proof cases are fixed before production changes:

| Boundary | Required evidence |
| --- | --- |
| Shared read helper | Literal absence, empty, zero, malformed, negative and numeric raw strings; independent integer property retained |
| CSS and root locators | Same production Root action, exact packet/payload, one setter and input/change/blur events |
| Packet shape | Null/bool, extra/missing keys, wrong version and noninteger/bool property refuse before eval |
| Conditional flag | Expected packet without strict true refuses before any write/delegate |
| Observation drift | Presence, raw-string and property changes each cause typed zero-setter refusal |
| Requested frame drift | Fresh reader metadata cannot replace the caller's earlier expected packet |
| Mutation boundary | DOM-only late drift is caught by the shared helper before the setter |
| Q6/type | Actual authentication, unavailable or changed native type refuses ahead of the attribute predicate |
| Value CAS/Unicode | Existing Python blankness and exact raw native-value CAS retained; no JS truncation or whitespace decision |
| Lease | Parent change at grant/read/action reply/readback cannot cause foreign dispatch or cache handoff |
| ACK distinction | Parsed negative precondition ACK differs from raised structured transport error after one effect; no retry |
| Post-write drift | One setter followed by changed metadata/readback is not reported as a known zero-effect refusal |
| Defaults | No expected argument preserves CSS/root/default-flag behavior and transport error semantics |

The fixture uses synthetic DOM APIs and setter counters, exercising the actual
production action and shared helper. It proves components, not real DOM
resolution, native counter ownership, account permissions or a Workflow consumer.
The four established nonbrowser default nodes remain separate controls. Native
execution requires a future explicit allocation.

Run only the component suite and established nonbrowser default controls:

```sh
python -m pytest -q plugins/career/tools/test_native_text_limit.py
python -m pytest -q \
  plugins/career/tools/test_root_actions.py::test_bad_receipt_and_personal_metadata_refuse_before_eval \
  plugins/career/tools/test_browser.py::test_native_date_uses_stock_type_with_verified_readback \
  plugins/career/tools/test_browser.py::test_autocomplete_one_time_code_cannot_be_filled_under_an_ordinary_label \
  plugins/career/tools/test_browser.py::test_unset_preference_cannot_replace_a_denied_site_grant
```

`test_conditional_text_fill.py` and `test_conditional_fill_lease.py` are additional
component regressions for the unchanged no-expected-argument paths. The new suite
uses Node only, with no reader/browser-dependency fixture. Its DOM observations
are synthetic and intentionally permit raw/property discrepancies to prove that
the helper reads both independently. It does not emulate browser attribute
reflection or establish real DOM resolution.
