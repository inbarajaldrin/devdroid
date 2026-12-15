---
name: move-session
description: Move a Claude Code session or a Codex thread, with its subagents and working files, to another machine over ssh or to another folder on the same machine, so it carries on there with the same id, and bring it back later with the new turns and file changes restored. Use when the user says move/send/transfer/migrate a session to a remote or another PC, move or relocate a session to another folder, "my Mac is going offline", "keep this running on my workstation", "bring my sessions back", or asks which sessions are away.
argument-hint: "<session id or 'all open'> [to <host> | to folder <dir>] | back <id> | status"
---

# Move Session

Move-session imports Claude reopen helpers from its `/ask` dependency. Session
locations and SSH aliases use the neutral [registry contracts](../ask/references/registry.md).
`~/.devdroid/machines.json` merges existing `/text` machine lists and destination
hosts from old move records during the first explicit move or setup; each saved
move adds its destination. Publishing on a visitor also enrolls the origin alias.
Registry and routing files use owner-only permissions, and `/ask` refuses any
redirect outside the independently enrolled inventory.
Owned legacy `0644` records from the old writer are migrated to owner-only mode
after verifying that they are regular files without group/world write access.
`/text` is optional: when its runtime is absent, moves continue and the chat-route
result explains that retargeting was skipped.

Moves a Claude Code session or Codex thread to another machine and back, keeping the same id on both;
a Claude Code session can also move to another folder on this machine (`relocate`).
Everything runs from this machine (home), which needs rsync 3.2.3 or newer (`brew install rsync` on
a Mac; the script finds it even when `/usr/bin/rsync`, Apple's older openrsync, is first on PATH).
The remote needs ssh, rsync 3.2.3+, python3 and `claude`, which `out` checks before changing anything. A move ends with the session open on the remote as a Claude
background session: `claude agents` there lists it, `claude attach <id8>` opens it in a terminal,
and `/ask --host <host>` can message it. Coming home, it runs here the same way, as a background
session, never as a plain terminal session.

**Where you see it (`window`):** when cmux runs on this machine, in a cmux tab running
`claude attach <id8>`. Away, the tab goes in the host's persistent `cmux ssh` workspace (opened with
`cmux ssh <host>` if there is none), which survives this machine closing. Home, it goes in the cmux
workspace the session left from, recreated under the same title if it was closed, else a new one
named after the session. The tab it left from is closed once only a shell is left in it, and the
host's tab once the session is home. Without cmux here, a terminal opens on the host's desktop
instead (and Terminal here on return). `--remote-window` also opens the host's desktop terminal;
`--no-window` shows it nowhere; `start <id>` reopens the session and its tab. Closing a tab only
detaches.

**WhatsApp chats follow the session.** A /text chat answered by the session names the machine it
runs on. `out` and `back` point every such chat at the machine the session runs on now, on every
account, through the home engine (which says so in the notice chat; a chat with other people may
wait for the user's confirmation, reported as `waiting_for_owner`). The machine a session left keeps
a note that it went home, so a stale message reaching it there is forwarded home by /ask instead of
reopening a copy. `routes <id>` reconciles chat routes and return notes with the move record.

**Model and name are carried, not left to Claude.** A start names the model the session last
answered with (`model` in the result), its name and its permission mode. Claude takes a resumed
session's model from its active chain, and once compaction has cut the model record out of it, falls
back to a default (the configured default may differ from the session's last model). Resuming a background job that has a saved
state with any flag starts a copy under a new id, so a start first sets the job's `state.json` aside
(kept in the move records, `job-state-<time>.json`; the job's other files stay) and then starts with
the flags. Changing the model later stays `/model` in the session.

Its scheduled jobs (CronCreate) travel with it in both directions, and one deleted while away stays
deleted (`crons` in the result counts them). Claude still expires a recurring job 30 days after it
was made.

Claude retires a background session that has been idle for 3 hours (`claude agents --all` then shows
it `done`; `daemon.log` says `retire … idle 3h`). Its history is kept: `start <id>` reopens an away
session on its host; a message through `/ask` or WhatsApp also reopens a retired session on its current
machine. Nothing reopens one after a reboot by itself.

```bash
M="python3 <skill-dir>/scripts/move_session.py"
$M plan <id>                                  # what this session needs; changes nothing
$M out <id> --host <host> [--workspace DIR [--to-dir REMOTE_DIR] | --cwd REMOTE_DIR] [--carry LOCAL[:REMOTE]]... [--no-start] [--no-window | --remote-window] [--stop | --after-exit S] [--leaving [--accept-down NAME]...] [--subagents wait|pause|stop]
$M start <id>                                 # reopen an away session in the background there
$M check <id>                                 # prove it loads there (one model call)
$M back <id> [--stop] [--branch there|here | --keep-both] [--subagents wait|pause|stop] [--no-window] [--after-exit S | --after-idle S] [--leaving [--accept-down NAME]...]  # bring it home
$M routes <id>                                # point its WhatsApp chats at where it runs now
$M relocate <id> --cwd DIR [--from DIR] [--stop] [--no-start] [--subagents wait|pause|stop]  # another folder, same machine
$M worktrees <id> [--bring]                   # where its worktree subagents can resume; --bring repairs a past move
$M status                                     # every moved session and where it is
```

Locate `<skill-dir>` from this loaded SKILL.md. Ids can be a unique prefix; an ambiguous one is
refused. Output is JSON. `REFUSED:` on stderr with exit 1 says in its message whether anything
changed. A send that failed partway leaves the session `sending` in `status`: rerun the same `out`
command to finish it (a different host or folder is refused until then).

Before anything is sent, `out` refuses a host where Claude is not signed in (`claude auth status`;
the user runs `/login` there) and, for a session in bypass-permissions mode, a host where the user has
not accepted that mode once (`claude --dangerously-skip-permissions` there). Both are the user's to
do; never accept on their behalf.

## Decide per session

Run `plan` for each session the user names (find ids with browse-chat-history, or read
`~/.claude/sessions/*.json` for the open ones). A move carries only what that session needs.

The folder it was launched in is often not where its work was. `plan` also reports `ssh_work` (shell
commands that ran on another machine over ssh, and the folders they `cd`'d into there),
`write_clusters` (folders outside its own where it wrote files or ran commands, most first), and a
`proposal` with its `why`. When most of the work ran on one machine over ssh and nothing was edited in
the launch folder, the proposal is transcript only to that `host` with `cwd` the folder used there;
the `carry` list names the other folders it worked in. Read it as a starting point and confirm it
with the user:

- **Transcript only** (no `--workspace`): the session talked, planned or reviewed; `plan` shows no
  edits and no shell commands, or its work lives somewhere the remote already has. It gets an empty
  folder at `~/moved-sessions/<id8-title>` on the remote.
- **With workspace** (`--workspace <folder>`): the session edits files or runs commands in a folder
  that must come along. `plan` suggests the git root (or cwd) when it saw edits or shell commands
  there, with `suggestion_reason`. The folder must contain the session's cwd. It is copied with
  rsync the first time (a clone: `.git` and uncommitted work included), minus `.venv`, `node_modules`, `__pycache__`,
  `.pytest_cache`, `*.pyc`, `.DS_Store`, which are rebuilt on the remote, and the git worktrees in
  `.claude/worktrees/` and `.git/worktrees/`, whose machine-local paths require transfer through git
  when their repository travels (see Subagents below).
  Once both sides have the repo, it travels through git, never by copying `.git`: commits go into the
  other side's `refs/remotes/<machine>/*` (pushed by `out`, fetched by `back`), the checked-out branch
  is fast-forwarded only if that side has not moved on, uncommitted edits go as a patch applied only
  onto the same commit in a clean tree (otherwise kept in the trip folder), and only untracked and
  ignored files are copied. When both sides committed, `git` in the result says which ref to merge;
  nothing on the receiving side is replaced. Tell the user that result. A folder under your home
  lands at the same home-relative path there; otherwise under `~/moved-sessions/`. `--to-dir` overrides.
- **Into a folder already there** (`--cwd REMOTE_DIR`, no `--workspace`): the session's work already
  lives on the remote (it worked there over ssh). It runs in that folder, existing or created; nothing
  of it is copied or brought back.
- **Other folders** (`--carry LOCAL[:REMOTE]`, repeatable, with any of the above): a folder the session
  needs apart from its own, such as a second repo it edited. It travels and comes back like the
  workspace (git-safe for repos). Without `:REMOTE` it lands at the same home-relative path there;
  `~` in a remote path is the host's home.
- Read `writes_outside` and `reads_outside`: files the session used outside the workspace that do
  not travel. Read `mac_only`: tools and commands the remote cannot run (browser automation,
  Fusion, Xcode, osascript). Tell the user what the session will lose before moving it.
- Report the `workspace_bytes` and ask before moving a very large folder, or pick a narrower one.
- **Ask whether the machine it leaves is going offline.** A move often means it is. `host_services`
  lists what the session left running there that outlives it, from its own commands, checked live:
  launchd agents, user systemd units, detached Docker containers, `tailscale funnel`/`serve`, crontab,
  `nohup`/`setsid` processes, and Cloudflare Workers whose config routes to this machine
  (`depends_on_this_machine`). `started` ones are the session's own; the others it only restarted.
  `live` is `true` (running), or `null` when it cannot be checked here. Never tell the user a service
  will keep running without knowing the machine stays up. If it is going offline, settle each
  `started` one with the user before moving: move it to the destination or an always-on machine (and
  repoint what routes to it, such as a Worker's origin), hand it to another machine, or let it go down.
  Then move with `--leaving`, naming each one let go with `--accept-down NAME`: `out --leaving` (and
  `back --leaving` for the host it leaves) refuses while one is still running and not accepted down.
  What was left running is in the record (`left_running_here`, `left_running_on_<host>`). A service
  started some other way (a script that starts a container) is not seen; ask about it.

- **Subagents** travel with the session: their transcripts (`<session>/subagents/`) go out and come
  back, and the moved session continues them with SendMessage, including their saved context. One that ran in a git worktree (`isolation: worktree`) can be
  resumed only where its worktree is. `plan` lists them in `subagent_worktrees`, and counts work done
  inside subagents as the session's own. A worktree travels when its repo does (the workspace or a
  `--carry` folder): through git (its commit pushed, `git worktree add` at the same place in the
  repo there, then its edits and untracked files like the workspace's), never copied, and its
  `.meta.json` is pointed at the folder there. `back` brings it home the same way; `subagent_worktrees`
  in each result says what happened. A worktree whose repo does not travel stays here, and that
  subagent cannot be resumed there; say so.
- **Subagents still working.** While a background subagent works, Claude reports the session as
  `shell`, which looks like between turns, so stopping it would cut the subagent off mid-step. A move
  that would stop the session (`--stop`, or the waiter after `/exit`) checks first. By default
  (`--subagents wait`) a direct `--stop` refuses, naming them, and a waiter waits for them to finish.
  Ask the user which they want:
  - `wait`: the move goes ahead when they finish.
  - `--subagents pause`: the session is asked to tell each one to stop at a safe point and say where
    it is; the move goes ahead once they have. A background subagent reads messages only between its
    turns: one waiting on a background command stops at once, but one working
    through its steps sees the message only when its task is done, so for it pause is the same as wait.
  - `--subagents stop`: cut off now, mid-step (`subagents_cut_off` lists them). Its transcript keeps
    every finished step, so after the move the session continues it with SendMessage ("you were stopped
    by a move; check where you got to and carry on"), memory and files included.
  After the move, continuing a paused or stopped subagent is the session's (or the user's) next message.
- `worktrees <id>` shows where each subagent worktree exists. For a session that is home,
  `worktrees <id> --bring` retrieves worktrees from its recorded host. It adds worktree folders
  to that repo, so ask first.

- **Project memory travels.** Claude keeps a project's memory (MEMORY.md and its topic files) in
  `~/.claude/projects/<folder key>/memory/`, per folder rather than per session. `out` merges it
  into the destination folder's memory (also with `--cwd`, where the key changes), and `back` brings
  it home the same way: nothing is removed, and a replaced file is kept in the trip's backups.
  `memory_warning` says when auto memory is on here but switched off at the destination
  (`autoMemoryEnabled: false` or `CLAUDE_CODE_DISABLE_AUTO_MEMORY`): the files arrive, but the session there will neither load nor
  update them. Tell the user; that setting is theirs.
- `live_commands` lists commands the session started that are still running as its children (a
  run driver, a long build). They stop when the session is stopped for the move (`commands_stopped`
  in the result names them); only ones started with setsid/nohup outlive it. Ask before moving.
- `repos` gives each repo the move would take: branch, uncommitted and untracked counts, and its
  worktrees with theirs. Uncommitted edits travel as a patch, applied only onto the same commit;
  untracked files are copied. `workspace_tracked_bytes` / `workspace_untracked_bytes` split the size:
  a workspace that is mostly untracked data copies slowly, so prefer a clone already on the host and
  `--cwd`. `files_naming_this_home` lists tracked files that hard-code this machine's home folder,
  which break where the user name differs.

Put the decision for each session in one table for the user, then move them.

## Another folder on this machine

`relocate <id> --cwd DIR` moves the session, same id, to a folder on this machine, for example after
its repo was moved or consolidated under one root. Make the folder (or move the repo there) first.
- The transcript goes to the new folder's project with its cwd paths rewritten from the session's
  launch folder (or `--from DIR`). Its own folder (subagent transcripts) goes with it, and the old
  project's memory is merged into the new one; the old project keeps its own memory.
- The job folder's paths are rewritten. Subagent worktrees that moved with the repo are pointed at
  their new place.
- The old transcript is kept whole in the ledger (`old_transcript_kept_at`), never deleted, so
  `claude --resume <id>` finds exactly one.
- A session open in a terminal is refused: `/exit` it first. A background one needs `--stop`, and is
  restarted in the new folder with its model, name, permissions and scheduled jobs (`--no-start` leaves
  it closed). `--subagents` works as for `out`.
- WhatsApp routes, `/ask` and `claude attach` address it by id, so they keep working.
- A session that is away is refused: bring it back first. Relocate moves Claude Code sessions only, not Codex threads.
- To make a second copy in another folder instead, use fork-session with `--target-cwd`.

## Out

When you are moving yourself, read "When you are the moved session" below before you go: after the
move you run everything on the new machine.

A session open on this machine is refused: ask the user to `/exit` it (or close its window) first,
since a session left open here would carry on separately.

### Leaving is the same in both directions

The user leaves a session with `/exit`, and it reopens at its destination. A waiter decides the user
has left when the session is **between turns** and **no one is attached**, seen twice 3 s apart:

- A terminal session (`running.kind` `interactive` in `plan`) closes on `/exit`.
- A background session (`bg`: started with `claude --bg`, listed in `claude agents`) only *detaches*
  the viewer on `/exit` and keeps running. The waiter then stops it with `claude stop`. "Between
  turns" is status `idle`, or `shell`: no turn is running but a background command still is. Moving
  stops the process and those commands with it; the result and the notice say so.
- Viewers are counted from `claude attach <id8>` processes on the session's machine, including a
  cmux tab in the host's `cmux ssh` workspace (it runs on the host) and a desktop window there, so
  every viewer has to be left. A viewer opened from inside the
  `claude agents` screen is not seen.

The waiter tells the user on WhatsApp (when /text is installed) that it is waiting
and why (viewers attached, or a turn running), and again when the session has moved or the waiter gave
up, and `out` says when the session is running on the host. Each notice is stamped with the moved
session's own name and return address at the machine it is on, so a swipe-reply reaches that session
(not whoever started the move). `MOVE_SESSION_QUIET=1` silences them. Its log is `~/.devdroid/move-session/<id>/<verb>-waiter.log`.

To move the session you are running in, start `out <your-id> --host <host> --after-exit 86400` (it
returns at once and leaves the waiter), then ask the user to `/exit`. To move another session the user
is still in, use the same command. A background session nobody is in can be moved at once with
`out --stop` (refused while a turn runs). Scheduled jobs created with CronCreate travel in a
reconstructed `session_cron_carry` record; creation times and deletions are preserved, so the session
does not need to recreate them. Its job folder
(`~/.claude/jobs/<id8>`) travels, so it resumes there as a background session with its saved options.

Before the user exits, tell them what will happen, since you will not be there to report it: a
cmux tab opens in the host's workspace attached to the session (without cmux here, a terminal on the
host's desktop, or `ssh -t <host> claude attach <id8>`; `claude agents` there lists it).

`out` copies the workspace, the sidecars (subagent transcripts, `session-env`, `tasks`,
`file-history`, and a background session's job folder) and the transcript with each record's `cwd` rewritten to the remote folder; message
text is left as written. It then reopens the session there with `claude --bg --resume <id>` and the
permission mode it last used, waits until it is open, prints the attach command (`started`) and
shows it (`window`, above). A repeat trip to the same host reuses the previous trip's folder.

A background session needs a trusted folder. When the source folder (the workspace, or the cwd) or a
folder above it is trusted on this machine, `out` marks the remote folder trusted in the remote
`~/.claude.json`, keeping the previous file in `~/.devdroid/move-session/<id>/` there, and reports it
as `trust`. Otherwise it moves the session but does not start it: `started` says how to trust the
folder there, after which `start <id>` opens it. Tell the user when trust was carried over.

Run `check` after a move when the user will not be attaching soon.

## Back

### When you are the moved session

After a move, run everything on the machine you now run on, including tools you used to run where
you came from. Do not reach back over ssh to run them on the old machine: a command run there carries
none of your identity. For example, a WhatsApp post made with `ssh <old machine> '... text.cjs send ...'`
reaches the chat with no sender and goes out as "devdroid —" instead of under your name. The /text script is installed on every
machine: `node ~/.devdroid/text/runtime/scripts/text.cjs send ...` here names you. Copy files you need
here rather than sending them from there. If a tool truly exists only on the old machine, say so to
the user instead of working around it.

If `~/.devdroid/move-session/<your session id>/home.json` exists on the machine you run on, you were
moved here. To go home when the user asks, run its `back` command (it ssh-es home and runs
`back <id> --stop --after-idle 86400` there, which returns at once), then ask the user to `/exit`,
exactly as when leaving for here, and end your turn. Home waits until you are between turns with no
one attached (see "Leaving is the same in both directions"), stops you here, brings the session home
as a background session there, shown in a cmux tab. Tell the user: every tab or window attached to
you (the cmux tab in this host's workspace, theirs over ssh, a desktop window) has to be exited or
closed; until then they get a WhatsApp notice
that the move is waiting, and another when it is done. Do not write your own script for this, and do
not start a background command that waits for the move: it keeps you from being between turns.

### From home

`back` refuses while the session is open on either machine. `--stop` closes it on the remote with
`claude stop`, only if it is idle. It keeps the local transcript as it was in `back-<time>/local-before.jsonl`, then:

1. Fetches the remote transcript and appends the lines added there to the local one. If the session
   was also continued here while away, it refuses and changes nothing. Ask the user, then:
   `--branch there|here` keeps both as two sessions from the point they split. The session's id
   continues the host's turns (`there`) or this machine's (`here`), and the other side becomes its own
   session, forked from that point with fork-session (`merged.forked` has its id and resume command).
   Nothing is removed from the transcript: with `there` the host's turns are added as a second branch
   from the shared point. This is usually what the user wants. `--keep-both` instead joins them into
   one line: the shared start, the block of turns that began earlier, then the later block re-linked
   onto its last message (`merged.earlier_first` says which came first). With the local copy
   still open (the session that is asking), use `--keep-both --after-exit 86400` and have the user
   `/exit`.
2. Pulls the workspace, carried folders and sidecars back, comparing contents rather than
   timestamps. A folder deleted on either side brings nothing (the result says which), and the
   conversation still comes home. Every local
   file this replaces is copied first into `~/.devdroid/move-session/<id>/back-<time>/replaced/`.
   Files deleted on the remote are not deleted here; list `workspace_changes` for the user.
3. Writes the transcript last and atomically (old bytes plus the new records), only if the session
   is still closed on both machines and the local file has not changed since step 1; otherwise it
   refuses after the file pull and says so. Rerunning `back` is safe.

It ends with the session running here in the background and shown in a cmux tab (`window`, above;
`--no-window` skips the tab).
The remote copies stay where they are. Sending the session out again later extends them.

Report per session: where it went, what travelled, what it lost, and the attach command.

## Codex threads

`$M --codex <verb> ...` (`--claude`, the default, says Claude explicitly) selects
scripts/codex_move.py and keeps the native Codex thread ID across machines.

```bash
$M --codex plan <thread-id>
$M --codex out <thread-id> --host <host> [--workspace DIR [--to-dir DIR] | --cwd DIR] [--carry LOCAL[:REMOTE]]... [--stop | --after-exit S] [--subagents wait|pause|stop] [--leaving [--accept-down NAME]...] [--no-start] [--no-window | --remote-window] [--prompt-file F]
$M --codex start|check <thread-id> [--prompt-file F]   # check waits for the native model turn
$M --codex back <thread-id> [--stop] [--branch there|here | --keep-both] [--subagents wait|pause|stop] [--after-exit S | --after-idle S] [--leaving [--accept-down NAME]...] [--no-start] [--no-window]
$M --codex routes <thread-id>
$M --codex worktrees <thread-id> [--bring]
$M --codex status                                       # `status` without --codex lists both kinds
```

- A rollout is only created or appended: backups first, checked prefixes and a journal for
  interrupted appends. Codex also stores native forks/reverts as immutable history references;
  the transmitted copy contains its inherited history. Native `thread/revert` creates a new
  revision and retains the old file, so `--branch there` can select the host's history under the
  original ID while a genuine native fork retains the local branch. `--branch here` forks the
  host's history instead. `--keep-both` preserves the local bytes and appends the host's turns
  in a single conversation; the existing local block comes first.
  Paginated selection uses native immutable `thread/revert`. For legacy history, which that API
  rejects, the adapter creates a new file containing the checked shared prefix and selects it
  with native `thread/resume(path=...)` under the same ID. Its original file stays intact. An
  interrupted prefix copy is completed by append only; destructive rollback is never called.
  Each child gets the same choice. The other branch gets independent child forks even when a
  child did not change locally. A branch result's `family_branch` maps old child IDs to fork IDs
  and their parents. A normal start resumes those native fork children once to establish and
  check their parent relationships; `--no-start` leaves that confirmation for `start`, retained
  through later trips. Retrying a return cannot change an already journaled branch choice.
- Paths in its structured fields (cwd, roots) are remapped; message text is left as written. Image
  assets it refers to travel too. Codex's own databases and indexes are never copied: the app-server
  on the other machine rebuilds them from the rollout when it resumes the thread by id.
- Codex's writer locks are held on both machines for the whole transfer, including its children.
  Exit attached clients first. Waiters observe a finished turn and no attached TUI. `--stop`
  refuses active parent work and waits for native idle unloading; Codex has no per-thread stop
  RPC, so a client that keeps a thread subscribed must be exited. A shared daemon is never stopped.
- Native children retain their IDs, history, names and working folders. Before transfer, finished
  children are closed through their parent's native agent tools and can be continued there with
  the native resume/message tools. `--subagents wait` refuses unfinished children on a direct move
  or waits in a waiter; `pause` asks them to finish/undo their current step and report a safe point;
  `stop` explicitly cuts them off. Child worktrees travel through git with their carried repository.
  A worktree used as the workspace travels as a standalone checkout; no `.git` file is copied.
  Codex's native `resume_agent` can inherit the parent's cwd. Continuation prompts include each
  carried worktree's actual path so the parent tells the original child to use that directory.
  Worktrees and children created on the host are discovered again before returning.
- Away starts and home starts with `--no-window` continue the thread in the managed app-server,
  watched by an observer on that machine until the turn completes (leaving at once would abort
  the turn). Attach to those with `codex --remote unix:// resume <id>` on that machine.
  A home start with a window (`back`, or `start` for an unloaded home thread) runs
  `codex --no-daemon resume <id>` in a dedicated TUI. The TUI owns the continuation turn;
  no competing headless turn is started. Closing its tab exits that client; reopen with `start`.
  If another dedicated client still holds the thread, `start` asks you to use its existing window
  or exit its clients before reopening; it does not attach that writer through the shared server.
  Starts need approval policy `never`; with another policy use `--no-start` and resume manually.
- Before sending it checks ssh, rsync, Codex 0.172.0 or newer, a login and model availability.
  A different ChatGPT account is allowed and reported as a warning: its access and usage limits
  apply. Ownership metadata is retained. Signing out still prevents a move.
- Plan uses the same command/service analysis as Claude: ssh work, outside writes, proposals,
  host services and subagent worktrees. `--leaving` must settle started services in either direction.
- The shared helpers carry WhatsApp routes and Codex-addressed notices, write the host's
  `home.json` return command, and open native Codex commands in cmux tabs in either direction.
  `--no-window` keeps the thread headless. Model, effort and the readable name are explicitly carried.
  The Codex return command uses a login shell on home so SSH can find Codex.
  Home windows use the latest returned model, effort, approval policy, sandbox and workspace roots.
  Their dedicated process uses local Codex configuration and invocation feature flags; no config
  file is imported or rewritten. `--no-daemon` bypasses the shared service's feature compatibility
  check, which otherwise says “This session requires <feature> to be enabled/disabled” when explicit
  invocation features differ (including `computer_use` in either direction). See Codex's native
  [launch policy](https://github.com/openai/codex/blob/rust-v0.172.0/codex-rs/tui/src/daemon_startup.rs).
  The shared daemon is never restarted or reconfigured. The user sees the resumed conversation and
  continuation in the home cmux tab, or Terminal without cmux, without that compatibility prompt.
  `started.status=launchRequested` means the window launch was requested, not that a model turn
  was acknowledged; `window` reports the window helper's result. `started.attach` reopens without
  resending the continuation prompt. A window failure leaves the returned history and this command
  available; `start` can reopen it. Dedicated TUIs are separate from `/ask`'s managed app-server:
  close the TUI before resuming the same thread through `/ask` or returning it to another machine.
- Chat rules (including named targets) move in both directions when `/text` is installed;
  otherwise the result includes a skip note. `/ask` reads the published location at
  `~/.devdroid/sessions/<id>/location.json`, so an old Codex reply follows the session
  even when its stored target names the previous host. Move-session publishes on both
  machines on departure and return. The reader also accepts old move records without
  importing move-session. Only `/ask` is required on calling machines. `routes`
  repairs chat rules and home notes.
- Dynamic client tools, attached threads, pending goals and queued input are refused when their
  native runtime cannot be reconstructed from the rollout. Auth/config, shell environment snapshots
  and global databases are not copied.

## Not covered

A remote transcript whose earlier lines were rewritten rather than
appended to is refused like a divergence (`--branch` and `--keep-both` treat the rewrite as remote
turns); both copies are kept in the trip folder for inspection. Weaving the turns of both machines
into one conversation: they were made without each other, so `--branch` keeps them as two. Sessions
from other tools.
