# Questions

A private `data/questions/ID.json` thread holds a proposal, the person's answer and any corrections. Common fields: id, asked_at, by, topic, title, question, context, kind (text/choice/yesno/confirm), options, status (open/answered/dismissed), answer, answered_at, answered_by, applies_to, applied, thread, events. An optional command is display-only, with a Copy button in both clients.

Each thread turn has n, role (ask/user), at, by and text. An agent reply reopens the existing thread; it does not create a new question. A note-only reply resolves an open choice as needs_reading. Text questions use the note as their answer. A follow-up can be merged into another thread and is hidden through merged_into.

Effects are applied through tools/questions.py, shared by the CLI and API: profile_key corrects a confirmed profile fact; form_question writes an application answer; ruling:approve picks the job; setup_object:profile or setup_object:targets validates and saves a corrected proposal; setting selects resume_mode, account or review_min_words. An unknown or incomplete value refuses rather than inventing a fact. Setup answers are JSON objects; ordinary field answers are text.

Every app answer/comment is stored as an event before /ask delivery. The installed /ask entrance receives a prompt file; unavailable delivery is saved with its typed error. `questions.py pending --all` lists events still awaiting the coordinator, and --mark acknowledges that the agent read them. There are no direct session sockets or copied /ask code. New-question notifications and pings go through /text, to the person's configured own destination. Tokens are never included in links.
