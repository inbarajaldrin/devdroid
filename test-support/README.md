# Disposable test homes

Node test files load `home.cjs` before application imports. Every Python test
module imports its local `environment.py` first (after any `__future__` directives).
Use this entrance so both package-based runners and direct file execution work:

```python
if __package__:
    from . import environment
else:
    import environment
```

That bootstrap loads `isolated_home` before test or application code, including
under pytest, unittest and direct execution. Plain suite commands need no
isolation environment variables. Keep `environment.py` beside new test modules;
its `test-support` path must point to this checkout.

Each test process gets a temporary HOME, CODEX_HOME, CLAUDE_CONFIG_DIR, XDG roots
and plugin state directories. The bootstrap resolves the temporary home before
publishing it, so HOME and resolved paths agree even where the temporary directory
has a symlink alias. Repeated suite imports reuse that process's existing home.
Node and Python children inherit their fixture homes and filesystem guards through
NODE_OPTIONS and PYTHONPATH. Access to the
real home outside the worktree is refused, including paths reached through symlinks.
A caught refusal still fails the process. The explicit TEXT_BAILEYS_PACKAGE and
its sibling dependencies are read-only inputs; Python's installed library code
can also be read. Application code never imports this test support.

The text suite checks the Node and Python entry points and exercises both
child-process guards without opening a real file. Keep the bootstrap first when
adding tests.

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
