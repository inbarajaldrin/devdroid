"""Check working capabilities. No interview receipts; never installs or deploys anything."""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from integrations import script
from runtime import CODE, HOME, Refused, read_json


def read_yaml(path):
    if importlib.util.find_spec("yaml") is None:
        raise ValueError("Install requirements.txt to read YAML workspace files.")
    import yaml
    try:
        return yaml.safe_load(path.read_text())
    except yaml.YAMLError as error:
        raise ValueError(str(error)) from error


def _context_url(root, company, domain=None):
    """Use saved application evidence or an adapter's declared HTTPS origin."""
    origin = None
    if domain is not None:
        parsed = urlsplit('https://' + domain)
        if (not parsed.hostname or parsed.netloc != domain or parsed.path or parsed.query or
                parsed.fragment or parsed.username or parsed.password or
                any(character.isspace() or character in '*\\' for character in domain)):
            raise Refused('ADAPTER_DOMAIN_UNBOUND', 'Declare an exact application hostname in the browser adapter.')
        parsed.port  # Reject malformed declared ports before requesting a context.
        origin = 'https://' + domain
    urls = [company.get('careers_url'), company.get('url')]
    for path in (root / 'data/postings').glob('*.json'):
        record = read_json(path, {})
        if isinstance(record, dict) and record.get('company') == company.get('name'):
            posting = record.get('posting') or {}
            urls.extend([posting.get('apply_url') if isinstance(posting, dict) else None, record.get('url')])
    for url in urls:
        if not isinstance(url, str):
            continue
        parsed = urlsplit(url)
        if (parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password and
                (origin is None or parsed.scheme + '://' + parsed.netloc == origin)):
            return url
    return origin + '/' if origin else None


def inspect(root=HOME, *, offline=False, run=None):
    root = Path(root).expanduser().resolve()
    from runtime import harness_root
    if harness_root(root):
        from workspace import Workspace
        try:
            return Workspace(root).inspect()
        except (OSError, ValueError, Refused) as error:
            return {"ok": False, "workspace": str(root), "read_only": True,
                    "live_verified": False, "error": str(error)}
    run = run or subprocess.run
    rows = []
    def check(name, ok, detail, **extra):
        rows.append(dict(check=name, ok=bool(ok), detail=detail, **extra))
    def command(argv, **kwargs):
        return run(argv, capture_output=True, text=True, timeout=kwargs.pop("timeout",30), **kwargs)
    try:
        settings = read_json(root / "settings.json", {})
        if not isinstance(settings, dict):
            raise ValueError("settings.json must be an object")
    except (OSError, ValueError) as error:
        check("settings", False, str(error))
        settings = {}
    installed = (CODE / ".claude-plugin/plugin.json").is_file()
    check("workspace", root.is_dir() and not (root / ".claude-plugin/plugin.json").is_file()
          and not (installed and CODE in root.parents),
          "Use an owned workspace outside the installed plugin: " + str(root))
    check("python", sys.version_info >= (3, 11), "Python 3.11+")
    for name in ("yaml", "qrcode", "PIL"):
        check("python:" + name, importlib.util.find_spec(name) is not None, "Install requirements.txt")
    try:
        version = command(["node", "--version"]).stdout.strip()
        node_ok = int(version.lstrip("v").split(".")[0]) >= 22
    except (OSError, ValueError, subprocess.TimeoutExpired):
        node_ok = False
    check("node", node_ok, "Node 22+; npm ci --prefix tools")
    for env, relative, fallback in (
        ("SIGN_IN_SCRIPT", "scripts/sign-in.mjs", ".devdroid/browser/runtime/scripts/sign-in.mjs"),
        ("ASK_SCRIPT", "skills/ask/scripts/ask.py", ".devdroid/ask/location.json"),
    ):
        try:
            path = script(env, relative, fallback)
            check(env, True, path)
        except Refused as error:
            check(env, False, str(error))
    if settings.get('notifications') != 'Enabled':
        check('WhatsApp notifications', True, 'Off. Everything remains in the app.')
    else:
        try:
            from integrations import Text
            group = Text.destination((settings.get('notification_group') or {}).get('id'))
            entry = script('TEXT_SCRIPT','scripts/text.cjs','.devdroid/text/runtime/scripts/text.cjs')
            if offline:
                check('WhatsApp destination',False,'Destination reachability is unverified offline',unverified=True)
            else:
                Text(runner=lambda argv,**kwargs: command(argv,**kwargs).stdout).check_destination(group)
                check('WhatsApp destination',True,'Selected destination resolves through /text; sends follow its permissions')
        except (Refused,OSError,ValueError,subprocess.TimeoutExpired) as error:
            check('WhatsApp destination',False,str(error))
    from notifications import phone_build_status
    phone_build = phone_build_status(root)
    if phone_build['requires_build'] is not None:
        check('phone build configuration', phone_build['requires_build'] is False,
              'Selected build inputs match the published build; OS entitlements and delivery remain unverified.'
              if phone_build['requires_build'] is False else
              phone_build.get('error', 'Selected phone build inputs require a separately reviewed rebuild.'))
    from models import available
    catalogs = {}
    try:
        from roles import RoleCatalog
        roles = RoleCatalog(root,settings)
        for name in roles.names():
            try:
                selected = roles.get(name)
                if not selected['enabled'] or selected['count']==0:
                    check(name,True,'Disabled by your role settings')
                    continue
                selected=roles.get(name,require_ready=True)
                provider=selected['app']
                template=settings.get('agent_commands',{}).get(provider) or {}
                argv=template.get('argv') or [provider]
                executable=argv[0].format(root=str(root),model=selected['model'],role=name,output='',
                                          reasoning_effort=selected['reasoning_effort'])
                if not shutil.which(executable): raise Refused('AGENT_MISSING','Install '+executable)
                if offline and provider=='codex':
                    check(name,False,'Codex model availability is unverified offline',unverified=True)
                    continue
                if provider not in catalogs: catalogs[provider]=available(provider,run=run,settings=settings)
                check(name,selected['model'] in [item['model'] for item in catalogs[provider]],
                      provider+' / '+selected['model']+' / '+selected['reasoning_effort'])
            except (Refused,OSError,subprocess.TimeoutExpired) as error:
                check(name,False,str(error))
    except (Refused,ImportError) as error:
        check('roles',False,str(error))
    for name in ("resume", "resume_pdf"):
        ok = bool(settings.get(name)) and (root / Path(settings[name]).expanduser()).is_file()
        if name == "resume_pdf" and settings.get("resume_mode") == "tailored per application":
            ok = True
        check(name, ok, "Save a readable local file path; tailored mode selects a PDF per application")
    try:
        profile = read_yaml(root / "profile.yml")
        check("profile", isinstance(profile, dict) and bool(profile), "Save the profile agreed in chat")
    except (OSError, ValueError) as error:
        check("profile", False, str(error))
    companies = []
    try:
        targets = read_yaml(root / "companies.yml")
        if not isinstance(targets, dict) or not isinstance(targets.get("companies"), list):
            raise ValueError("companies.yml needs a companies list")
        companies = [c for c in targets["companies"] if isinstance(c, dict) and c.get("enabled") is not False]
        if not companies:
            raise ValueError("No target companies saved yet")
    except (OSError, ValueError) as error:
        check("scanner runs", False, str(error))
    context_companies = []
    metadata_only = False
    for company in companies:
        name = company.get('name') or 'Unnamed company'
        if not company.get('adapter'):
            context_companies.append((company, None))
            continue
        try:
            from site_adapters import SiteAdapters, COMMANDS
            knowledge = SiteAdapters().describe(company['adapter'], company=company.get('adapter_company'))
            selected = company.get('adapter_company')
            if selected and not any(layer['layer'] == 'companies/' + selected for layer in knowledge['layers']):
                raise Refused('ADAPTER_LAYER_MISSING', 'The selected company adapter layer is missing.')
            if not knowledge['enabled']:
                raise Refused('ADAPTER_DISABLED', 'The selected adapter is disabled.')
            capabilities = knowledge['capabilities']
            for operation, capability in capabilities.items():
                if not isinstance(capability, dict) or not isinstance(capability.get('status'), str):
                    raise Refused('ADAPTER_FORMAT', 'Each capability needs a readable status.')
                if capability['status'] == 'pending':
                    raise Refused(capability.get('code') or 'ADAPTER_CAPABILITY_PENDING', operation + ' still needs an executable port.')
                if capability['status'] == 'implemented' and operation in COMMANDS and operation not in knowledge['commands']:
                    raise Refused('ADAPTER_COMMAND_MISSING', operation + ' is declared implemented without a command.')
            if not knowledge['commands'] and not capabilities:
                raise Refused('ADAPTER_COMMAND_MISSING', 'Declare executable operations or an explicit manual capability.')
            needs = knowledge['registration_needs']
            limitations = {operation: capability for operation, capability in capabilities.items()
                           if capability['status'] != 'implemented'}
            summary = '; '.join(operation + ': ' + capability['status'] +
                               (' (' + capability['channel'] + ')' if isinstance(capability.get('channel'), str) else '')
                               for operation, capability in capabilities.items())
            check('adapter:' + name, True,
                  'Layered commands, notes and reader verified locally. ' + (summary + '. ' if summary else '') +
                  ('Browser operations need owned origin contexts.' if needs else
                   'Public read or manual capabilities require no employer context; execution is not live verified.'),
                  capabilities=capabilities, operations=list(knowledge['commands']), limitations=limitations,
                  browser_required=bool(needs), live_verified=False)
            if needs:
                context_companies.append((company, knowledge))
            else:
                metadata_only = True
        except (Refused, OSError, ValueError) as error:
            check('adapter:' + name, False, str(error), code=getattr(error, 'code', 'ADAPTER_FORMAT'), live_verified=False)
            metadata_only = True
    try:
        if offline:
            check("stock OpenCLI", False, "Unverified offline; run career check with /sign-in installed", unverified=True)
            if context_companies:
                check("sign-in context", False, "Unverified offline; no browser was contacted", unverified=True)
        else:
            entry = script("SIGN_IN_SCRIPT", "scripts/sign-in.mjs", ".devdroid/browser/runtime/scripts/sign-in.mjs")
            result = command(["node", str(CODE / "scripts/browser-runtime.mjs"), entry, "--local-only"])
            proof = json.loads(result.stdout)
            check("stock OpenCLI", result.returncode == 0 and proof.get("ok") is True,
                  "Exact stock binary pinned by /sign-in, checked without starting a daemon")
            account = settings.get("account")
            if context_companies and (not isinstance(account, str) or not account.strip()):
                raise ValueError("Save your /sign-in account in settings.json (account).")
            if not companies:
                raise ValueError("Save enabled companies and their verified /sign-in logins in companies.yml through Questions.")
            for company, knowledge in context_companies:
                site, name = company.get('login'), company.get('name') or 'Unnamed company'
                needs = knowledge['registration_needs'] if knowledge else [dict(site=site, domains=[])]
                detail=f'Owned jobs context for {name} at its registered origin; employer authentication is not asserted.'
                for need in needs:
                    for domain in need['domains'] or [None]:
                        try:
                            url = _context_url(root, company, domain)
                            login = site or need['site']
                            if not login or not url:
                                raise Refused('ADAPTER_DOMAIN_UNBOUND' if knowledge else 'ACCOUNT_REQUIRED',
                                              f'Save {name}’s registered site and application origin.')
                            result=command(['node',entry,'context',account,'--site',login,'--url',url,'--action','read'])
                            envelope=json.loads(result.stdout)
                            proof=envelope.get('data',{}) if isinstance(envelope,dict) else {}
                            parsed=urlsplit(url)
                            ok=(result.returncode==0 and isinstance(envelope,dict) and envelope.get('ok') is True and
                                isinstance(proof,dict) and proof.get('account')==account and
                                proof.get('site')==login and proof.get('status')=='browser-context' and
                                proof.get('origin')==parsed.scheme+'://'+parsed.netloc and proof.get('action')=='read' and
                                isinstance(proof.get('contextId'),str) and bool(proof['contextId'].strip()))
                            check('sign-in context',ok,detail)
                            if ok:
                                from browser_display import diagnostic, notice
                                def display_command(argv):
                                    result = command(argv)
                                    if result.returncode:
                                        raise Refused('CHROME_DISPLAY_UNAVAILABLE', 'Sign-in refused its read-only display diagnostic.')
                                    return result.stdout
                                try:
                                    display = diagnostic(display_command, entry, account, site=login, context=proof['contextId'])
                                    mode = display['display']['mode']
                                    check('browser display', mode != 'no-display', notice(display) or mode,
                                          code=display['display'].get('code'), display=display)
                                except Refused as error:
                                    check('browser display', False, str(error), code=error.code)
                        except (Refused,OSError,ValueError,subprocess.TimeoutExpired) as error:
                            check('sign-in context',False,detail+' '+str(error),code=getattr(error,'code','CONTEXT_UNVERIFIED'))
    except (Refused, OSError, ValueError, subprocess.TimeoutExpired) as error:
        check("sign-in context", False, str(error))
    try:
        if companies and offline:
            check("scanner runs", False, "Unverified offline; no public feed requests made", unverified=True)
        elif companies:
            result = command(["node", str(CODE / "tools/scan.mjs"), "--dry-run"],
                             cwd=root, env=dict(os.environ, CAREER_HOME=str(root)))
            check("scanner runs", result.returncode == 0, result.stdout.strip() or result.stderr.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        check("scanner runs", False, str(error))
    from phone_deploy import readiness
    for row in readiness(root, settings, run=run):
        check(row["check"], row["ok"], row["detail"])
    contexts = [row for row in rows if row["check"] == "sign-in context"]
    displays = [row for row in rows if row['check'] == 'browser display']
    return {"ok": all(row["ok"] for row in rows), "checks": rows,
            "live_verified": not offline and not metadata_only and bool(contexts) and all(row["ok"] for row in [*contexts, *displays])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    result = inspect(offline=args.offline)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
