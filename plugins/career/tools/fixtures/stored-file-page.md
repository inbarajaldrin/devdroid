# Stored file projection fixture

`test_stored_file_page.py` reads this disposable HTML with the actual native form
reader, the shared installed saved-file observer expression and `dom-roots.js`.
The two server cards intentionally have the same filename. One radio is hidden
and has an actual visible associated label. An unrelated required input shares
the dialog and must remain independent.

The projection only observes DOM and returns detached page data. Tests freeze
its inputs and compare DOM/native state, MutationObserver records and click
counts. Neither observer source nor browser action logic is copied into this
fixture. Loopback Chrome uses the existing isolated native reader fixture.

The proxy selector is the exact observed dialog locator. `saved_file.observation`
retains all cards and native controls; filenames are not keys or byte evidence.
Section/context metadata is limited to a shared visible native fieldset legend
outside every card. Free-form preceding-card context is not retained.
The caller validates the observer digest and must intercept this proxy before
generic field writers. Selected bytes and submission authority are not proved
by this projection.
