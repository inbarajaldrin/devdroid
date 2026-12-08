"""Explicitly apply saved interview choices. No models, installs or external effects.

proposal is read-only. configure requires the current revision and a personal
caller; its journal preserves overwritten bytes and interrupted attempts.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
import uuid

import yaml

import onboarding
from roles import document
from runtime import CODE, PERSON_BY, Refused, assert_writable, locked, now, read_json, write_json

APPLICABLE = ('intake_resume', 'intake_roles', 'intake_companies', 'cv_curation',
              'profile', 'voice_claims', 'targets', 'sources', 'volume', 'tour_job',
              'review_policy', 'notifications', 'daily_run', 'mail', 'phone')
LEDGER = '.private/onboarding-applied.json'


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _hash(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _path(root, relative):
    path = root / relative
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.resolve().is_relative_to(root):
        raise Refused('ONBOARDING_PATH', 'Configuration paths must remain inside the home without links.')
    if path.exists() and not path.is_file():
        raise Refused('ONBOARDING_PATH', 'A configuration destination must be a regular file.')
    return path


def _root(home):
    raw = Path(home).expanduser().absolute()
    if any(p.is_symlink() for p in (raw, *raw.parents)):
        raise Refused('ONBOARDING_PATH', 'The career home must not traverse links.')
    root, _ = onboarding._path(home)
    if root == CODE or root.is_relative_to(CODE) or CODE.is_relative_to(root):
        raise Refused('ONBOARDING_PATH', 'Personal data belongs outside the installed plugin.')
    _path(root, LEDGER)
    return root


def _object(root, name, *, yaml_file=False):
    path = _path(root, name)
    try:
        data = (yaml.safe_load(path.read_text()) if yaml_file else read_json(path)) if path.exists() else {}
        if not isinstance(data, dict):
            raise ValueError()
        if not yaml_file:
            json.dumps(data, allow_nan=False)
        return data
    except (ValueError, TypeError, OSError, yaml.YAMLError) as error:
        raise Refused('ONBOARDING_CONFIG', 'Preserve and repair the invalid configuration: ' + name) from error


def _merge(current, values):
    if not isinstance(current, dict) or not isinstance(values, dict):
        raise Refused('ONBOARDING_CONFIG', 'Configuration sections must be objects.')
    result = copy.deepcopy(current)
    for key, value in values.items():
        result[key] = _merge(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else copy.deepcopy(value)
    return result


def _cadence(values, current):
    from schedule import cadence
    result = _merge(current, values)
    if 'enabled' in values and type(values['enabled']) is not bool:
        raise Refused('ONBOARDING_SCHEDULE', 'Choose enabled as a boolean.')
    if 'frequency' in values:
        intervals = {'daily': 86400, 'hourly': 3600, 'weekly': 604800}
        if not isinstance(values['frequency'], str):
            raise Refused('ONBOARDING_SCHEDULE', 'Frequency must be a string.')
        if values['frequency'] not in intervals and 'interval_seconds' not in values:
            raise Refused('ONBOARDING_SCHEDULE', 'Specify interval_seconds for this cadence.')
        if values['frequency'] in intervals:
            interval = intervals[values['frequency']]
            if 'interval_seconds' in values and values['interval_seconds'] != interval:
                raise Refused('ONBOARDING_SCHEDULE', 'Frequency and interval_seconds disagree.')
            result['interval_seconds'] = interval
    if 'time' in values:
        if 'at' in values and values['time'] != values['at']:
            raise Refused('ONBOARDING_SCHEDULE', 'Time and at disagree.')
        result['at'] = values['time']
    if result.get('at') is not None and 'timezone' not in result:
        raise Refused('ONBOARDING_SCHEDULE', 'Confirm the timezone for the chosen daily time.')
    cadence(result)
    return result


def _material_choices(current, proposed):
    """Replace complete recipes while retaining unaffected roles' bindings."""
    result=copy.deepcopy(current)
    if not isinstance(result,dict) or not isinstance(proposed,dict):
        raise Refused('ONBOARDING_CONFIG','Material choices must be an object.')
    recipes=copy.deepcopy(result.get('recipes',{}))
    if not isinstance(recipes,dict) or not isinstance(proposed.get('recipes',{}),dict):
        raise Refused('ONBOARDING_CONFIG','Material recipes must be an object.')
    names={}
    for name,recipe in proposed.get('recipes',{}).items():
        # Content-addressed names avoid silently changing a portfolio or cover
        # letter that uses the same short recipe name as the new CV guidance.
        target='cv-setup-'+_digest(recipe)
        if target in recipes and recipes[target]!=recipe:
            raise Refused('ONBOARDING_CONFIG','The addressed CV recipe has different contents; preserve and inspect it.')
        recipes[target]=copy.deepcopy(recipe)
        names[name]=target
    if 'recipes' in proposed:result['recipes']=recipes
    for key,value in proposed.items():
        if key=='recipes':continue
        chosen=copy.deepcopy(value)
        if key in ('resume','portfolio','cover_letter') and isinstance(chosen,dict) and chosen.get('recipe') in names:
            chosen['recipe']=names[chosen['recipe']]
        result[key]=chosen
    return result


def _build(home, expected_revision, steps, *, by=None):
    root = _root(home)
    _, state_path = onboarding._path(root)
    state = onboarding._load(state_path)
    if type(expected_revision) is not int:
        raise Refused('ONBOARDING_STALE', 'Supply the exact current onboarding revision.')
    onboarding._revision(state, expected_revision)
    ledger = _object(root, LEDGER)
    if ledger and (ledger.get('version') != 1 or not isinstance(ledger.get('steps'), dict)):
        raise Refused('ONBOARDING_CONFIG', 'Preserve and repair the onboarding application receipt.')
    _path(root, '.private/onboarding-apply/.path-check')
    for receipt in (root / '.private/onboarding-apply').glob('*/receipt.json'):
        saved = _object(root, receipt.relative_to(root))
        if saved.get('status') not in ('complete', 'rolled_back'):
            raise Refused('ONBOARDING_RECOVERY', 'Reconcile the interrupted configuration attempt: ' + str(receipt))
    choices = copy.deepcopy(state['answers'])
    if state.get('review_mode_requested'):
        choices['review_mode'] = state['review_mode']
    if state.get('learning_window_requested'):
        choices['learning_window'] = state['learning_window']
    if state.get('cv_documents') is not None:
        choices['cv_documents'] = copy.deepcopy(state['cv_documents'])
    allowed = (*APPLICABLE, 'review_mode', 'learning_window', 'cv_documents')
    if steps is not None and (not isinstance(steps, list) or any(not isinstance(s, str) or s not in allowed or s not in choices for s in steps)
                              or len(set(steps)) != len(steps)):
        raise Refused('ONBOARDING_STEPS', 'Select unique, already answered configuration steps.')
    selected = [s for s in allowed if s in choices and (steps is None or s in steps)
                and ledger.get('steps', {}).get(s) != _digest(choices[s])]
    settings = _object(root, 'settings.json')
    files = {}
    pending = []
    cv_receipts = []
    role_overrides = {}
    if 'profile' in selected and state.get('cv_profile') is not None:
        dependency=state['cv_profile']
        if (not isinstance(dependency,dict) or set(dependency)!={'version','selection','confirmed_by','answer_digest'}
                or type(dependency.get('version')) is not int or dependency['version']!=1
                or dependency.get('answer_digest')!=_digest(choices['profile'])):
            raise Refused('CV_SETUP_RECEIPT','The CV-derived profile answer differs from its confirmed receipt dependency.')
        onboarding._cv_packet(root,state,dependency['selection'],dependency['confirmed_by'])
        import cv_setup
        cv_receipts.append(cv_setup.verify(root,dependency['selection']['suggestion_id'],
            source=dependency['selection'].get('source')))
    def put(name, value, *, kind='json'):
        _path(root, name)
        files[name] = (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode() if kind == 'json' else (
            yaml.safe_dump(value, sort_keys=False, allow_unicode=True).encode() if kind == 'yaml' else value.encode() if isinstance(value, str) else value)
    for step in selected:
        values = choices[step]
        if step == 'intake_resume':
            source = Path(values['resume']).expanduser()
            source = source if source.is_absolute() else root / source
            if any(p.is_symlink() for p in (source, *source.parents)) or not source.is_file():
                raise Refused('ONBOARDING_RESUME', 'Select an existing regular resume file without links.')
            data = source.read_bytes()
            destination = 'resume/' + _hash(data) + '-' + source.name
            existing = _path(root, destination)
            if existing.exists() and existing.read_bytes() != data:
                raise Refused('ONBOARDING_RESUME', 'The saved resume differs; retain it before applying.')
            put(destination, data, kind='bytes')
            settings['resume_source'] = str(root / destination)
            if source.suffix.lower() in ('.pdf', '.docx'):
                if source.suffix.lower() == '.pdf':
                    settings['resume_pdf'] = str(root / destination)
                if not settings.get('resume'):
                    pending.append({'code': 'RESUME_TEXT_REQUIRED', 'message': 'Supply extracted UTF-8 CV material before filling.'})
            else:
                try:
                    data.decode('utf-8')
                except UnicodeDecodeError as error:
                    raise Refused('ONBOARDING_RESUME', 'Provide a PDF or extracted UTF-8 resume material.') from error
                settings['resume'] = str(root / destination)
            put('resume/selection.json', _merge(_object(root, 'resume/selection.json'), values | {'path': destination, 'sha256': _hash(data)}))
        elif step == 'cv_curation':
            settings['resume_strategy'] = copy.deepcopy(values)
            settings['resume_mode'] = values['strategy']
            selection = json.loads(files['resume/selection.json']) if 'resume/selection.json' in files else _object(root, 'resume/selection.json')
            put('resume/selection.json', _merge(selection, values))
        elif step == 'profile':
            from profile_yaml import rewrite
            current = _path(root, 'profile.yml')
            put('profile.yml', rewrite(current.read_text() if current.exists() else '',
                                       _merge(_object(root, 'profile.yml', yaml_file=True), values['facts'])), kind='text')
        elif step == 'voice_claims':
            path = _path(root, 'writing.md')
            legacy = _path(root, 'WRITING.md')
            text = path.read_text() if path.exists() else legacy.read_text() if legacy.exists() else ''
            start, end = '<!-- career-onboarding:voice -->', '<!-- /career-onboarding:voice -->'
            block = start + '\n' + values['instructions'] + '\n' + end
            if start in text or end in text:
                if text.count(start) != 1 or text.count(end) != 1 or text.index(start) >= text.index(end):
                    raise Refused('ONBOARDING_CONFIG', 'Repair the onboarding voice section before applying.')
                text = text[:text.index(start)] + block + text[text.index(end) + len(end):]
            else:
                text += ('\n\n' if text else '') + block + '\n'
            put('writing.md', text, kind='text')
        elif step in ('intake_roles', 'intake_companies', 'targets', 'sources'):
            key, value = {'intake_roles': ('target_roles', values.get('roles')),
                          'intake_companies': ('target_companies', values.get('companies')),
                          'targets': ('targets', values.get('targets')), 'sources': ('sources', values.get('sources'))}[step]
            settings[key] = _merge(settings.get(key, {}), value) if isinstance(value, dict) and isinstance(settings.get(key, {}), dict) else copy.deepcopy(value)
            if step == 'sources' and any(str(name).strip().lower() in ('forwarded', 'forwarded links') for name in value):
                channels = settings.setdefault('intake_channels', {})
                channels.setdefault('forwarded', {})['enabled'] = True
            if step == 'targets':
                put('companies.yml', _merge(_object(root, 'companies.yml', yaml_file=True), values['targets']), kind='yaml')
        elif step == 'volume':
            settings['daily_target'] = values['daily_target']
            settings['daily_run'] = _merge(settings.get('daily_run', {}), {'target': values['daily_target']})
        elif step == 'review_policy':
            worker = values['roles']['worker']['count']
            if worker not in (0, values['workers']):
                raise Refused('ONBOARDING_ROLES', 'Worker role count and worker concurrency disagree; confirm one count.')
            settings.update(workers=values['workers'], same_site_workers=values['same_site_workers'], learning_window=values['learning_window'])
            settings.setdefault('review_mode', state['review_mode'])
            settings['review_policy'] = _merge(settings.get('review_policy', {}), values['review'])
        elif step == 'notifications':
            preferences = values['preferences']
            settings['notification_preferences'] = _merge(settings.get('notification_preferences', {}), preferences)
            if 'enabled' in preferences:
                if type(preferences['enabled']) is not bool:
                    raise Refused('ONBOARDING_CONFIG', 'Notification enabled must be a boolean.')
                settings['notifications'] = 'Enabled' if preferences['enabled'] else 'Disabled'
        elif step == 'daily_run':
            schedule = values['schedule']
            selected_schedule = {k:v for k,v in schedule.items() if k != 'stages'}
            current = settings.get('daily_run', {})
            settings['daily_run'] = _cadence(selected_schedule, current)
            stages = schedule.get('stages', {})
            from daily_run import STAGES
            if not isinstance(stages, dict) or any(k not in STAGES or type(v) is not bool for k,v in stages.items()):
                raise Refused('ONBOARDING_SCHEDULE', 'Daily stages must be named booleans from the daily workflow.')
            settings['daily_run'].update(stages)
            if settings['daily_run'].get('enabled') and not any(settings['daily_run'].get(s) for s in STAGES):
                pending.append({'code':'DAILY_STAGES_REQUIRED', 'message':'Choose daily stages before starting the scheduler.'})
        elif step == 'mail':
            preferences = copy.deepcopy(values['preferences'])
            has_followups = 'followups' in preferences
            followups = preferences.pop('followups', None)
            if has_followups:
                if (not isinstance(followups,dict) or not followups or not set(followups) <= {'calendar','assessments'}
                        or 'calendar' in followups and (not isinstance(followups['calendar'],dict)
                        or not set(followups['calendar']).issubset({'mode','account','calendar_id','private'}))
                        or 'assessments' in followups and (not isinstance(followups['assessments'],dict)
                        or set(followups['assessments']) != {'agent_may_take'}
                        or type(followups['assessments']['agent_may_take']) is not bool)):
                    raise Refused('FOLLOWUP_PREFERENCE','Choose a calendar mode and its exact private calendar data, and whether the agent may take assessments.')
                if by not in PERSON_BY:
                    raise Refused('PERSON_APPROVAL','Name the personal surface reviewing this calendar configuration.')
                from followups import calendar_preference
                stamp = state.get('updated_at') or datetime.fromtimestamp(state_path.stat().st_mtime,timezone.utc).isoformat()
                chosen = {}
                if 'calendar' in followups:
                    chosen['calendar'] = calendar_preference(dict(followups['calendar'],by=by,confirmed_at=stamp))
                if 'assessments' in followups:
                    # Off by default: only this personal choice lets the agent offer to take an assessment.
                    chosen['assessments'] = dict(followups['assessments'],by=by,confirmed_at=stamp)
                settings['followups'] = _merge(settings.get('followups') or {},chosen)
            settings['mail'] = _cadence(preferences, settings.get('mail', {}))
            if settings['mail'].get('enabled') and not settings['mail'].get('account'):
                pending.append({'code':'MAIL_ACCOUNT_REQUIRED', 'message':'Choose the sign-in mail account before polling.'})
        elif step == 'phone':
            settings['phone'] = _merge(settings.get('phone', {}), {'choice': values['choice']})
        elif step in ('review_mode', 'learning_window'):
            settings[step] = values
        elif step == 'cv_documents':
            if not isinstance(values,dict) or not isinstance(values.get('selection'),dict):
                raise Refused('CV_SETUP_RECEIPT','Inspect the confirmed CV selection before configuring it.')
            packet=onboarding._cv_packet(root,state,values['selection'],values.get('confirmed_by'))
            if {k:v for k,v in values.items() if k not in ('selection','confirmed_by')} != packet['cv_documents']:
                raise Refused('CV_SETUP_RECEIPT','The confirmed CV selection differs from its current receipts.')
            import cv_setup
            source=values['selection'].get('source')
            for reference in values['receipts'].values():
                envelope=cv_setup.verify(root,reference['id'],source=source)
                cv_receipts.append(envelope)
            extracted=cv_setup.verify(root,cv_receipts[-1]['references']['extraction']['id'],source=source)
            settings['resume']=extracted['result']['text']['path']
            for key,value in values['settings'].items():
                if key=='application_materials':
                    settings[key]=_material_choices(settings.get(key,{}),value)
                else:settings[key]=copy.deepcopy(value)
            if 'resume_strategy' in values['settings']:
                selection=json.loads(files['resume/selection.json']) if 'resume/selection.json' in files else _object(root,'resume/selection.json')
                put('resume/selection.json',_merge(selection,values['settings']['resume_strategy']))
            pending.extend({'code':'CV_SETUP_CHOICE','message':choice} for choice in values['pending'])
    if any(s in selected for s in ('review_policy', 'tour_job')):
        from roles import RoleCatalog
        if not _path(root, '.private/role-defaults.json').exists():
            put('.private/role-defaults.json', RoleCatalog(root, settings).default_digests())
        role_step = next(s for s in reversed(state['answers']) if s in selected and s in ('review_policy', 'tour_job'))
        chosen = state['answers'][role_step]['roles']
        onboarding._roles(chosen)
        settings.setdefault('roles', {})
        if not isinstance(settings['roles'], dict) or not isinstance(settings.get('agent_commands', {}), dict):
            raise Refused('ONBOARDING_ROLES', 'Role and app command settings must be objects.')
        templates = read_json(CODE / 'skills/jobs/examples/settings.json')['agent_commands']
        settings.setdefault('agent_commands', {})
        for name, values in chosen.items():
            selection = {k:v for k,v in values.items() if k != 'confirmed'}
            selection['enabled'] = values['count'] > 0
            if name == 'worker':
                settings['workers'] = values['count']
            if name == 'worker' and 'review_policy' in selected:
                selection['per_site'] = state['answers']['review_policy']['same_site_workers']
            settings['roles'][name] = _merge(settings['roles'].get(name, {}), selection)
            provider = values['app']
            if provider not in settings['agent_commands']:
                if provider not in templates:
                    raise Refused('ONBOARDING_ROLES', 'Configure the explicitly selected app command: ' + provider)
                settings['agent_commands'][provider] = copy.deepcopy(templates[provider])
            from models import command
            command(settings, values, {'root':str(root), 'role':name, 'output':str(root / '.private/role-result')})
            override = _path(root, 'roles/' + name + '.md')
            if override.exists():
                front, prompt = document(override)
                if any(k in front for k in selection):
                    chosen_front=_merge(front,selection)
                    role_overrides[name]={'settings':chosen_front,'prompt':prompt}
                    put('roles/' + name + '.md', '---\n' + yaml.safe_dump(chosen_front, sort_keys=False) + '---\n' + prompt, kind='text')
        catalog=RoleCatalog(root)
        catalog.validate_worker_context(settings=settings,overrides=role_overrides,changed_roles=list(chosen))
    if cv_receipts:
        from roles import RoleCatalog
        staged=RoleCatalog(root).staged(settings=settings,overrides=role_overrides)
        drafter=staged.get('drafter')
        # Sidecar context hashes use canonical compact JSON, independently of the
        # configuration proposal's digest format.
        import cv_setup
        future_role={'role':drafter,'command_digest':cv_setup._digest(staged.settings.get('agent_commands',{}).get(drafter.get('app')))}
        # Facts read without a model (cv_setup.read) record no drafter and depend on none.
        if any('role' in receipt['context'] and receipt['context']['role'] != future_role for receipt in cv_receipts):
            raise Refused('CV_SETUP_ROLE_CHANGED','The staged drafter choices differ from the reviewed CV proposals.')
    if selected:
        put('settings.json', settings)
        for name, initial in (('saved', {}), ('labels', {}), ('earlier', {'entries': []})):
            if not _path(root, 'answers/' + name + '.json').exists():
                legacy = {'saved':'data/answers.json', 'labels':'field-rules.json', 'earlier':'data/earlier_answers.json'}[name]
                put('answers/' + name + '.json', _object(root, legacy) if _path(root, legacy).exists() else initial)
    before = {name: _path(root, name).read_bytes() if _path(root, name).exists() else None for name in files}
    files = {name:data for name,data in files.items() if data != before[name]}
    view = {'version':1, 'revision':state['revision'], 'steps':selected, 'pending':pending,
            'choices':{s:choices[s] for s in selected},
            'changes':[{'path':name, 'before_sha256':_hash(before[name]), 'sha256':_hash(data)} for name,data in sorted(files.items())],
            'settings':settings, 'submission_authority':False, 'services_started':False}
    view['digest'] = _digest(view)
    return root, state, ledger, choices, selected, files, before, view


def proposal(home, *, expected_revision, steps=None, by=None):
    """Preview exact saved choices and affected file hashes without creating files."""
    return _build(home, expected_revision, steps, by=by)[-1]


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.onboarding-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def configure(home, *, expected_revision, by, steps=None, expected_digest=None):
    """Apply a current personal configuration request; never creates submit authority."""
    if by not in PERSON_BY:
        raise Refused('PERSON_APPROVAL', 'Applying onboarding choices requires the person’s explicit request.')
    root = _root(home)
    assert_writable(root)
    with locked(root, blocking=False):
        root, state, ledger, choices, selected, files, before, view = _build(root, expected_revision, steps, by=by)
        if expected_digest is not None and expected_digest != view['digest'] and not (not selected and expected_digest == ledger.get('digest')):
            raise Refused('ONBOARDING_STALE', 'Configuration or source bytes changed; review a fresh application proposal.')
        if not selected:
            return {'ok':True, 'revision':state['revision'], 'applied_steps':[], 'paths':[], 'pending':view['pending'],
                    'receipt':ledger.get('receipt'), 'submission_authority':False, 'services_started':False}
        attempt = _path(root, '.private/onboarding-apply/' + uuid.uuid4().hex + '/receipt.json').parent
        attempt.mkdir(parents=True, mode=0o700)
        record = {'version':1, 'revision':state['revision'], 'by':by, 'steps':selected, 'status':'started',
                  'created_at':now(), 'digest':view['digest'], 'paths':[], 'proposal':view}
        receipt = attempt / 'receipt.json'
        for name,data in before.items():
            if data is not None:
                _write(attempt / 'before' / name, data)
        rulings = _path(root, 'rulings.md')
        old_rulings = rulings.read_bytes() if rulings.exists() else None
        legacy_rulings = _path(root, 'STATE.md')
        ruling_text = old_rulings if old_rulings is not None else legacy_rulings.read_bytes() if legacy_rulings.exists() else b''
        files['rulings.md'] = ruling_text + ('\n\n## ' + now() + '\nApplied onboarding revision ' + str(state['revision']) + ' by ' + by + ': ' + ', '.join(selected) + '.\n').encode()
        before['rulings.md'] = old_rulings
        old_ledger = _path(root, LEDGER).read_bytes() if _path(root, LEDGER).exists() else None
        before[LEDGER] = old_ledger
        updated = _merge(ledger, {'version':1, 'revision':state['revision'], 'by':by, 'receipt':str(receipt),
                                  'digest':view['digest'], 'steps':{s:_digest(choices[s]) for s in selected}})
        files[LEDGER] = (json.dumps(updated, indent=2) + '\n').encode()
        for name in ('rulings.md', LEDGER):
            if before[name] is not None:
                _write(attempt / 'before' / name, before[name])
        write_json(receipt, record)
        try:
            for name,data in files.items():
                record['paths'].append(name)
                write_json(receipt, record)
                _write(_path(root, name), data)
            record['status'] = 'complete'
            write_json(receipt, record)
        except BaseException as error:
            failed = []
            for name in reversed(record['paths']):
                try:
                    if before[name] is not None:
                        _write(_path(root, name), before[name])
                    elif _path(root, name).exists():
                        retained = attempt / 'retained-new' / name
                        retained.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                        _path(root, name).rename(retained)
                except BaseException:
                    failed.append(name)
            record.update(status='rollback_failed' if failed else 'rolled_back', rollback_errors=failed)
            write_json(receipt, record)
            raise Refused('ONBOARDING_APPLY', 'Configuration stopped; evidence retained at ' + str(receipt)) from error
        return {'ok':True, 'revision':state['revision'], 'applied_steps':selected, 'paths':list(files),
                'pending':view['pending'], 'receipt':str(receipt), 'submission_authority':False, 'services_started':False}
