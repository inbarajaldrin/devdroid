# Codex turn notices

`--no-wait` returns when Codex accepts the input. When called from a Claude
session or Codex thread, it leaves a detached watcher for that turn and sends
the recorded caller one of these messages through `/ask`:

```text
[codex <name>] finished

<final reply>
```

```text
[codex <name>] failed: <reason>
```

The reply is limited to about 4,000 characters in the notice. Longer replies
include `[… full reply: <path>]`, pointing to the full text on the machine
running the worker. Failures include model errors, quota, auth and interruption.
The chosen `--name` also signs messages that the worker sends through `/ask`.

If Codex reports repeated model connection or stream-disconnect retries for
two minutes, the watcher sends this once and continues watching:

```text
[codex <name>] can't reach the model (retrying since HH:MM)
```

`HH:MM` is the first retry's local time on the worker's machine. Model output
resets the retry interval. Ordinary silence does not trigger a notice, and a
later completion or failure still arrives. The watcher never interrupts a turn
or restarts the daemon. If its app-server socket disconnects, it reconnects
without repairing the daemon and recovers that same turn from history.

Follow-up input into a watched turn shares its watcher and recorded caller.
`--no-notify` suppresses notices for that dispatch; it does not cancel a watcher
left by an earlier dispatch. Scripts with no caller get no notices. `--output`
still saves the final reply, including with `--no-notify` or no caller.

To attach a waiting command to an existing Codex turn:

```bash
python3 "$ASK" --await --session <thread> --output /tmp/answer.txt
```

This prints the final reply and optionally records it, like a waiting send.
It also accepts `--codex`, `--exact`, `--metadata`, and `--timeout`; without a
timeout it waits until the turn ends. If the turn finishes during attachment,
its final reply is read from history. With an idle thread it reads the latest
turn. It sends no input and does not cancel a detached watcher.

State, full replies, and watcher logs live in `~/.devdroid/ask/turns/`, one
directory per thread and turn. A notice delivery failure is recorded in
`watch.log`; it does not cancel watching for the terminal result. Calls through
`--host` carry the caller's harness and address back to its machine; automatic
notices require `localHost` in the caller's machine registry. With `--host`,
`--output` follows the existing remote-output contract: the receipt records
`remoteOutput` on the worker's machine.
