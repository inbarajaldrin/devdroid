# Onboarding

Follow these seven steps with the user; read saved progress before continuing.

In Codex, show skill names as `$name` instead of `/name`; keep built-in screens `/plugins` and `/hooks`, terminal commands, and WhatsApp commands as written.

## From an update

`/devdroid:update` sends a user here once, when they have devdroid installed but no onboarding progress file. Start at step 2 with these changes:

- Open with: "devdroid now comes with tours. Here's everything it can do; you already have the ones marked (installed):" instead of the first line of step 2.
- Show the same sections, with "(installed)" after each plugin the user already has.
- "all" means every listed plugin they don't have yet.
- Then continue with the same steps: questions only for newly picked plugins, install, reload, setups, and the tour offer, listing every installed plugin.
- If they pick nothing new, go straight to the tour offer. Write the progress file either way, so this shows only once.

## New since last time

`/devdroid:update` sends a user here when their progress file exists but this guide has plugin sections or tours missing from `shown.plugins` or `shown.tours`. Show only those:

- Open with: "New in devdroid since you last looked:"
- Then only the new plugin sections, followed by "Which would you like? Name them, or say "all"." ("all" means these new plugins), and only the new tours in the tour offer, for plugins the user has installed.
- Continue with the same steps for anything picked, then add everything shown to `shown.plugins` and `shown.tours`.
- Career now has a guided first-application tour. If career is installed and `career` is missing from `shown.tours`, offer it through step 7, even when its plugin section was already shown. Resume saved career onboarding rather than starting its intake again.

## 1. Paste prompt

What can I do with devdroid? Walk me through its onboarding process: https://github.com/inbarajaldrin/devdroid/blob/main/onboarding.md

## 2. Response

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

- start from your resume, role interests and target companies
- curate a daily list, prepare applications with your chosen agents, and track replies
- try one guided application on the web, then choose searches, review preferences, notifications and the optional iPhone app

Which would you like? Name them, or say "all".

## 3. Questions up front

Ask one question at a time, only when it applies, and save each answer before the next question.

Onboarding checks for Claude Code and Codex.

If only one app is installed, use that app.

If both, ask once in Claude Code:

> You have Claude Code and Codex. Where should devdroid go?
> 1. **Both:** agents in either app can use everything, and reach each other while they work.
> 2. **Only Claude Code:** session-tools still goes into Codex too, so your Claude and Codex agents can reach each other.

In Codex:

> You have Claude Code and Codex. Where should devdroid go?
> 1. **Both:** agents in either app can use everything, and reach each other while they work.
> 2. **Only Codex:** session-tools still goes into Claude Code too, so your Claude and Codex agents can reach each other.

If sign-in was picked, ask: "Would you like your agents to use your Google apps, like Gmail, Calendar and Drive? It takes a few minutes in your browser."

If the user says later, ask again the first time an agent needs Gmail, Calendar or Drive.

If text was picked, ask:

> Do you have a second WhatsApp number your agents can use to message you?
> - **Yes:** You'll scan two QR codes to link your own number and the second number. Your agents will message you from the second number, with notifications.
> - **No:** You'll scan one QR code to link your own number. Your agents will message you inside your account, with their names but no notifications.

If career was picked, ask in this order, carrying answers into career setup:

1. Which resume should we start from? Would you like to update it, or convert it to LaTeX?
2. What types of roles do you plan to apply to?
3. Which companies interest you? Leaving this open is fine.

Ask whether they want everything configured before the first application. Otherwise continue the ordered career setup in step 6, offering a guided first application after targets. Save progress through career's onboarding planning/answer interface; never treat an intake answer as permission to submit.

## 4. Install everything at once

"all" means every plugin listed above, nothing more.

Install in this order, keeping only the picked plugins and what they need; a plugin always comes after the plugins it needs:

1. devdroid
2. session-tools
3. sign-in
4. text
5. apple-docs, windows-docs
6. career

text needs session-tools; career needs sign-in and session-tools. When a pick needs a plugin the user didn't pick, say so in one line, for example: "text needs session-tools, so I'll add it too." Name every plugin as you install it, the core included, for example: "Installing devdroid (it keeps your plugins updated), session-tools, sign-in, text and apple-docs…" Leave career's Apple docs dependency for its later setup, so onboarding installs only the docs plugins the user picked.

Register `inbarajaldrin/devdroid` with `claude plugin marketplace add` or `codex plugin marketplace add`; install each `<plugin>@devdroid` with `claude plugin install` or `codex plugin add`.

Use the answers from step 3 to choose the apps, never to choose a docs plugin.

## 5. Reload

Before asking the user to reload, save progress in `~/.devdroid/onboarding/progress.json`: the selected plugins and apps, answers, completed installs and setups, the next step, and any selected or completed tours. Also record what the user has been shown, as `shown.plugins` (every plugin section shown in step 2) and `shown.tours` (every tour offered in step 7), and add to these lists whenever more is shown; updates use them to show only what is new.

Update that file after each completed step; on return, verify what finished and continue from the saved next step without re-asking answered questions.

Then ask the user to reload, the one step only they can do:

- In Claude Code: "Installed. Type `/reload-plugins` so I can use them, then I'll carry on."
- In Codex: "Installed. Quit Codex and run `codex resume --last`, then I'll carry on."

## 6. Setups needing hands

Plugin setups (WhatsApp, sign-in) run once, shared through ~/.devdroid.

Read each installed skill’s setup instructions, carry forward the saved answers, and do the install and checks yourself; ask the user only for steps needing their hands.

Run the setups that need the user's hands in this order: Codex hooks (in Codex), then sign-in's Google steps (if yes), then text.

For sign-in, use `setup --sites none --google yes` for yes, `setup --sites none --google no` for no, or `setup --sites none --google ask` for later; follow its Google setup for browser steps only on yes.

- **text**, in this order:
  1. Scan the QR code(s) in WhatsApp → Linked devices.
  2. Check: the agent texts you, from the second number or in your "Message yourself" chat. You reply once, and it answers.

  Decided automatically, nothing asked: your chat is where agents reach you. Notices stay in the chat where something happened, or come to your chat when other people's chats are involved. On a Linux machine, /text keeps running after you log out.

  Optional, anytime: a personal agent, commands on any chat, a notice group, which chats an agent answers, and other machines.
- **sign-in**: install and check; Google browser steps if chosen now; KDE focus rule automatic, GNOME extension asked once.
- **Codex**: "Codex needs one extra step that only you can do: approving devdroid's hooks once in Codex's `/hooks` screen, so the update notice can show."
- **career**: read the installed jobs skill and its complete setup example. Resume the saved resume/roles/companies intake. Work through CV curation, profile facts, voice and claims, then targets, in that order. Offer the guided first application from step 7 here; afterward ask whether to continue sources, volume, review policy, notifications, daily run, mail watching and phone app. If they want everything up front, finish all eleven steps before the tour. Start on the web; offer the phone later, reusing Apple signing and device setup if available. Confirm the app, model and reasoning effort for each of the six roles before using them; never infer these choices from the current agent. This is one resumable career setup, with the first application as its tour.
- **session-tools, apple-docs, windows-docs, devdroid**: no setup questions. Say so in one line, naming only what the user picked, for example: "session-tools, sign-in and docs need no setup."

## 7. One tour offer

Offer only installed plugins: "All set. Want a tour? Pick any or all: session-tools (2 min), sign-in (3 min), text (3 min), docs (10 min), career (one guided application)."

Tours run once, in the app in use.

Run the chosen tours back to back in the order below, starting each with its short heading. Career resumes its saved setup: if its guided application already ran in step 6, offer to continue remaining setup rather than repeating it.

Use the user’s choices for each action in a tour; pause for their answer or result before the next action.

Use only the installed docs skills; if the available machine cannot run the app, say what is missing.

### session-tools

**1. Have your agents work with each other (`/ask`)**

Before this step, check whether Codex is installed and which of the user's machines you can reach over ssh. If you reach any, name them: "This also works with your agents on <machine>." If you reach none, say once: "If you'd like your agents to reach your other machines, ask me and I'll set up ssh."

> Your Claude and Codex agents can message each other, either kind to either kind. `/ask` can start a fresh agent and hand it a task, or message a session that's already running, on this machine or on your other machines. Try it:
> - **With Codex:** "/ask Codex to make an image of <anything>". Codex makes it, and I open it here.
> - **Without Codex:** "/ask <another session>, in this project or another one, <something>". Its answer comes back here.
>
> You can also write it into a project's instructions, for example "have Codex review every change before you call it done".

In Codex, the example points the other way: "$ask Claude to review this folder's README and say what it would change", and the instructions example is "have Claude review every change before you call it done".

**2. Search your history (`/browse-chat-history`)**

> Say "/browse-chat-history what did we work on yesterday", or anything you want found. It searches all your past Claude, Codex and Cursor sessions, and offers to resume the one you want.
>
> It's also worth putting into a project's instructions, for example "when you hit an error, search history for whether it came up before and how it was fixed".

**Also in session-tools**

> - **`/handoff`** *[what the next session is for]*: writes a note so a fresh session can continue. Rules you say must always carry over are kept in every note. **`/continue-from-handoff`** picks it up in a new session.
> - **`/move-session`:** moves a session, with its subagents and working files, to another machine or folder, and back.
> - **`/fork-session`:** branches a session from a chosen point, keeping the original.
> - **`/browse-chat-history`** can also recover a lost file from the session that wrote it.

### sign-in

**1. Sign in to a site.**

> Say "/sign-in to <a site you use>". Chrome opens on that site; sign in as usual and click **Done** in the small window at the top left. You never type a password for me, and I never see it.

Then confirm the sign-in worked.

**2. Have an agent use it.**

> Now ask me for something from that site, for example <an example that fits the site>. I work in the background, so your own Chrome stays yours.

**3. Turn the site into a skill.**

> Say "make a skill for <site>". I'll build one in your own skills folder, and from then on any agent, in Claude Code or Codex, can use it directly: "/<site> …". If the site doesn't have ready-made commands yet, I build them first, so this can take a few minutes.

After this step, also offer it on your own when the user keeps asking for the same kind of work on a site.

**Also in sign-in**

> - **Your Google apps:** Gmail, Calendar, Drive and the rest, within the permissions you approve with Google.
> - **Final steps stay yours:** placing an order, sending or paying happens if you gave permission; otherwise I ask you first.
> - **Downloads:** invoices, statements, exports and videos from sites you're signed in to, saved where you want them.

If Google was not set up, the first line is instead: "Want your agents to use Gmail, Calendar or Drive? Ask me and I'll set it up."

### text

**1. Reply to my message.**

> Reply to the message I just sent you. Attach a photo or any file if you like.

Answer with a GIF, and say what you received. Agents can send and receive images, GIFs, videos, stickers, voice notes and files.

**2. Call any agent by name.**

> Start a message with `@` and an agent's name; that agent answers. Want a `/list` command here, to see every running agent? I'll add it.

**3. Point an agent at a message, and name it.**

> Swipe-reply to my message with `/rename <a name you like>`.

Take that name. Swipe-replying to any agent's message reaches that agent, and `/rename` works the same for any of them.

**4. Get told when work finishes.**

> In any session, say "/text me when this is done".

**5. Your limits.**

> Want `/usage` here? It shows your Claude and Codex usage. You'd sign in to each account once.

On no, skip this step.

**Recap**

> - **In this chat:** `/list` and `/usage`, if you added them.
> - **In a swipe-reply:** `/rename <name>` renames that agent.
> - **In any of your chats:** `@name` calls that agent.
> - **Anywhere:** swipe-reply to an agent's message to have it respond; attach any file and the agent receives it.

**Menu**

> I can also set one of these up for you now:
> 1. **A personal agent:** a group for you and me (or another agent). Tell it whatever it should know, like where your documents are or what you're working on. Then message it for anything: prepare something, send an email, remind you.
> 2. **A group for one of your projects:** I make the group and ask that project's agent to post there.
> 3. **An assistant for a friend or family member:** you choose its name, what it does and what it may do. They call it by name; it answers for you under its own label, can make images, and texts you when something needs you.
> 4. **A reminders group:** your day every morning, a ping before each meeting, and birthdays, from your Google or Apple calendar.
> 5. **A command of your own:** for example `/battery`, which shows your laptop's battery instantly, with no agent involved.

Leave "send an email" out of item 1 when Google is not set up. For item 4, ask which calendar the user uses; offer Apple only on a Mac.

### docs

Open with only the installed docs skills:

> It helps your agents build for Apple platforms from Apple's current documentation:
> - **`/apple-docs`:** apps for iPhone, iPad, Mac, Apple Watch, Apple TV and Vision Pro; checking which features your supported versions have; packaging, signing and notarizing Mac apps; Safari extensions, new or ported from Chrome or Firefox.
>
> Want to build something with it? About ten minutes. I'll make a small, real app, and you try it.

With windows-docs installed, show only `/windows-docs` ("Windows apps, tools and installers") and build a Windows app; both lines only for someone who installed both.

> What should we build?
> 1. **A camera app:** live camera with something useful on top, like reading text it sees, or a fun filter.
> 2. **A small game:** something you can play right away.
> 3. **An app of your choice:** tell me what you'd like.

**What happens** (check the machine first):

1. **It builds one app that runs on both Mac and iPhone,** and runs it on your Mac first. The camera app uses your Mac's camera after you click **Allow** once; the game you just play.
2. **"Want it on your phone?"** On yes, it asks only for what's missing. Each of these is needed once:
   - plug in your iPhone, unlock it, and tap **Trust**;
   - turn on **Developer Mode** (Settings → Privacy & Security; the phone restarts);
   - sign in with your Apple ID in Xcode. A free account works, but the app then stops opening after 7 days until it's installed again;
   - allow the camera when the app first opens.

   Then it installs the app, and it opens on your phone.

*Without Xcode:* the Mac app is built without it (apple-docs' guide for a SwiftPM app). The phone is offered with a note: "That needs Xcode, a large download from the App Store. Want to install it?"

*On Windows:* a Windows app, run right there.

**Along the way,** the agent shows which current documentation pages it used, and how it checked that each feature exists on your system version.

### career

**Try one job on the web (`/jobs`)**

Resume the installed career skill's saved onboarding plan. First gather resume (update and LaTeX offered), roles and companies; then finish CV curation, profile facts, voice and claims, and targets if they are still pending. Ask: "Want to try submitting to one job to see how it works?" The user may supply a link or ask the agent to find one from their targets. Use one selected CV, ask only what that application needs, show the filled form and uploaded file, and submit only after the user's current request names that application and exactly matches the preview. Passwords, codes and CAPTCHA stay with the user.

Everyone starts with two taps: approve to fill, then approve the filled application to submit. Offer one tap after the last N filled applications needed no new answers and had no reviewer flags (N defaults to 10 and is adjustable); switch sooner only when explicitly requested. One tap still asks about unknown or vague answers and still requires a current request for each named application.

After the first application, ask whether to continue the remaining seven setup steps. Keep their answers in their career folder. Offer the iPhone app later; reuse any signing and paired-device setup from the docs tour. Add `career` to `shown.tours` when offered, and record completion only when the guided workflow reports its outcome.
