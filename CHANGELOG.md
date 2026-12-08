# Changelog

## Unreleased

- Career setup and `/devdroid:update` offer an existing folder or the default career workspace, retaining saved choices. `/jobs` can list live harness postings, application folders, open questions, chat, profile and writing rules in place. Harness writes await an explicit writer ownership decision; its running services remain in charge.
- A shared sign-in login can record multiple sites with explicit `add-site --shared`. Import one ext-bridge login while preserving other accounts, and offer an offline Chrome for Testing carry with an explicit source executable. Carry is never run by the updater.
- Career uses sign-in's pinned OpenCLI and Chrome with no second OpenCLI version pin. Updates report the career workspace and run its health check; harness checks remain offline and do not claim verified sign-in.

## 1.0.0 — 2026-12-02

The first numbered devdroid release includes the unnumbered release published
on December 2, 2026, and adds a built-in update path.

### Updates

- docs is now two plugins, apple-docs and windows-docs, so you only carry the one you use. The update keeps the one that fits this machine; ask for the other anytime.
- The new devdroid core announces new releases in your terminal when a
  session starts, checking at most once a day. All plugins share one version and depend on the core in Claude Code;
  install the core first in Codex.
- `/devdroid:update` in Claude Code, or `$devdroid:update` in Codex, shows the
  release notes and asks before updating installed plugins and runtimes.
  It backs up runtimes, restarts them and runs their health checks; a failed
  upgrade restores the saved runtimes and reports the fix. Runtimes you have
  not installed are skipped.
- Checks can be disabled. Private trial repositories, pre-release opt-in and
  branch/tag selection let you try a release in a separate profile.

### Sign-in

- Logins use installed Google Chrome, with a separate profile per login.
  Existing logins from Chrome for Testing carry over on first opening where
  possible; otherwise sign in once again.
- Site-specific identity checks move out of the generic engine; Google
  Workspace keeps its own. Recurring website work can live in personal
  adapters and skills.
- Signing in opens plain Google Chrome with no tool attached, so sites that
  sign in through a Google account accept it. On macOS, Chrome starts in your
  desktop session even when an agent on another machine asks for it.
- Login browsers no longer open a network control port; agents reach them
  only through private channels, so other accounts on the same computer
  cannot drive them, and setup no longer asks whether the machine is private.
  Watching a login's browser remotely through an SSH tunnel is no longer
  available.
- When you sign in at another machine's screen, you are asked once where to
  keep the login. `remove LOGIN` deletes a login after you confirm.
- Agents can use broader browser commands and page scripts on a verified
  site. Page changes need a standing grant or a one-time Allow. For final,
  paid or hard-to-undo steps, your current request is the decision when it
  names the action; agents ask when there is none or the details differ.
  Passwords and authentication codes stay with you; browser output redacts
  secrets. Sign-in challenges are recognized from the page's actual fields.
- Carry a login to another of your machines with approval. Secret files a
  page offers download straight to files only you can read.
- Google Workspace API calls run within the permissions you approve with
  Google, reads and changes alike. Setup adds a Personal-audience path for
  creator-only apps, alongside Testing and Production.
- Site skills are saved for the agent that created them, Claude Code or Codex.
- Improved background windows and tabs, with KDE and GNOME focus protection.
  Detected Keychain or cookie loss restores saved cookies and stops the
  browser with recovery instructions.
- OpenCLI 2.0.3 and extension 1.0.27, with the extension patched locally.

### Sessions and messaging

- `move-session` moves an agent session to another machine and back,
  optionally with its workspace, preserving its name and supported settings.
  A returned Codex thread opens in its own window.
- History search covers Claude Code and Codex sessions by default, on this
  machine and others.
- `/ask` starts persistent named agents, renames them and reopens stopped
  ones across supported agents. It follows moved sessions through a location
  record limited to your registered machines.
- WhatsApp delivery and recovery survive restarts and reconnects more
  reliably. Qualifying unreadable messages request a resend; delayed messages
  show their times.
- Tag several agents in one message. Agents share a naming scheme, remain
  listed while running or recently used, and reopen when messaged.
- With two numbers, system notices use the agent number; replies to those
  notices return to the account that owns them.
- Messages carry a one-line header. Full answering instructions return after
  compaction, unknown continuity and retries; replies must match the delivery's
  recorded recipient.
- Swipe-replies omit quotes still visible in the recipient's current history;
  otherwise they include all available quoted text.
- Eligible approvals open a one-click desktop window, falling back to
  WhatsApp when you are away or do not answer.
- Chat timers send advance and expiry notices; renew with a swipe-reply.
- `/list` filters agents across reachable machines. `/usage` reads each
  declared account, including multiple organizations on one email.
- Wake words work anywhere in a message; rename agents from WhatsApp. Each
  shared chat has its own AI label and headers. Any WhatsApp action can be
  requested; actions affecting other people need your approval.
- File-backed attachments and received media support up to 2 GiB, previously
  25 MiB.

### Career and compatibility

- Career uses workspace recipes instead of built-in job-site detection and
  vendor feed parsers. Companies use their explicit login; sign-in keeps the
  logins themselves. Upgraded recipes may need mapping before use.
- Career uses whichever browser runtime sign-in has verified, fills ordinary
  checkboxes and public usernames, sends notifications to a chat you choose,
  and installs its dependencies for the agent you are using.
- Retired sign-in identity kinds convert to the lower-assurance generic
  check. Personal adapters live in `~/.opencli/clis`.
- With two text accounts on one machine, `othersAccount` must name the second
  account in the main config. Setup infers a sole secondary account; doctor
  reports missing or unmatched choices. `agentAsleepHours` defaults to 24.
- A shared machine list lives in `~/.devdroid/machines.json`, imported from
  existing settings on first setup or move. Text syncs rules only with its
  configured machines.
- Plugins find ask through `ASK_SCRIPT`, then its published location record,
  then the plugin install record.
- Career no longer uses `bridge_site`; company logins come from
  `companies.yml`, and the sign-in account stays in settings.
