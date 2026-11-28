---
name: grabcad
description: Search and browse GrabCAD Community CAD models through sign-in's GrabCAD login, inspect a model's folders and formats, and download exact files with source provenance. Use for /grabcad, GrabCAD library links, or finding community CAD such as relays, motors and mechanisms.
---

Use the installed sign-in runtime (`~/.devdroid/browser/runtime/scripts/sign-in.mjs` below).
The login is `grabcad`. Stop for signed-out sessions or challenges; the person signs in by hand.

```sh
node ~/.devdroid/browser/runtime/scripts/sign-in.mjs run grabcad -- grabcad whoami
node ~/.devdroid/browser/runtime/scripts/sign-in.mjs run grabcad -- grabcad search "songle relay" --limit 8
node ~/.devdroid/browser/runtime/scripts/sign-in.mjs run grabcad -- grabcad files spdt-srd-05vdc-sl-c-1
node ~/.devdroid/browser/runtime/scripts/sign-in.mjs run grabcad -- grabcad files spdt-srd-05vdc-sl-c-1 --folder SPDT-SRD-05VDC-SL-C
node ~/.devdroid/browser/runtime/scripts/sign-in.mjs run grabcad -- grabcad files spdt-srd-05vdc-sl-c-1 --folder SPDT-SRD-05VDC-SL-C --file SPDT-SRD-05VDC-SL-C.step
node ~/.devdroid/browser/runtime/scripts/sign-in.mjs download grabcad --adapter grabcad --to /chosen/folder/SPDT-SRD-05VDC-SL-C.step
```

`--folder '["Parent","Child"]'` descends multiple exact folder names in order.
Use only observed model links, folders and exact filenames. Folder traversal and download preparation
use the rendered UI and the login's standing `fill` grant for `grabcad.com/library/`. If missing,
ask through sign-in's grant command with a concrete explanation. Search and whoami need no grant.
Read [the site map](references/site-map.md) for the page layout.

Inspect thumbnails and a model's preview visually before choosing a mechanical part. The file listing
reports preview image URLs; use the browser's ordinary read and screenshot controls to inspect them.
Don't infer geometry quality from a title or a render. Ask for a destination only if the user hasn't
already specified one. Download saves a new file and `.source.json`, preserving existing outputs.
The adapter checks empty/HTML responses, STEP framing, byte count and SHA-256. Community uploads
are contributor models; don't describe them as manufacturer-certified.

Import into CAD only when requested, verify solids and geometry, and retain the original and sidecar.
Publishing, likes, comments and messages need separate user intent.

This draft is for review. It does not replace the reference skill in `~/.claude/skills/grabcad`.
