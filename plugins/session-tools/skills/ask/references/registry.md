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
Registry and location files must be regular files owned by the
current user with no group or other access (normally mode `0600`). Readers check
the opened file's ownership and mode, reject symbolic links, and refuse unsafe
files with `OWNER_ONLY`; a failed ownership or write-permission check never triggers repair.
For legacy routing and inventory-source files, an owned regular file with no group
or world write access is safely migrated once to owner-only mode through its open
file descriptor. This accepts the old move writer's `0644` files inside `0700`
directories without changing their contents. A wrong owner, symlink or group/world
write permission refuses before any repair. New location and registry files still
require owner-only permissions immediately.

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

This fallback runs per lookup and imports no move-session code. It preserves file
contents and normalizes verified legacy permissions once. Existing moves resolve
when their hosts are enrolled. A published location takes precedence over legacy records.

## Machines

`/ask` and move-session use the full inventory in `~/.devdroid/machines.json`;
`/text` setup contributes its explicitly chosen hosts:

```json
{"version":1,"hosts":["origin","worker"],"localHost":"origin","legacyImported":true}
```

`hosts` is the sorted union of SSH aliases; an alias matches
`[A-Za-z0-9][A-Za-z0-9._-]*`. Optional `localHost` names this machine so `/ask` can
exclude it from remote discovery. `/text` setup records its configured host there.
Move-session adds its destination whenever it saves its own move. `/text` setup
adds its chosen hosts without expanding its engine configuration from the inventory.

During the first setup or explicit move, either language writer merges existing neutral hosts, every valid
`machines` entry and `host`/`homeHost` from the main and secondary `/text` configs,
and destination hosts from all move-session records. Missing or malformed legacy
files do not discard other sources. Unsafe file ownership or write permissions refuse
the migration. Legacy file contents stay unchanged; verified permissions may be
tightened as described above. `legacyImported` records that the merge
is complete. Only setup and explicit moves write inventory; discovery and location
resolution read it without mutation, even when it is absent or not yet migrated.

`/text`'s config `machines` is a separate list for rule replication only. WhatsApp
discovery, setup's name binding, `/list` and `@name` resolution use this host, its
`linkedVia` home and its `proxyReceivers`. The home owns the WhatsApp intake: it
delivers to its own agents locally and forwards input only to its proxy receivers.
A receiver accepts signed inbound input only from its `linkedVia` home; listing
the home's agents does not grant reverse inbound authority. Replication-only and
registry-only hosts are omitted from callable discovery; an unmatched tag gets
the existing unknown-agent note. Adding a host through a move grants neither
WhatsApp callability nor replication membership.

Both adapters hold the exclusive `~/.devdroid/machines.lock` directory across
read/merge/atomic replace, preserving additions from concurrent writers. They
wait up to five seconds for a writer, then refuse. After a crashed writer, inspect
that no writer remains before removing the abandoned empty lock directory. Invalid
neutral files refuse and are never overwritten. Unknown fields are preserved.
