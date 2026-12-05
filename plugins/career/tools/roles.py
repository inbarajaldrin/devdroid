"""Harness-neutral role prompts, explicit choices and update notices."""
from __future__ import annotations

import hashlib
import copy
import json
import re
from pathlib import Path

import yaml

from runtime import CODE, Refused, assert_writable, read_json, write_json, write_text, locked

ROLE_NAMES = ('coordinator', 'run-agent', 'worker', 'drafter', 'reviewer', 'curator')
DEFAULTS = CODE / 'roles'


def role_name(name):
    if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,79}', name):
        raise Refused('ROLE_CONFIG', 'Use a role name containing lowercase letters, digits and hyphens.')
    return name


def document(path):
    try:
        raw = path.read_text()
        if not raw.startswith('---\n'):
            return {}, raw
        front, prompt = raw[4:].split('\n---\n', 1)
        settings = yaml.safe_load(front)
        if not isinstance(settings, dict):
            raise ValueError()
        return settings, prompt
    except (ValueError, yaml.YAMLError) as error:
        raise Refused('ROLE_CONFIG', 'Role front matter must be a YAML object followed by a prompt.') from error


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def context_configuration(selected):
    """Validate explicit capacity at configuration time; unknown is not a claim.

    model_context_tokens is optional provider evidence in the selected role.
    No model catalog or provider capacity is inferred from a model name.
    """
    app = selected['app']
    if app == 'codex':
        return dict(requested_auto_compact_tokens=None, configured_auto_compact_tokens=None,
                    effective_auto_compact_tokens=None, effective_availability='not-applicable',
                    model_context_tokens=None, availability='not-applicable', context_env={})
    if app != 'claude':
        raise Refused('AGENT_CONFIG', 'Company agents require an explicitly chosen Claude or Codex app.')
    capacity = selected.get('model_context_tokens')
    if capacity is not None and (type(capacity) is not int or capacity < 1):
        raise Refused('ROLE_CONTEXT_CONFIG', 'Model context capacity must be a positive token count or unknown.')
    if capacity is not None and capacity < 400000:
        raise Refused('ROLE_CONTEXT_CAPACITY', 'The selected model cannot provide a 400k auto-compact window; choose a supported model explicitly.')
    return dict(requested_auto_compact_tokens=400000, configured_auto_compact_tokens=400000,
                effective_auto_compact_tokens=None, effective_availability='unobserved',
                model_context_tokens=capacity, availability='unknown' if capacity is None else 'supported',
                context_env={'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '400000'})


class RoleCatalog:
    """User role files win over workspace settings and shipped recommendations.

    Role files contain YAML front matter (app, model, reasoning_effort, count,
    enabled, merged_into) and Markdown prompt text. Missing execution choices
    are reported as incomplete, never replaced with a provider's defaults.
    """
    def __init__(self, root, settings=None, *, defaults=DEFAULTS):
        self.root, self.defaults = Path(root), Path(defaults)
        self.settings = read_json(self.root / 'settings.json', settings or {})
        if (not isinstance(self.settings, dict) or not isinstance(self.settings.get('roles', {}), dict)
                or not isinstance(self.settings.get('prompts', {}), dict)):
            raise Refused('ROLE_CONFIG', 'Role settings and prompt mappings must be objects.')
        self._proposed = {}

    def _path(self, name, directory):
        path = directory / (role_name(name) + '.md')
        if not path.resolve().is_relative_to(directory.resolve()):
            raise Refused('ROLE_CONFIG', 'Role files must remain inside their role directory.')
        return path

    def names(self):
        configured = self.settings.get('roles', {})
        if not isinstance(configured, dict):
            raise Refused('ROLE_CONFIG', 'settings.roles must be an object.')
        return sorted(set(ROLE_NAMES) | set(configured) | set(self._proposed) | {p.stem for p in (self.root / 'roles').glob('*.md')})

    def _load(self, name):
        name = role_name(name)
        default = self._path(name, self.defaults)
        options, prompt = document(default) if default.is_file() else ({'enabled': True, 'count': 1}, '')
        # Older workspace selections remain visible but still require explicit effort.
        old = self.settings.get(name)
        if old is None and name in ('drafter','reviewer') and isinstance(self.settings.get('agent'),str):
            old={'agent':self.settings['agent']}
        if isinstance(old, dict):
            options.update({k: v for k, v in old.items() if k in ('app', 'model', 'reasoning_effort', 'count', 'enabled', 'merged_into')})
            if 'agent' in old and 'app' not in old:
                options['app'] = old['agent']
        configured = self.settings.get('roles', {}).get(name, {})
        if not isinstance(configured, dict):
            raise Refused('ROLE_CONFIG', 'Each role setting must be an object.')
        options.update(configured)
        override = self._path(name, self.root / 'roles')
        if override.is_file() or name in self._proposed:
            chosen, prompt = self._proposed.get(name) or document(override)
            options.update(chosen)
        elif name in self.settings.get('prompts', {}) or (isinstance(old, dict) and (self.root / 'prompts' / (name + '.md')).is_file()):
            path = (self.root / self.settings.get('prompts', {}).get(name, 'prompts/' + name + '.md')).resolve()
            if not path.is_relative_to(self.root.resolve()) or not path.is_file():
                raise Refused('ROLE_CONFIG', 'Role prompt files must exist inside the workspace.')
            prompt = path.read_text()
        count = options.get('count', 1)
        if type(count) is not int or count < 0:
            raise Refused('ROLE_CONFIG', 'Role count must be a nonnegative integer.')
        enabled = options.get('enabled', True)
        if type(enabled) is not bool:
            raise Refused('ROLE_CONFIG', 'Role enabled must be true or false.')
        missing = [key for key in ('app', 'model', 'reasoning_effort')
                   if not isinstance(options.get(key), str) or not options[key].strip()]
        if not prompt.strip():
            missing.append('prompt')
        return {**options, 'editable_settings':copy.deepcopy(options), 'name': name, 'session_name': options.get('session_name', options.get('name')), 'prompt': prompt, 'count': count,
                'enabled': enabled and count > 0, 'missing': missing,
                'complete': not missing, 'overridden': override.is_file() or name in self._proposed or bool(configured) or isinstance(old, dict) or name in self.settings.get('prompts', {}),
                'default_digest': fingerprint(default) if default.is_file() else None}

    def get(self, name, *, require_ready=False):
        chain, requested = [], name
        while True:
            if name in chain:
                raise Refused('ROLE_CONFIG', 'Merged role references form a cycle.')
            chain.append(name)
            value = self._load(name)
            if not value['enabled'] or not value.get('merged_into'):
                break
            name = role_name(value['merged_into'])
        value = {**value, 'requested_role': requested, 'merged_roles': chain[:-1]}
        if require_ready:
            if not value['enabled']:
                raise Refused('ROLE_DISABLED', 'This role is disabled by your settings.')
            if not value['complete']:
                raise Refused('ROLE_INCOMPLETE', 'Choose and confirm ' + ', '.join(value['missing']) + ' for ' + value['name'] + '.')
        return value

    def staged(self, *, settings=None, overrides=None):
        """Clone full settings and pending role files for pure normal resolution.

        overrides maps role names to {settings: full_front_matter, prompt: text}.
        Construction validates data shape, not role readiness or capacity, and
        performs no writes, locks, model execution or environment changes.
        """
        candidate = copy.copy(self)
        candidate.settings = copy.deepcopy(self.settings if settings is None else settings)
        candidate._proposed = copy.deepcopy(self._proposed)
        if (not isinstance(candidate.settings,dict) or not isinstance(candidate.settings.get('roles',{}),dict)
                or not isinstance(candidate.settings.get('prompts',{}),dict)):
            raise Refused('ROLE_CONFIG', 'Role settings and prompt mappings must be objects.')
        if overrides is not None:
            if not isinstance(overrides,dict):
                raise Refused('ROLE_CONFIG', 'Supply pending role files as a mapping.')
            for name, source in overrides.items():
                role_name(name)
                if (not isinstance(source,dict) or set(source)!={'settings','prompt'}
                        or not isinstance(source['settings'],dict) or not isinstance(source['prompt'],str)):
                    raise Refused('ROLE_CONFIG', 'A pending role file needs full front matter and prompt text.')
                candidate._proposed[name] = (copy.deepcopy(source['settings']), source['prompt'])
        return candidate

    def _worker_depends_on(self, changed):
        name, seen = 'worker', set()
        while name not in seen:
            if name in changed:
                return True
            seen.add(name)
            try:
                selected = self._load(name)
                if not selected['enabled'] or not selected.get('merged_into'):
                    return False
                name = role_name(selected['merged_into'])
            except Refused:
                # An unrelated edit does not acquire validation of another role.
                return False
        return False

    def validate_worker_context(self, *, changed_roles=None, settings=None, overrides=None):
        """Pure capacity validation for current or staged effective worker choices.

        settings, when supplied, is the complete staged settings object. overrides
        maps role names to {settings: full_front_matter, prompt: text} for pending
        role files. Neither the catalog, inputs nor workspace are mutated.
        changed_roles=None checks the worker; otherwise only edits on its active
        merge chain trigger validation. Disabled/incomplete workers and other
        providers retain their choices without new role-configuration policy.
        """
        if changed_roles is not None:
            if not isinstance(changed_roles,(list,tuple,set,frozenset)):
                raise Refused('ROLE_CONFIG', 'Supply the changed role names as a collection.')
            changed_roles = {role_name(name) for name in changed_roles}
            if not changed_roles:
                return None
        candidate = self.staged(settings=settings, overrides=overrides)
        if changed_roles is not None and not candidate._worker_depends_on(changed_roles):
            return None
        worker = candidate.get('worker')
        if not worker['enabled'] or not worker['complete'] or worker.get('app') not in ('claude','codex'):
            return None
        return context_configuration(worker)

    def catalog(self):
        rows, current, overridden = [], {}, set()
        for name in self.names():
            resolved=self.get(name)
            source=self._load(name)
            current[name] = source['default_digest']
            if source['overridden']:
                overridden.add(name)
            rows.append({**resolved,'editable_settings':source['editable_settings'],'source_prompt':source['prompt']})
        return {'roles':rows,'notices':self._notices(self._previous_defaults(), current, overridden),
                'defaults_token':self._defaults_token(current)}

    def _defaults_path(self):
        path = self.root / '.private/role-defaults.json'
        if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(self.root.resolve()):
            raise Refused('ROLE_DEFAULTS', 'Default-role observations must stay inside the workspace.')
        return path

    def default_digests(self):
        return {name: self._load(name)['default_digest'] for name in self.names()}

    def defaults_token(self):
        return self._defaults_token(self.default_digests())

    @staticmethod
    def _defaults_token(current):
        return hashlib.sha256(json.dumps(current, sort_keys=True,
            separators=(',', ':')).encode()).hexdigest()

    def _previous_defaults(self):
        path = self._defaults_path()
        try:
            previous = read_json(path, {})
        except (OSError, ValueError) as error:
            raise Refused('ROLE_DEFAULTS', 'Preserve and repair the default-role observations.') from error
        if (not isinstance(previous, dict) or any(not isinstance(name, str) or
                (digest is not None and (not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest)))
                for name, digest in previous.items())):
            raise Refused('ROLE_DEFAULTS', 'Preserve and repair the default-role observations.')
        return previous

    def _baseline_defaults(self):
        self._previous_defaults()
        if not self._defaults_path().exists():
            write_json(self._defaults_path(), self.default_digests())

    def record_defaults(self):
        """Initialize an absent baseline; updates never dismiss existing notices."""
        with locked(self.root):
            self._baseline_defaults()
            return self.catalog()

    def default_notices(self):
        previous = self._previous_defaults()
        current = self.default_digests()
        return self._notices(previous, current)

    def _notices(self, previous, current, overridden=None):
        return [{'role': name, 'code': 'ROLE_DEFAULT_CHANGED',
                 'message': 'The shipped default changed; your role override was kept.'}
                for name in current if (name in overridden if overridden is not None else self._load(name)['overridden'])
                and name in previous and previous[name] != current[name]]

    def acknowledge_defaults(self, *, seen=None):
        """Record inspected defaults without changing any user role file."""
        with locked(self.root):
            current = self.default_digests()
            if seen is not None and seen != self._defaults_token(current):
                raise Refused('ROLE_DEFAULTS_CHANGED', 'Reload the role defaults before acknowledging their changes.')
            notices = self._notices(self._previous_defaults(), current)
            write_json(self._defaults_path(), current)
            return notices

    def save(self, name, settings, prompt):
        with locked(self.root):
            return self._save(name, settings, prompt)

    def _save(self, name, settings, prompt):
        name = role_name(name)
        assert_writable(self.root)
        if not isinstance(settings, dict) or not isinstance(prompt, str):
            raise Refused('ROLE_CONFIG', 'Supply role settings and a Markdown prompt.')
        candidate = RoleCatalog(self.root, self.settings, defaults=self.defaults)
        candidate._proposed[name] = (settings, prompt)
        candidate.get(name)
        context = candidate.validate_worker_context(changed_roles=[name])
        self._baseline_defaults()
        write_text(self._path(name, self.root / 'roles'), '---\n' + yaml.safe_dump(settings, sort_keys=False) + '---\n' + prompt)
        result = self.get(name)
        if context is not None:
            result['worker_context'] = context
        return result

    def configure(self, name, settings, *, confirmed, prompt=None):
        """Save explicitly confirmed source choices while preserving its prompt."""
        if confirmed is not True or not isinstance(settings,dict):
            raise Refused('ROLE_CONFIRMATION','Confirm the displayed app, model, effort and role settings.')
        name=role_name(name)
        with locked(self.root):
            latest=RoleCatalog(self.root,self.settings,defaults=self.defaults)
            self.settings=latest.settings
            source=latest._load(name)
            chosen={**source['editable_settings'],**settings}
            if 'agent' in settings and 'app' not in settings:
                chosen['app']=settings['agent']
            text=source['prompt'] if prompt is None else prompt
            if not isinstance(text,str): raise Refused('ROLE_CONFIG','The prompt must be Markdown text.')
            candidate=RoleCatalog(self.root,self.settings,defaults=self.defaults)
            candidate._proposed[name]=(chosen,text)
            effective=candidate.get(name)
            if effective['enabled'] and not effective['complete']:
                raise Refused('ROLE_INCOMPLETE','Choose and confirm '+', '.join(effective['missing'])+' for '+name+'.')
            saved = self._save(name,chosen,text)
            result = next(row for row in self.catalog()['roles'] if row['requested_role']==name)
            if 'worker_context' in saved:
                result['worker_context'] = saved['worker_context']
            return result

    def generate_claude(self):
        """Generate disposable definitions from the same resolved role catalog."""
        assert_writable(self.root)
        directory = self.root / '.private/generated-claude-agents'
        definitions = []
        for name in self.names():
            role = self.get(name)
            if not role['enabled'] or role.get('app') != 'claude':
                continue
            role = self.get(name, require_ready=True)
            header = {'name': 'career-' + name, 'description': 'Career ' + name,
                      'model': role['model'], 'effort': role['reasoning_effort']}
            definitions.append((name, header, role['prompt']))
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        generated = []
        # Validate every chosen role before replacing any generated definitions.
        for path in directory.glob('career-*.md'):
            path.unlink()
        for name, header, prompt in definitions:
            path = directory / ('career-' + name + '.md')
            write_text(path, '---\n' + yaml.safe_dump(header, sort_keys=False) + '---\n<!-- Generated from Career roles; edit roles/*.md. -->\n' + prompt)
            generated.append(str(path))
        return generated
