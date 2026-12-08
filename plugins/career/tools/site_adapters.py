"""Career knowledge and command routing for user-owned OpenCLI adapters.

OpenCLI owns loading code; sign-in owns browser permissions. The workflow owns
the exact current-request check and the final submission operation.
"""
from __future__ import annotations

import json
import hashlib
import re
import os
from pathlib import Path

from runtime import CODE, Refused

COMMANDS = ('search', 'detail', 'form', 'formfill', 'submit')
VERSION = re.compile(r'\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?')
def opencli_version(code=None):
    pin = Path(code or CODE).parent / 'sign-in/browser/versions.json'
    if not pin.is_file():
        from integrations import script
        entry = Path(script('SIGN_IN_SCRIPT','scripts/sign-in.mjs','.devdroid/browser/runtime/scripts/sign-in.mjs'))
        pin = entry.parent.parent / 'browser/versions.json'
    try:
        version = json.loads(pin.read_text())['opencli']['version']
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused('ADAPTER_OPENCLI_PIN','Read the OpenCLI version from the installed sign-in runtime pin.') from error
    if not isinstance(version,str) or not VERSION.fullmatch(version):
        raise Refused('ADAPTER_OPENCLI_PIN','The sign-in OpenCLI version pin is invalid.')
    return version


OPENCLI_VERSION = opencli_version()


def validate_manifest(manifest,site):
    if (not isinstance(manifest,dict) or type(manifest.get('version')) is not int or
            manifest['version']!=1 or manifest.get('site')!=site):
        raise Refused('ADAPTER_FORMAT','Use career adapter manifest schema version 1 and the declared site namespace.')
    generated=manifest.get('opencli')
    if generated is not None and (not isinstance(generated,str) or not VERSION.fullmatch(generated)):
        raise Refused('ADAPTER_FORMAT','Optional generated OpenCLI metadata must be a semantic version.')
    return generated


def resolver_descriptor(directory,descriptor,*,kind=None,reader=None):
    if descriptor is None:return None
    if (not isinstance(descriptor,dict) or type(descriptor.get('version')) is not int or descriptor['version'] not in (1,2) or
            not isinstance(descriptor.get('enabled',True),bool) or not isinstance(descriptor.get('arguments'),list) or
            any(not isinstance(arg,str) or '\0' in arg for arg in descriptor['arguments'])):
        raise Refused('ADAPTER_RESOLVER_FORMAT','Data resolvers require a supported explicit version and argument list.')
    if descriptor['version']==2 and (kind!='field_resolver' or descriptor['arguments']!=['--helper','resolve-field-policy'] or
            set(descriptor)-{'version','enabled','arguments','company','files','context_schema','context_defaults','coverage','choice_resolver'}):
        raise Refused('ADAPTER_RESOLVER_FORMAT','Version 2 is the closed field-policy DATA resolver opt-in.')
    if not descriptor.get('enabled',True):return None
    defaults=descriptor.get('context_defaults',{})
    if (not isinstance(defaults,dict) or set(defaults)-{'channel'} or
            defaults.get('channel') is not None and not isinstance(defaults['channel'],str)):
        raise Refused('ADAPTER_RESOLVER_FORMAT','Resolver context defaults support only a data-only channel string or null.')
    identifier(descriptor.get('company'))
    if 'coverage' in descriptor:
        coverage=descriptor['coverage']
        if (kind!='field_resolver' or not isinstance(coverage,dict) or type(coverage.get('version')) is not int or
                coverage['version']!=1 or not isinstance(coverage.get('arguments'),list) or
                any(not isinstance(arg,str) or '\0' in arg for arg in coverage['arguments'])):
            raise Refused('ADAPTER_RESOLVER_FORMAT','Field coverage requires version 1 and its explicit data-only argument list.')
    if 'choice_resolver' in descriptor:
        choice = descriptor['choice_resolver']
        if (kind != 'field_resolver' or not isinstance(choice,dict) or set(choice) != {'version','arguments'} or
                type(choice.get('version')) is not int or choice['version'] != 1 or
                choice.get('arguments') != ['--helper','resolve-choice']):
            raise Refused('ADAPTER_RESOLVER_FORMAT','Source choice resolution requires the closed version 1 data-only helper.')
    if 'write_policy_resolver' in descriptor:
        policy=descriptor['write_policy_resolver']
        if (kind!='field_resolver' or not isinstance(policy,dict) or set(policy)!={'version','arguments'} or
                type(policy.get('version')) is not int or policy['version']!=1 or
                policy.get('arguments')!=['--helper','resolve-write-policy']):
            raise Refused('ADAPTER_RESOLVER_FORMAT','Source write prediction requires the closed version 1 data-only helper.')
    if 'input_defaults' in descriptor:
        defaults=descriptor['input_defaults']
        if (kind!='schema_resolver' or not isinstance(defaults,dict) or set(defaults)-{'board'} or
                defaults.get('board') is not None and not isinstance(defaults['board'],str)):
            raise Refused('ADAPTER_RESOLVER_FORMAT','Schema input defaults support only an explicit board string or null.')
    files=descriptor.get('files')
    if not isinstance(files,dict) or not files:
        raise Refused('ADAPTER_RESOLVER_FORMAT','Data resolvers must hash their executable file closure.')
    for relative,expected in files.items():
        if not isinstance(expected,str) or not re.fullmatch(r'[0-9a-f]{64}',expected):
            raise Refused('ADAPTER_RESOLVER_FORMAT','Resolver files need exact SHA-256 digests.')
        try:
            path=inside(directory,relative,reader=reader)
            actual=hashlib.sha256(reader.bytes(path) if reader is not None else path.read_bytes()).hexdigest()
        except OSError as error:raise Refused('ADAPTER_RESOLVER_CHANGED','A resolver dependency is unavailable.') from error
        if actual!=expected:
            raise Refused('ADAPTER_RESOLVER_CHANGED','A resolver dependency differs from its declared digest.')
    return dict(descriptor)


def validate_observer_descriptor(value,expected_sha256,*,site=None):
    """Validate the shared saved-file observation contract without evaluating it."""
    from urllib.parse import urlsplit
    sha=lambda data:hashlib.sha256(data).hexdigest()
    fail=lambda:Refused('ADAPTER_OBSERVER_FORMAT','Use a digest-bound observer with its exact site, HTTPS origin and configuration.')
    if (not isinstance(value,dict) or set(value)!={'version','site','domain','origin','config','observer','sha256'} or
            type(value['version']) is not int or value['version']!=1):raise fail()
    identifier(value['site'])
    if site is not None and value['site']!=site:raise fail()
    domain=value['domain'];origin=value['origin'];config=value['config'];observer=value['observer']
    if (not isinstance(domain,str) or not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*',domain) or
            origin!='https://'+domain or not isinstance(config,dict) or set(config)!={'SETTINGS_URL','SETTINGS_INPUT'} or
            any(not isinstance(item,str) or not item.strip() for item in config.values()) or
            not isinstance(observer,dict) or set(observer)!={'source','sha256'} or
            not isinstance(observer['source'],str) or not observer['source'].strip()):raise fail()
    try:
        url=urlsplit(config['SETTINGS_URL'])
        valid=url.scheme=='https' and url.netloc==domain and not url.username and not url.password
        body={key:item for key,item in value.items() if key!='sha256'}
        actual=sha(json.dumps(body,sort_keys=True,separators=(',',':')).encode())
        source_sha=sha(observer['source'].encode())
    except (ValueError,TypeError):raise fail()
    if (not valid or not isinstance(expected_sha256,str) or not re.fullmatch(r'[0-9a-f]{64}',expected_sha256) or
            value['sha256']!=expected_sha256 or actual!=expected_sha256 or
            observer['sha256']!=source_sha):raise fail()
    return json.loads(json.dumps(value))


def validate_stored_file_binding(value,observer_descriptor):
    """Validate optional role data against the independently validated observer."""
    if value is None:return None
    if (not isinstance(value,dict) or set(value)!={'version','enabled','material_role','name','observer_sha256'} or
            type(value['version']) is not int or value['version']!=1 or type(value['enabled']) is not bool or
            value['material_role'] not in ('resume','portfolio','cover_letter') or
            not isinstance(value['name'],str) or not value['name'].strip() or
            not isinstance(value['observer_sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',value['observer_sha256'])):
        raise Refused('ADAPTER_STORED_FILE_BINDING','Use an explicit material role and observer-source digest for the saved-file field.')
    if value['enabled'] and (not isinstance(observer_descriptor,dict) or
            not isinstance(observer_descriptor.get('observer'),dict) or
            observer_descriptor['observer'].get('sha256')!=value['observer_sha256']):
        raise Refused('ADAPTER_STORED_FILE_BINDING','The saved-file field must name the installed observer source digest.')
    return dict(value)


def normalizer_source():
    try:
        return compose_normalizer(Path(__file__).with_name('site-state.js').read_text().strip().removesuffix(';'))
    except OSError as error:
        raise Refused('ADAPTER_NORMALIZER_MISSING', 'Install the shared site-state normalizer before using migrated site readers.') from error


def compose_normalizer(source):
    from root_actions import root_source
    return (source.replace('__STRUCTURED_FIELDS__', Path(__file__).with_name('structured-page.js').read_text().strip())
            .replace('__PROMPT_READER__', Path(__file__).with_name('prompt-page.js').read_text().strip())
            .replace('__DOM_ROOTS__', root_source()))


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,62}', value):
        raise Refused('ADAPTER_NAME', 'Use a site, layer or command name of lowercase letters, digits and hyphens.')
    return value


def apply_origins_spec(value):
    """Other origins this site's applications continue on, each with its own jobs-login site.

    Sign-in binds each site of a login to one origin. When "Apply" leaves the posting's origin (Indeed's posting on
    www.indeed.com, its form on smartapply.indeed.com), the adapter names the jobs-login site registered for the
    other origin and the path every application step there stays under. Sign-in still proves that site's origin
    and its grant on every page; this map only says which registered site to ask for."""
    from urllib.parse import urlsplit
    fail = lambda: Refused('ADAPTER_FORMAT', 'Apply origins map an exact HTTPS origin to its jobs-login site and the path its steps stay under.')
    if not isinstance(value, dict) or not value:
        raise fail()
    result, sites = {}, set()
    for origin, spec in value.items():
        try:
            parsed = urlsplit(origin) if isinstance(origin, str) else None
            host = parsed.hostname if parsed else None
        except ValueError:
            raise fail()
        if (not parsed or parsed.scheme != 'https' or not host or parsed.username or parsed.password or
                origin != 'https://' + parsed.netloc or parsed.netloc != parsed.netloc.lower() or
                not isinstance(spec, dict) or set(spec) != {'site', 'path'} or not isinstance(spec['path'], str) or
                not re.fullmatch(r'/(?:[A-Za-z0-9._~-]+/)+', spec['path']) or
                any(part in ('.', '..') for part in spec['path'].split('/'))):
            raise fail()
        site = identifier(spec['site'])
        if site in sites:
            raise Refused('ADAPTER_FORMAT', 'One jobs-login site holds one origin.')
        sites.add(site)
        result[origin] = dict(site=site, path=spec['path'])
    return result


def pending_site(item):
    """The adapter whose notes carry a harness helper that was not ported (apply.py's shared helpers go to
    application-routing)."""
    site = item.get('site')
    if isinstance(site, str) and site != 'shared':
        return site
    source = item.get('source')
    if not isinstance(source, str) or not source.endswith('.py'):
        return None
    stem = Path(source).stem
    return 'application-routing' if stem == 'apply' else stem.removeprefix('apply_').removesuffix('_page').replace('_', '-')


def inside(directory, relative, *, reader=None):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise Refused('ADAPTER_PATH', 'Adapter knowledge paths must be relative to the site directory.')
    file = Path(os.path.abspath(directory / relative)) if reader is not None else (directory / relative).resolve()
    base = Path(os.path.abspath(directory)) if reader is not None else directory.resolve()
    if not file.is_relative_to(base):
        raise Refused('ADAPTER_PATH', 'Adapter knowledge must stay inside its site directory.')
    return file


class SiteAdapters:
    """Read layered knowledge and invoke installed commands through sign-in.

    ``execute`` receives a request dict including ``argv`` and ``knowledge``.
    For submit it is mandatory: the workflow must validate its current request
    and approved evidence there, immediately before executing the final action.
    This module never accepts a grant or a boolean as submit authorization.
    """

    def __init__(self, root=None, runner=None, *, normalizer=None, reader=None):
        self.root = Path(root) if root is not None else Path.home() / '.opencli/clis'
        self.runner = runner
        self.normalizer = normalizer
        self.reader = reader

    def _text(self, path):
        return self.reader.text(path) if self.reader is not None else path.read_text()

    def _bytes(self, path):
        return self.reader.bytes(path) if self.reader is not None else path.read_bytes()

    def describe(self, site, *, company=None, application=None):
        site = identifier(site)
        directory = self.root / site
        if not directory.resolve().is_relative_to(self.root.resolve()):
            raise Refused('ADAPTER_PATH', 'The site directory must stay inside the adapter root.')
        try:
            manifest = json.loads(self._text(directory / 'career.json'))
        except FileNotFoundError as error:
            raise Refused('ADAPTER_MISSING', 'Create this site’s career.json beside its OpenCLI commands.') from error
        except (ValueError, OSError) as error:
            raise Refused('ADAPTER_FORMAT', 'Cannot read the adapter manifest.') from error
        generated_opencli=validate_manifest(manifest,site)
        layers = [('platform', manifest.get('platform'))]
        for kind, selected in (('companies', company), ('applications', application)):
            group = manifest.get(kind, {})
            if not isinstance(group, dict):
                raise Refused('ADAPTER_FORMAT', 'Adapter layer collections must be objects.')
            if selected is not None:
                selected = identifier(selected)
                if selected in group:
                    layers.append((kind + '/' + selected, group[selected]))
        commands, notes, versions, reader, field_rules, login, capabilities, searches, enabled = {}, [], [], None, [], site, {}, [], True
        resolvers={}
        apply_origins={}
        observer_descriptor=None
        observer_file=None
        stored_file_binding=None
        for name, layer in layers:
            if (not isinstance(layer, dict) or not isinstance(layer.get('version'), int) or
                    isinstance(layer.get('version'), bool) or layer['version'] < 1 or
                    not isinstance(layer.get('commands', {}), dict)):
                raise Refused('ADAPTER_FORMAT', 'Every knowledge layer needs a positive version and command map.')
            for operation, command in layer.get('commands', {}).items():
                if operation not in COMMANDS or not isinstance(command, dict):
                    raise Refused('ADAPTER_FORMAT', 'Map supported career operations to OpenCLI commands.')
                identifier(command.get('name'))
                if command.get('site') is not None:
                    identifier(command['site'])
                if command.get('transport','sign-in') not in ('public','sign-in'):
                    raise Refused('ADAPTER_FORMAT','Choose public or sign-in command transport.')
                if not isinstance(command.get('arguments',[]),list) or any(not isinstance(arg,str) or '\0' in arg for arg in command.get('arguments',[])):
                    raise Refused('ADAPTER_FORMAT','Command defaults must be an argv list of strings.')
                if not isinstance(command.get('help'), str) or not command['help'].strip():
                    raise Refused('ADAPTER_FORMAT', 'Each command needs help text.')
                commands[operation] = dict(command)
            if layer.get('login') is not None:
                login=identifier(layer['login'])
            if 'enabled' in layer:
                if not isinstance(layer['enabled'],bool):
                    raise Refused('ADAPTER_FORMAT','Source enabled choices must be boolean.')
                enabled=layer['enabled']
            if 'capabilities' in layer:
                if not isinstance(layer['capabilities'],dict):
                    raise Refused('ADAPTER_FORMAT','Adapter capabilities must be an operation map.')
                capabilities.update(layer['capabilities'])
            if 'apply_origins' in layer:
                apply_origins.update(apply_origins_spec(layer['apply_origins']))
            for kind in ('field_resolver','entry_resolver','schema_resolver'):
                if kind in layer:resolvers[kind]=resolver_descriptor(directory,layer[kind],kind=kind,reader=self.reader)
            if 'observer_descriptor' in layer:
                spec=layer['observer_descriptor']
                if not isinstance(spec,dict) or set(spec)!={'path','sha256'}:
                    raise Refused('ADAPTER_OBSERVER_FORMAT','Observer metadata needs a relative file path and raw SHA-256.')
                path=inside(directory,spec['path'],reader=self.reader)
                try:
                    raw=self._bytes(path)
                    value=json.loads(raw)
                except (OSError,ValueError) as error:
                    raise Refused('ADAPTER_OBSERVER_CHANGED','The saved-file observer cannot be read.') from error
                if hashlib.sha256(raw).hexdigest()!=spec['sha256']:
                    raise Refused('ADAPTER_OBSERVER_CHANGED','The saved-file observer differs from its manifest digest.')
                observer_descriptor=validate_observer_descriptor(value,value.get('sha256') if isinstance(value,dict) else None,site=site)
                observer_file=dict(path=str(path),sha256=spec['sha256'])
            if 'stored_file_binding' in layer:stored_file_binding=layer['stored_file_binding']
            files = layer.get('notes', [])
            if not isinstance(files, list):
                raise Refused('ADAPTER_FORMAT', 'Layer notes must be a list of relative paths.')
            for relative in files:
                try:
                    notes.append(dict(layer=name, path=relative, text=self._text(inside(directory, relative, reader=self.reader))))
                except OSError as error:
                    raise Refused('ADAPTER_NOTES', 'A declared adapter notes file could not be read.') from error
            versions.append(dict(layer=name, version=layer['version']))
            if 'searches' in layer:
                try:
                    queries=json.loads(self._text(inside(directory,layer['searches'],reader=self.reader)))
                except (OSError,ValueError) as error:
                    raise Refused('ADAPTER_SEARCHES','Cannot read saved platform searches.') from error
                if not isinstance(queries,list) or any(not isinstance(query,str) for query in queries):
                    raise Refused('ADAPTER_SEARCHES','Saved platform searches must be query strings.')
                searches.extend(dict(layer=name,query=query,arguments=[query]) for query in queries)
            if 'field_rules' in layer:
                path = inside(directory, layer['field_rules'], reader=self.reader)
                try:
                    rules = json.loads(self._text(path))
                except (OSError, ValueError) as error:
                    raise Refused('ADAPTER_RULES', 'Cannot read the adapter field bindings.') from error
                if not isinstance(rules, list) or any(not isinstance(rule,dict) or not isinstance(rule.get('pattern'),str) or
                    rule.get('profile_key') is not None and not isinstance(rule['profile_key'],str) for rule in rules):
                    raise Refused('ADAPTER_RULES', 'Adapter field bindings must be a list of pattern and profile-key objects.')
                field_rules.extend(rules)
            if 'reader' in layer:
                spec = layer['reader']
                if not isinstance(spec, dict) or not isinstance(spec.get('sha256'), str):
                    raise Refused('ADAPTER_FORMAT', 'A reader requires a relative path and SHA-256 digest.')
                path = inside(directory, spec.get('path'), reader=self.reader)
                try:
                    data = self._bytes(path)
                except OSError as error:
                    raise Refused('ADAPTER_READER', 'Cannot read the site reader.') from error
                if hashlib.sha256(data).hexdigest() != spec['sha256']:
                    raise Refused('ADAPTER_READER_CHANGED', 'The site reader differs from its manifest digest.')
                try:
                    text = data.decode()
                except UnicodeDecodeError as error:
                    raise Refused('ADAPTER_READER', 'The site reader must be UTF-8 JavaScript.') from error
                reader = dict(path=str(path), sha256=spec['sha256'], source=text)
                if spec.get('normalizer') == 'site-state-v1':
                    normalizer = self.normalizer or normalizer_source()
                    reader['normalizer_sha256'] = hashlib.sha256(normalizer.encode()).hexdigest()
                    reader['source'] = text.replace('__CAREER_NORMALIZE_SITE_STATE__', '('+normalizer+')')
        # NOTES.md is automatic even for adapters whose manifest omits it.
        if (directory / 'NOTES.md').exists() and not any(n['path'] == 'NOTES.md' for n in notes):
            notes.insert(0, dict(layer='platform', path='NOTES.md', text=self._text(inside(directory, 'NOTES.md', reader=self.reader))))
        for operation in ('form','formfill','submit'):
            commands.setdefault(operation,dict(name=operation,help='Use the shared career engine in its owned jobs browser.',
                engine_only=True,browser=True))
        if commands['form'].get('engine_only'):
            capabilities.setdefault('form',dict(status='core-at-observed-application-origin',registration='on-first-application'))
        domains=sorted({command['domain'] for command in commands.values() if isinstance(command.get('domain'),str)})
        needs={}
        for operation,command in commands.items():
            if command.get('engine_only') or command.get('transport','sign-in')=='public' or command.get('browser') is False:
                continue
            domain=command.get('domain') if isinstance(command.get('domain'),str) else None
            entry=needs.setdefault((login,domain),dict(account='jobs',site=login,domains=[domain] if domain else [],required_for=[]))
            entry['required_for'].append(operation)
        from urllib.parse import urlsplit
        for origin,spec in apply_origins.items():
            if spec['site']==login:
                raise Refused('ADAPTER_FORMAT','An apply origin names a jobs-login site other than the posting site.')
            # The application form on that origin needs its own registered site (sign-in: one origin per site).
            needs.setdefault((spec['site'],urlsplit(origin).hostname),dict(account='jobs',site=spec['site'],
                domains=[urlsplit(origin).hostname],required_for=[]))['required_for'].append('form')
        stored_file_binding=validate_stored_file_binding(stored_file_binding,observer_descriptor)
        return dict(site=site, login=login, opencli=OPENCLI_VERSION, generated_opencli=generated_opencli,commands=commands, layers=versions, notes=notes,
                    reader=reader, field_rules=field_rules, field_resolver=resolvers.get('field_resolver'),entry_resolver=resolvers.get('entry_resolver'),schema_resolver=resolvers.get('schema_resolver'),
                    observer_descriptor=observer_descriptor,observer_file=observer_file,stored_file_binding=stored_file_binding,
                    domains=domains, registration_needs=list(needs.values()),capabilities=capabilities,searches=searches,enabled=enabled,
                    **({'apply_origins':apply_origins} if apply_origins else {}))

    def invoke(self, site, command, arguments=None, *, company=None, application=None, execute=None, context=None):
        if command not in COMMANDS:
            raise Refused('ADAPTER_COMMAND', 'Choose search, detail, form, formfill or submit.')
        knowledge = self.describe(site, company=company, application=application)
        selected = knowledge['commands'].get(command)
        if not selected:
            raise Refused('ADAPTER_COMMAND_MISSING', 'This adapter does not implement the requested operation.')
        arguments = [] if arguments is None else arguments
        if not isinstance(arguments, (list, tuple)) or any(not isinstance(v, str) or '\0' in v for v in arguments):
            raise Refused('ADAPTER_ARGS', 'Pass OpenCLI arguments as a list of strings.')
        arguments=[*selected.get('arguments',[]),*arguments]
        # sign-in adapterArgs validates global routing flags again at its entrance.
        reserved = ('profile', 'session', 'site-session', 'keep-tab', 'window', 'trace', 'format')
        for value in arguments:
            match = re.match(r'^--([a-z-]+)(?:=|$)', value)
            if match and any(flag.startswith(match[1]) for flag in reserved):
                raise Refused('ADAPTER_ARGS', 'The jobs login fixes browser routing and output options.')
        arguments = list(arguments)
        if selected.get('core_reader'):
            from reader_source import native_reader_source
            arguments.extend(['--core-reader', native_reader_source()])
        if selected.get('normalizer'):
            arguments.extend(['--normalizer', self.normalizer or normalizer_source()])
        if selected.get('feed_core'):
            from runtime import HOME,read_json
            arguments.extend(['--feed-core',Path(__file__).with_name('feed_runtime.mjs').resolve().as_uri(),
                              '--feed-settings',json.dumps(read_json(HOME/'settings.json',{}).get('scan',{}))])
        if selected.get('public_core'):
            arguments.extend(['--public-core',Path(__file__).with_name('public-feed.mjs').resolve().as_uri()])
        namespace=selected.get('site',site)
        request = dict(site=knowledge['login'], adapter=site, command_site=namespace, operation=command, command=selected['name'], arguments=list(arguments), reader=knowledge['reader'],
                       argv=['run', 'jobs', '--site', knowledge['login'], '--', namespace, selected['name'], *arguments],
                       knowledge=knowledge)
        if command == 'submit':
            from native_final import validate_final_context
            if execute is None:
                raise Refused('CURRENT_REQUEST_REQUIRED', 'Submit requires the engine’s current request, exact digests and owned browser context.')
            validate_final_context(context)
        if execute is not None:
            result = execute(request, context=context)
        else:
            if selected.get('engine_only'):
                raise Refused('ADAPTER_OWNED_BROWSER_REQUIRED','This generic form operation requires the career engine owned browser hook.')
            from integrations import run, script
            entry = script('SIGN_IN_SCRIPT', 'scripts/sign-in.mjs', '.devdroid/browser/runtime/scripts/sign-in.mjs')
            if selected.get('transport')=='public':
                if command not in ('search','detail'):
                    raise Refused('ADAPTER_PUBLIC_READ_REQUIRED','Public adapter routing supports search and detail only.')
                argv=['node',str(Path(__file__).with_name('site-adapter-public.mjs')),entry,str(self.root),namespace,selected['name'],*arguments]
            else:
                argv=['node',entry,*request['argv']]
            raw = (self.runner or run)(argv, structured_errors=True)
            try:
                result = json.loads(raw)
            except (ValueError, TypeError) as error:
                raise Refused('ADAPTER_RECEIPT', 'The adapter returned no JSON receipt; inspect before retrying.') from error
        return dict(result=result, knowledge=knowledge)


def main(argv=None):
    """The scanner and agent entrance for the same installed adapter routing."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', required=True)
    parser.add_argument('--company')
    parser.add_argument('--application')
    parser.add_argument('operation', choices=COMMANDS)
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    result = SiteAdapters().invoke(args.site, args.operation, args.arguments,
                                  company=args.company, application=args.application)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    import sys
    try:
        sys.exit(main())
    except Refused as error:
        print(json.dumps({'ok':False,'code':error.code,'error':str(error)}), file=sys.stderr)
        sys.exit(1)
