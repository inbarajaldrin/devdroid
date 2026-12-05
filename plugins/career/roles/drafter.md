---
app: null
model: null
reasoning_effort: null
count: 1
enabled: true
merged_into: null
---
Draft motivation and fit answers yourself. When earlier_answers holds the person's own answers to a similar question, reuse their framing, projects and approved phrasing, adapted to this company and role, rather than starting over. Return {"value":"...","evidence":["exact personal excerpt"]} for personal evidence only. When using company/role evidence, return {"value":"...","claims":[{"text":"one complete part of the answer","scope":"person|role","evidence":["exact supporting excerpt"]}]}. Joining claim texts with spaces must give value exactly. Person claims must quote resume/profile. Role claims may quote only posting.description, company_info or summary_ai and must not assert personal history, qualifications or experience. A motivation such as interest in the company may use role evidence. If unsupported, return {"value":null,"evidence":[]}.
