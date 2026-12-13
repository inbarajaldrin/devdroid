"""Preview, copy, verify and switch legacy jobs data into the standard career home.

No source code is executed. Side effects outside storage are explicit operations,
reviewed with the plan and journaled before invocation. Failed homes are retained.
"""
from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import re
import unicodedata
from urllib.parse import urlsplit

import yaml

import runtime
from runtime import CODE, Refused, locked, now, read_json, write_json, write_text


def standard_home():
    return _safe_root(Path.home() / '.devdroid/career')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def checksum(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory(root):
    """All bytes and opaque link targets; never traverse links or special files."""
    root = Path(root)
    rows = []
    for path in sorted(root.rglob('*')):
        info = path.lstat()
        row = {'path': path.relative_to(root).as_posix(), 'mode': stat.S_IMODE(info.st_mode)}
        if stat.S_ISLNK(info.st_mode):
            row.update(kind='symlink', target=os.readlink(path))
            rows.append(row)
            continue
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise Refused('MIGRATION_LINK', 'Resolve special files in the source before importing: ' + row['path'])
        row['kind'] = 'directory' if path.is_dir() else 'file'
        if row['kind'] == 'file':
            row.update(size=info.st_size, sha256=checksum(path))
        rows.append(row)
    return rows


def _safe_root(path):
    path = Path(path).expanduser().absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise Refused('MIGRATION_PATH', 'Migration paths must not traverse symbolic links.')
    return path.resolve()


def _roots(source, destination):
    source, destination = _safe_root(source), _safe_root(destination)
    if destination != standard_home():
        raise Refused('MIGRATION_HOME', 'Import into ~/.devdroid/career; custom homes are not a per-plugin setup choice.')
    same_home = source == destination and any((source / name).is_dir() for name in ('tools', 'scripts', 'app', 'web', 'prompts'))
    if (not source.is_dir() or (source == destination and not same_home)
            or (source != destination and (source.is_relative_to(destination) or destination.is_relative_to(source))) or source == CODE or source.is_relative_to(CODE)
            or CODE.is_relative_to(source)):
        raise Refused('MIGRATION_PATH', 'Choose a legacy data folder outside the plugin and standard home.')
    return source, destination


def _mappings(source, harness, files):
    pairs = [(p.relative_to(source).as_posix(), 'data/' + p.name)
             for p in sorted((source / 'harness/data').glob('*'))
             if not p.name.startswith('competition')]
    pairs += [('applications', 'data/applications'),
             ('harness/profile.yml', 'profile.yml'), ('harness/settings.json', 'settings.json'),
             ('harness/companies.yml', 'companies.yml'), ('harness/WRITING.md', 'writing.md'),
             ('harness/STATE.md', 'rulings.md'), ('harness/resume', 'resume'),
             ('base/cv', 'resume/legacy'), ('_templates', 'resume/templates'),
             ('harness/answers', 'answers'), ('harness/field-rules.json', 'field-rules.json'), ('harness/screening_rules.yaml', 'answers/screening_rules.yaml'),
             ('applications/ANSWERS_INDEX.json', 'answers/ANSWERS_INDEX.json'),
             ('applications/ANSWERS_INDEX.md', 'answers/ANSWERS_INDEX.md'),
             ('harness/.private', '.private'), ('harness/roles', 'roles'), ('harness/mods', 'mods'),
             # Job knowledge kept beside the harness code: claims, banned phrases, the run agent's old brief, job sources.
             ('harness/narrative.md', 'answers/narrative.md'),
             ('harness/tools/cv-facts.forbidden.yml', 'answers/forbidden-phrases.yml'),
             ('harness/daily-run/prompt.md', 'roles/harness/daily-run-prompt.md'),
             ('harness/sources', 'data/sources')]
    if not harness:
        pairs = [(name, name) for name in ('data', 'profile.yml', 'settings.json', 'companies.yml',
                  'writing.md', 'rulings.md', 'resume', 'answers', 'roles', 'mods', '.private', 'field-rules.json')]
        pairs += [('WRITING.md', 'writing.md'), ('STATE.md', 'rulings.md')]
        pairs += [(p.name, 'resume/' + p.name) for p in source.glob('resume.*') if p.is_file()]
    selected = []
    observed={row['path'] for row in files}
    folded=lambda value:unicodedata.normalize('NFC',value).casefold()
    for old, new in pairs:
        if (source / old).exists() or (source / old).is_symlink():
            if old not in observed:
                aliases=[name for name in observed if folded(name)==folded(old) and (source/name).samefile(source/old)]
                if len(aliases)!=1:
                    raise Refused('MIGRATION_PATH','An import mapping has no unique observed source spelling: '+old)
                old=aliases[0]
            previous = next((item for item in selected if item['target'] == new), None)
            if previous:
                if (source / old).samefile(source / previous['source']):
                    continue  # Case-insensitive volumes expose WRITING.md through both spellings.
                raise Refused('MIGRATION_COLLISION', 'Two source paths map to ' + new)
            selected.append({'source': old, 'target': new})
    return selected


def _mapped_relative(plan, relative):
    """Resolve a source path forward through its most specific import mapping."""
    relative=Path(relative)
    if relative.is_absolute() or '..' in relative.parts:
        raise Refused('MIGRATION_PATH','An imported source reference must stay inside its source namespace.')
    candidates=[]
    for mapping in plan['mappings']:
        original=Path(mapping['source'])
        if relative==original or relative.is_relative_to(original):
            candidates.append((len(original.parts),Path(mapping['target'])/relative.relative_to(original)))
    if not candidates:return None
    depth=max(row[0] for row in candidates)
    targets={path for length,path in candidates if length==depth}
    if len(targets)!=1:
        raise Refused('MIGRATION_COLLISION','The selected source has conflicting forward import mappings.')
    target=targets.pop()
    if target.is_absolute() or '..' in target.parts:
        raise Refused('MIGRATION_PATH','An imported material must stay inside the destination.')
    return target


def _check_destination_paths(files, mappings):
    """Directory merges cannot make two original files own one active path."""
    destinations={}
    for mapping in mappings:
        prefix=Path(mapping['source'])
        for row in files:
            original=Path(row['path'])
            if original!=prefix and not original.is_relative_to(prefix):continue
            target=Path(mapping['target'])/original.relative_to(prefix)
            prior=destinations.get(target)
            if prior and (prior['kind']!='directory' or row['kind']!='directory') and prior['path']!=row['path']:
                raise Refused('MIGRATION_COLLISION','Distinct source entries map to the same active destination: '+target.as_posix())
            destinations[target]=row


def preview(source, *, destination=None, require_phone=True, operations=None, mail_account=None, mail_query=None,
            company_templates=None, site_mapping=None, binding_catalog=None, choices=None):
    source, destination = _roots(source, destination or standard_home())
    choices = _choices(choices)
    harness = (source / 'harness/data/postings').is_dir()
    from workspace import Workspace
    counts = Workspace(source).inspect()['counts']
    files = inventory(source)
    mappings = _mappings(source, harness, files)
    _check_destination_paths(files,mappings)
    for row in files:
        if row['kind'] == 'symlink' and any(row['path'] == m['source'] or row['path'].startswith(m['source'] + '/') for m in mappings):
            raise Refused('MIGRATION_LINK', 'Active job data must not follow links; retain and resolve: ' + row['path'])
    plan = {'version': 1, 'source': str(source), 'destination': str(destination),
            'layout': 'harness' if harness else 'career', 'files': files,
            'same_home': source == destination, 'root_mode': stat.S_IMODE(source.stat().st_mode),
            'counts': counts, 'mappings': mappings,
            'require_phone': require_phone, 'operations': operations,
            'mail_account': mail_account, 'mail_query': mail_query,
            'company_templates': copy.deepcopy(company_templates), 'site_mapping': copy.deepcopy(site_mapping),
            'binding_catalog':copy.deepcopy(binding_catalog), 'choices':copy.deepcopy(choices),
            'archive_paths': ([m['source'] for m in mappings
                               if m['source'].casefold()=='applications' or m['source'].casefold().startswith('harness/')] +
                              ['harness/tools', 'harness/app', 'harness/web']) if harness
                             else [m['source'] for m in mappings],
            'preservation': 'All source bytes backed up; non-job projects stay in the original folder.'}
    if type(require_phone) is not bool:
        raise Refused('MIGRATION_CHOICE', 'Confirm whether the existing paired phone must switch with the web app.')
    for option in (company_templates, site_mapping):
        if option is not None and not isinstance(option, dict):
            raise Refused('MIGRATION_OPTIONS', 'Company templates and site mapping must be objects.')
    if binding_catalog is not None:
        try:
            if not isinstance(binding_catalog, dict):
                raise ValueError()
            json.dumps(binding_catalog, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise Refused('MIGRATION_OPTIONS', 'A reviewed binding catalog must be a JSON object.') from error
    material = source / 'harness' if harness else source
    tools = material / 'tools'
    config, settings, companies_present = _source_config(material)
    if tools.is_dir() or companies_present or _site_settings(settings) or _platforms_present(material):
        plan['adapters'] = _adapter_preview(material, tools if tools.is_dir() else None,
                                             config, settings, companies_present,
                                             templates=company_templates, site_mapping=site_mapping,
                                             binding_catalog=binding_catalog)
    plan['registration_needs'] = plan.get('adapters', {}).get('registration_needs', [])
    records = Workspace(source).records('postings') if harness else []
    if harness:
        intents = _legacy_intents(source)
        changes, locations = [], []
        for original in records:
            normalized = _harness_record(source, original, intents, choices.get('locations'))
            if normalized.get('status') != original.get('status'):
                changes.append({'id':original['id'], 'from':original.get('status'), 'to':normalized.get('status'),
                                'attempted':bool((normalized.get('submission') or {}).get('attempted_at'))})
            if normalized.get('location') != original.get('location'):
                locations.append({'id':original['id'], 'from':original.get('location'), 'to':normalized.get('location')})
        unknown = set(choices.get('locations', {})) - {rec['id'] for rec in records}
        if unknown:
            raise Refused('MIGRATION_OPTIONS', 'Location corrections name postings the source does not have: ' + ', '.join(sorted(unknown)))
        plan['record_transformations'] = {'statuses':changes, 'fresh_pick_required':True, 'legacy_approvals_are_history':True,
                                          'locations':locations,
                                          'competitions_retained':sorted(rec['id'] for rec in records if _is_competition(rec)),
                                          'sites':(plan.get('adapters') or {}).get('site_bindings') or {'bound': {}, 'new_adapters': [], 'rules': []},
                                          'questions':_question_transformations({r['id']:r for r in records},
                                                                                Workspace(source).records('questions')
                                                                                if (source / 'harness/data/questions').is_dir() else [])}
    plan['settings_choices'] = _settings_choices(source, material, harness, files, mappings, records, choices)
    plan['digest'] = digest(plan)
    return plan


SITE_KEYS = {'ats', 'board', 'workday', 'careers_url',
             'note', 'notes', 'feed', 'feed_recipe', 'feed_recipes', 'page_script', 'page_scripts',
             'search', 'searches', 'search_config', 'search_arguments', 'platforms', 'sign_in_site'}
SETTINGS_SITE_KEYS = {'feed', 'feed_recipe', 'feed_recipes', 'page_script', 'page_scripts',
                      'recipes', 'adapters', 'site_adapters', 'search_arguments', 'search_config', 'platforms'}


def _source_config(material):
    try:
        path = material / 'companies.yml'
        config = yaml.safe_load(path.read_text()) if path.exists() else {'companies': []}
        settings = read_json(material / 'settings.json', {})
        if not isinstance(config, dict) or not isinstance(config.get('companies', []), list) or not isinstance(settings, dict):
            raise ValueError()
        json.dumps([config, settings], allow_nan=False)
        return config, settings, path.exists()
    except (OSError, ValueError, TypeError, yaml.YAMLError) as error:
        raise Refused('MIGRATION_COMPANIES', 'Preserve and repair the source companies/settings before importing.') from error


def _platforms_present(material):
    return any((material / name).is_file() for name in ('platforms.yml', 'platforms.yaml', 'platforms.json'))


def _site_settings(settings):
    sources = settings.get('sources')
    return bool(SETTINGS_SITE_KEYS.intersection(settings) or isinstance(sources, dict)
                or isinstance(sources, list) and any(isinstance(row, dict) for row in sources))


def _staged_files(stage):
    rows = inventory(stage)
    if any(row['kind'] == 'symlink' for row in rows):
        raise Refused('MIGRATION_ADAPTERS', 'Executable adapter staging must not contain links.')
    return {row['path']: row['sha256'] for row in rows if row['kind'] == 'file'}


def _registrations(rows):
    """Normalize exact declared registration metadata, never identity or permissions."""
    from site_adapters import identifier
    if not isinstance(rows, list):
        raise Refused('MIGRATION_REGISTRATIONS', 'Provide the declared jobs registration list.')
    grouped = {}
    for row in rows:
        if (not isinstance(row, dict) or row.get('account') != 'jobs'
                or not isinstance(row.get('domains'), list) or not row['domains']
                or any(not isinstance(host, str) or not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z0-9]+', host) for host in row['domains'])
                or not isinstance(row.get('required_for'), list) or not row['required_for']
                or any(op not in ('search', 'detail', 'form', 'formfill', 'submit') for op in row['required_for'])
                or row.get('registered', True) is not True):
            raise Refused('MIGRATION_REGISTRATIONS', 'Registrations need jobs, a site key, exact declared domains and browser operations.')
        site = identifier(row.get('site'))
        value = grouped.setdefault(site, {'account':'jobs', 'site':site, 'domains':set(), 'required_for':set()})
        value['domains'].update(row['domains'])
        value['required_for'].update(row['required_for'])
    return [{**grouped[site], 'domains':sorted(grouped[site]['domains']),
             'required_for':sorted(grouped[site]['required_for'])} for site in sorted(grouped)]


def _observed_site_mapping(company, material, config):
    proposals = (company or {}).get('proposed_site_mapping', {})
    if not isinstance(proposals, dict):
        raise Refused('MIGRATION_BINDINGS', 'Observed site proposals must be a mapping.')
    for name, proposal in proposals.items():
        if (not isinstance(proposal, dict) or not isinstance(proposal.get('domains'), list) or not proposal['domains']
                or not isinstance(proposal.get('domain_evidence'), list) or not proposal['domain_evidence']
                or material is None or config is None):
            raise Refused('MIGRATION_BINDINGS', 'Observed app hosts require source-root evidence in the preview.')
        proven = set()
        for evidence in proposal['domain_evidence']:
            if (not isinstance(evidence, dict) or not isinstance(evidence.get('path'), str)
                    or type(evidence.get('company_index')) is not int or not 0 <= evidence['company_index'] < len(config.get('companies', []))):
                raise Refused('MIGRATION_BINDINGS', 'Observed host evidence must identify its source and company index.')
            from site_adapters import inside
            path = inside(material, evidence['path'])
            original = config['companies'][evidence['company_index']]
            if (not path.is_file() or path.is_symlink() or checksum(path) != evidence.get('sha256')
                    or (company.get('source_files') or {}).get(evidence['path']) != evidence.get('sha256')
                    or original.get('name') != name):
                raise Refused('MIGRATION_BINDINGS', 'Observed app host evidence differs from the exact source bytes/company.')
            if evidence.get('kind') == 'company':
                data = yaml.safe_load(path.read_text())
                index = evidence.get('index')
                if (not isinstance(data, dict) or type(index) is not int or not isinstance(data.get('companies'), list)
                        or not 0 <= index < len(data['companies']) or data['companies'][index] != original
                        or evidence.get('field') not in ('workday.host', 'careers_url')):
                    raise Refused('MIGRATION_BINDINGS', 'Company host evidence needs its original row and declared application field.')
                value = original
                for key in evidence['field'].split('.'):
                    value = value.get(key) if isinstance(value, dict) else None
            elif evidence.get('kind') == 'posting':
                data = read_json(path)
                if (Path(evidence['path']).parent != Path('data/postings') or path.suffix != '.json'
                        or not isinstance(data, dict) or data.get('company') != name
                        or evidence.get('field') not in ('url', 'apply_url', 'application_url')):
                    raise Refused('MIGRATION_BINDINGS', 'Posting host evidence needs the original company application URL.')
                value = data.get(evidence['field'])
            else:
                raise Refused('MIGRATION_BINDINGS', 'App-host evidence must be an actual company or posting record.')
            if not isinstance(value, str) or value != evidence.get('value') or any(c in value for c in '\r\n\t\0'):
                raise Refused('MIGRATION_BINDINGS', 'Observed evidence must preserve its exact source field value.')
            observed = urlsplit(value if '://' in value else 'https://' + value)
            if (observed.scheme != 'https' or observed.username or observed.password
                    or observed.hostname != evidence.get('domain') or evidence['domain'] not in proposal['domains']):
                raise Refused('MIGRATION_BINDINGS', 'Observed host evidence must be a declared HTTPS application host.')
            proven.add(evidence['domain'])
        if proven != set(proposal['domains']):
            raise Refused('MIGRATION_BINDINGS', 'Every proposed application host needs its own source evidence.')
    return proposals


def _base_binding_state(base, company, stage, site_mapping, *, material=None, config=None):
    """Cover only exact missing-domain reader items; retain the original receipt."""
    pending = base.get('pending', []) if base else []
    if not isinstance(pending, list) or any(not isinstance(row, dict) for row in pending):
        raise Refused('MIGRATION_BINDINGS', 'Base pending entries must identify their source modules.')
    proofs = company.get('resolved_base_bindings', []) if company else []
    if not isinstance(proofs, list):
        raise Refused('MIGRATION_BINDINGS', 'Resolved bindings must be an explicit list.')
    canonical = company.get('companies', {}).get('companies', []) if company else []
    sources = {row['path']:row['sha256'] for row in (base or {}).get('source', {}).get('files', [])}
    explicit = {} if site_mapping is None else site_mapping
    observed = _observed_site_mapping(company, material, config)
    covered = set()
    namespaces = {}
    from site_adapters import SiteAdapters, inside
    for proof in proofs:
        if not isinstance(proof, dict) or type(proof.get('index')) is not int or not 0 <= proof['index'] < len(canonical):
            raise Refused('MIGRATION_BINDINGS', 'A resolved reader needs its exact original company index.')
        row = canonical[proof['index']]
        requested = explicit.get(row['name'], {})
        chosen = requested if isinstance(requested, dict) and 'domains' in requested else observed.get(row['name'], requested)
        reader = proof.get('reader')
        if (not isinstance(chosen, dict) or not isinstance(chosen.get('domains'), list) or len(chosen['domains']) != 1
                or proof.get('domains') != chosen['domains'] or not isinstance(proof.get('source'), str) or proof['source'] not in sources
                or proof.get('source_sha256') != sources[proof['source']]
                or proof.get('adapter') != row.get('adapter') or proof.get('login') != row.get('login')
                or proof.get('site') != row.get('login') or proof.get('adapter_company') != row.get('adapter_company')
                or proof.get('command_site') != chosen.get('command_site', row.get('adapter_company'))
                or not isinstance(proof.get('required_for'), list) or any(not isinstance(op, str) for op in proof['required_for']) or sorted(proof['required_for']) != ['form', 'formfill', 'submit']
                or not isinstance(reader, dict) or not isinstance(reader.get('sha256'), str)):
            raise Refused('MIGRATION_BINDINGS', 'A reader binding must match explicit app hosts, company namespace and exact source bytes.')
        file = inside(stage, reader.get('path'))
        if not file.is_file() or checksum(file) != reader['sha256']:
            raise Refused('MIGRATION_BINDINGS', 'A generated reader template differs from the binding proof.')
        described = SiteAdapters(stage).describe(row['adapter'], company=row['adapter_company'])
        actual_reader = described.get('reader') or {}
        if (actual_reader.get('sha256') != reader['sha256'] or
                actual_reader.get('path') != str(file)):
            raise Refused('MIGRATION_BINDINGS', 'The proven template must be the effective company reader.')
        if described.get('login') != proof['login']:
            raise Refused('MIGRATION_BINDINGS', 'Effective company login differs from its binding proof.')
        for operation in proof['required_for']:
            command = described['commands'].get(operation, {})
            if (command.get('site') != proof['command_site'] or command.get('domain') != proof['domains'][0]
                    or command.get('transport', 'sign-in') != 'sign-in' or command.get('browser') is False):
                raise Refused('MIGRATION_BINDINGS', 'Generated browser commands do not match the proven namespace and origin.')
        previous = namespaces.setdefault(proof['command_site'], proof['index'])
        if previous != proof['index']:
            raise Refused('MIGRATION_BINDINGS', 'Company browser namespaces must be unique even when login aliases are shared.')
        key = (proof['source'], proof['adapter'], proof['index'])
        if key in covered:
            raise Refused('MIGRATION_BINDINGS', 'A source/company binding must be unambiguous.')
        covered.add(key)
    unresolved, notes_only = [], []
    from site_adapters import pending_site
    for item in pending:
        required = [index for index,row in enumerate(canonical) if row.get('adapter') == item.get('site')]
        if (item.get('reason') == 'Missing verified domain' and required and
                all((item.get('source'), item.get('site'), index) in covered for index in required)):
            continue
        site = pending_site(item)
        # Q13b: a helper that cannot be code stays as knowledge in its adapter's notes; the worker does that step.
        if (item.get('definitions') and item.get('reason') != 'Missing verified domain' and site
                and (stage / site / 'career.json').is_file()
                and '## Not ported from the harness' in (stage / site / 'NOTES.md').read_text()):
            notes_only.append(dict(item, notes=site + '/NOTES.md'))
            continue
        unresolved.append(item)
    # Live read/fill/guard checks are the proving run's work (Q15): recorded, never treated as proved.
    checks = (base or {}).get('binding_checks', [])
    deferred = [check for check in checks if check.get('status') != 'verified' or
                check.get('capability') != 'operable' or check.get('readability') == 'deferred']
    if base and base.get('complete') is not True and not pending and not checks:
        unresolved.append({'reason':'Base converter did not prove completion.'})
    return {'unresolved_base_pending':unresolved, 'resolved_base_bindings':proofs,
            'notes_only':notes_only, 'deferred_live_checks':deferred}


def _convert_adapters(material, tools, stage, config, settings, companies_present, *, templates=None, site_mapping=None,
                      binding_catalog=None):
    base = None
    if tools is not None:
        from site_adapter_import import convert
        catalog_option = {} if binding_catalog is None else {'binding_catalog':copy.deepcopy(binding_catalog)}
        base = convert(tools, stage, **catalog_option)
        if not isinstance(base, dict) or base.get('files') != _staged_files(stage):
            raise Refused('MIGRATION_ADAPTERS', 'Site converter files differ from its receipt.')
    company = None
    if companies_present or _site_settings(settings) or _platforms_present(material):
        from site_company_import import convert_companies
        company = convert_companies(copy.deepcopy(dict(config, settings=settings)), stage, source_root=material,
                                    templates=copy.deepcopy(templates), site_mapping=copy.deepcopy(site_mapping))
        if (not isinstance(company, dict) or not isinstance(company.get('companies'), dict)
                or not isinstance(company.get('company_mapping'), list) or not isinstance(company.get('files'), dict)
                or 'settings' in company and not isinstance(company['settings'], dict)):
            raise Refused('MIGRATION_COMPANIES', 'Company conversion returned no canonical config and mapping receipt.')
        if company.get('complete') is True:
            canonical = company['companies'].get('companies', [])
            original = config.get('companies', [])
            mapping = company['company_mapping']
            if (not isinstance(canonical, list) or len(canonical) != len(original)
                    or any(not isinstance(row, dict) or type(row.get('index')) is not int for row in mapping)
                    or sorted(row['index'] for row in mapping) != list(range(len(original)))
                    or any(not isinstance(row, dict) or SITE_KEYS.intersection(row) for row in canonical)):
                raise Refused('MIGRATION_COMPANIES', 'Every company needs a canonical mapping without legacy site code.')
            for row in mapping:
                index = row['index']
                if (any(row.get(key) != canonical[index].get(key) for key in ('name', 'login', 'adapter', 'adapter_company'))
                        or row.get('name') != original[index].get('name')
                        or not isinstance(row.get('source_sha256'), str) or not re.fullmatch(r'[0-9a-f]{64}', row['source_sha256'])
                        or row.get('pending') or row.get('binding_pending')):
                    raise Refused('MIGRATION_COMPANIES', 'Canonical company bindings must match their complete source mapping.')
            if 'settings' not in company and _site_settings(settings):
                raise Refused('MIGRATION_COMPANIES', 'Legacy site settings require an explicit cleaned settings receipt.')
    staged = _staged_files(stage)
    postings = _site_bindings(material, _source_postings(material),
                              {'company_conversion': company, 'files': staged})
    starters = _starter_adapters(stage, postings)
    final = _staged_files(stage)
    declared = dict(base['files'] if base else {})
    if company:
        declared.update(company['files'])
    declared.update(starters)
    if declared != final:
        raise Refused('MIGRATION_BYTES', 'Combined company/site file hashes differ from private staging.')
    registrations = []
    if company:
        for row in [*company['company_mapping'], *company.get('platform_mapping', [])]:
            if not isinstance(row, dict):
                raise Refused('MIGRATION_COMPANIES', 'Company mappings must be objects.')
            declared = row.get('registration_needs', [])
            if not isinstance(declared, list):
                raise Refused('MIGRATION_REGISTRATIONS', 'Company registration needs must be a list.')
            registrations.extend(need for need in declared if need.get('domains'))
    # Also inspect effective company layers, including inherited browser commands.
    if company and company.get('complete') is True:
        from site_adapters import SiteAdapters
        for row in company['companies'].get('companies', []):
            if row.get('adapter'):
                described = SiteAdapters(stage).describe(row['adapter'], company=row.get('adapter_company'))
                registrations.extend(described.get('registration_needs', []))
    bindings = _base_binding_state(base, company, stage, site_mapping, material=material, config=config)
    # Platform-only protected searches also need exact site registration metadata.
    used = {row.get('adapter') for row in (company or {}).get('companies', {}).get('companies', [])}
    binding_pending = []
    from site_adapters import SiteAdapters
    for manifest in stage.glob('*/career.json'):
        if manifest.parent.name in used:
            continue
        described = SiteAdapters(stage).describe(manifest.parent.name)
        for need in described.get('registration_needs', []):
            if need.get('domains'):
                registrations.append(need)
            else:
                binding_pending.append({'source':manifest.relative_to(stage).as_posix(), 'site':need.get('site'),
                                        'required_for':need.get('required_for'), 'reason':'Missing declared browser origin',
                                        'code':'BINDING_PENDING'})
    complete = (not bindings['unresolved_base_pending'] and not binding_pending
                and (company is None or company.get('complete') is True and not company.get('pending')))
    cadence = (company or {}).get('platform_settings', {}).get('cadence', {})
    if not isinstance(cadence, dict):
        raise Refused('MIGRATION_SETTINGS', 'Preserved source cadence must be an exact mapping.')
    source_selections = _platform_selections(company, settings)
    intake_choices, channel_holds = _source_channels(company, settings, source_selections)
    audit = {'companies':len((company or {}).get('company_mapping', [])),
             'platforms':len((company or {}).get('platform_mapping', [])),
             'limitations':len((company or {}).get('limitations', [])),
             'source_cadence_keys':list(cadence), 'source_cadence_sha256':digest(cadence),
             'source_selections':len(source_selections or []), 'source_selections_sha256':digest(source_selections),
             'intake_channel_choices':len(intake_choices), 'source_channel_holds':len(channel_holds)}
    return {'conversion':base, 'company_conversion':company, 'files':final, **bindings, 'audit':audit,
            'site_bindings':postings,
            'source_selections':source_selections,
            'intake_channel_choices':intake_choices, 'source_channel_holds':channel_holds,
            'binding_pending':binding_pending, 'complete':complete,
            'registration_needs':_registrations(registrations)}


def _adapter_preview(material, tools, config, settings, companies_present, *, templates=None, site_mapping=None,
                     binding_catalog=None):
    root = _safe_root(Path.home() / '.opencli/clis')
    with tempfile.TemporaryDirectory(prefix='career-import-preview-') as scratch:
        receipt = _convert_adapters(material, tools, Path(scratch), config, settings, companies_present,
                                    templates=templates, site_mapping=site_mapping, binding_catalog=binding_catalog)
    targets = {}
    for relative in receipt['files']:
        path = _safe_root(root / relative)
        if not path.is_relative_to(root) or (path.exists() and not path.is_file()):
            raise Refused('MIGRATION_ADAPTERS', 'Invalid adapter publication path.')
        targets[relative] = {'sha256': checksum(path), 'mode': stat.S_IMODE(path.stat().st_mode)} if path.exists() else None
    return {**receipt, 'source_tools':tools.relative_to(material).as_posix() if tools is not None else None,
            'targets':targets}


def _settings_changes(current, original, cleaned):
    result = dict(current)
    for key in original.keys() - cleaned.keys():
        result.pop(key, None)
    for key, value in cleaned.items():
        if key not in original or value != original[key]:
            if isinstance(value, dict) and isinstance(original.get(key), dict) and isinstance(result.get(key), dict):
                result[key] = _settings_changes(result[key], original[key], value)
            else:
                result[key] = value
    return result


def _platform_selections(company, settings):
    """Included legacy platforms are choices; optional backend advertisements are not."""
    if 'sources' in settings or not (company or {}).get('platform_mapping'):
        return None
    from site_adapters import identifier
    selected = []
    for row in company['platform_mapping']:
        if (not isinstance(row, dict) or not isinstance(row.get('name'), str) or not row['name']
                or type(row.get('enabled')) is not bool or not isinstance(row.get('channel'), str)):
            raise Refused('MIGRATION_SOURCES', 'Platform choices need their original name, enabled choice and method.')
        selected.append({'name':row['name'], 'adapter':identifier(row.get('adapter')),
                         'enabled':row['enabled'], 'channel':row['channel']})
    return selected


def _source_channels(company, settings, selections):
    """Preview read/intake continuity without overriding an explicit intake choice."""
    if selections is None:
        return {}, []
    channels = settings.get('intake_channels', {})
    if not isinstance(channels, dict):
        raise Refused('MIGRATION_SOURCES', 'Preserve and review the existing intake channel settings.')
    choices, holds = {}, []
    for selected, row in zip(selections, company['platform_mapping']):
        if not selected['enabled'] or row.get('capabilities', {}).get('search', {}).get('status') != 'implemented':
            continue
        channel = runtime.slug(selected['channel'])
        if channel not in channels:
            choices[channel] = {'enabled':True}
        elif not isinstance(channels[channel], dict):
            raise Refused('MIGRATION_SOURCES', 'Preserve and review an invalid intake channel setting.')
        elif channels[channel].get('enabled') is not True:
            holds.append({'name':selected['name'], 'adapter':selected['adapter'], 'channel':channel,
                          'code':'SOURCE_INTAKE_CHOICE', 'blocking':False,
                          'reason':'Preserved explicit intake setting holds this source until the person enables its channel.'})
    return choices, holds


def _apply_company_config(stage, receipt, original_settings):
    company = receipt.get('company_conversion')
    if company is None:
        return
    write_text(stage / 'companies.yml', yaml.safe_dump(company['companies'], sort_keys=False, allow_unicode=True))
    current = read_json(stage / 'settings.json', {})
    if 'settings' in company:
        current = _settings_changes(current, original_settings, company['settings'])
    if receipt.get('source_selections') is not None:
        current['sources'] = copy.deepcopy(receipt['source_selections'])
    if receipt.get('intake_channel_choices'):
        channels = current.setdefault('intake_channels', {})
        for channel, choice in receipt['intake_channel_choices'].items():
            channels[channel] = dict(channels.get(channel, {}), **copy.deepcopy(choice))
    cadence = company.get('platform_settings', {}).get('cadence', {})
    if cadence:
        if current.get('source_cadence') not in (None, cadence):
            raise Refused('MIGRATION_SETTINGS', 'Source cadence choices conflict; preserve both and review before switching.')
        current['source_cadence'] = copy.deepcopy(cadence)
    if receipt['registration_needs']:
        current['account'] = 'jobs'
    write_json(stage / 'settings.json', current)


def _registration_proof(needs, carry):
    if not needs:
        return []
    actual = _registrations(carry.get('registrations'))
    if actual != needs:
        raise Refused('MIGRATION_REGISTRATIONS', 'Carry must prove exactly the previewed jobs site/domain registrations before switching. Registration is not signed-in identity or submit permission.')
    return actual


@dataclass
class MigrationOperations:
    """Every external effect has a rollback entrance; callbacks receive context only.

    Results are JSON objects with ok=True (readiness uses the screens contract).
    Rollback must retain new mail/submit/browser evidence and never replay effects.
    """
    quiesce: object
    carry: object
    switch: object
    health: object
    rollback: object
    readiness: object = None


def _copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if source.is_symlink():
        target.symlink_to(os.readlink(source))
    elif source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True, symlinks=True)
    else:
        shutil.copy2(source, target)


def _verify(source, backup, expected):
    # Compare bytes and directory counts, not just a tarball's checksum.
    source_observation=inventory(source)
    if source_observation != expected:
        raise Refused('MIGRATION_BYTES', 'Source or backup bytes changed; preserve this attempt and preview again.')
    backup_observation=inventory(backup)
    if backup_observation != expected:
        raise Refused('MIGRATION_BYTES', 'Source or backup bytes changed; preserve this attempt and preview again.')
    return dict(source_observation=source_observation,backup_observation=backup_observation)


def _legacy_intents(raw):
    result = []
    for file in (raw / 'applications').rglob('submit-intent.json'):
        try:
            value = read_json(file)
        except (OSError, ValueError) as error:
            raise Refused('MIGRATION_RECORD', 'Preserve and inspect an unreadable submission tombstone.') from error
        if not isinstance(value, dict):
            raise Refused('MIGRATION_RECORD', 'Submission tombstones must be objects; preserve them for review.')
        result.append((file.relative_to(raw).as_posix(), value))
    return result


# A degree requirement such as "pursuing a degree in Robotics, Computer Science" ends in this clause.
_EDUCATION_CLAUSE = re.compile(
    r"(?i)\b(?:degrees?|ph\.?\s?d\.?|doctorate|doctoral|master(?:['’]?s)?|bachelor(?:['’]?s)?|b\.\s?s\.?|m\.\s?s\.?"
    r"|programs?|programme|major(?:ing)?|field of study|studies)(?=\W)[^\n]{0,50}?\bin\s+$")


def _misparsed_location(rec):
    """True when the saved location is only ever a field-of-study list in the saved posting text."""
    location = rec.get('location')
    if not isinstance(location, str) or not location.strip():
        return False
    posting = rec.get('posting') if isinstance(rec.get('posting'), dict) else {}
    found = []
    for text in (posting.get('description'), posting.get('degree'), rec.get('description')):
        if isinstance(text, str):
            for match in re.finditer(re.escape(location), text):
                found.append(bool(_EDUCATION_CLAUSE.search(text[max(0, match.start() - 160):match.start()])))
    return bool(found) and all(found)


DAILY_STAGES = ('gather', 'intake', 'scan', 'filter', 'curate', 'mail', 'remind')
DAILY_RUN_KEYS = {'at', 'timezone', 'interval_seconds', 'retry_seconds', 'enabled', *DAILY_STAGES}
MAIL_KEYS = {'at', 'timezone', 'interval_seconds', 'retry_seconds', 'enabled', 'query', 'immediate_categories'}
CHOICE_KEYS = ('daily_target', 'resume_pdf', 'resume', 'resume_mode', 'review_mode', 'one_tap_drafts', 'locations', 'daily_run', 'mail',
               'answers', 'roles')
ROLE_CHOICE_KEYS = {'app', 'model', 'reasoning_effort', 'count', 'enabled'}
# A saved answer he gave: the exact form question, his answer, and who it is for: everyone (person),
# one company (employer) or one application. `given` records where and when he gave it.
ANSWER_KEYS = {'question', 'value', 'scope', 'company', 'posting_id', 'given'}
ANSWER_SCOPES = {'person': (), 'employer': ('company',), 'application': ('posting_id',)}


def _launch_agents(script):
    """Installed launchd agents that run this source's script (read only; never loaded or changed)."""
    import plistlib
    rows = []
    for path in sorted((Path.home() / 'Library/LaunchAgents').glob('*.plist')):
        try:
            with path.open('rb') as stream:
                value = plistlib.load(stream)
        except Exception:  # An unreadable agent proposes nothing; it is never repaired here.
            continue
        if isinstance(value, dict) and str(script) in [str(arg) for arg in value.get('ProgramArguments') or []]:
            rows.append((path, value))
    return rows


def _schedule_origins(material):
    """The harness's own run and mail times, from the launchd agents that ran its scripts."""
    from schedule import local_zone
    found = {}
    for path, agent in _launch_agents(material / 'daily-run/run.sh'):
        when = agent.get('StartCalendarInterval')
        if (isinstance(when, dict) and set(when) == {'Hour', 'Minute'} and type(when['Hour']) is int
                and type(when['Minute']) is int and 0 <= when['Hour'] < 24 and 0 <= when['Minute'] < 60):
            found['daily_run'] = dict(value={'at': '%02d:%02d' % (when['Hour'], when['Minute']), 'timezone': local_zone(),
                                             'interval_seconds': 86400},
                                      origin=str(path), reason='launchd ran the harness daily run at this local time '
                                      'every day; the timezone is this computer\'s, which launchd uses.')
    for path, agent in _launch_agents(material / 'tools/run_gmail_watch.sh'):
        interval = agent.get('StartInterval')
        if type(interval) is int and interval > 0:
            found['mail'] = dict(value={'interval_seconds': interval}, origin=str(path),
                                 reason='launchd ran the harness mail watcher this often.')
    return found


def _choices(choices):
    """Explicit importer choices; a present null declines the derived proposal."""
    if choices is None:
        return {}
    if not isinstance(choices, dict) or set(choices) - set(CHOICE_KEYS):
        raise Refused('MIGRATION_OPTIONS', 'Import choices take ' + ', '.join(CHOICE_KEYS) + ' only.')
    for key, allowed in (('daily_run', DAILY_RUN_KEYS), ('mail', MAIL_KEYS)):
        value = choices.get(key)
        if value is None:
            continue
        if not isinstance(value, dict) or set(value) - allowed:
            raise Refused('MIGRATION_OPTIONS', key + ' takes ' + ', '.join(sorted(allowed)) + '.')
        if any(type(value[flag]) is not bool for flag in value if flag == 'enabled' or flag in DAILY_STAGES):
            raise Refused('MIGRATION_OPTIONS', key + ' switches are true or false.')
        from schedule import cadence
        cadence({name: value[name] for name in ('at', 'timezone', 'interval_seconds', 'retry_seconds') if name in value})
    target = choices.get('daily_target')
    if target is not None and (type(target) is not int or target < 1):
        raise Refused('MIGRATION_OPTIONS', 'Choose a positive daily target, or null for none.')
    for key in ('resume_pdf', 'resume'):
        value = choices.get(key)
        if value is not None and (not isinstance(value, str) or not value or Path(value).is_absolute() or '..' in Path(value).parts):
            raise Refused('MIGRATION_OPTIONS', 'Name a resume file by its path inside the source folder.')
    from onboarding import CV_STRATEGIES
    if choices.get('resume_mode') is not None and choices['resume_mode'] not in CV_STRATEGIES:
        raise Refused('MIGRATION_OPTIONS', 'Choose a CV strategy: ' + ', '.join(CV_STRATEGIES) + '.')
    if choices.get('review_mode') is not None and choices['review_mode'] not in ('one_tap', 'two_tap'):
        raise Refused('MIGRATION_OPTIONS', 'Choose one_tap or two_tap; a moved user keeps the tap mode they chose.')
    if choices.get('one_tap_drafts') is not None and choices['one_tap_drafts'] not in ('person', 'reviewer'):
        raise Refused('MIGRATION_OPTIONS', 'one_tap_drafts is person (long drafts held for him) or reviewer.')
    roles = choices.get('roles') or {}
    from roles import ROLE_NAMES
    if (not isinstance(roles, dict) or set(roles) - set(ROLE_NAMES)
            or any(not isinstance(row, dict) or not row or set(row) - ROLE_CHOICE_KEYS
                   or row.get('app') not in (None, 'claude', 'codex') for row in roles.values())):
        raise Refused('MIGRATION_OPTIONS', 'Role choices map a role (' + ', '.join(ROLE_NAMES) + ') to its app (claude or codex), '
                                           'model, reasoning_effort and optional count or enabled.')
    locations = choices.get('locations', {})
    if not isinstance(locations, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not v.strip() or len(v) > 200
                                              for k, v in locations.items()):
        raise Refused('MIGRATION_OPTIONS', 'Location corrections map a posting id to its location text.')
    answers = choices.get('answers', [])
    if not isinstance(answers, list):
        raise Refused('MIGRATION_OPTIONS', 'Saved answers are a list of {question, value, scope} choices.')
    from workflow import AUTH_FACT, normalize
    seen = set()
    for row in answers:
        if (not isinstance(row, dict) or set(row) - ANSWER_KEYS or row.get('scope') not in ANSWER_SCOPES
                or any(not isinstance(row.get(key), str) or not row[key].strip() or len(row[key]) > 2000
                       for key in ('question', 'value', *ANSWER_SCOPES[row['scope']]))
                or any(key in row for key in ('company', 'posting_id') if key not in ANSWER_SCOPES[row['scope']])
                or row.get('given') is not None and not isinstance(row['given'], str)):
            raise Refused('MIGRATION_OPTIONS', 'Each saved answer names its form question, value and scope: person, '
                                               'employer with company, or application with posting_id.')
        if AUTH_FACT.search(row['question']):
            raise Refused('MIGRATION_OPTIONS', 'A work-authorization answer depends on the job\'s country; answer it in Questions.')
        identity = (normalize(row['question']), row['scope'], row.get('company') or row.get('posting_id'))
        if identity in seen:
            raise Refused('MIGRATION_OPTIONS', 'Give each question one saved answer per scope: ' + row['question'])
        seen.add(identity)
    return choices


def _source_relative(source, value):
    """A harness path (absolute inside the source, or relative to it) as a source-relative path."""
    if not isinstance(value, str) or not value:
        return None
    path = Path(value).expanduser()
    if path.is_absolute():
        path = path.resolve()
        return path.relative_to(source).as_posix() if path.is_relative_to(source) else None
    return None if '..' in path.parts else path.as_posix()


def _latex_closure(root, relative, known, depth=0):
    """Source-relative files a LaTeX document reads through \\input or \\include, in reading order."""
    if depth > 10 or relative not in known:
        raise Refused('MIGRATION_RESUME', 'Review the chosen LaTeX CV: an input is missing or nested too deeply: ' + relative)
    rows = [relative]
    for line in (root / relative).read_text(encoding='utf-8').splitlines():
        code = re.split(r'(?<!\\)%', line, maxsplit=1)[0]
        for name in re.findall(r'\\(?:input|include)\{([^}]+)\}', code):
            child = Path(relative).parent / name.strip()
            child = child if child.suffix else child.with_suffix('.tex')
            child = Path(os.path.normpath(child))
            if child.is_absolute() or '..' in child.parts:
                raise Refused('MIGRATION_RESUME', 'A LaTeX CV input reaches outside the source folder: ' + name)
            rows += [row for row in _latex_closure(root, child.as_posix(), known, depth + 1) if row not in rows]
    return rows


def _latex_text(root, relative, depth=0):
    """The document with each input written in place, so the drafter reads the whole CV."""
    out = []
    for line in (root / relative).read_text(encoding='utf-8').splitlines(keepends=True):
        code = re.split(r'(?<!\\)%', line, maxsplit=1)[0]
        match = re.search(r'\\(?:input|include)\{([^}]+)\}', code)
        if not match or depth > 10:
            out.append(line)
            continue
        child = Path(os.path.normpath(Path(relative).parent / match.group(1).strip()))
        child = child if child.suffix else child.with_suffix('.tex')
        out.append(line[:match.start()] + '\n' + _latex_text(root, child.as_posix(), depth + 1).rstrip('\n') + '\n' + line[match.end():])
    return ''.join(out)


def _harness_tap_mode(material):
    """The tap mode the person used in the harness: its daily list was approved with one tap (Q7a).

    A moved user keeps that mode; the two-tap learning start is for new users. Only the harness's own
    daily-list tool is evidence; without it nothing is proposed."""
    tool = material / 'tools/daily.py'
    try:
        head = tool.read_text(encoding='utf-8', errors='replace')[:2000] if tool.is_file() else ''
    except OSError:
        head = ''
    if 'one tap' not in head.lower():
        return None
    return dict(value='one_tap', origin='harness/tools/daily.py',
                reason='The harness daily list was approved with one tap; a moved user keeps the tap mode they chose. '
                       'Choose review_mode in the import choices to change it.')


def _settings_choices(source, material, harness, files, mappings, records, choices):
    """Settings the import would write, each with where it came from. Nothing here is a hidden default."""
    known = {row['path'] for row in files if row['kind'] == 'file'}
    current = read_json(material / 'settings.json', {}) if (material / 'settings.json').is_file() else {}
    current = current if isinstance(current, dict) else {}
    plan = {}
    volume = material / 'volume.yml'
    if harness and current.get('daily_target') is None and volume.is_file():
        try:
            config = yaml.safe_load(volume.read_text())
            channels = config.get('channels') if isinstance(config, dict) else None
            caps = {name: row['max'] for name, row in channels.items()
                    if isinstance(row, dict) and type(row.get('max')) is int and row['max'] >= 0} if isinstance(channels, dict) else {}
        except (yaml.YAMLError, OSError, AttributeError):
            caps = {}
        if caps and sum(caps.values()) >= 1:
            plan['daily_target'] = dict(value=sum(caps.values()), origin='harness/volume.yml', channels=caps,
                reason='volume.yml ramps each channel from start by step a day up to max; /jobs keeps one daily target '
                       'with no ramp, so it takes the total the ramp reaches (the sum of every channel\'s max).')
    mode = _harness_tap_mode(material) if harness and current.get('review_mode') is None else None
    if mode:
        plan['review_mode'] = mode
    used = sorted({value for value in (_source_relative(source, (rec.get('materials') or {}).get('resume_source'))
                                       for rec in records) if value})
    if harness and not current.get('resume_pdf') and len(used) == 1 and used[0] in known and used[0].lower().endswith('.pdf'):
        count = sum(1 for rec in records if (rec.get('materials') or {}).get('resume_source'))
        plan['resume_pdf'] = dict(value=used[0], origin='postings materials.resume_source',
                                  reason=f'Every one of the {count} applications that records its CV used this file.')
        log = Path(used[0]).with_suffix('.log').as_posix()
        if not current.get('resume') and log in known:
            head = (source / log).read_text(encoding='utf-8', errors='replace').splitlines()[:20]
            driver = next((line[2:].strip() for line in head if line.startswith('**') and line.strip().endswith('.tex')), None)
            driver = (Path(used[0]).parent / driver).as_posix() if driver and '/' not in driver else None
            if driver in known:
                plan['resume'] = dict(value=driver, origin=log,
                                      reason='The LaTeX log beside that PDF names the document it was built from.')
    if harness:
        plan.update(_schedule_origins(material))
    for key in ('daily_run', 'mail'):
        if choices.get(key) is not None:
            derived = (plan.get(key) or {}).get('value') or {}
            plan[key] = dict(value={**derived, **choices[key]}, origin='explicit choice',
                             **({'derived': plan[key]} if key in plan else {}))
        elif key in choices:
            plan.pop(key, None)
    for key in ('daily_target', 'resume_pdf', 'resume', 'resume_mode', 'review_mode', 'one_tap_drafts'):
        if key in choices:
            plan[key] = dict(value=choices[key], origin='explicit choice')
            if choices[key] is None:
                plan[key]['reason'] = 'Declined; the setting stays as imported.'
    if choices.get('answers'):
        plan['answers'] = _answer_choices(source, harness, records, choices['answers'])
    if choices.get('roles'):
        # Q19a: the person's own explicit choice of app, model and effort per role; the import never picks them itself.
        plan['roles'] = dict(value=copy.deepcopy(choices['roles']), origin='explicit choice',
                             reason='Confirmed by the person for the move; each role is saved through the role catalog.')
    for key in ('resume_pdf', 'resume'):
        value = (plan.get(key) or {}).get('value')
        if value is None:
            continue
        if value not in known or _mapped_relative({'mappings': mappings}, Path(value)) is None:
            raise Refused('MIGRATION_RESUME', 'The chosen ' + key + ' is not an imported source file: ' + value)
        if key == 'resume':
            if value.endswith('.tex'):
                plan[key]['inputs'] = _latex_closure(source, value, known)
            else:
                try:
                    (source / value).read_text(encoding='utf-8')
                except UnicodeError as error:
                    raise Refused('MIGRATION_RESUME', 'The resume setting needs UTF-8 text, such as the CV\'s LaTeX source.') from error
    return plan


def _answer_choices(source, harness, records, answers):
    """His saved answers, each with the source questions it settles and whether it adds or replaces an answer."""
    from workflow import normalize
    from workspace import Workspace
    questions = Workspace(source).records('questions') if harness and (source / 'harness/data/questions').is_dir() else []
    companies = {rec.get('company') for rec in records}
    company = {rec['id']: rec.get('company') for rec in records}
    effects = []
    for row in answers:
        if row['scope'] == 'employer' and row['company'] not in companies:
            raise Refused('MIGRATION_OPTIONS', 'A saved answer names a company the source does not have: ' + row['company'])
        if row['scope'] == 'application' and row['posting_id'] not in company:
            raise Refused('MIGRATION_OPTIONS', 'A saved answer names a posting the source does not have: ' + row['posting_id'])
        settles = []
        for q in questions:
            asked = (q.get('applies_to') or {}).get('form_question') if isinstance(q.get('applies_to'), dict) else None
            pid = q.get('posting_id') or (q.get('applies_to') or {}).get('posting_id')
            # A harness question names the form question in its own words around it, or exactly in applies_to.
            text = normalize(' '.join(str(q.get(key) or '') for key in ('title', 'question')))
            if (normalize(asked) != normalize(row['question']) and normalize(row['question']).rstrip('?') not in text
                    or row['scope'] == 'employer' and company.get(pid) != row['company']
                    or row['scope'] == 'application' and pid != row['posting_id']):
                continue
            settles.append(dict(id=q.get('id'), posting_id=pid, status=q.get('status'), answer=q.get('answer')))
        earlier = {str(q['answer']) for q in settles if q['answer'] not in (None, '')}
        effects.append(dict(row, applies_to={'person': 'every application', 'employer': row.get('company'),
                                             'application': row.get('posting_id')}[row['scope']],
                            action=('replaces ' + ', '.join(sorted(earlier)) if earlier - {row['value']} else
                                    'keeps the same answer' if earlier else 'adds'),
                            source_questions=settles))
    return dict(value=copy.deepcopy(answers), origin='explicit choice', effects=effects,
                reason='Saved before the re-check, so live applications use them and Questions does not ask them again. '
                       'They replace an answer the move would carry for the same question.')


def _apply_settings_choices(stage, plan, raw):
    chosen = plan.get('settings_choices') or {}
    if not chosen:
        return
    settings = read_json(stage / 'settings.json', {})
    if chosen.get('daily_target', {}).get('value') is not None:
        settings['daily_target'] = chosen['daily_target']['value']
        settings['daily_run'] = {**settings.get('daily_run', {}), 'target': chosen['daily_target']['value']}
    if chosen.get('resume_pdf', {}).get('value') is not None:
        settings['resume_pdf'] = _mapped_relative(plan, Path(chosen['resume_pdf']['value'])).as_posix()
    if chosen.get('resume', {}).get('value') is not None:
        row = chosen['resume']
        if len(row.get('inputs') or []) > 1:
            # One readable file for the drafter; the LaTeX originals stay in resume/legacy.
            target = Path('resume/imported') / Path(row['value']).name
            write_text(stage / target, _latex_text(raw, row['value']))
        else:
            target = _mapped_relative(plan, Path(row['value']))
        settings['resume'] = target.as_posix()
    for key in ('resume_mode', 'review_mode', 'one_tap_drafts'):
        if chosen.get(key, {}).get('value') is not None:
            settings[key] = chosen[key]['value']
    for key in ('daily_run', 'mail'):
        if chosen.get(key, {}).get('value'):
            settings[key] = {**(settings.get(key) or {}), **chosen[key]['value']}
    write_json(stage / 'settings.json', settings)
    if chosen.get('roles', {}).get('value'):
        from roles import RoleCatalog
        for name, values in chosen['roles']['value'].items():
            RoleCatalog(stage, read_json(stage / 'settings.json', {})).configure(name, values, confirmed=True)


def _question_transformations(records, questions):
    """What the move does to the old questions: every one retires; answers move; live applications are re-checked."""
    from question_recheck import before
    # Source records carry the harness status; the move reads it as the legacy status.
    legacy = {pid: dict(rec, career_import={'legacy_status': rec.get('status')}, status='new') for pid, rec in records.items()}
    return dict(before(questions, legacy), retire='every question moves to private history; Questions starts clean',
                recheck='each live application is re-checked and asks only what is still needed (' + 'question_recheck.py)')


def _routing_rules(material):
    """The harness's own application routing (detect_ats in tools/apply.py), read from its syntax tree as data.

    Only `if <literal> in url` and `if re.search(<literal>, url)` tests (joined by `or`) that return a literal
    name are kept; anything else is skipped. No harness code runs.
    """
    import ast
    path = material / 'tools/apply.py'
    if not path.is_file():
        return []
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, UnicodeError, OSError):
        return []
    function = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'detect_ats'), None)
    rules = []
    for node in function.body if function else []:
        if (not isinstance(node, ast.If) or len(node.body) != 1 or not isinstance(node.body[0], ast.Return)
                or not isinstance(node.body[0].value, ast.Constant) or not isinstance(node.body[0].value.value, str)):
            continue
        tests = node.test.values if isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.Or) else [node.test]
        matches = []
        for test in tests:
            if (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.In)
                    and isinstance(test.left, ast.Constant) and isinstance(test.left.value, str)):
                matches.append({'contains': test.left.value})
            elif (isinstance(test, ast.Call) and isinstance(test.func, ast.Attribute) and test.func.attr == 'search'
                    and isinstance(test.func.value, ast.Name) and test.func.value.id == 're' and test.args
                    and isinstance(test.args[0], ast.Constant) and isinstance(test.args[0].value, str)):
                try:
                    re.compile(test.args[0].value)
                except re.error:
                    break
                matches.append({'regex': test.args[0].value})
            else:
                break
        else:
            rules.append({'name': node.body[0].value.value, 'any': matches})
    return rules


def _route(rules, url):
    text = (url or '').lower() if isinstance(url, str) else ''
    for rule in rules:
        if any(('contains' in m and m['contains'] in text) or ('regex' in m and re.search(m['regex'], text))
               for m in rule['any']):
            return rule['name']
    return None


def _is_competition(rec):
    return rec.get('kind') == 'competition' or isinstance(rec.get('competition'), dict)


def _site_bindings(material, records, adapters):
    """Bind each job posting to its OpenCLI adapter and sign-in site, from the person's own harness data.

    Precedence: the posting's application URL routed by the harness's own rules (or the posting's recorded
    apply_ats), then its companies.yml row. A company row is used whole when it agrees with that route.
    """
    if not adapters or not records:
        return {'bound': {}, 'new_adapters': [], 'rules': []}
    from site_adapters import identifier
    def _slug(value):  # The company converter's login rule.
        text = unicodedata.normalize('NFKD', str(value)).encode('ascii', 'ignore').decode().lower()
        text = re.sub(r'[^a-z0-9]+', '-', text).strip('-')
        if not text or not text[0].isalpha():
            text = 'company-' + text
        return identifier(text[:52].rstrip('-'))
    conversion = adapters.get('company_conversion') or {}
    rows = {row['name']: row for row in (conversion.get('companies') or {}).get('companies', [])
            if isinstance(row, dict) and row.get('adapter') and row.get('login')}
    platforms = {row['adapter']: row['login'] for row in conversion.get('platform_mapping', [])
                 if isinstance(row, dict) and row.get('adapter') and row.get('login')}
    names = {relative.split('/')[0] for relative in adapters.get('files', {}) if relative.endswith('/career.json')
             and relative.count('/') == 1}
    rules = _routing_rules(material)
    bound, unmapped = {}, []
    for rec in records:
        if _is_competition(rec) or rec.get('site'):
            continue
        posting = rec.get('posting') if isinstance(rec.get('posting'), dict) else {}
        url = posting.get('apply_url') or rec.get('url')
        route = _route(rules, url)
        origin = 'harness application routing'
        if route not in names:
            route, origin = (posting.get('apply_ats'), 'posting apply_ats') if posting.get('apply_ats') in names else (None, None)
        row = rows.get(rec.get('company'))
        if row and route in (None, row['adapter']):
            bound[rec['id']] = {'site': row['login'], 'adapter': row['adapter'], 'adapter_company': row.get('adapter_company'),
                                'origin': 'companies.yml'}
        elif route:
            site = platforms.get(route) or (row['login'] if row else _slug(str(rec.get('company') or route).split('(')[0].strip()))
            bound[rec['id']] = {'site': site, 'adapter': route, 'adapter_company': None, 'origin': origin}
        else:
            # No harness adapter knows this site: the company's own adapter is created by its worker (Q21).
            name = _slug(str(rec.get('company') or 'company').split('(')[0].strip())
            host = urlsplit(url).hostname if isinstance(url, str) and '://' in url else None
            if name in names:
                bound[rec['id']] = {'site': name, 'adapter': name, 'adapter_company': None, 'origin': 'adapter of the same name'}
                continue
            bound[rec['id']] = {'site': name, 'adapter': name, 'adapter_company': None, 'origin': 'new adapter'}
            unmapped.append({'id': rec['id'], 'company': rec.get('company'), 'host': host, 'status': rec.get('status'),
                             'adapter': name, 'reason': 'No harness adapter routes this application address; '
                             'its worker creates this adapter on the first application.'})
    return {'bound': bound, 'new_adapters': unmapped, 'rules': rules}


def _source_postings(material):
    """Harness posting records (read only), for binding each posting to its adapter."""
    if material.name != 'harness' or not (material / 'data/postings').is_dir():
        return []
    from workspace import Workspace
    return Workspace(material.parent).records('postings')


def _starter_adapters(stage, postings):
    """An empty adapter for each site no harness adapter knew, so its worker has a folder to learn into (Q21)."""
    from site_adapters import OPENCLI_VERSION
    files = {}
    hosts = {}
    for row in postings.get('new_adapters', []):
        hosts.setdefault(row['adapter'], set()).update([row['host']] if row.get('host') else [])
    for name in sorted(hosts):
        folder = stage / name
        if folder.exists():
            continue
        folder.mkdir(mode=0o700)
        manifest = dict(version=1, opencli=OPENCLI_VERSION, site=name,
                        platform=dict(version=1, commands={}, notes=['NOTES.md'],
                                      capabilities={'form': {'status': 'core-at-observed-application-origin',
                                                             'registration': 'on-first-application'}}),
                        companies={}, applications={})
        notes = ('# ' + name + '\n\nNo harness adapter knew this site, so the import made this empty adapter. '
                 'The shared engine reads and fills the form; add commands and notes here as you learn the site.\n')
        if hosts[name]:
            notes += '\nApplication addresses seen in the imported postings: ' + ', '.join(sorted(hosts[name])) + '\n'
        for relative, text in (('career.json', json.dumps(manifest, indent=2) + '\n'), ('NOTES.md', notes),
                               ('package.json', '{"type":"module","private":true}\n')):
            write_text(folder / relative, text)
            files[name + '/' + relative] = hashlib.sha256(text.encode()).hexdigest()
    return files


def _bind_sites(stage, plan):
    """Write the previewed site bindings into the imported postings."""
    bound = ((plan.get('record_transformations') or {}).get('sites') or {}).get('bound') or {}
    for pid, binding in bound.items():
        path = stage / 'data/postings' / (pid + '.json')
        rec = read_json(path)
        if not isinstance(rec, dict) or rec.get('id') != pid:
            raise Refused('MIGRATION_RECORD', 'A previewed site binding names a posting the import does not have: ' + pid)
        rec.update(site=binding['site'], login=binding['site'], adapter=binding['adapter'])
        if binding.get('adapter_company'):
            rec['adapter_company'] = binding['adapter_company']
        metadata = rec.setdefault('career_import', {'version': 1})
        metadata['site_binding'] = binding['origin']
        write_json(path, rec)


def _retain_competitions(stage, plan):
    """Competitions stay in the original folder (Q13); their records are not active job data."""
    for pid in (plan.get('record_transformations') or {}).get('competitions_retained', []):
        path = stage / 'data/postings' / (pid + '.json')
        if path.is_file():
            path.unlink()


def _import_counts(plan):
    counts = dict(plan['counts'])
    counts['postings'] -= len((plan.get('record_transformations') or {}).get('competitions_retained', []))
    return counts


def _counts_match(counts, expected, stage):
    """Every record arrived; old questions are counted in their private history (the re-check asks anew)."""
    report = read_json(stage / '.private/history/question-move.json', None)
    if report is None:
        return counts == expected
    rest = lambda value: {key: n for key, n in value.items() if key not in ('questions', 'open_questions')}
    return rest(counts) == rest(expected) and report.get('retired', 0) == expected.get('questions', 0)


def _harness_records(root):
    from workspace import Workspace
    return {rec['id']:rec for rec in Workspace(root).records('postings') if isinstance(rec.get('id'), str)}


def _harness_record(source, original, intents, locations=None):
    """Keep attempts immutable and make unattempted legacy picks require a fresh tap."""
    from workspace import application_dir, submission_record
    rec = copy.deepcopy(original)
    ruling = rec.get('ruling') or {}
    if not isinstance(ruling, dict) or not isinstance(rec.get('submission') or {}, dict):
        raise Refused('MIGRATION_RECORD', 'Preserve and review malformed legacy ruling/submission evidence.')
    material = rec.get('materials') or {}
    if not isinstance(material, dict):
        raise Refused('MIGRATION_RECORD', 'Application material links must be an object.')
    folder = None
    if any(material.get(k) for k in ('application_dir', 'form_fill_json', 'review_json', 'form_answers_md')) or rec.get('title') and rec.get('first_seen'):
        folder = application_dir(source, rec).relative_to(source).as_posix()
    if folder and (source / folder).is_dir() and not material.get('application_dir'):
        rec['materials'] = dict(material, application_dir=folder)
    observed = []
    for relative, intent in intents:
        if Path(relative).parent.as_posix() == folder or intent.get('posting_id') == rec['id']:
            observed.append({'path':relative, 'record':copy.deepcopy(intent)})
            if any(intent.get(k) for k in ('attempted_at', 'clicked_at', 'submitted_at', 'confirmed_at')):
                merged = dict(rec.get('submission') or {})
                for key, value in intent.items():
                    merged.setdefault(key, value)
                rec['submission'] = merged
    rec = submission_record(source, rec)
    metadata = {'version':1, 'source_layout':'harness', 'legacy_status':original.get('status'),
                'legacy_ruling':copy.deepcopy(ruling),
                'legacy_selection':{key:copy.deepcopy(original[key]) for key in ('selection', 'selected', 'picked', 'selected_at', 'selected_by', 'rulings') if key in original}}
    if observed:
        metadata['submission_tombstones'] = observed
    if 'career_import' in rec:
        metadata['previous'] = rec['career_import']
    corrected = (locations or {}).get(rec['id'])
    if corrected is not None or _misparsed_location(original):
        # A harness scan saved a degree's fields of study as the location; show none rather than wrong text.
        metadata['legacy_location'] = original.get('location')
        if corrected is not None:
            rec['location'] = corrected
        else:
            rec.pop('location', None)
    rec['career_import'] = metadata
    if not (rec.get('submission') or {}).get('attempted_at') and rec.get('status') in ('queued', 'approved'):
        rec['status'] = 'new'
        rec['ruling'] = {}
    else:
        rec['ruling'] = copy.deepcopy(ruling)
    for key in ('submit_digest', 'submit_approved_at', 'submit_approved_by', 'submit_request', 'submit_request_id'):
        rec['ruling'].pop(key, None)
    return rec


def _archive_legacy_forms(stage, rec):
    """Move obsolete active schemas to history; submission tombstones stay active."""
    from workspace import application_dir
    folder = application_dir(stage, rec)
    fill = read_json(folder / 'form_fill.json')
    review = read_json(folder / 'review.json')
    bad_fill = (folder / 'form_fill.json').is_file() and (not isinstance(fill, dict) or fill.get('posting_id') != rec['id'] or
        not isinstance(fill.get('rows'), list) or any(not isinstance(row, dict) or not row.get('name') for row in fill['rows']))
    bad_review = (folder / 'review.json').is_file() and (not isinstance(review, dict) or not isinstance(review.get('boxes'), list) or
        bool(review['boxes']) and (not review.get('fill_digest') or any(not isinstance(box, dict) or not box.get('name') for box in review['boxes'])))
    historical_navigation = any((folder / name).is_file() for name in ('plan.json', 'steps.json'))
    if not bad_fill and not bad_review and not historical_navigation:
        return
    active = {name:(folder / name).read_bytes() for name in ('form_fill.json', 'review.json', 'plan.json', 'steps.json') if (folder / name).is_file()}
    fingerprint = digest({name:hashlib.sha256(data).hexdigest() for name,data in active.items()})
    history = folder / 'history/imported' / fingerprint
    if history.exists():
        raise Refused('MIGRATION_HISTORY', 'An imported form history destination already exists; retain it before continuing.')
    history.mkdir(parents=True, mode=0o700)
    archived = []
    for name, data in active.items():
        old = folder / name
        target = history / name
        old_relative = 'applications/' + old.relative_to(stage / 'data/applications').as_posix()
        new_relative = 'applications/' + target.relative_to(stage / 'data/applications').as_posix()
        old.rename(target)
        for key, value in (rec.get('materials') or {}).items():
            if value == old_relative:
                rec['materials'][key] = new_relative
        archived.append({'original':old_relative, 'history':new_relative, 'sha256':hashlib.sha256(data).hexdigest()})
    metadata = rec.get('career_import')
    if not isinstance(metadata, dict):
        metadata = {'version':1, 'source_layout':'career', **({'previous':metadata} if metadata is not None else {})}
        rec['career_import'] = metadata
    metadata['archived_artifacts'] = archived


def _archive_browser_contexts(stage):
    paths = [stage / name for name in ('data/active.json', '.private/active.json', '.private/browser-context.json',
             '.private/browser_context.json', '.private/browser-contexts.json', '.private/browser-session.json')]
    paths.extend((stage / '.private/application-sessions').glob('*.json'))
    paths.extend((stage / '.private/current-requests').glob('*.json'))
    paths = [path for path in paths if path.is_file()]
    if not paths:
        return
    fingerprint = digest({path.relative_to(stage).as_posix():checksum(path) for path in paths})
    history = stage / '.private/history/imported-browser' / fingerprint
    history.mkdir(parents=True, mode=0o700)
    rows = []
    for path in paths:
        relative = path.relative_to(stage)
        target = history / relative
        if target.exists():
            raise Refused('MIGRATION_HISTORY', 'A browser context history destination already exists.')
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        rows.append({'original':relative.as_posix(), 'history':target.relative_to(stage).as_posix(), 'sha256':checksum(path)})
        path.rename(target)
    write_json(history / 'manifest.json', {'version':1, 'authority':'historical only; original browser quiesced; current requests must be issued again', 'files':rows})


def _native(stage, plan, raw):
    observations=[]
    sources={row['path']:row for row in plan['files']}
    for mapping in plan['mappings']:
        original, copied = raw / mapping['source'], stage / mapping['target']
        _copy(original, copied)
        if original.is_dir():
            files=inventory(copied)
            copied_rows={r['path']:r for r in files}
            if any(copied_rows.get(r['path'])!=r for r in inventory(original)):
                raise Refused('MIGRATION_BYTES', 'Imported material differs from the verified backup.')
        else:
            copied_sha=checksum(copied)
            if checksum(original)!=copied_sha:
                raise Refused('MIGRATION_BYTES', 'Imported material differs from the verified backup.')
            info=copied.stat()
            files=[dict(path='',kind='file',mode=stat.S_IMODE(info.st_mode),size=info.st_size,sha256=copied_sha)]
        observations.append(dict(mapping,source_row=copy.deepcopy(sources[mapping['source']]),files=files))
    for old, new in (('data/answers.json', 'answers/saved.json'),
                     ('data/earlier_answers.json', 'answers/earlier.json'),
                     ('field-rules.json', 'answers/labels.json')):
        original, canonical = stage / old, stage / new
        if original.exists() and not canonical.exists():
            _copy(original, canonical)
            if checksum(original) != checksum(canonical):
                raise Refused('MIGRATION_BYTES', 'Canonical answer bytes differ from their imported evidence.')
    from setup import prepare
    services = stage / '.private/services'
    if services.exists():
        services.rename(stage / '.private/imported-services')
    prepare(stage, service_home=plan['destination'], preserve=True)
    _resume_paths(stage, plan)
    _apply_settings_choices(stage, plan, raw)
    _archive_browser_contexts(stage)
    if plan['layout'] != 'harness':
        for path in (stage / 'data/postings').glob('*.json'):
            record = read_json(path)
            _archive_legacy_forms(stage, record)
            if (record.get('career_import') or {}).get('archived_artifacts'):
                write_json(path, record)
        return observations
    from workspace import Workspace
    source = Path(plan['source'])
    intents = _legacy_intents(raw)
    _retain_competitions(stage, plan)
    for path in (stage / 'data/postings').glob('*.json'):
        rec = _harness_record(source, read_json(path), intents, (plan.get('choices') or {}).get('locations'))
        # Absolute artifact links become portable; raw records stay byte-exact in the backup.
        materials = rec.get('materials') or {}
        for key, value in materials.items():
            if isinstance(value, str) and Path(value).is_absolute():
                old = Path(value).resolve()
                mapped=_mapped_relative(plan,old.relative_to(source)) if old.is_relative_to(source) else None
                if mapped is None:
                    raise Refused('MIGRATION_PATH', 'An application material has no reviewed source mapping; review it before importing.')
                if old.is_relative_to(source / 'applications'):
                    materials[key] = old.relative_to(source).as_posix()
                else:
                    materials[key]=mapped.as_posix()
        _archive_legacy_forms(stage, rec)
        write_json(path, rec)
    chat = Workspace(source).listing('chat')
    write_json(stage / 'data/chat.json', chat)
    _chat_read_through_import(stage, chat)
    write_json(stage / '.private/import.json', {'version': 1, 'layout': 'harness', 'source': str(source)})
    # Questions start clean: answers move, old questions retire, live applications are re-checked.
    from question_recheck import move
    move(stage, answers=((plan.get('settings_choices') or {}).get('answers') or {}).get('value'))
    return observations


def _chat_read_through_import(stage, chat):
    """Imported chat history is already read (U3): only agent messages after the move count as unread."""
    from chat_read import MAX_SEQUENCE, _token
    rows = sorted((row for row in chat if isinstance(row, dict) and type(row.get('n')) is int
                   and 1 <= row['n'] <= MAX_SEQUENCE), key=lambda row: row['n'])
    agents = [row['n'] for row in rows if row.get('from') == 'agent']
    path = stage / '.private/chat-read.json'
    if not agents or path.exists():
        return
    write_json(path, dict(version=1, through=agents[-1], revision=1, anchor=_token(rows, agents[-1]),
                          updated_at=now(), by='import'))


def _resume_paths(stage, plan):
    path = stage / 'settings.json'
    settings = read_json(path, {})
    source = Path(plan['source'])
    material = source / 'harness' if plan['layout'] == 'harness' else source
    known = {row['path'] for row in plan['files'] if row['kind'] == 'file'}
    for key in ('resume', 'resume_pdf'):
        value = settings.get(key)
        if not value:
            continue
        if not isinstance(value, str):
            raise Refused('MIGRATION_RESUME', 'Review the selected resume path before importing.')
        old = Path(value).expanduser()
        candidates = [old] if old.is_absolute() else [material / old, source / old]
        copied = None
        for candidate in candidates:
            candidate = candidate.resolve()
            if not candidate.is_relative_to(source) or candidate.relative_to(source).as_posix() not in known:
                continue
            copied = _mapped_relative(plan,candidate.relative_to(source))
            if copied is not None:
                break
        if copied is None or not (stage / copied).is_file():
            raise Refused('MIGRATION_RESUME', 'Selected resume is outside the import mappings; review its source before importing.')
        settings[key] = copied.as_posix()
    write_json(path, settings)


def _watcher(stage, plan):
    watcher = stage / 'data/gmail-watch-state.json'
    if not watcher.exists():
        return
    settings = read_json(stage / 'settings.json', {})
    account = plan.get('mail_account') or settings.get('mail', {}).get('account')
    if not account:
        raise Refused('MIGRATION_MAIL_ACCOUNT', 'Confirm the sign-in mail account before importing the existing watcher.')
    from mail import import_watcher
    state = import_watcher(stage, watcher, account=account, query=plan.get('mail_query') or settings.get('mail', {}).get('query'))
    if plan.get('mail_account') or plan.get('mail_query'):
        chosen = dict(settings.get('mail', {}), account=account)
        query = (state or {}).get('config', {}).get('query') or plan.get('mail_query') or chosen.get('query')
        if query is not None:
            chosen['query'] = query
        settings['mail'] = chosen
        write_json(stage / 'settings.json', settings)


def _archive(context, modes, *, restore=False):
    source = Path(context['source'])
    for entry in sorted(modes, key=lambda row: len(Path(row['path']).parts), reverse=not restore):
        if entry.get('kind') == 'symlink':
            continue
        path = source / entry['path']
        mode = entry['mode'] if restore else entry['mode'] & ~0o222
        path.chmod(mode)


def _effect(operations, name, context, journal, save):
    journal['effects'].append({'name': name, 'state': 'started', 'at': now()})
    save()
    result = getattr(operations, name)(copy.deepcopy(context))
    if not isinstance(result, dict) or result.get('ok') is not True:
        raise Refused('MIGRATION_' + name.upper(), 'Migration ' + name + ' did not report success.')
    journal['effects'][-1].update(state='complete', result=result)
    save()
    return result


def _readiness(operations, context, require_phone):
    if operations.readiness is None:
        from screens import readiness
        result = readiness(Path(context['home']), require_phone=require_phone)
    else:
        result = operations.readiness(copy.deepcopy(context))
    if (not isinstance(result, dict) or result.get('ready') is not True
            or result.get('protocol') != 1 or result.get('web_ready') is not True
            or (require_phone and result.get('phone_ready') is not True)):
        raise Refused('MIGRATION_CLIENTS', 'Web and the selected phone shell must be ready together; switch-over waits.')
    return result


def _validate_plan(plan):
    if not isinstance(plan, dict):
        raise Refused('MIGRATION_PLAN', 'Use a complete importer preview.')
    unsigned = {k: v for k, v in plan.items() if k != 'digest'}
    if plan.get('version') != 1 or plan.get('digest') != digest(unsigned):
        raise Refused('MIGRATION_CONFIRM', 'Confirm the exact migration preview digest.')


def _validate_operations(operations):
    if not isinstance(operations, MigrationOperations) or any(not callable(getattr(operations, name))
            for name in ('quiesce', 'carry', 'switch', 'health', 'rollback')):
        raise Refused('MIGRATION_OPERATIONS', 'Supply verified operations and their rollback entrance.')


def check_readiness(plan, *, operations):
    _validate_plan(plan)
    _validate_operations(operations)
    if 'adapters' in plan and plan['adapters'].get('complete') is not True:
        raise Refused('MIGRATION_ADAPTERS', 'Resolve every pending site/company binding before updating.')
    source, destination = _roots(plan['source'], plan['destination'])
    context = {'source': str(source), 'destination': str(destination),
               'home': str(source / 'harness' if plan['layout'] == 'harness' else source),
               'require_phone': plan['require_phone'], 'registration_needs':plan.get('registration_needs', [])}
    return {'ok': True, 'registration_needs':plan.get('registration_needs', []), **_readiness(operations, context, plan['require_phone'])}


def migrate(plan, *, confirmation, operations):
    """A confirmed, exclusive transaction. Failure retains data and a rollback journal."""
    _validate_plan(plan)
    _validate_operations(operations)
    if confirmation != plan['digest']:
        raise Refused('MIGRATION_CONFIRM', 'Confirm the exact migration preview digest.')
    source, destination = _roots(plan['source'], plan['destination'])
    if preview(source, destination=destination, require_phone=plan['require_phone'],
               operations=plan['operations'], mail_account=plan.get('mail_account'),
               mail_query=plan.get('mail_query'), company_templates=plan.get('company_templates'),
               site_mapping=plan.get('site_mapping'), binding_catalog=plan.get('binding_catalog'),
               choices=plan.get('choices')) != plan:
        raise Refused('MIGRATION_STALE', 'Source changed after preview; review a fresh plan.')
    parent = _safe_root(destination.parent)
    context = {'source': str(source), 'destination': str(destination),
               'home': str(source / 'harness' if plan['layout'] == 'harness' else source),
               'require_phone': plan['require_phone'], 'registration_needs':plan.get('registration_needs', [])}
    _readiness(operations, context, plan['require_phone'])
    with locked(parent / '.career-migration', blocking=False):
        return _migrate(plan, source, destination, operations)


def _migrate(plan, source, destination, operations):
    if destination.exists() and not plan['same_home']:
        raise Refused('MIGRATION_EXISTS', 'The standard home already exists; retain and reconcile it before importing.')
    attempts = destination.parent / 'career-migrations'
    _safe_root(attempts)
    # Unknown effects from an interrupted process must be reconciled before another attempt.
    for path in attempts.glob('*/receipt.json'):
        previous = read_json(path, {})
        if previous.get('status') not in ('rolled_back', 'complete'):
            raise Refused('MIGRATION_RECOVERY', 'Reconcile the retained interrupted attempt before starting another: ' + str(path))
    attempt = attempts / uuid.uuid4().hex
    stage = attempt / 'home'
    attempts.mkdir(parents=True, exist_ok=True, mode=0o700)
    attempt.mkdir(mode=0o700)
    stage.mkdir(mode=0o700)
    raw = stage / '.private/backups' / attempt.name / 'source'
    context = {'source': str(source), 'destination': str(destination), 'home': str(stage),
               'attempt': str(attempt), 'require_phone': plan['require_phone'],
               'evidence': str(attempt / 'receipt.json'),
               'registration_needs':plan.get('registration_needs', []),
               'company_mapping':plan.get('adapters', {}).get('company_conversion', {}).get('company_mapping', []) if plan.get('adapters', {}).get('company_conversion') else []}
    journal = {'version': 1, **context, 'plan': plan, 'status': 'started', 'effects': [], 'created_at': now()}
    pointer = runtime.WORKSPACE_CONFIG
    _safe_root(pointer)
    previous_pointer = pointer.read_text() if pointer.exists() else None
    journal['previous_pointer'] = previous_pointer
    modes = [row for row in plan['files'] if any(
        row['path'] == prefix or row['path'].startswith(prefix + '/') for prefix in plan['archive_paths'])]
    if plan['same_home']:
        modes = [{'path': '.', 'mode': plan['root_mode']}, *plan['files']]
    journal['archive_modes'] = modes
    save = lambda: write_json(attempt / 'receipt.json', journal)
    save()
    promoted = False
    original_moved = False
    archived = False
    verified_home = None
    adapter_changes = []
    try:
        _effect(operations, 'quiesce', context, journal, save)
        _copy(source, raw)
        verified = _verify(source, raw, plan['files'])
        mapped = _native(stage, plan, raw)
        from workspace import Workspace
        if not _counts_match(Workspace(stage).inspect()['counts'], _import_counts(plan), stage):
            raise Refused('MIGRATION_COUNTS', 'Imported record counts differ from the preview.')
        if 'adapters' in plan:
            material = source / 'harness' if plan['layout'] == 'harness' else source
            relative_tools = plan['adapters']['source_tools']
            config, settings, companies_present = _source_config(material)
            adapter_stage = stage / '.private/opencli-stage'
            adapter_stage.mkdir(mode=0o700)
            receipt = _convert_adapters(material, material / relative_tools if relative_tools else None,
                                        adapter_stage, config, settings, companies_present,
                                        templates=plan.get('company_templates'), site_mapping=plan.get('site_mapping'),
                                        binding_catalog=plan.get('binding_catalog'))
            journal['adapters'] = receipt
            save()
            expected = {k:v for k,v in plan['adapters'].items() if k not in ('targets', 'source_tools')}
            if receipt != expected:
                raise Refused('MIGRATION_ADAPTERS', 'Site/company conversion has pending or changed evidence; retain and resolve it before switching.')
            _source_material_bindings(stage, plan, raw, adapter_stage, verified, mapped, journal, save)
            if receipt['complete'] is not True:
                raise Refused('MIGRATION_ADAPTERS', 'Site/company conversion has pending or changed evidence; retain and resolve it before switching.')
            _apply_company_config(stage, receipt, settings)
            _bind_sites(stage, plan)
        _watcher(stage, plan)
        journal['readiness'] = _readiness(operations, context, plan['require_phone'])
        save()
        _verify(source, raw, plan['files'])
        verified_home = inventory(stage)
        journal['verified_home'] = verified_home
        save()
        carried = _effect(operations, 'carry', context, journal, save)
        journal['registrations'] = _registration_proof(plan.get('registration_needs', []), carried)
        save()
        # Copy verification precedes any publication, browser handover or service switch.
        if 'adapters' in plan:
            adapter_changes = _publish_adapters(adapter_stage, attempt, journal, save, plan['adapters']['targets'])
        journal['promotion_started'] = True
        save()
        if plan['same_home']:
            original = attempt / 'original-home'
            journal['original_home'] = str(original)
            save()
            source.rename(original)
            original_moved = True
            source = original
            context['source'] = str(original)
            journal['source'] = str(original)
            save()
        stage.rename(destination)
        promoted = True
        context['home'] = str(destination)
        journal['home'] = str(destination)
        journal['promoted'] = True
        write_json(pointer, {'version': 1, 'workspace': str(destination)})
        _effect(operations, 'switch', context, journal, save)
        _readiness(operations, context, plan['require_phone'])
        _effect(operations, 'health', context, journal, save)
        _verify(source, destination / '.private/backups' / attempt.name / 'source', plan['files'])
        journal['status'] = 'archiving'
        save()
        archived = True
        _archive(context, modes)
        journal['status'] = 'complete'
        save()
        write_json(destination / '.private/backups' / attempt.name / 'receipt.json', journal)
        return {'ok': True, 'workspace': str(destination), 'attempt': str(attempt),
                'receipt': str(attempt / 'receipt.json'), 'counts': _import_counts(plan), 'source_counts': plan['counts'],
                'source_retained': True, 'source_archive': str(source)}
    except BaseException as error:
        journal['failure'] = {'type': type(error).__name__, 'code': getattr(error, 'code', 'MIGRATION_FAILED')}
        journal['status'] = 'rolling_back'
        save()
        rollback_errors = []
        try:
            _effect(operations, 'rollback', context, journal, save)
        except BaseException:
            rollback_errors.append('external operations; inspect journal before restarting writers')
        if not rollback_errors:
            try:
                _restore_adapters(adapter_changes or journal.get('adapter_changes', []), attempt)
                if archived:
                    _archive(context, modes, restore=True)
                current = destination if promoted else stage
                if verified_home is not None:
                    journal['reconciliation_required'] = inventory(current) != verified_home
                if promoted:
                    # Retain every new submit/mail/browser attempt; never overwrite with a snapshot.
                    destination.rename(attempt / 'retained-home')
                    journal['home'] = str(attempt / 'retained-home')
                if original_moved:
                    source.rename(destination)
                if previous_pointer is not None:
                    write_text(pointer, previous_pointer)
                elif pointer.exists() and promoted:
                    pointer.rename(attempt / 'rolled-back-pointer.json')
            except BaseException:
                rollback_errors.append('storage restoration; inspect retained home and source modes')
        if rollback_errors and promoted and destination.exists():
            # An unproven running writer must never be redirected onto the old source.
            write_json(destination / '.private/migration-hold.json', {'receipt': str(attempt / 'receipt.json')})
        journal['rollback_errors'] = rollback_errors
        journal['status'] = ('rollback_failed' if rollback_errors else
                             'reconciliation_required' if journal.get('reconciliation_required') else 'rolled_back')
        save()
        failure = Refused('MIGRATION_FAILED', 'Migration stopped; evidence retained at ' + str(attempt)
                          + ('; rollback needs recovery.' if rollback_errors else '; rollback completed.')
                          + (' Reconcile new evidence before retrying.' if journal.get('reconciliation_required') else ''))
        failure.rollback_complete = not rollback_errors
        failure.receipt = str(attempt / 'receipt.json')
        raise failure from error


def _source_material_bindings(stage, plan, raw, adapter_stage, verified, mapped, journal, save):
    """Persist a data proposal inside this transaction; never activate a policy."""
    adapters = plan['adapters']
    policy = (adapters.get('conversion') or {}).get('proposed_source_policy')
    if policy is None:
        return
    tools = adapters.get('source_tools')
    source_files = policy.get('source_files') if isinstance(policy, dict) else None
    readset_ref = policy.get('readset') if isinstance(policy, dict) else None
    if (not isinstance(policy, dict) or not isinstance(tools, str) or not tools
            or Path(tools).is_absolute() or '..' in Path(tools).parts
            or not isinstance(source_files, dict) or not source_files.get('apply.py')
            or not isinstance(readset_ref, dict) or not isinstance(readset_ref.get('path'), str)):
        raise Refused('MIGRATION_MATERIAL_BINDINGS', 'A proposed source policy needs its reviewed original module declaration.')
    module = (Path('harness') if plan['layout'] == 'harness' else Path()) / tools / 'apply.py'
    if not any(row['path'] == module.as_posix() and row['kind'] == 'file' for row in plan['files']):
        raise Refused('MIGRATION_MATERIAL_BINDINGS', 'The proposed source module is absent from the reviewed inventory.')
    from site_adapters import inside
    from source_material_bindings import verified_copy, preview as binding_preview
    observed = verified_copy(plan, backup_path=raw.relative_to(stage).as_posix(),
                             **verified, mapped_observations=mapped)
    records = []
    for row in plan['files']:
        if row['kind'] != 'file' or not row['path'].endswith('.json'):
            continue
        active = _mapped_relative(plan, row['path'])
        if active is not None and active.parent == Path('data/postings'):
            records.append(dict(source=row['path'], active=active.as_posix()))
    site = inside(adapter_stage, policy.get('adapter'))
    readset = inside(site, readset_ref['path']).read_bytes()
    proposal = binding_preview(stage, plan, copy_observation=observed, source_module=module.as_posix(),
                               policy=policy, readset=readset, records=records)
    files, artifacts = proposal['files'], proposal['artifacts']
    if set(files) != set(artifacts):
        raise Refused('MIGRATION_MATERIAL_BINDINGS', 'Proposed binding artifact hashes must cover every output.')
    targets = {}
    for relative, text in artifacts.items():
        path = Path(relative)
        if (path.is_absolute() or '..' in path.parts or path.as_posix() != relative
                or not relative.startswith(('.private/backups/', '.private/material-source-bindings/'))
                or not isinstance(text, str) or hashlib.sha256(text.encode()).hexdigest() != files[relative]):
            raise Refused('MIGRATION_MATERIAL_BINDINGS', 'Binding artifacts need exact private relative paths and raw hashes.')
        target = _safe_root(stage / path)
        if not target.is_relative_to(stage) or target.exists():
            raise Refused('MIGRATION_MATERIAL_BINDINGS', 'Retain an existing binding artifact instead of overwriting it.')
        targets[relative] = target
    state = journal['source_material_bindings'] = dict(status='staging', files=files,
        proposed_binding=proposal['proposed_binding'], pending=proposal['pending'])
    save()
    for relative, target in targets.items():
        runtime.assert_writable(target)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            with target.open('xb') as stream:
                stream.write(artifacts[relative].encode())
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError as error:
            raise Refused('MIGRATION_MATERIAL_BINDINGS', 'Retain an existing binding artifact instead of overwriting it.') from error
        if checksum(target) != files[relative]:
            raise Refused('MIGRATION_MATERIAL_BINDINGS', 'Persisted binding metadata differs from its proposed raw bytes.')
    state['status'] = 'proposed'
    save()



def _publish_adapters(staged, attempt, journal, save, expected):
    root = _safe_root(Path.home() / '.opencli/clis')
    changes = journal['adapter_changes'] = []
    for row in inventory(staged):
        if row['kind'] != 'file':
            continue
        target = _safe_root(root / row['path'])
        if not target.is_relative_to(root):
            raise Refused('MIGRATION_ADAPTERS', 'Adapter path escapes the OpenCLI root.')
        backup = attempt / 'adapters-before' / row['path']
        existed = target.exists()
        current = {'sha256': checksum(target), 'mode': stat.S_IMODE(target.stat().st_mode)} if existed else None
        if current != expected[row['path']]:
            raise Refused('MIGRATION_STALE', 'An OpenCLI adapter changed since preview; retain this attempt and preview again.')
        if existed:
            if not target.is_file():
                raise Refused('MIGRATION_ADAPTERS', 'Adapter destination is not a file.')
            _copy(target, backup)
            if checksum(target) != checksum(backup):
                raise Refused('MIGRATION_BYTES', 'Existing adapter backup differs.')
        changes.append({'path': str(target), 'relative': row['path'], 'existed': existed})
        save()  # An interruption before publication is recoverable too.
        temporary = target.with_name('.career-' + uuid.uuid4().hex)
        try:
            _copy(staged / row['path'], temporary)
            if checksum(temporary) != row['sha256']:
                raise Refused('MIGRATION_BYTES', 'Adapter publication differs from verified staging.')
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                retained = attempt / 'adapter-interrupted' / row['path']
                retained.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                temporary.rename(retained)
    return changes


def _restore_adapters(changes, attempt):
    for change in reversed(changes):
        target = Path(change['path'])
        if target.exists():
            retained = attempt / 'adapters-after' / change['relative']
            retained.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            target.rename(retained)
        if change['existed']:
            _copy(attempt / 'adapters-before' / change['relative'], target)


def command_operations(commands):
    """Reviewed argv arrays, no shell or ambient source scripts. Results stay private."""
    required = ('quiesce', 'carry', 'switch', 'health', 'rollback')
    for name in (*required, 'readiness'):
        if name == 'readiness' and name not in commands:
            continue
        argv = commands.get(name)
        if not isinstance(argv, list) or not argv or any(not isinstance(s, str) or '\0' in s for s in argv):
            raise Refused('MIGRATION_OPERATIONS', 'Provide a reviewed command array for ' + name)
    def command(name):
        def invoke(context):
            argv = list(commands[name])
            for key, value in context.items():
                rendered = json.dumps(value, separators=(',', ':')) if isinstance(value, (list, dict, bool)) else str(value)
                argv = [part.replace('{' + key + '}', rendered) for part in argv]
            result = subprocess.run(argv, text=True, capture_output=True, timeout=600,
                                    env=dict(os.environ, CAREER_HOME=context['home']))
            if result.returncode:
                raise Refused('MIGRATION_OPERATION', name + ' failed; output is not a health verdict.')
            return json.loads(result.stdout)
        return invoke
    return MigrationOperations(**{name: command(name) for name in required},
                               readiness=command('readiness') if 'readiness' in commands else None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('preview', 'ready', 'apply'))
    parser.add_argument('--source', type=Path)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--confirm')
    parser.add_argument('--operations', type=Path, help='JSON of reviewed argv arrays, included in the preview')
    parser.add_argument('--mail-account', help='Explicit sign-in mail account for the existing watcher')
    parser.add_argument('--mail-query', help='Reviewed mail query retained with the import')
    parser.add_argument('--company-templates', type=Path, help='Explicit JSON company/feed templates included in the preview')
    parser.add_argument('--site-mapping', type=Path, help='Explicit JSON company-to-site mapping included in the preview')
    parser.add_argument('--binding-catalog', type=Path, help='Reviewed JSON fixture proof catalog included in the preview')
    parser.add_argument('--web-only', action='store_true', help='Explicitly confirm no existing paired phone needs switching')
    parser.add_argument('--choices', type=Path, help='JSON import choices shown in the preview: daily_target, resume_pdf, '
                        'resume, resume_mode, review_mode, daily_run, mail (null declines a derived proposal), locations {posting id: text} '
                        'and answers [{question, value, scope: person|employer|application, company|posting_id, given}]')
    args = parser.parse_args(argv)
    if args.action == 'preview':
        if not args.source:
            parser.error('preview requires --source')
        catalog = read_json(args.binding_catalog) if args.binding_catalog else None
        if args.binding_catalog and not isinstance(catalog, dict):
            raise Refused('MIGRATION_OPTIONS', 'A reviewed binding catalog must be a JSON object.')
        result = preview(args.source, require_phone=not args.web_only,
                         operations=read_json(args.operations) if args.operations else None,
                         mail_account=args.mail_account, mail_query=args.mail_query,
                         company_templates=read_json(args.company_templates) if args.company_templates else None,
                         site_mapping=read_json(args.site_mapping) if args.site_mapping else None,
                         binding_catalog=catalog, choices=read_json(args.choices) if args.choices else None)
    elif args.action == 'ready':
        if not args.plan:
            parser.error('ready requires --plan')
        plan = read_json(args.plan)
        result = check_readiness(plan, operations=command_operations(plan.get('operations') or {}))
    else:
        if not args.plan or not args.confirm:
            parser.error('apply requires --plan and --confirm DIGEST')
        plan = read_json(args.plan)
        result = migrate(plan, confirmation=args.confirm, operations=command_operations(plan.get('operations') or {}))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (Refused, OSError, ValueError, ImportError) as error:
        print(json.dumps({'ok': False, 'code': getattr(error, 'code', 'MIGRATION_INPUT'),
                          'error': str(error), 'rollback_complete': getattr(error, 'rollback_complete', None),
                          'receipt': getattr(error, 'receipt', None)}), file=sys.stderr)
        sys.exit(1)
