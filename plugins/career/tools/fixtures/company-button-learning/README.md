# Native pressed-button learning fixture

`application.html` preserves the synthetic bare native answer-button regression
in `test_native_application_forms.py`, adding stable IDs and local click/input/
submit counters. `recorded/ashby-questions.html` supports the pressed-button
anatomy but includes a hidden checkbox proxy; this bare fixture is not a newly
captured employer DOM and is not produced by deleting that recorded proxy.

`reader.js` is the proposed local read-only contract, published with `NOTES.md`
through the existing owned company learning CLI. It returns data using existing
choose-option/write and exact compare contracts. It never changes DOM values or
attributes, clicks, navigates, grants authority, installs or registers anything.
Its handling covers only the exact two native unknown button selectors; every
other native fact and safety gate remains intact.

All values are fictional and confirmed in the disposable test profile before
dispatch. The browser is loopback-only. There is no network request, account,
real agent or Submit action. A context-free final preflight is comparison only;
it is not proof of the person's request-aware approval or submission authority.
