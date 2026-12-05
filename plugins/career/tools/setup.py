"""Prepare an owned workspace and inactive service templates. Never activates services."""
import argparse
import json
import os
import plistlib
import shlex
import sys
from pathlib import Path

from runtime import CODE, WORKSPACE_CONFIG, assert_writable, harness_root, write_json, write_text


def prepare(root, platform=sys.platform, *, service_home=None, preserve=False):
    root = Path(root).expanduser().resolve()
    assert_writable(root)
    if root == CODE or CODE in root.parents or root in CODE.parents:
        raise ValueError("Choose your own workspace outside the installed plugin.")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ("resume", "answers", "roles", "mods/web", "mods/phone"):
        (root / name).mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ("postings", "questions", "applications"):
        (root / "data" / name).mkdir(parents=True, exist_ok=True, mode=0o700)
    (root / ".private").mkdir(exist_ok=True, mode=0o700)
    write_json(root / ".private/layout.json", {"version": 1, "storage": "career", "code": "installed-plugin"})
    if not (root / "settings.json").exists():
        write_json(root / 'settings.json',json.loads((CODE / 'skills/jobs/examples/settings.json').read_text()))
    from models import roles
    from runtime import read_json
    current = read_json(root / 'settings.json',{})
    if not preserve and 'agent' in current:
        write_json(root / 'settings.json',roles(current))
    if not (root / "companies.yml").exists():
        write_text(root / "companies.yml", "companies: []\ntitle_filter: {}\nlocation_filter: {}\n")
    from upgrade_companies import upgrade
    if not preserve:
        upgrade(root / "companies.yml")
    if not (root / "data/pipeline.md").exists():
        write_text(root / "data/pipeline.md", "# Pipeline\n\n## Pending\n\n## Processed\n")
    if not (root / ".gitignore").exists():
        write_text(root / ".gitignore", ".private/\nsettings.json\nprofile.yml\nresume*\ndata/\nrecipes/\n.setup/\n.application/\n.schedule/\n.events/\n.answers/\n.notifications/\n.venv/\nnode_modules/\n")
    service_home = Path(service_home).resolve() if service_home is not None else root
    services = root / ".private/services"
    services.mkdir(parents=True, exist_ok=True)
    python = os.environ.get("CAREER_PYTHON", sys.executable)
    env = {"CAREER_HOME": str(service_home), "CAREER_PYTHON": python, "HOME": str(Path.home()),
           "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}
    for name in ("SIGN_IN_SCRIPT", "TEXT_SCRIPT", "ASK_SCRIPT", "APPLE_DOCS_SKILL", "CAREER_APP_LINK", "CAREER_FUNNEL_BASE"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    if platform == "darwin":
        for name, command, interval in (
            ("server", [python, str(CODE / "tools/serve.py"), "--bind", "127.0.0.1", "--link-bind", "off"], None),
            ("scan", [python, str(CODE / "tools/schedule.py")], 3600),
            ("phone-deploy", [python, str(CODE / "tools/phone_deploy.py")], 180),
        ):
            content = {"Label": "dev.career." + name, "ProgramArguments": command,
                       "WorkingDirectory": str(service_home), "EnvironmentVariables": env, "RunAtLoad": True,
                       "StandardErrorPath": str(service_home / ".private" / (name + ".log")),
                       "StandardOutPath": str(service_home / ".private" / (name + ".log"))}
            if interval:
                if name == "scan":
                    content["StartCalendarInterval"] = {"Minute": 0}
                else:
                    content["StartInterval"] = interval
            else:
                content["KeepAlive"] = True
            target = services / ("dev.career." + name + ".plist")
            if not target.exists():
                with target.open("xb") as stream:
                    plistlib.dump(content, stream)
    elif platform.startswith("linux"):
        def unit_arg(value):
            if any(char in value for char in '\n\r\0'):
                raise ValueError("Service paths must be single-line strings.")
            return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'
        env_lines = "\n".join("Environment=" + unit_arg(k + "=" + v) for k, v in env.items())
        for name, argv, kind in (
            ("server", [python, str(CODE / "tools/serve.py"), "--bind", "127.0.0.1", "--link-bind", "off"], "simple"),
            ("scan", [python, str(CODE / "tools/schedule.py")], "oneshot"),
        ):
            target = services / ("career-" + name + ".service")
            if target.exists():
                continue
            write_text(target,
                f"[Unit]\nDescription=Career {name}\n[Service]\nType={kind}\n{env_lines}\n"
                f"WorkingDirectory={unit_arg(str(service_home))}\nExecStart={' '.join(map(unit_arg, argv))}\n"
                + ("Restart=on-failure\n[Install]\nWantedBy=default.target\n" if kind == "simple" else ""))
        if not (services / "career-scan.timer").exists():
            write_text(services / "career-scan.timer", "[Unit]\nDescription=Career scan catch-up\n[Timer]\n"
                   "OnCalendar=hourly\nPersistent=true\nUnit=career-scan.service\n[Install]\nWantedBy=timers.target\n")
    else:
        raise ValueError("Use a Mac or Linux workspace.")
    return {"workspace": str(root), "services": str(services), "activated": False}


def select_workspace(root, *, existing=False, config=None):
    root = Path(root).expanduser().resolve()
    from migration import standard_home
    if existing or harness_root(root) or root != standard_home():
        from runtime import Refused
        raise Refused('MIGRATION_REQUIRED',
                      'Existing folders are import sources. Preview tools/migration.py into ~/.devdroid/career.')
    result = prepare(root)
    write_json(config or WORKSPACE_CONFIG, {"version": 1, "workspace": str(root)})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path.home() / ".devdroid/career")
    parser.add_argument("--existing", action="store_true", help="Legacy option: existing folders must use the migration preview")
    parser.add_argument("--marketplace", help="Registered catalog containing the required plugins")
    parser.add_argument("--host", choices=('claude','codex'), help="Plugin CLI; defaults to the invoking agent")
    args = parser.parse_args()
    from dependencies import install
    install(marketplace=args.marketplace, host=args.host)
    print(json.dumps(select_workspace(args.workspace, existing=args.existing), indent=2))
