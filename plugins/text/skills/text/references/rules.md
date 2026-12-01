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
these are chosen with the owner, with no built-in role. The created agent is retained.
Codex permissions save sandbox and approvalPolicy; Claude saves permissionMode and
allowedTools. For example, choose read-only/on-request or default with an explicit
tool list only after explaining what that lets the agent do. Do not invent a choice. /ask follows moved Claude sessions to their current
continuation. Names can contain slashes. A failed lookup never starts a substitute
for a live session. Named agents use @name.

Swipe-replies win over commands, /help and all ordinary triggers. A genuine owner's
reply to a UUID-addressed stamp remains addressed by its UUID/name/host.
New stamps use the same readable name-first, UUID-last format, with @host.
Standing/home return addresses are also retained behind each sent message ID.
Plain messages keep their exact return address behind their ID. Unknown peer quotes
cannot grant access to arbitrary sessions or give an unruled outsider a default mode.
Phone/LID aliases are learned from WhatsApp and checked for both incoming and outgoing
messages. An unresolved address cannot evade a protected contact's chosen mode.

Without a rule, the owner can route by swipe-reply or a unique roster @name. A
swipe-reply in a shared chat holds its answer as a private draft; an @name request
uses answer mode. A swipe never changes the saved chat mode. Otherwise a keyword anywhere
in the message, a WhatsApp mention of the linked account, @name or every:true can wake the
target.
ownerEvery:true wakes the target on every owner message in that chat, without admitting other people's chatter.
Defaults: a chat holding only the owner's numbers uses ownerEvery:true; a chat with other people uses a wake word, a mention and @name (keywords:["@ai"], mention:true), so plain talk there wakes nothing. Set every or ownerEvery there only when the owner asks.
Tagging means calling the agent. The chat's own trigger calls its rule target when it
matches, and every matching configured @name or unique roster @name also calls its agent.
Each agent receives the message once, even when it is both the chat target and tagged.
For example, `@ai @helper status` calls both the keyword target and helper; `@helper status`
alone calls helper when the chat requires `@ai`. An ownerEvery chat still calls its target
when another agent is tagged. Each delivery follows the chat's saved answer mode and
permissions and answers with that agent's normal name or label. Swipe-replies call only
the agent replied to; chat commands and /help keep their precedence.
In any chat, the owner can tag either harness by its own name: `example-worker-87`
answers to @example-worker-87. An unnamed agent answers to its folder, such as
@example-folder. Spaces and punctuation become hyphens; letters are lowercase. Tags begin with a letter, digit or underscore and continue with letters, digits, underscores, slashes or hyphens. A name that normalizes to nothing falls back to the folder, then the id.
When names collide, the whole group uses the shortest common UUID-ending length that distinguishes every member and avoids canonical names, across machines and harnesses. Every appended part is a suffix of that agent's own UUID. Conflicts between generated groups extend the whole groups. Identical UUIDs or exhausted endings refuse group tags; use an exact UUID with its machine and harness. A generated-name query resolves only when its ending uniquely identifies its UUID owner in the whole group, before applying machine or harness scope. Absent or ambiguous endings are refused with a reason. Typed tags identify the matching agent in the current roster; a later agent can hold the same short ending. Saving a generated-name reference in a default target, named target, group listener or other saved route resolves it immediately and stores its full UUID. Missing or ambiguous generated references refuse the save. Saved generated-name routes therefore hold exact agents even if the displayed short name is later reused. An agent's own native name remains stored as a named standing route. Existing saved routes are not reinterpreted by unrelated edits. `/list`, reply headers, notices
and routing all use this name. HARNESS tells Claude and Codex apart.
Only the owner may call arbitrary roster names; configured named targets keep the
rule's allowed-sender checks. `text agents` lists reachable names. Both harnesses keep
named agents indefinitely, running agents while running, and unnamed stopped agents
used within `agentAsleepHours` (default 24). `codexAsleepHours` is an accepted alias when
the neutral key is absent. Activity includes the harness's timestamp and messages
exchanged with that exact agent by this engine. Older unnamed stopped agents drop off.
Stopped agents show as `asleep`; messaging resumes that exact conversation through
`/ask`, with ordinary acceptance receipts and held failures. `/list asleep` filters them.
UUID reply stamps keep their exact return addresses. Listing agents leaves saved rules and retained targets unchanged.
An unmatched tag in an owner's routing message gets a short notice naming it. The
owner's own chat or private group keeps the note there; other chats use `noticeChat`,
else `ownerChat`. Matched agents still receive the message. Configured names and wake
words are recognized; other people's tags produce no owner notice.
ownerContext:true lets the chat's agent read the owner's own messages there as context, without answering
them unless the owner wakes it. Setup asks this once for each chat with other people.
No match means no guessed destination. A hint appears at most once a minute, only
when an owner's unmatched message quotes an apparent agent frame. Diagnostics go to
the owner's notice chat so ordinary conversation never causes an unconfirmed shared post.

Only the owner may wake an agent unless allow lists other person JIDs. Commands have
their own allow lists, defaulting to owner only. List both phone and LID when needed;
they identify one person, not two invitations. Expiry disables other people's access,
never the owner's messages or stamped replies.

`expiresAt` is a timer, not deletion. Its home engine posts one advance notice in
`noticeChat` (else `ownerChat`), `timerNoticeMinutes` before expiry (default 60), and
one ended notice. No repeated reminders follow the ended notice. If the engine
returns after expiry, it posts only the ended notice. The maintenance loop checks
every 30 seconds while the transport is ready.

With two numbers, the agent account posts both notices, including for a timer
owned by the other account. A renewal swipe-reply is routed back to that timer's
account, and its confirmation comes from the agent number. An unavailable agent
engine leaves the notice held for retry with the same message ID.

The owner can swipe-reply to either notice with `renew` for the saved duration, or
`renew 7d`, `renew 30d`, `renew 90d`. The new expiry is measured from that reply,
keeping the complete rule and saved permissions, with a short confirmation.
`timerDurationMs` retains the last duration; rules-set records it for a newly set
future expiry when it is omitted. Older timers whose original length was never
stored ask for an explicit length once. A changed or already renewed timer's old
notice cannot renew it again; use the latest notice. Nobody else may renew a timer,
and a local JSON request cannot stand in for an owner reply.

aiName (optional, up to 40 characters) is the label the chat's messages start with in place of the general prefix; setup asks for it for every chat with other people.

`helpIntro` is an optional introduction on one line, up to 120 characters (no
backticks). The agent setting up a chat with other people proposes it; the owner
approves its exact words through rule-change confirmation, including when automatic
rule changes are otherwise enabled. It appears at the top of shared /help, followed
by the explanation generated from the chat's setup. Owner-only /help keeps its own
instructions. Shared-help privacy filtering and saved help permissions still apply;
approving an introduction does not itself post anything to the shared chat.

answerMode is required for a shared chat, including a chat where no outsider is
currently allowed. Ask the user to choose answer, draft, listen or tell-me. A private
group can omit it. The saved chat mode applies to owner requests too; draft stays held, listen answers only privately when asked, and tell-me only notifies. A confirmed answer
rule grants standing permission to reply to matching messages; it does not authorize
introductions or setup notes to third parties. Shared help and proactive sends follow the saved permissions.

- answer: deliver through /ask; the agent's response goes to the original message.
- draft: hold every response to other people, including direct send --confirmed.
  Show the draft privately. The owner releases it in the engine’s local window, or with an
  authenticated WhatsApp message in ownerChat, noticeChat or a private rule chat saying
  send <draft-id>, or send while quoting the draft. Revision creates a
  new approval ID; the old one cannot be released. Drafts can be discarded.
- listen: deliver context through /ask, with no response until the owner says
  reply <delivery-id> in an owner space. The answer goes to noticeChat, falls back to
  ownerChat, or stays in the source chat when its rule is private. Local calls cannot
  simulate that request. Notices are limited to one per chat per minute; the listening
  JSON command lists retained messages and their reply handles.
- tell-me: notify only the owner; no agent, no script and no outward response.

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
chosen at setup: `"label"` (the chat's label, the default), `{"text":"..."}` (the owner's own
words, up to 60 characters) or `"none"`. Instruction commands expand
their text and go through /ask on the target host. /help is reserved and uses no agent.
Shared help omits phone numbers, participant IDs, session IDs, paths and hosts; it is
proposed privately until the owner saves allow, ask (each post), or deny. The choice is not re-asked.
In a chat only the owner reads (their own or notice chat, or a private rule with nobody
allowed), the owner's /help lists what they can do there, from that chat's rule: agents and
how to reach them, swipe-reply, /rename, commands and the approval words.
"/rename NAME" from the owner, in a swipe-reply or after @name, renames that agent on
its machine through /ask, keeping its id; rules keep working. Nobody else may rename.

A bundle may also contain `permissions`, keyed by exact chat, for example:

~~~json
{"version":1,"rules":[],"permissions":{"project@g.us":{"help":"allow","send":"ask"}}}
~~~

The optional `projects` map retains the owner's project-chat choices. Keys are
stable project identities, preferably absolute folders. A value is `{"mode":"direct"}`
or `{"mode":"group","chat":"project@g.us","subject":"Project name"}`. group-create
saves the choice only after owner approval. Editing or clearing these choices through
rules-set uses rule-change confirmation and synchronizes them with the rule bundle.

With two numbers, `speakers` maps an exact chat to the account that speaks to it, as the owner chose.
Each help/send choice is allow, ask or deny. Missing choices are asked once; ask is
itself a saved choice. A rules-set diff includes permission changes. Widening authority
requires one genuine owner confirmation per change, and never releases a draft.
Confirmed rules apply on available machines and retain/report offline peers for later
synchronization. Conflicts refuse rather than overwrite; prepared inputs stay durable.
No rule save sends introductions or notes. announce creates a separate proposal.

`setup convert` imports an earlier configuration into this format.

The setup conversation offers an existing agent or a fresh long-running one. Recommend
the fresh choice for other people; save the conversation’s actual role words and
permission choices. An existing full-access target is a widening, confirmed once. If it
also does owner work, recommend draft to let the owner check for private context.
