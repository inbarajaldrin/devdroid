# Disposable test homes

Node test files load `home.cjs` before application imports. Pytest suites load
`isolated_home` from their collection-time `conftest.py`; capture-window's unittest
modules load it through `tests/environment.py`. Plain suite commands need no
isolation environment variables.

Each test process gets a temporary HOME, CODEX_HOME, CLAUDE_CONFIG_DIR, XDG roots
and plugin state directories. Node and Python children inherit their fixture
homes and filesystem guards through NODE_OPTIONS and PYTHONPATH. Access to the
real home outside the worktree is refused, including paths reached through symlinks.
Default PATH fixtures refuse agent, service, GitHub, package-manager and desktop
commands; individual tests supply their own fakes ahead of these. The `node`
fixture forwards to the test runner with the inherited isolation preload.
External socket connections are refused; loopback sockets remain available to
fixture HTTP servers. Browser suites skip an unavailable dependency rather than
fetching it through a real package manager.
A caught refusal still fails the process. The explicit TEXT_BAILEYS_PACKAGE and
its sibling dependencies are read-only inputs; Python's installed library code
can also be read. Application code never imports this test support.

The text suite checks the Node entry points and exercises both child-process
guards without opening a real file. Keep the bootstrap first when adding tests.

For a complete read-only tree proof, run this before and after the suites:

```sh
python3 test-support/snapshot.py ~/.devdroid .scratchpad/before.json
# Run the normal test commands.
python3 test-support/snapshot.py ~/.devdroid .scratchpad/after.json .scratchpad/before.json
```

Manifests list every path, mode, size, nanosecond mtime and regular-file SHA-256.
Symlinks are recorded without following them. A difference fails the checker and
prints only metadata and hashes. File contents are never printed. Keep these
machine-specific proof artifacts in `.scratchpad`, outside commits.

For repeated per-suite checks, `--reuse` reuses a previously computed digest only
when device, inode, ctime, mtime, mode and size all match. Every entry is still
visited. Content writes change ctime even if a test restores the mtime, so those
files are rehashed and the proof fails. The first snapshot always hashes all
regular files.
