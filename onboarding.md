# Onboarding

Follow these seven steps with the user; read saved progress before continuing.

In Codex, show skill names as `$name` instead of `/name`; keep built-in screens `/plugins` and `/hooks`, terminal commands, and WhatsApp commands as written.

## 1. Paste prompt

What can I do with devdroid? Walk me through its onboarding process: https://github.com/inbarajaldrin/devdroid/blob/main/onboarding.md

## 2. Response

Accept `apple-docs`, `windows-docs`, both, or `docs` for both; `all` includes every plugin listed, including both docs plugins.

Show every section below, then wait for the user to pick.

devdroid gives your agents new skills. Here's what's available.

**session-tools**: useful agent tools for orchestration across sessions and machines

- `/ask`: message or delegate work to Claude and Codex agents, in either direction and across your machines
- `/browse-chat-history`: search every past session (Claude Code, Codex, Cursor) on any of your machines, trace which agent changed a file and why, and recover a lost file
- `/move-session`: move a Claude or Codex session, with its subagents and working files, to another machine or another folder, and back
- `/fork-session`: branch a session from a chosen point, keeping the original
- `/handoff` and `/continue-from-handoff`: write a handoff note for a fresh agent, and pick up from it

**sign-in** · `/sign-in`: your agents use websites you sign in to

- read pages, search and export your data
- fill in forms, download files, click through multi-step flows
- submit, order or send when you ask for exactly that, otherwise with your go
- Gmail, Calendar, Drive and your other Google apps, within the permissions you approve

**text** · `/text`: your agents on WhatsApp

- message any agent from your phone, by swipe-replying or tagging it by name
- get told when work finishes, or when an agent needs you
- approve what agents want to send or do, with one tap
- add an agent to a WhatsApp group, with a role you give it
- agents can respond to people on your behalf
- see every running agent across your machines

**docs**: your agents build for Apple platforms and Windows using current official docs

- `/apple-docs`: build apps for iPhone, iPad, Mac, Apple Watch, Apple TV and Vision Pro; check which features your supported system versions have; package, sign and notarize Mac apps; build Safari extensions, new or ported from Chrome or Firefox
- `/windows-docs`: build Windows apps, tools and installers

**career** · `/jobs`: your agents help run your job search

- find openings at companies you choose
- prepare application answers from your resume for each role
- review each application with you before submitting and track the outcome

**dev-tools**: Tools for building software with agents, from reviewing a change to checking it before you commit.

**utils**: Send a file to your iPhone or iPad with AirDrop, and screenshot or record an app window in the background.

**devdroid**: Update devdroid plugins and installed runtimes, with release notes and update notices.

Which would you like? Name them, or say "all".

## 3. Questions up front

Ask one question at a time, only when it applies, and save each answer before the next question.

Onboarding checks for Claude Code and Codex.

If only one app is installed, use that app.

If both, ask once: "You have Claude Code and Codex. Installing devdroid in both lets agents in either one reach the other while they work. Should I install it in both?"

On yes, picked plugins install in both.

On no, install the picked plugins in the app in use and session-tools in the other app; explain: "session-tools goes in the other app too, so agents on both sides can use /ask."

With session-tools in Codex too, Codex agents use $ask while they work (reports, questions) and Claude answers or steers them; they collaborate both ways.

Without it, a Codex worker can only answer when its turn ends.

If sign-in was picked, ask: "Would you like your agents to use Gmail, Calendar or Drive now, or later?"

"later" asks on first use.

If text was picked, ask: "Will you use one WhatsApp number or two?"

## 4. Install everything at once

Install the picked plugins in one pass, with devdroid first and the declared dependencies alongside; leave career’s Apple docs dependency for its later setup so onboarding installs only the docs plugins the user picked.

Register `inbarajaldrin/devdroid` with `claude plugin marketplace add` or `codex plugin marketplace add`; install each `<plugin>@devdroid` with `claude plugin install` or `codex plugin add`.

Use the answers from step 3 to choose the apps, never to choose a docs plugin.

## 5. Reload

Before asking the user to reload, save progress in `~/.devdroid/onboarding/progress.json`: the selected plugins and apps, answers, completed installs and setups, the next step, and any selected or completed tours.

Update that file after each completed step; on return, verify what finished and continue from the saved next step without re-asking answered questions.

Reload, the user’s step: Claude Code `/reload-plugins`; Codex: quit and `codex resume --last`.

Codex has no reload command; installing via Codex’s /plugins screen also refreshes per source.

## 6. Setups needing hands

Plugin setups (WhatsApp, sign-in) run once, shared through ~/.devdroid.

Read each installed skill’s setup instructions, carry forward the saved answers, and do the install and checks yourself; ask the user only for steps needing their hands.

For sign-in, use `setup --sites none --google yes` for now or `setup --sites none --google ask` for later, then follow its Google setup for the browser steps.

- **text**: QR scans for the chosen one or two numbers; the session running setup is the devdroid group’s agent, and a message resumes it after it closes.
- **sign-in**: install and check; Google browser steps if chosen now; KDE focus rule automatic, GNOME extension asked once.
- **Codex**: approve devdroid’s hooks once in `/hooks`.
- **career**: to be set up with you later.
- **session-tools, apple-docs, windows-docs, dev-tools, utils, devdroid**: no setup questions.

## 7. One tour offer

**career**: to be set up with you later.

Offer only installed plugins: "Want a tour? Pick any or all: session-tools, sign-in, text, docs."

Tours run once, in the app in use.

Run the chosen tours back to back in the order below, starting each with its short heading; career’s setup and tour are "to be set up with you later".

Use the user’s choices for each action in a tour; pause for their answer or result before the next action.

Use only the installed docs skills; if the available machine cannot run the app, say what is missing.

### session-tools

About two minutes, right here.

1. `/ask`: Claude and Codex agents message each other, either kind to either kind; start a fresh agent with a task or message a running session, here or on other machines. Agent checks Codex and ssh-reachable machines first; names reachable machines, else offers once to set up ssh. Never claim agents use /ask on their own.
2. Try, in Claude Code with Codex: "/ask Codex to make an image of <anything>" (Codex makes it, I open it here). In Codex: "$ask Claude to review this folder's README and say what it would change". With one app, ask another session: "/ask another session, in this project or another one, <something>".
3. "You can also write it into a project's instructions, for example 'have Codex review every change before you call it done'." In Codex: "have Claude review every change before you call it done".
4. `/browse-chat-history`: "what did we work on yesterday", offers to resume; instructions example: "when you hit an error, search history for whether it came up before and how it was fixed".

Then a list, nothing to try:

- `/handoff [what's next]` + `/continue-from-handoff` (standing notes carry)
- `/move-session`
- `/fork-session`
- recovering a lost file

### sign-in

About three minutes.

1. "/sign-in to <site>": Chrome opens, you sign in, click Done in the small window at the top left; you never type a password for me and I never see it; agent confirms.
2. Ask for something from that site (agent picks an example that fits the site); works in the background, your own Chrome stays yours.
3. "make a skill for <site>": built in your personal skills folder (Claude or Codex), any agent can then use "/<site> ..."; builds the site's commands first if missing (can take a few minutes); after this it is also offered when the same work repeats.

Also in sign-in:

- Your Google apps (Gmail, Calendar, Drive and the rest, within the permissions you approve with Google; or, if not set up, "Want your agents to use Gmail, Calendar or Drive? Ask me and I'll set it up.")
- Final steps stay yours (placing an order, sending or paying happens if you gave permission; otherwise I ask you first)
- Downloads: invoices, statements, exports and videos from sites you're signed in to, saved where you want them

### text

Introduce yourself by the session’s real name: "I’m <name>; errors and held messages come to me, even after this session is closed."

1. Message me in the devdroid group, attach any file; I answer with a GIF and say what I got (agents send/receive images, GIFs, videos, stickers, voice notes, files).
2. `/list` in the devdroid group, then `@name` in any chat.
3. Swipe-reply to an agent's message = that agent responds to that exact message.
4. "say '/text me when this is done'" in any session.
5. `/usage` in the devdroid group: offered at that moment (needs one sign-in per Claude/Codex account; no = skip).

Menu:

- project group (I ask that project's agent via /ask to post there)
- assistant for a friend/family (home agent, called by name, own label, images with Codex)
- reminders group (Google or Apple calendar; morning day, meeting pings, birthdays; schedules)
- your own command, e.g. /battery (script, no agent, instant)

### docs

Start by showing only the installed docs skills: `/apple-docs`, `/windows-docs`, or both, using `$` in Codex.

About ten minutes. I'll make a small, real app, and you try it.

One question: a camera app (live camera with something useful on top: read text it sees, or a fun filter) or a small game. Agent checks the machine first.

- Mac: one SwiftUI app for Mac and iPhone; runs on the Mac first (Mac camera, one Allow); then "Want it on your phone?" (plug in + Trust, Developer Mode, Apple ID in Xcode, free account = 7 days, Allow camera). No Simulator.
- Mac without Xcode: Mac app built without Xcode (SwiftPM guide); phone offered with the Xcode download note.
- Windows: a Windows app run there.

Along the way: which current docs pages it used and how it checked availability on the user's version.
