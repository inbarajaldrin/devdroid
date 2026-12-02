# Session and machine registries

These file contracts are independent of installed skills. `/ask` owns the Python
readers in `scripts/session_registry.py`; transfer tools publish locations and use
`scripts/session_reopen.py` for Claude reopen state (cron carry and session markers).
`/ask` needs neither move-session nor `/text` installed. Move-session depends on `/ask`.

## Location

`~/.devdroid/sessions/<full-session-id>/location.json` contains:

```json
{"host":"worker","kind":"codex","state":"ready","updatedAt":1796000000000}
```

`host` is an SSH alias, or `""` when the session belongs on the machine holding the
file. `kind` is `claude` or `codex`. `updatedAt` is Unix time in milliseconds.
`state` is `ready` or `moving`; absent means `ready`. A `moving` location refuses
delivery and reopening until the transfer is repaired. It must not redirect to a
stale local copy. Writers replace files atomically; readers reject invalid data.

Every redirect, including a legacy redirect, must name a host already enrolled in
the independently trusted `machines.json`. An unknown host raises
`UNTRUSTED_SESSION_HOST`; the transport records non-delivery and `/text` holds the
message for repair and explicit resend. Reading a location never enrolls its host
or migrates inventory. Missing inventory therefore grants no remote destinations.
Registry, location and legacy routing files must be regular files owned by the
current user with no group or other access (normally mode `0600`). Readers check
the opened file's ownership and mode, reject symbolic links, and refuse unsafe
files with `OWNER_ONLY`; they never silently repair their permissions.

Move-session publishes on the origin whenever it saves a move, and on the visited
machine when it writes the home note or marks a return. On departure the origin
points to the visitor and the visitor records `""`; on return the origin records
`""` and the visitor points to the origin. The visited machine needs only Python,
not an installed registry helper: move-session sends the registry implementation
on stdin, enrolling the origin alias through the same writer before publishing
the remote location. Codex routing overrides an old reply's host.
IDs can be addressed by an unambiguous hexadecimal prefix of at least eight
characters; Claude and Codex remain distinct.

For compatibility, **only when no published location exists**, the `/ask` reader
understands `~/.devdroid/move-session/<id>/record.json` and `home.json`:

- An `away` record points to `host`. For Claude, a returned home note takes
  precedence over an older `home` record; otherwise `home` means local. For Codex,
  a completed home record takes precedence over its visitor note.
- A returned home note points to `home_host`, or the host in `home` (`user@host`).
- `kind` (or historical `provider`) distinguishes Codex; absent means Claude.
- An unfinished transfer refuses delivery.

This documented, read-only fallback runs per lookup and imports no move-session
code. Existing moves resolve when their hosts are enrolled and their routing files
have owner-only permissions. A published location takes precedence over legacy records.

## Machines

All three tools read `~/.devdroid/machines.json`:

```json
{"version":1,"hosts":["origin","worker"],"localHost":"origin","legacyImported":true}
```

`hosts` is the sorted union of SSH aliases; an alias matches
`[A-Za-z0-9][A-Za-z0-9._-]*`. Optional `localHost` names this machine so `/ask` can
exclude it from remote discovery. `/text` setup records its configured host there.
Move-session adds its destination whenever it saves its own move. `/text` setup
adds its chosen hosts; its daemon and CLI only read the neutral list on startup.
Running daemons take up machine-list changes on restart.

During the first setup or explicit move, either language writer merges existing neutral hosts, every valid
`machines` entry and `host`/`homeHost` from the main and secondary `/text` configs,
and destination hosts from all move-session records. Missing or malformed legacy
files do not discard other sources. Unsafe file ownership or permissions refuse
the migration. Legacy files stay unchanged. `legacyImported` records that the merge
is complete. Only setup and explicit moves write inventory; discovery and location
resolution read it without mutation, even when it is absent or not yet migrated.

`/text`'s config `machines` is a separate, explicitly configured list of engine
replication peers. The shared registry supplies agent discovery via the runtime
`agentMachines` field; it never replaces `config.machines` or grants relay or rule
replication membership. A host added by a move can appear in discovery without
receiving any `/text` rule updates.

Both adapters hold the exclusive `~/.devdroid/machines.lock` directory across
read/merge/atomic replace, preserving additions from concurrent writers. They
wait up to five seconds for a writer, then refuse. After a crashed writer, inspect
that no writer remains before removing the abandoned empty lock directory. Invalid
neutral files refuse and are never overwritten. Unknown fields are preserved.
