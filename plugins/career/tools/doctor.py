"""Read-only local readiness report. Never starts a browser, service or sign-in."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from integrations import script
from runtime import CODE, HOME, SETUP_CHOICES, PERSON_BY, Refused, read_json


def inspect(root=HOME):
    root = Path(root)
    settings = read_json(root / "settings.json", {})
    rows = []
    def check(name, ok, detail):
        rows.append({"check": name, "ok": bool(ok), "detail": detail})
    check("python version", sys.version_info >= (3, 11), "Python 3.11 or newer is required.")
    try:
        version = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=5).stdout.strip()
        node_ok = int(version.lstrip("v").split(".")[0]) >= 22
    except (OSError, ValueError, subprocess.TimeoutExpired):
        node_ok = False
    check("node version", node_ok, "Node 22 or newer is required.")
    check("workspace", root.is_dir(), str(root))
    for name in ("yaml", "qrcode", "PIL"):
        check("python:" + name, importlib.util.find_spec(name) is not None, "Install requirements.txt in the workspace venv.")
    for name in ("node", settings.get("agent", "codex")):
        check("command:" + name, shutil.which(name), "Must be available in the service PATH.")
    check("scanner dependencies", (root / "tools/node_modules/js-yaml").is_dir(), "Run npm ci --prefix tools.")
    for env, relative, fallback in (
        ("SIGN_IN_SCRIPT", "scripts/sign-in.mjs", ".devdroid/browser/runtime/scripts/sign-in.mjs"),
        ("TEXT_SCRIPT", "scripts/text.cjs", ".devdroid/text/runtime/scripts/text.cjs"),
        ("ASK_SCRIPT", "skills/ask/scripts/ask.py", ".claude/skills/ask/scripts/ask.py"),
    ):
        try:
            path = script(env, relative, fallback)
            check(env, True, path)
        except Refused as error:
            check(env, False, str(error))
    for name in ("profile", "targets"):
        questions = [read_json(path) for path in (root / "data/questions").glob("*.json")]
        confirmed = any((q.get("applies_to") or {}).get("setup_object") == name and q.get("applied") and
                        q.get("status") == "answered" and q.get("answered_by") in PERSON_BY for q in questions)
        check("confirmed:" + name, confirmed, "Correct the proposed object in the Questions tab.")
    choices = tuple(key for key, *_ in SETUP_CHOICES)
    for name in choices:
        chosen = any((q.get("applies_to") or {}).get("setting") == name and q.get("applied") and q.get("status") == "answered" and q.get("answered_by") in PERSON_BY for q in questions)
        check("choice:" + name, chosen and settings.get(name) is not None, "Choose in Questions.")
    check("resume material", Path(settings.get("resume", "")).is_file(), "UTF-8 material supplied by the person.")
    check("resume PDF", settings.get("resume_mode") == "tailored per application" or Path(settings.get("resume_pdf", "")).is_file(), "Set resume_pdf; tailored mode requires each application PDF.")
    apple = os.environ.get("APPLE_DOCS_SKILL", str(Path.home() / ".claude/skills/apple-docs/SKILL.md"))
    check("apple-docs", Path(apple).is_file(), "Install apple-docs through the docs plugin; set APPLE_DOCS_SKILL if needed.")
    check("coordinator", (settings.get("coordinator") or {}).get("session"), "Register a Claude or Codex coordinator for chat and app events.")
    compatible = False
    try:
        entry = script("SIGN_IN_SCRIPT", "scripts/sign-in.mjs", ".devdroid/browser/runtime/scripts/sign-in.mjs")
        result = subprocess.run(["node", str(CODE / "scripts/browser-runtime.mjs"), entry, "--local-only"], capture_output=True, text=True, timeout=5)
        proof = json.loads(result.stdout)
        compatible = result.returncode == 0 and proof.get("ok") is True and proof.get("data", {}).get("version") == "2.0.2"
    except (Refused, OSError, ValueError, subprocess.TimeoutExpired):
        pass
    check("stock OpenCLI", compatible, "Requires the exact executable pinned by sign-in; doctor checks its version without contacting the daemon.")
    check("browser form writes", settings.get("live_browser_writes") == "Disabled" or
          (settings.get("live_browser_writes") == "Enabled" and compatible),
          "Career owns writes. Disabled is a valid safe mode; Enabled still requires a separate approval for each application.")
    rows.append({"check": "iPhone build host", "ok": sys.platform == "darwin", "optional": True, "detail": "The iPhone app requires a Mac, Xcode and the person's Apple team. Linux uses the website."})
    return {"ok": all(row["ok"] for row in rows if not row.get("optional")), "checks": rows, "live_verified": False}


if __name__ == "__main__":
    result = inspect()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
