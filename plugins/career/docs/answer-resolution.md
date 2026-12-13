# Adapter answer data

An adapter can opt into `platform.field_resolver` (or an overriding company/application layer) with version 1, `enabled`, a detail-command company layer, an argv list, a context schema and SHA-256 hashes for its executable files. `SiteAdapters.describe` verifies those files. Set `enabled:false` to retain the helper without using it. The helper runs as a public data command; it has no browser context, fill grant or current submission request.

The workflow calls the resolver with `--input {"field":...}` and an explicit `--context` snapshot: confirmed profile facts, matching scoped saved answers and current application replies as label/value pairs, approved earlier wording, observed fields and state, canonical screening rules, company, posting text, source and material. Screening rules come from `answers/screening_rules.yaml`; adapter field-meaning patterns are separate metadata. The earlier-wording adapter projects canonical records into its preserved matcher format without manufacturing approval or provenance.

The result states `matched`, a scalar value or an explicit missing reason. Known derived values enter the same field planner, preview, option matching, upload handling, read-back and review as other answers. Missing facts become Questions. Existing person mappings and explicit ask choices win over adapter defaults; current replies, scoped saved answers and personal edits retain their normal precedence. Classifier-learned label records carry `origin:classifier`; user-authored label mappings may omit it or use `origin:person`.

The optional [source choice data API](source-choice-data.md) preserves source
query/strict metadata and can resolve a current observed option through its public
data helper. Its native planner consumption and wider writer/retry effects remain
pending; installing that descriptor alone does not execute them.

Observed native `id` and `aid` values remain structural metadata in verified templates so the same resolver can prepare a requested preview. A plan remains memory-only until a worker reads and fills the real form. Actual content must still match the current exact request before submission. Helper-file, profile, interpretation or screening-rule changes invalidate affected material; no helper result creates approval.

## Questions context and proposals

`tools/question_context.py` runs wherever a form question becomes a Question (`Workflow.missing_questions`, so
also the harness move's re-check). Each item gets `job` (role, location, workplace as the record states them).
A question the profile already answers in another shape is never asked blank: degree questions map the profile's
education onto the form's options (highest completed or in progress as the form asks, with a one-line reason when
both readings differ), and date questions take the profile's availability in the form's own format (`01/27 – 12/27`,
`January 2027 to December 2027`, a season list). Judgment questions (housing, relocation, transportation,
availability, fit) get the drafter's proposal through `Agents.task('drafter', {operation: 'suggest', ...})` and a
deterministic context line about what the question asks. A question about the posting's own list ("Do you have the
Required Specific Experience listed in the description of this position?") shows that list word for word, read from
the heading it names in the posting text, and the drafter gets it as `listed_requirements` to weigh every item. A
place question (housing, relocation, commute, on-site) shows the company, job location and workplace and where he
lives; a transportation question adds the posting's own sentences about getting there and the profile's fact on it,
and gets no proposal while the profile has none. Other judgment questions show no line. An unconfigured or refusing
drafter leaves only the context line. The value is `proposed_answer`, shown as the U17 pre-filled pick: untouched,
it is what the company's Send carries; nothing is sent without that Send. `question_context.py --home WORKSPACE`
enriches the open questions again, for example after the drafter is configured.
