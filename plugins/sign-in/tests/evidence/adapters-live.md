Live qualification completed 2026-11-28 UTC on the owner's Mac, using OpenCLI 2.0.3 and extension
1.0.27. The controller started and held the login browsers. After the Keychain gate was discovered,
all commands reused those running browsers. Cookie-store protection from dev's `1dcded5` and the
site-module composition from `9e7c3ab` are merged into this branch. No reference skill was edited.

Commands below run from the repository root. Raw nonsecret receipts and both CAD downloads are in
`.scratchpad/signin-adapters/`. The [comparison receipt](grabcad-comparison.json) records actual
byte and metadata equality. [Reference hashes](grabcad-reference.json) identify the unchanged inputs.

```sh
node plugins/sign-in/scripts/sign-in.mjs run grabcad -- grabcad search 'SPDT-SRD-05VDC-SL-C' --limit 8
node plugins/sign-in/scripts/sign-in.mjs run grabcad -- grabcad files spdt-srd-05vdc-sl-c-1
node plugins/sign-in/scripts/sign-in.mjs run grabcad -- grabcad files spdt-srd-05vdc-sl-c-1 --folder SPDT-SRD-05VDC-SL-C
node plugins/sign-in/scripts/sign-in.mjs run grabcad -- grabcad files spdt-srd-05vdc-sl-c-1 --folder SPDT-SRD-05VDC-SL-C --file SPDT-SRD-05VDC-SL-C.step
node plugins/sign-in/scripts/sign-in.mjs download grabcad --adapter grabcad --to "$PWD/.scratchpad/signin-adapters/new/SPDT-SRD-05VDC-SL-C.step"

uv run --python 3.11 ~/.claude/skills/grabcad/scripts/grabcad_cli.py search 'SPDT-SRD-05VDC-SL-C' --limit 8
uv run --python 3.11 ~/.claude/skills/grabcad/scripts/grabcad_cli.py files spdt-srd-05vdc-sl-c-1 --folder SPDT-SRD-05VDC-SL-C
uv run --python 3.11 ~/.claude/skills/grabcad/scripts/grabcad_cli.py get spdt-srd-05vdc-sl-c-1 --folder SPDT-SRD-05VDC-SL-C --file SPDT-SRD-05VDC-SL-C.step --out "$PWD/.scratchpad/signin-adapters/old"
```

Search returned the same single model by Aleksander Ugnenko. Both paths opened its folder at
`details?folder_id=10034413`, with matching breadcrumbs and STEP, WRL and FCStd rows. The native
download used the prepared adapter tab after transfer to a browser lease. Both STEP files are
40,384 bytes with SHA-256 `110ff167949b1a5aa4bc3b22ef978f4ddd6142c8ada06fff2b283c67400ff08f`.
Source URL, contributor, title, filename, community provenance, size and hash match; capture times
are distinct. The new CAD file has mode `600`. Calling the real exclusive placement function
against that destination returned `OUTPUT_EXISTS` and preserved its hash.

```sh
node plugins/sign-in/scripts/sign-in.mjs run youtube-premium -- youtube whoami
node plugins/sign-in/scripts/sign-in.mjs run youtube-premium -- youtube video 'https://www.youtube.com/watch?v=jNQXAC9IVRw'
node plugins/sign-in/scripts/sign-in.mjs drive yc -- browser --session adapter-proof open https://apply.ycombinator.com/
node plugins/sign-in/scripts/sign-in.mjs drive yc -- browser --session adapter-proof get title
```

The built-in YouTube whoami returned `logged_in: true`; video returned “Me at the zoo”, channel
“jawed”, video ID `jNQXAC9IVRw`, and playability `OK`. YouTube search was separately tried and
refused because that built-in command asks for raw cookies; the cookie boundary remains in force.
YC returned “Apply to Y Combinator”. Effective OpenCLI discovery found zero commands with domain
`apply.ycombinator.com`, confirming that this exercised the adapter-free drive path. These use
the login's existing generic identity proof, which does not claim personal identity verification.

YouTube and YC retained PIDs 76540 and 79096 across setup and the live commands. No command
reported `SIGN_INS_PROTECTED`. Final setup verifies installed source checksums, adapter hashes,
OpenCLI compatibility and the merged cookie protection.

`node --test tests/*.test.mjs` passed 321 tests with zero failures or skips. The isolated tests cover effective user/plugin precedence, missing adapters, wrong origin/profile,
declared-read clicks and request writes, main-frame escapes, cookie/raw-CDP restrictions, user
adapter controls without an approval gate, nested exact selections, malformed content, native
download frame/GUID correlation, exclusive output, and browser-wide setting serialization.
