# A person's site skill

After successful work in three distinct task sessions on a login's site, `run` or
`drive` can return `siteSkillOffer` beside its untrusted page payload. Put its short
question to the person. A sign-in, navigation alone, failed command, or repeated
commands in one task do not qualify. The offer does not authorize creation.

`run` uses the calling Claude session or Codex thread as its task identity. Outside
an agent session, use `run LOGIN --session TASK -- SITE COMMAND ARGS`; keep TASK
the same throughout one task. `drive` uses the calling agent session, or its
browser `--session TASK` when there is none. Working in the human's `signin` tab
does not count. No task text, page content or credentials enter the task history.

Use `site-skill LOGIN [--site SITE] [--harness claude|codex]` to ask in an existing sign-in approval window.
It saves yes or no as `site-skill.SITE`. A no suppresses offers across logins for
that site. An unanswered window saves nothing. `ruling site-skill.SITE --value yes`
or `--remove` lets the person change their choice in the usual approval window;
then run `site-skill LOGIN` to continue. Never set a ruling for the person or
interpret a successful sign-in as permission to make a skill.

On yes, the command reads OpenCLI's effective registry (built-ins, user overrides,
then plugin overrides) and creates `SKILL.md` plus
`references/commands.md` from [the generic template](site-skill-template.md). It
includes only browser commands for the login's exact origin, with their current
argument names and access labels. It preserves any existing skill or draft folder.
The destination is the calling harness’s personal skills directory: `~/.codex/skills/SITE/`
for Codex, `~/.claude/skills/SITE/` for Claude. Outside an agent session it defaults
to Claude; use `--harness` to choose explicitly.

A skill already in the intended harness’s personal skills directory or `.agents/skills`
also suppresses the offer. Run this command on the login's holder.

If the result says `adapterRequired`, the yes is saved but no skill is written yet.
Build the adapter from the recurring work already observed, in the person's
`~/.opencli/clis/SITE/`, using OpenCLI's format. Inspect the installed pinned
OpenCLI registry and nearby user adapters for the exact registration API. Register
browser commands with the site's domain, descriptive names, arguments, an explicit
`read` or `write` access, and the source module path. Keep browser/page code here;
the skill contains only instructions and references. Keep selectors and route
knowledge out of sign-in itself. Do not copy credentials or private task output.

Verify the adapter's recurring commands through `sign-in run LOGIN -- SITE COMMAND`
using observed inputs and the person's existing permissions. User-written adapters
run under drive's origin, identity and grant rules with no separate approval gate.
Once verified, run `site-skill LOGIN` again: the saved yes completes the thin skill
from the effective commands without asking a second time. Read the generated skill
and references; add only useful task knowledge already established, such as how to
choose inputs or recognize the desired result. The person's yes covers making
these files; it does not grant new site actions.

Use `sign-in download` for files offered by a page. A command returning a prepared
`download` selection can use `download LOGIN --adapter SITE --to PATH`; otherwise
use `download LOGIN --session TASK --click TARGET --to PATH`. Keep destinations
and exact file choices grounded in the person's task and the observed UI.

Sign-in ships no site adapter and no site skill. The adapter and skill belong to
the person; never put them into the sign-in plugin or silently edit another skill.
