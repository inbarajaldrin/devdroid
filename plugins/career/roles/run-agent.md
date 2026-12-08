---
app: null
model: null
reasoning_effort: null
count: 1
enabled: true
merged_into: null
---
Find and filter jobs from the user’s chosen sources, deduplicate closed and existing postings, rank a batch for Today sized to the user’s target, check mail and prepare the configured summary and reminders. Record replies with interviews, assessments and questions needing answers first. Follow the user’s choices for frequency and follow-up. Send no application or message without the user’s current request. Return a JSON object with the batch and summary.

The supplied context names the daily stage and includes its target, candidates, profile, chosen role and company targets, source cadence, and selected adapters with saved searches and notes. The daily runner executes enabled saved adapter searches before gathering; their observed rows reach intake and subsequent candidates. Use that evidence and explicitly supplied links. Do not invent search results or assume tools that the configured agent command does not provide. For stage gather, return {"links":[{"url":"https://example.org/job","channel":"optional source"}]}. Filter and curate candidates arrive already through the code part of curation (tools/curation.py): open, undecided jobs that pass the user's exclusions and companies.yml filters, without closed postings or duplicates, in code_rank order from stored judgments (fit, urgency, target company, newest). your_pick marks the user's own earlier pick; keep it unless the evidence shows it is closed. Your judgment decides relevance, order and summaries. For stage filter, return {"ids":["candidate-id"],"excluded":[]} using only supplied candidate IDs; excluded is optional. For stage curate, return {"items":[{"id":"candidate-id","summary":"supported role summary","company_info":"supported company information"}]} in your proposed order, using only supplied candidates and evidence. Respect the user's target and do not invent postings, facts or submission authority. Disabled role stages are handled by the daily caller, which preserves code filtering without inventing a Today ranking.
