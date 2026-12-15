# Chat rules, version 1

A bundle is {"version":1,"rules":[...]}, with at most one rule per exact chat JID.
A chat containing other people must have an explicit answerMode chosen by the user.
private:true is only for a group containing the user and their agents.

~~~json
{
  "version": 1,
  "rules": [{
    "chat": "project@g.us",
    "label": "Jobs",
    "target": {"kind":"live","agent":"claude","host":"local","id":"11111111-1111-4111-8111-111111111111"},
    "named": {"reviewer":{"kind":"standing","agent":"claude","host":"box","id":"reviewer"}},
    "triggers": {"keywords":["@ai"],"mention":true,"every":false},
    "allow": ["contact@s.whatsapp.net","contact@lid"],
    "answerMode": "draft",
    "style": "plain",
    "commands": {
      "/usage": {"type":"script","host":"box","argv":["/usr/bin/uptime"]},
      "/review": {"type":"instruction","host":"local","text":"Review the current changes."}
    },
    "expiresAt": "2099-01-01T00:00:00Z"
  }]
}
~~~

Targets always have host and agent (claude or codex). live needs an exact UUID;
standing takes an exact native agent name (such as `Review Helper`), canonical tag, or UUID. Names resolve uniquely to UUIDs before exact delivery; missing or ambiguous names stay held. A live UUID never resolves through another agent's name.
Both reopen a closed session in the background, in its own folder with the access it
last had, so a restart loses nothing.
home uses an absolute cwd instead of id, plus homeKey, rolePrompt and permissions;
these are chosen with the user, with no built-in role. The created agent is retained.
Codex permissions save sandbox and approvalPolicy; Claude saves permissionMode and
allowedTools. For example, choose read-only/on-request or default with an explicit
tool list only after explaining what that lets the agent do. Do not invent a choice. /ask follows moved Claude sessions to their current
continuation. Names can contain slashes. A failed lookup never starts a substitute
for a live session. Named agents use @name.

An untagged swipe-reply wins over commands, /help and all ordinary triggers. A genuine
untagged reply from the user to a UUID-addressed stamp reaches its exact UUID/name/host.
When the user's swipe-reply includes agent tags, only the tagged agents receive it,
with the replied-to message as quoted context. To include the replied-to agent, tag it too.
For example, swipe-reply to writer's message with `@planner what do you think?`:
only planner receives it, with writer's message attached. If no tag matches, nobody
receives the swipe and the user gets the unmatched-tag notice, without a fallback.
Without an agent tag, swipe controls (`send`, `confirm`, `discard`, `renew`, `resend`,
`allow`, `ask`, `deny`) and `/rename` keep their usual behavior.
New stamps use the same readable name-first, UUID-last format, with @host.
Standing/home return addresses are also retained behind each sent message ID.
Plain messages keep their exact return address behind their ID. Unknown peer quotes
cannot grant access to arbitrary sessions or give an unruled outsider a default mode.
Phone/LID aliases are learned from WhatsApp and checked for both incoming and outgoing
messages. An unresolved address cannot evade a protected contact's chosen mode.

Without a rule, the user can route by swipe-reply or a unique roster @name. A
swipe-reply without tags in a shared chat holds its answer as a private draft; an @name request
uses answer mode. A swipe never changes the saved chat mode. Otherwise a keyword anywhere
in the message, a WhatsApp mention of the linked account, @name or every:true can wake the
target.
With ownerEvery:true, untagged messages from the user wake the target; other people's chatter does not.
Defaults: a chat holding only the user's numbers uses ownerEvery:true; a chat with other people uses a wake word, a mention and @name (keywords:["@ai"], mention:true), so plain talk there wakes nothing. Set every or ownerEvery there only when the user asks.
Tagging means calling the agent. In a chat that wakes an agent on every message,
the user's agent tags send their message only to the tagged agents. Other people's
@words keep the chat's existing delivery and access checks. The chat's target receives
the user's tagged message only when tagged by its name or a configured keyword such as `@ai`. Without an agent
tag, the chat's triggers work as usual. Configured @names and unique roster @names
count; WhatsApp mentions of people keep their usual behavior. Each agent receives
the message once. For example, in a chat that wakes writer on every message,
`@planner status` reaches only planner; `@writer @planner status` reaches both.
For the user's tags, including swipe-replies, `@planner` also reaches `@planner/notes` when exactly one roster or configured agent has that path-segment prefix; an exact name always wins.
If several agents fit, the notice lists their full tags; if none fit, it lists nearby names when available (at most eight), and that tag delivers to nobody.
In keyword-only chats, `@ai` still calls the target and other agent tags call their agents.
Each delivery follows the chat's saved answer mode and
permissions and answers with that agent's normal name or label. Chat commands and
/help keep their precedence outside swipe-replies.
In any chat, the user can tag either harness by its own name: `example-worker-87`
answers to @example-worker-87. An unnamed agent answers to its folder, such as
@example-folder. Spaces and punctuation become hyphens; letters are lowercase. Tags begin with a letter, digit or underscore and continue with letters, digits, underscores, slashes or hyphens. A name that normalizes to nothing falls back to the folder, then the id.
When names collide, the whole group uses the shortest common UUID-ending length that distinguishes every member and avoids canonical names, across machines and harnesses. Every appended part is a suffix of that agent's own UUID. Conflicts between generated groups extend the whole groups. Identical UUIDs or exhausted endings refuse group tags; use an exact UUID with its machine and harness. A generated-name query resolves only when its ending uniquely identifies its UUID owner in the whole group, before applying machine or harness scope. Absent or ambiguous endings are refused with a reason. Typed tags identify the matching agent in the current roster; a later agent can hold the same short ending. Saving a generated-name reference in a default target, named target, group listener or other saved route resolves it immediately and stores its full UUID. Missing or ambiguous generated references refuse the save. Saved generated-name routes therefore hold exact agents even if the displayed short name is later reused. An agent's own native name remains stored as a named standing route. Existing saved routes are not reinterpreted by unrelated edits. `/list`, reply headers, notices
and routing all use this name. HARNESS tells Claude and Codex apart.
Only the user may call arbitrary roster names; configured named targets keep the
rule's allowed-sender checks. `text agents` lists reachable names. Both harnesses keep
every agent, named or not, while running and, once stopped, while it was
used within `agentAsleepHours` (default 24). Activity includes the harness's timestamp and messages
exchanged with that exact agent by this engine. Older unnamed stopped agents drop off.
Stopped agents show as `asleep`; messaging resumes that exact conversation through
`/ask`, with ordinary acceptance receipts and held failures. `/list asleep` filters them.
UUID reply stamps keep their exact return addresses. Listing agents leaves saved rules and retained targets unchanged.
An unmatched tag in the user's routing message gets a short notice naming it. The
user's own chat or private group keeps the note there; other chats use `noticeChat`,
else `ownerChat`. If no tag matches, nobody receives the message; the chat's target
is not a fallback. Matched agents still receive the message. Configured names and wake
words are recognized; other people's tags produce no notice to the user.
ownerContext:true lets the chat's agent read the user's own messages there as context, without answering
them unless the user wakes it. Ask this once when adding a rule for a chat with other people.
No match means no guessed destination. A hint appears at most once a minute, only
when the user's unmatched message quotes an apparent agent frame. Diagnostics go to
the user's notice chat so ordinary conversation never causes an unconfirmed shared post.

Only the user may wake an agent unless allow lists other person JIDs. Commands have
their own allow lists, defaulting to the user only. List both phone and LID when needed;
they identify one person, not two invitations. Expiry disables other people's access,
never the user's messages or stamped replies.

`expiresAt` is a timer, not deletion. Its home engine posts one advance notice in
`noticeChat` (else `ownerChat`), `timerNoticeMinutes` before expiry (default 60), and
one ended notice. No repeated reminders follow the ended notice. If the engine
returns after expiry, it posts only the ended notice. The maintenance loop checks
every 30 seconds while the transport is ready.

With two numbers, the agent account posts both notices, including for a timer
owned by the other account. A renewal swipe-reply is routed back to that timer's
account, and its confirmation comes from the agent number. An unavailable agent
engine leaves the notice held for retry with the same message ID.

The user can swipe-reply to either notice with `renew` for the saved duration, or
`renew 7d`, `renew 30d`, `renew 90d`. The new expiry is measured from that reply,
keeping the complete rule and saved permissions, with a short confirmation.
`timerDurationMs` retains the last duration; rules-set records it for a newly set
future expiry when it is omitted. Older timers whose original length was never
stored ask for an explicit length once. A changed or already renewed timer's old
notice cannot renew it again; use the latest notice. Nobody else may renew a timer,
and a local JSON request cannot stand in for a user reply.

aiName (optional, up to 40 characters) is the label the chat's messages start with in place of the general prefix; ask for it when adding a rule for a chat with other people where an agent can speak.

`helpIntro` is an optional introduction on one line, up to 120 characters (no
backticks). The agent setting up a chat with other people proposes it; the user
approves its exact words through rule-change confirmation, including when automatic
rule changes are otherwise enabled. It appears at the top of shared /help, followed
by the explanation generated from the chat's setup. The user’s private /help keeps its own
instructions. Shared-help privacy filtering and saved help permissions still apply;
approving an introduction does not itself post anything to the shared chat.

answerMode is required for a shared chat, including a chat where no outsider is
currently allowed. Ask the user to choose answer, draft, listen or tell-me. A private
group can omit it. The saved chat mode applies to the user's requests too; draft stays held, listen answers only privately when asked, and tell-me only notifies. A confirmed answer
rule grants standing permission to reply to matching messages; it does not authorize
introductions or setup notes to third parties. Shared help and proactive sends follow the saved permissions.

- answer: deliver through /ask; the agent's response goes to the original message.
- draft: hold every response to other people, including direct send --confirmed.
  Show the draft privately. The user releases it in the engine’s local window, or with an
  authenticated WhatsApp message in ownerChat, noticeChat or a private rule chat saying
  send <draft-id>, or send while quoting the draft. Revision creates a
  new approval ID; the old one cannot be released. Drafts can be discarded.
- listen: deliver context through /ask, with no response until the user says
  reply <delivery-id> in a space only the user reads. The answer goes to noticeChat, falls back to
  ownerChat, or stays in the source chat when its rule is private. Local calls cannot
  simulate that request. Notices are limited to one per chat per minute; the listening
  JSON command lists retained messages and their reply handles.
- tell-me: notify only the user; no agent, no script and no outward response.

Bare send never guesses among drafts or machines. Confirmations come from the engine’s
local approval window, the in-process WhatsApp adapter or an authenticated relay of that
WhatsApp event. The local JSON entrance rejects fabricated inbound messages, approval
flags and unsigned relays.
This is a guardrail for agents using the interface; it is not protection from a shell
user replacing the runtime or editing its state.

style is stamped or plain. With the default header, plain text uses the chat’s aiName or
the general aiPrefix. A custom header supplies its own text, header:none omits it, and an
attachment without text has no caption or header. Project-group notifications honor the
rule’s stamped style. Script commands use absolute argv without a
shell; arguments are appended as one literal argument. A script may set `timeoutSeconds` (1 to 600, default 60) and `"image":"first-line"`: its first output line names an image file to attach and the rest is the caption. A command's `header` is
chosen at setup: `"label"` (the chat's label, the default), `{"text":"..."}` (the user's own
words, up to 60 characters) or `"none"`. Instruction commands expand
their text and go through /ask on the target host. /help is reserved and uses no agent.
Shared help omits phone numbers, participant IDs, session IDs, paths and hosts; it is
proposed privately until the user saves allow, ask (each post), or deny. The choice is not re-asked.
In a chat only the user reads (their own or notice chat, or a private rule with nobody
allowed), the user's /help lists what they can do there, from that chat's rule: agents and
how to reach them, swipe-reply, /rename, commands and the approval words.
"/rename NAME" from the user, in a swipe-reply or after @name, renames that agent on
its machine through /ask, keeping its id; rules keep working. Nobody else may rename.

`schedules` sits beside `commands`, keyed by a stable name such as `agenda` or
`meeting-pings`. Each value is a complete script or instruction command with
`when` added. All command settings, including `host`, `timeoutSeconds`, `image`
and `header`, work the same way. Instructions must use the target's host.
A script schedule with `"header":"none"` may list `words`: up to 50 exact messages
(each up to 1000 characters) it may post. Approving the rule approves those words, so
they post as the user's own without a "send this?"; any other output still waits for
one. A chat with other people whose rule only posts such schedules needs no aiName.

~~~json
"schedules": {
  "agenda": {
    "type":"script", "host":"local",
    "argv":["/usr/bin/python3","/home/you/.devdroid/text/agenda.py"],
    "when":{"daily":"04:00"}, "timeZone":"Europe/Paris",
    "header":{"text":"My day"}
  },
  "meeting-pings": {
    "type":"script", "host":"local",
    "argv":["/usr/bin/python3","/home/you/.devdroid/text/meeting-pings.py"],
    "when":{"everyMinutes":5}, "timeZone":"Europe/Paris",
    "header":"none"
  }
}
~~~

Replace the example home and executable paths with absolute paths on the chosen
machine. `when` is either `{"daily":"HH:MM"}` (24-hour time), optionally with
`"weekdays":[1,2,3,4,5]` (Monday is 1, Sunday is 7), or
`{"everyMinutes":5}` (a whole number from 1 to 525600). `paused:true` stops new
runs; false or omission enables them. A schedule name starts with a letter and
contains up to 64 letters, digits, underscores or hyphens.

Choose an IANA `timeZone` with the user. If omitted, the engine saves its configured
`timeZone`, else the machine's local zone, when it first registers that schedule.
That choice stays fixed across restarts and travel until the schedule is edited;
set `timeZone` explicitly when the user's zone differs from the machine's.
Daily times follow that zone's clock: a repeated time fires at its first occurrence;
a skipped time fires at the first available minute after it. Intervals measure
elapsed minutes and keep their original cadence across DST.

The command runs only on the engine whose `host` matches the schedule. That engine
checks every 30 seconds when its transport is ready. New or edited schedules start
at the next future occurrence; an interval starts N minutes after registration.
Pause/resume preserves the due time. A missed time runs once late after sleep,
downtime or a pause; multiple missed occurrences collapse to one. Changing the
command or timing registers it afresh; removing it deletes its due-time record.
No launchd or systemd job is needed beyond the engine's existing service.

Scripts run as absolute argv without a shell or an agent. Only stdout is posted;
empty or whitespace-only stdout posts nothing, including with `image:first-line`.
Non-zero exit, timeout or delivery failure retains the work and reports its reason
once in `noticeChat` (else the user's own chat), using the usual held-failure tools.
A crash during a run holds uncertain work for inspection rather than running it
again automatically. Future due times continue. Sending still follows the chat's
saved answer mode and header permissions.

Use `rules-get` to list schedules, then `rules-set` with the complete edited bundle
to add, pause, resume or remove one, through the usual rule-change approval and
machine synchronization. Private `/help` lists schedules and their status; shared
help keeps them private. See [scheduled commands](operations.md#scheduled-commands)
for setup and script responsibilities.

A bundle may also contain `permissions`, keyed by exact chat, for example:

~~~json
{"version":1,"rules":[],"permissions":{"project@g.us":{"help":"allow","send":"ask"}}}
~~~

The optional `projects` map retains the user's project-chat choices. Keys are
stable project identities, preferably absolute folders. A value is `{"mode":"direct"}`
or `{"mode":"group","chat":"project@g.us","subject":"Project name"}`. group-create
saves the choice only after the user's approval. Editing or clearing these choices through
rules-set uses rule-change confirmation and synchronizes them with the rule bundle.

With two numbers, `speakers` maps an exact chat to the account that speaks to it, as the user chose.
Each help/send choice is allow, ask or deny. Missing choices are asked once; ask is
itself a saved choice. A rules-set diff includes permission changes. Widening authority
requires one genuine user confirmation per change, and never releases a draft.
Confirmed rules apply on available machines and retain/report offline peers for later
synchronization. Conflicts refuse rather than overwrite; prepared inputs stay durable.
No rule save sends introductions or notes. announce creates a separate proposal.

`setup convert` imports an earlier configuration into this format.

When adding a chat rule, offer an existing agent or a fresh long-running one. Recommend
the fresh choice for other people; save the conversation’s actual role words and
permission choices. An existing full-access target is a widening, confirmed once. If it
also does work for the user, recommend draft to let the user check for private context.
