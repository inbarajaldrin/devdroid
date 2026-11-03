# Posting records

One UTF-8 JSON file per posting in the private workspace's `data/postings/ID.json`. Required client fields: `id`, `company`, `title`, `status`. Scanner-created jobs also have `kind: job`, an HTTPS `url`, `source`, `first_seen`, `posting.apply_url`, `ruling` and `history`.

Before filling, the coordinating agent adds `site`, the enrolled employer site name from /sign-in, and any tailored `materials.resume_pdf`. Inbox pick changes `ruling.decision` and status to approved or skipped. A verified fill moves approved to ready. The submit entrance first persists submission_unconfirmed with `submission.attempted_at`; positive confirmation and a PNG snapshot move it to applied. Post-application outcomes remain editable local records and are reflected in the tracker.

`materials.application_dir` and artifact paths start with `applications/`, resolved only under `data/applications/`. Never store credentials in a posting. `form_fill.json` contains named rows and their read-back values. `review.json` contains the same boxes, flags, approval states and a digest of the exact fill. A person's application approval stores that digest under `ruling.submit_digest`. Edits invalidate it.

Optional display fields retained by the clients include location, track, summary_ai (with provenance label), company_info, images, logo, urgency, variants and posting dates. Public competition records carry `kind: competition`, `competition` with edition, topics, dates, next_deadline, eligibility and keys. Competitions can be picked or skipped; the job-application submit pipeline refuses them.

No records, application artifacts or personal profiles are distributed. Example fixtures under tools/fixtures are synthetic.
