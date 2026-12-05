# Company learning observation fixtures

Synthetic loopback-only application data. `unknown.html` intentionally contains
an unimplemented native widget and a blocking notice; observation must preserve
both facts. It has no dismiss policy, user credentials, external services or
registration grant. Event counters detect unexpected input, clicks and submits.

Browser tests attach a mutation observer after initial fixture setup, then invoke
the production neutral observation method with the shared native reader and
value-free dismissal observer. Authentication variants use disposable sentinel
values; a refusal must not expose them or authorize a browser write.
