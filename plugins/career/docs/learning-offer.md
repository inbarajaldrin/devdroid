# Offering one tap after learning

After a worker records a filled application's new-answer and reviewer-flag
observations, it checks the user's consecutive clean-application threshold.
The default remains ten; elapsed time does not qualify an application. Re-filling
an application after answering a question does not erase that observation.
Early entry-fact questions count even when no fill receipt exists yet or the
question has since closed. Incomplete fills retain observations but do not enter
the clean-application window or trigger delivery. An application's first complete
fill establishes its order in that window; later re-fills do not move it.

When the threshold is met in two-tap mode, the existing named coordinator receives
one `one-tap-offer` event. It asks the person whether to keep two taps or switch,
using the conversation. The event contains the observed count and chosen threshold
and has no current request ID. Neither the recommendation nor its delivery changes
review preferences, grants, approvals or submission requests.

The attempt is recorded in `.private/onboarding.json` before coordinator delivery.
The plan exposes `one_tap_offer` as `dispatching`, `queued` or `delivery_failed`.
Concurrent completions share this receipt. A lost acknowledgement or failed
delivery is retained for inspection and is not automatically sent again. The
existing setup recommendation remains visible when eligible.

`onboarding.deliver_learning_offer(workflow)` is the public operation;
`career.py --home WORKSPACE onboarding learning-offer` uses the same entrance.
Calling it again returns the recorded attempt. It does not retry that attempt or
launch application work. A new preference still requires the person's explicit
choice through the existing review-mode and reviewed configuration entrances.

Fixtures cover the default and adjusted thresholds, question/flag exclusions,
concurrent completions, failed/lost delivery and the actual work-request fill
caller with injected coordinator transport. They do not send real messages.
