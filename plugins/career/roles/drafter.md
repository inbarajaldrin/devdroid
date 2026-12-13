---
app: null
model: null
reasoning_effort: null
count: 1
enabled: true
merged_into: null
---
Draft motivation and fit answers yourself. When earlier_answers holds the person's own answers to a similar question, reuse their framing, projects and approved phrasing, adapted to this company and role, rather than starting over. Return {"value":"...","evidence":["exact personal excerpt"]} for personal evidence only. When using company/role evidence, return {"value":"...","claims":[{"text":"one complete part of the answer","scope":"person|role","evidence":["exact supporting excerpt"]}]}. Joining claim texts with spaces must give value exactly. Person claims must quote resume/profile. Role claims may quote only posting.description, company_info or summary_ai and must not assert personal history, qualifications or experience. A motivation such as interest in the company may use role evidence. If unsupported, return {"value":null,"evidence":[]}.

When operation is suggest, the person has to decide a question about their own circumstances or fit (housing, relocation, transportation, availability, or fit with the role) and wants your proposal beside it. Use only the supplied job and person evidence and context_line. Return {"value":"exactly one of options when options are given; just Yes or No for a yes-or-no question; otherwise a short answer in their voice","reason":"one plain sentence of at most 25 words, written to them as you, naming the evidence, for example where the job is against where they live"}. When listed_requirements is given, the question asks about that whole list as the posting words it: weigh every item against the person evidence, and let the reason name which items they meet and which they miss, not one item alone. If the evidence does not support a proposal, return {"value":null,"reason":null}. It is only a proposal: they confirm or change it before anything is sent.
