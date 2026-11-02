# Upstream Notices

devdroid incorporates ideas from the following open-source projects. Each is listed with its source, license, and scope of use in this repository.

## Codex (OpenAI Claude Code plugin)

**Source:** https://github.com/openai/codex-plugin-cc
**Copyright:** Copyright OpenAI
**License:** Apache-2.0
**Scope:** Conceptual influence — no code directly copied. The codex plugin's
overall shape (thin slash commands fronting a JS/Node companion that wraps the
external Codex CLI) shaped the design of devdroid's CLI-wrapping skills. Listed
here as acknowledged prior art for the "wrap an external CLI as a Claude Code
skill" pattern that both skills below adapt.
**Used in:**
- `plugins/ai-bridges/skills/ask-gpt/` — multi-mode gateway to the Codex CLI for image analysis, text Q&A, code reviews, and background jobs.
- `plugins/ai-bridges/skills/ask-cursor/` — multi-mode gateway to the Cursor CLI (`cursor-agent`), adapted for cursor's different argument model and stream-json output format.

---

## mattpocock/skills

**Source:** https://github.com/mattpocock/skills (`skills/productivity/handoff`)
**Copyright:** Copyright (c) 2026 Matt Pocock
**License:** MIT
**Scope:** Adapted. devdroid's `handoff` started from the upstream skill's text (write a handoff a fresh agent can
continue from; suggested skills; reference artifacts instead of copying them; redact secrets; tailor to arguments)
and changes where it is saved and what it must capture.
**Used in:**
- `plugins/session-tools/skills/handoff/`
- `plugins/meta-builders/skills/building-rules/`: ideas only, reworded, from `skills/engineering/codebase-design` (deep modules: the interface is everything a caller must know, depth, seams, and the interface as the test surface). No text copied.
- `plugins/session-tools/skills/continue-from-handoff/` (devdroid's own companion that reads handoffs back)

---

## Dimillian/Skills

**Source:** https://github.com/Dimillian/Skills (`macos-spm-app-packaging/assets/templates`)
**Copyright:** Copyright (c) 2026 Thomas Ricouard
**License:** MIT
**Scope:** Copied. Four scripts for packaging, running, signing and notarizing a Mac app built with SwiftPM, each
carrying a reference header; the MIT license text sits beside them in `scripts/LICENSE`. `setup_dev_signing.sh` is
modified to write a PKCS#12 file macOS can import under OpenSSL 3.
**Used in:**
- `plugins/docs/skills/apple-docs/scripts/`

---

## How to add a new upstream

When a plugin imports, copies, or adapts code from an upstream project:

1. Preserve the upstream copyright header in the derived file.
2. Add an entry to this file with source, license, and scope.
3. Verify the upstream's license is compatible with Apache-2.0. MIT, BSD, Apache-2.0, and similar permissive licenses are compatible. GPL/AGPL are NOT compatible and must be either refused or flagged in a separate "Copyleft dependencies" section.
4. For *conceptual* influence (no code copied), list the project here without a copyright header — it's acknowledged prior art for the domain, not a derivative-work relationship.

---

## ponytail

**Source:** https://github.com/DietrichGebert/ponytail
**Copyright:** Copyright (c) 2026 DietrichGebert
**License:** MIT
**Scope:** Ideas only, reworded. Its ladder for the smallest complete diff (whether it needs to exist, what already does it, then the smallest change) shaped one paragraph. No text or code copied.
**Used in:**
- `plugins/meta-builders/skills/building-rules/`
