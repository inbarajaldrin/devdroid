# Job Search

Job Search is Career's shared web and iPhone interface. The plugin remains named
`career`. The phone loads the same screens from its paired server; its shell owns
secure pairing, link sharing and notification preferences.

## Screens

The floating bar opens Home, Jobs, Questions, Applied and Settings. The chat bubble
opens a conversation over the current screen. It remembers its left or right
side, moves above visible actions, hides while scrolling down and returns when
scrolling stops. Reading a reply acknowledges the server's shared read cursor.

- **Home** shows the saved run summary, matched mail observations, decisions
  waiting on you, today's sent count and the saved daily target, then totals.
  An unconfirmed send does not count as sent. Pasting a link uses the existing
  forwarded-job intake. Viewed notices remain in Latest and Waiting; they do not
  count as replies in Stats.
- **Jobs** starts as a list. Tick jobs for Apply to N, or open a posting and apply
  to that one. On wide screens the posting opens beside the list. The posting
  shows Role, Location, Start and Pay, its source link, saved Full description,
  short duties and requirements, and one stage line. Full description draws the
  saved text as headings, lists and paragraphs: scraped page parts (navigation,
  cookie notices, Apply buttons, footers) are removed, stored HTML is read for its
  structure only, and a posting with no job text left shows only Open the posting. Swipe and additional
  research or fit information belong in mods.
- **Questions** separates Ready to send from Waiting on you. Ready items open
  their filled application for review. Sending a selection first displays the
  exact current answers, attachments and consent, then requires approval.
  Waiting items are grouped by company and application. The company name and the
  application label link to the job posting itself, in a new tab. Tapping a draft
  answer opens it for typing, with Done, Undo and Rewrite. Picks, edits, rewrites
  and notes stay local until that company's Send. An untouched proposed answer
  counts as accepted on Send. A note without an answer asks the agent a question
  and holds the application. Failed items retain their drafts; successful items
  leave the local draft set. A saved answer that could not be applied stays in
  its company with the error and can be edited or sent again, including after
  reopening the app. Failed confirmations still show the proposed text for
  review and editing.
  Reviewer flags use the same company's marked Send: approving carries the
  exact displayed field receipt, editing uses the existing field edit entrance,
  and a note becomes a field-specific message. Blocked or changed fields still
  refuse in that entrance.
- **Applied** has Waiting, Active and Closed views. Viewed mail observations
  appear as a pill in Waiting. Uniquely matched reply observations can surface
  an email in Active without rewriting the application status. Subject-based
  mail categories are hints, not authority. Open email displays the saved
  observation and offers the saved original URL when present, otherwise a
  message to the agent to open it. What was sent shows the saved application
  without editing or submission controls.
- **Settings** holds phone pairing, Applying and Schedule, then Personal info,
  Agents, Job preferences and Sign-ins. Personal and preference edits compare
  the displayed revision before saving, including setup's current learning
  state. Review mode and the learning window update that existing state without
  discarding observations. Saved feedback stays beside the form until an edit
  or a newer revision; an older refresh cannot replace the saved response.
  Agents uses the existing role settings
  and prompt controls. Sign-ins lists the configured jobs login's registered
  sites and fill permission metadata; it does not claim that a site is signed
  in. Sign in opens that registered site's existing sign-in window. It never
  grants fill permission or accepts a password or verification code.

Fresh data never moves the person. A repaint of the same screen keeps the scroll
place, opened sections and expanded text; it waits while a text box has focus or a
finger is down, and an open field editor keeps what was typed. Items that arrive
while a list is open wait behind "N new, tap to show". A new page build reloads
only on a navigation or while the page is hidden. Every link off the app opens in
a new tab; the phone shell hands it, and `window.open`, to the system browser.
In Review, tapping a field's answer opens it for editing; the pencil is only a hint.

Setup uses the existing resumable interview and first-application tour. Each
step shows ordinary form controls and its saved facts. Advanced JSON import is
available for structured answers. Review, What was sent, Full description,
setup and the four Settings pages use the same typography, spacing and cards as the
main screens.

## Shared contracts

All APIs require the existing paired token and work through the same web and
phone mounts. Existing intake, current-request, review, question, role and chat
entrances carry their actions. The interface adds these local configuration
entrances:

| Entrance | Behavior |
| --- | --- |
| `GET /app-state` | Saved public settings, personal profile, revision, run summary and next scheduled wake; no provider call |
| `POST /app-state` | Exact `{revision,section,values}` for `applying`, `schedule`, `preferences` or `personal`; stale revisions refuse |
| `GET /signins` | Fresh public sign-in inventory for the configured account; no browser start |
| `POST /signins/open` | Exact `{site}` selected from that fresh account inventory |
| `POST /questions/ID/answer` | Existing answer/note packet; optional `note_only:true` explicitly asks the agent without treating a text note as a personal answer |

The CLI exposes the same explicit note behavior through
`questions.py comment ID --as-question TEXT`. Existing ordinary comment behavior
is retained when the option is omitted. The WhatsApp daily-summary preference
affects only that summary delivery; other notifications and the local summary
remain independent.

Saving preferences creates no application request. Request creation, exact
preview approval, owned browser grants and final-action checks remain in the
application engine. Screen navigation and phone notifications cannot approve
an application. A shell hash change still requires a matching installed-phone
receipt before joint switch-over.

## Verification

`test_job_search_web.py` drives the shipped screens through real local HTTP and
Chrome, using synthetic applications and dependency boundaries. It checks local
marks before company Send, note-only handling, explicit application requests,
preference saving and phone/wide layouts. `test_app_state.py` checks revision
conflicts, settings preservation, mail projection, date preservation, sign-in
selection and notification separation. Existing client, daily-preview, setup,
role, shared-chat and phone checks exercise their original entrances.

Phone screen review uses an owned iOS simulator and a synthetic loopback server.
It proves screen loading and navigation, not device deployment, provider sign-in,
employer forms or production switch-over. The [switch-over runbook](harness-switch-over.md)
remains the release gate.
