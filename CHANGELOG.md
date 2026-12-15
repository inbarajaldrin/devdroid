# Changelog

## 0.2.0 — 2026-12-14

devdroid is a set of everyday skills for Claude Code and Codex: your agents can message you on WhatsApp, sign in to websites for you, talk to each other across your machines, and find anything from your past sessions. From this release on, devdroid tells you when a new release is out and updates with one command.

### Already using devdroid? Update by hand once

Run these once. After that, new releases announce themselves.

In Claude Code:

```text
/plugin marketplace update devdroid
/plugin install devdroid@devdroid
```

then type `/reload-plugins` and run `/devdroid:update`.

In Codex:

```bash
codex plugin marketplace upgrade devdroid
codex plugin add devdroid@devdroid
```

then quit Codex, run `codex resume --last` to continue where you were, and run `$devdroid:update`.

### Updates from now on

- When a check finds a new release, a line tells you at the start of your next session. It checks at most once a day. In Codex, trust devdroid's hook in `/hooks` first. To turn the check off, set `checkUpdates` to `false` in `~/.config/devdroid/settings.json`.
- `/devdroid:update` (`$devdroid:update` in Codex) shows what changed and asks first, then updates your plugins and the WhatsApp and sign-in services and checks they're healthy. If a service fails its check, the previous one is put back and you're told what to fix.
- After this update, your agent walks you once through what devdroid can do, and offers once to check any logins that need it.

### What's new

- **docs is now two plugins, apple-docs and windows-docs.** The update installs the one for your machine (both on Linux); ask for the other anytime.
- **Signing in to websites:**
  - You sign in to your ordinary Chrome, so sites that use "Sign in with Google" accept it.
  - The window closes by itself once you're signed in, the first time on a site too, and your agent is told how it went.
  - If you press Done before you've finished, the window stays and says so.
  - Whether you're signed in is decided from the site's own sign-in, never from words on the page.
  - On a Mac, approval windows answer only a click, so typing meant for another app can't answer them.
  - On a Mac, sign-in works even when your agent runs over SSH or in the background, as long as you're logged into the Mac (it can be locked).
  - Asking your agent to submit or order something is your go-ahead for that step. It still asks when you haven't asked, or when the details differ. It can also ask you to allow one single action, without standing permission.
  - You can delete a login.
- **Google:** your agents can read and change things in Gmail, Calendar, Drive and your other Google apps within the permissions you approve. A Google login knows your Google account from the start.
- **WhatsApp:**
  - Setup is shorter.
  - Tagging an agent reaches only the agents you tag, and a partial @name finds its match.
  - WhatsApp runs scheduled messages and checks itself.
  - Messages between your machines are confirmed sooner.
  - Your agents can use any WhatsApp action after your approval.
  - Only the three newest backups are kept.
- **Agents and sessions:**
  - `/move-session` can move a session to another folder, shows what will stop before a move, and takes the project's memory along.
  - WhatsApp follows a moved session.
  - A background Codex worker tells whoever started it when it's done, and signs messages as itself.
  - Searching your history covers Claude Code and Codex by default.
- **Job Search** fills ordinary checkboxes and public usernames, sends notifications to a chat you choose, and installs what it needs for Claude Code or Codex.
- **capture-window** screenshots a window that Stage Manager has shrunk, without changing your focus. **difit**'s viewer always shows the latest change.

### Things that work differently

| What changed | What to do |
|---|---|
| A login on another machine can no longer be watched through an SSH tunnel: it needed an open control port anyone on that computer could use. | Sign in on the screen you're at and move the login with `carry`, or sign in on that machine's screen. |
| On Linux, sign-in needs the key store unlocked. | Log in once at the machine's screen. |
| In a chat where one agent hears every message, tagging another agent no longer also reaches the chat's own agent. | Tag every agent you want, the chat's own included. |
| WhatsApp setup no longer makes a notice group. Notices arrive in the chat they concern, otherwise in your own chat. | Existing notice groups keep working; ask your agent for one anytime. |
| On a Linux laptop with an unencrypted disk, sign-in asks once how to protect saved sign-ins. | Answer once; the choice is kept for that machine. |
