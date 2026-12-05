"""Plan one observed sub-entry action from explicit profile bindings.

No browser or storage access occurs here. Callers persist ``{**progress,
after: next}`` before executing one action, then pass it with a fresh page and
fresh bindings. A pending action is consumed only after its postcondition is
observed. Missing coverage or uncertain effects raise ENTRY_PLAN_HOLD.
"""
from copy import deepcopy
from datetime import date, datetime
import hashlib
import json
import math

from answer_fields import profile_node
from field_policy import compare_value, multiselect_value, personal_control
from runtime import Refused


def _hold(message):
    raise Refused('ENTRY_PLAN_HOLD', message)


def _digest(value):
    try:
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                        default=lambda item: item.isoformat() if isinstance(item, (date, datetime)) else _hold('Unsupported fact type.')).encode()).hexdigest()
    except (TypeError, ValueError):
        _hold('The entry observation and facts must be serializable data.')


def _path(value):
    if not isinstance(value, str) or not value.strip() or any(not part or part.strip() != part for part in value.split('.')):
        _hold('Bindings need explicit dotted profile paths.')
    return value


def _fact(item, path):
    value = profile_node(item, _path(path))
    if isinstance(value, dict):
        if value.get('confirm') or 'value' not in value:
            _hold('An entry fact is missing or requires confirmation: ' + path)
        value = value['value']
    if value is None or not isinstance(value, (str, bool, int, float, date, list)):
        _hold('An entry fact is missing or not a supported scalar: ' + path)
    if isinstance(value, float) and not math.isfinite(value):
        _hold('An entry fact must be finite.')
    return value


def _enabled(item, binding):
    if 'when' not in binding:
        return True
    condition = binding['when']
    if (not isinstance(condition, dict) or set(condition) != {'path', 'equals'} or
            type(condition['equals']) not in (str, bool, int, float) or
            isinstance(condition['equals'], float) and not math.isfinite(condition['equals'])):
        _hold('Only an explicit item-path equality predicate is supported.')
    value = _fact(item, condition['path'])
    if type(value) not in (str, bool, int, float):
        _hold('A predicate needs a known scalar fact.')
    return type(value) is type(condition['equals']) and value == condition['equals']


def _checkbox_controller(item, binding, field):
    condition = binding.get('when')
    if (field.get('type') == 'checkbox' and field.get('write', {}).get('command') == 'check' and
            not binding.get('transform') and isinstance(condition, dict) and set(condition) == {'path', 'equals'} and
            condition['equals'] is True and binding.get('item_path') == condition['path']):
        value = _fact(item, condition['path'])
        return value if type(value) is bool else None
    return None


def _value(item, binding, field):
    value = _fact(item, binding.get('item_path'))
    transform = binding.get('transform')
    if transform is not None:
        if (not isinstance(transform, dict) or set(transform) != {'op', 'length'} or
                transform['op'] != 'prefix' or type(transform['length']) is not int or
                not 1 <= transform['length'] <= 256 or not isinstance(binding.get('evidence'), str) or
                not binding['evidence'].strip() or isinstance(value, (list, bool))):
            _hold('A projection needs a finite source-declared prefix and its evidence.')
        value = (value.isoformat() if isinstance(value, date) else str(value))[:transform['length']]
    if isinstance(value, bool):
        value = 'Yes' if value else 'No'
    elif isinstance(value, date):
        value = value.isoformat()
    elif isinstance(value, (int, float)):
        value = str(value)
    if field['write']['command'] == 'toggle-options':
        try:
            return multiselect_value(value, field.get('options', []))
        except Refused:
            _hold('The entry choices do not match the observed options.')
    if not isinstance(value, str) or not value.strip() or value == 'Ask me every time':
        _hold('A required entry fact is empty or reserved for a personal answer.')
    if field.get('options') and value not in field['options']:
        _hold('An entry answer needs an exact observed option, not an inferred match.')
    if field.get('type') == 'date-parts':
        from structured_fields import date_parts
        try:
            date_parts(field, value)
        except Refused:
            _hold('The date needs complete known facts matching its observed parts.')
    return value


def _control(control, *, enabled=False):
    if (not isinstance(control, dict) or control.get('non_submitting') is not True or
            not isinstance(control.get('evidence'), str) or not control['evidence'].strip() or
            not isinstance(control.get('selector'), str) or not control['selector'] or
            control.get('tag') not in ('button', 'input') or control.get('type') != 'button' or
            type(control.get('enabled')) is not bool or personal_control(control) or
            control.get('final') or control.get('submitting') or enabled and not control['enabled']):
        _hold('The entry action needs an observed, proven, non-submitting native control.')


def _snapshot(page):
    return deepcopy({key: page.get(key) for key in ('url', 'step', 'fields', 'repeaters')})


def _unique(rows, key):
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get(key), str) or not row[key] for row in rows):
        _hold('The observation needs explicit unique selectors and names.')
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        _hold('An observed identity is ambiguous.')
    return result


def _members(field):
    parts = field.get('write', {}).get('parts')
    if parts is not None:
        if not isinstance(parts, list) or not parts or any(not isinstance(part, dict) or not isinstance(part.get('selector'), str) for part in parts):
            _hold('Composite fields need exact observed part selectors.')
        return {part['selector'] for part in parts}
    return {field['selector']}


def _same(actual, wanted, field):
    try:
        return compare_value(actual, wanted, field['compare'])
    except Refused:
        _hold('The entry field has no supported readback comparison.')


def _qualified_after_add(before, actual, fields, old_fields, new_entry):
    """Prove only the reader's duplicate-label section prefix, not a label edit."""
    label, section = before.get('visible_name'), before.get('section')
    if (not actual or not isinstance(label, str) or not label or before.get('name') != label or
            not isinstance(section, str) or not section or actual.get('name') != section + ' / ' + label or
            {key: value for key, value in before.items() if key != 'name'} !=
            {key: value for key, value in actual.items() if key != 'name'}):
        return False
    selectors = new_entry.get('field_selectors')
    if not isinstance(selectors, list) or not selectors or any(not isinstance(selector, str) for selector in selectors):
        return False
    owned = set(selectors)
    return any(selector not in old_fields and _members(field) <= owned and
               field.get('visible_name') == label and isinstance(field.get('section'), str) and field['section'] and
               field['section'] != section and field.get('name') == field['section'] + ' / ' + label
               for selector, field in fields.items())


def _after(page, profile, progress):
    """Consume one caller-journaled action without ever proposing its replay."""
    saved = deepcopy(progress.get('saved', []))
    if not isinstance(saved, list) or any(not isinstance(record, dict) for record in saved):
        _hold('Saved entry progress must be explicit data records.')
    action = progress.get('after')
    if action is None:
        return saved
    if not isinstance(action, dict) or action.get('action') not in ('add', 'fill', 'save'):
        _hold('The pending entry action is not recognized.')
    before = action.get('before')
    if not isinstance(before, dict) or any(before.get(key) != page.get(key) for key in ('url', 'step')):
        _hold('The pending action left its observed application step.')
    if _digest(profile_node(profile, _path(action.get('profile_path')))) != action.get('profile_digest'):
        _hold('The pending action source array changed during its uncertain effect.')
    if _snapshot(page) == before:
        _hold('The pending action has no new observation; do not repeat it.')
    old_groups = _unique(before.get('repeaters'), 'selector')
    groups = _unique(page.get('repeaters'), 'selector')
    group_selector = action.get('group_selector')
    if set(groups) != set(old_groups) or group_selector not in groups:
        _hold('A pending action changed the observed groups.')
    for selector, group in old_groups.items():
        if selector != group_selector and groups[selector] != group:
            _hold('The pending action changed another group.')
    previous, current = old_groups[group_selector], groups[group_selector]
    if any(previous.get(key) != current.get(key) for key in ('name', 'selector', 'add_control')):
        _hold('The group action contract changed.')
    old_entries = _unique(previous.get('entries'), 'selector')
    entries = _unique(current.get('entries'), 'selector')
    entry_selector = action.get('entry_selector')
    owned = set(old_entries.get(entry_selector, {}).get('field_selectors', []))
    before_fields = _unique(before.get('fields'), 'selector')
    fields = _unique(page.get('fields'), 'selector')
    _unique(list(fields.values()), 'name')
    new_entries = [entry for selector, entry in entries.items() if selector not in old_entries]
    for selector, field in before_fields.items():
        if action['action'] == 'add' or not (_members(field) & owned):
            qualified = (action['action'] == 'add' and len(new_entries) == 1 and
                         _qualified_after_add(field, fields.get(selector), fields, before_fields, new_entries[0]))
            if fields.get(selector) != field and not qualified:
                _hold('The pending action changed a field outside its entry.')
    for selector, entry in old_entries.items():
        if selector != entry_selector and entries.get(selector) != entry:
            _hold('The pending action changed another entry.')
    allowed = set(new_entries[0].get('field_selectors', [])) if action['action'] == 'add' and len(new_entries) == 1 else set(entries.get(entry_selector, {}).get('field_selectors', []))
    for selector in fields.keys() - before_fields.keys():
        if action['action'] == 'save' or not _members(fields[selector]) <= allowed:
            _hold('The action introduced a field outside its observed entry.')
    if action['action'] == 'add':
        if len(entries) != len(old_entries) + 1 or not set(old_entries) < set(entries):
            _hold('Add did not produce exactly one new observed entry.')
        return saved
    if set(entries) != set(old_entries) or entry_selector not in entries:
        _hold('The entry collapsed, disappeared or changed identity.')
    entry = entries[entry_selector]
    if action['action'] == 'fill':
        expected = action.get('field', {})
        actual = fields.get(expected.get('selector'))
        if (not actual or any(actual.get(key) != expected.get(key) for key in ('name', 'type', 'selector', 'write', 'compare', 'options', 'required')) or
                not _same(actual.get('value'), action.get('value'), actual)):
            _hold('The pending fill has no exact native field readback.')
    else:
        if (entry.get('save_control') or {}).get('enabled'):
            _hold('Save has no settled completion; do not repeat it.')
        values = {}
        for selector, field in before_fields.items():
            if _members(field) & owned:
                if fields.get(selector) != field:
                    _hold('Save changed or concealed an entry value.')
                values[selector] = field.get('value')
        source = profile_node(profile, action['profile_path'])
        index = action.get('item_index')
        if not isinstance(source, list) or type(index) is not int or not 0 <= index < len(source):
            _hold('The saved item identity is missing.')
        saved = [record for record in saved if (record.get('group_selector'), record.get('entry_selector')) != (group_selector, entry_selector)]
        saved.append(dict(group_selector=group_selector, entry_selector=entry_selector, profile_path=action['profile_path'],
                          item_index=index, profile_digest=_digest(source[index]), values=values))
    return saved


def plan_entries(page, profile, bindings, *, progress=None):
    """Return version/status/next/progress, or raise a typed ENTRY_PLAN_HOLD.

    Each group binding requires observed_complete:true. Fields reference native
    selectors and item-relative paths; ``when:{path,equals}`` compares known facts.
    The only projection is ``transform:{op:'prefix',length:N}`` with evidence.
    Pending-action hashes cover their source array; saved hashes cover one item.
    """
    if (not isinstance(page, dict) or not isinstance(profile, dict) or
            not isinstance(page.get('url'), str) or not page['url'] or not page.get('step') or
            page.get('ready') is not True or any(page.get(key) for key in ('busy', 'unreadable', 'unknown', 'blocked', 'challenge', 'signed_out', 'confirmation'))):
        _hold('A settled, fully readable current application step is required.')
    if (not isinstance(bindings, dict) or type(bindings.get('version')) is not int or bindings['version'] != 1 or
            not isinstance(bindings.get('holds', []), list) or bindings.get('holds')):
        _hold('The adapter has unresolved entry mappings or an unsupported binding version.')
    groups = _unique(page.get('repeaters'), 'selector')
    bound_groups = _unique(bindings.get('groups'), 'selector')
    if not groups or set(groups) != set(bound_groups):
        _hold('Every observed group needs an exact binding; zero or unobserved groups are unsupported.')
    _unique(list(groups.values()), 'name')
    fields = _unique(page.get('fields'), 'selector')
    _unique(list(fields.values()), 'name')
    if any(not isinstance(field.get('write'), dict) or not isinstance(field.get('compare'), dict) for field in fields.values()):
        _hold('Every current field needs its native write and readback contract.')
    if progress is None:
        progress = dict(version=1, saved=[])
    if not isinstance(progress, dict) or type(progress.get('version')) is not int or progress['version'] != 1:
        _hold('The entry progress version is unsupported.')
    saved = _after(page, profile, progress)
    pending = progress.get('after')
    candidates, occupied, entry_selectors = [], set(), set()
    saved_seen = set()
    for group_selector, group in groups.items():
        binding = bound_groups[group_selector]
        if binding.get('observed_complete') is not True or group.get('collapsed') or group.get('unreadable'):
            _hold('The whole group must be observed; collapsed or unknown entries cannot be assumed complete.')
        path = _path(binding.get('profile_path'))
        items = profile_node(profile, path)
        if not isinstance(items, list) or not items or any(not isinstance(item, dict) for item in items):
            _hold('The bound profile array needs known explicit entries.')
        entries = _unique(group.get('entries'), 'selector')
        mapped = _unique(binding.get('entries'), 'selector')
        if not entries or set(mapped) != set(entries):
            _hold('Every current editable entry needs an explicit profile item identity.')
        if entry_selectors & set(entries):
            _hold('An entry selector cannot identify entries in different groups.')
        entry_selectors.update(entries)
        indices = set()
        for selector, entry in entries.items():
            match = mapped[selector]
            index = match.get('item_index')
            if type(index) is not int or not 0 <= index < len(items) or index in indices:
                _hold('Entry identities must refer to distinct known source items.')
            indices.add(index)
            owned = entry.get('field_selectors')
            if not isinstance(owned, list) or not owned or any(not isinstance(s, str) or not s for s in owned) or len(set(owned)) != len(owned):
                _hold('The entry has no complete observed native field ownership.')
            if occupied & set(owned):
                _hold('An observed field belongs to more than one entry.')
            occupied.update(owned)
            native = {s: field for s, field in fields.items() if _members(field) & set(owned)}
            if not native or any(not _members(field) <= set(owned) for field in native.values()) or set().union(*(_members(f) for f in native.values())) != set(owned):
                _hold('The entry contains unknown or partially owned native fields.')
            field_bindings = _unique(match.get('fields'), 'selector')
            if set(native) != set(field_bindings):
                _hold('All current fields, including required fields, need exact bindings.')
            if 'save' in match and match['save'] != entry.get('save_control'):
                _hold('The bound Save differs from the current observed control.')
            completion = match.get('completion')
            inline = 'completion' in match
            if inline and (not isinstance(completion, dict) or completion.get('mode') != 'inline' or
                           not isinstance(completion.get('evidence'), str) or not completion['evidence'].strip() or
                           'save_control' not in entry or entry['save_control'] is not None):
                _hold('Inline completion needs explicit source evidence and an observed null Save control.')
            if pending and pending['group_selector'] == group_selector:
                old = _unique(next(g for g in pending['before']['repeaters'] if g['selector'] == group_selector)['entries'], 'selector')
                if pending['action'] == 'add' and selector not in old and index != pending['item_index']:
                    _hold('The newly added entry was rebound to the wrong source item.')
                if pending.get('entry_selector') == selector and index != pending['item_index']:
                    _hold('The pending entry source identity changed.')
            if pending:
                previous_identity = next((identity for identity in pending.get('identities', [])
                    if identity['group_selector'] == group_selector and identity['entry_selector'] == selector), None)
                if previous_identity and (previous_identity['item_index'] != index or previous_identity['profile_path'] != path):
                    _hold('An existing explicit entry identity changed after the action.')
            transitions = {}
            for field_selector, field in native.items():
                spec = field_bindings[field_selector]
                if _checkbox_controller(items[index], spec, field) is True and field.get('value') == 'No':
                    if spec['item_path'] in transitions:
                        _hold('A conditional controller has ambiguous native identity.')
                    transitions[spec['item_path']] = field_selector
            changes, values = [], {}
            for field_selector, field in native.items():
                spec = field_bindings[field_selector]
                _path(spec.get('item_path'))
                if 'value' not in field or field['value'] is None or field.get('date_parts_valid') is False:
                    _hold('Every entry value must be readable; partial dates are not blank entries.')
                if personal_control(field) or field.get('human_completed') or field.get('readonly') or field.get('disabled'):
                    _hold('An entry field is reserved, disabled or unreadable for automatic filling.')
                if field['write'].get('command') not in ('fill', 'type', 'select', 'check', 'toggle-options', 'inspect-choice', 'date-parts'):
                    _hold('This entry field has no supported native fill operation.')
                if not _enabled(items[index], spec):
                    if _checkbox_controller(items[index], spec, field) is False and field.get('value') == 'No':
                        values[field_selector] = 'No'
                        continue
                    condition = spec.get('when') or {}
                    if condition.get('path') in transitions and condition.get('equals') is False and field.get('value') == '':
                        # A single proven controller write must precede fresh dependent discovery.
                        values[field_selector] = ''
                        continue
                    if field.get('required') or field.get('value') not in ('', None):
                        _hold('A false predicate still owns a required or populated current field.')
                    values[field_selector] = field.get('value')
                    continue
                expected = _value(items[index], spec, field)
                values[field_selector] = expected
                if not _same(field.get('value'), expected, field):
                    if field.get('value') not in ('', None) and field_selector not in transitions.values():
                        _hold('A populated entry conflicts with its explicitly bound profile item.')
                    changes.append(dict(field=deepcopy(field), value=expected, profile_key=path + '.' + str(index) + '.' + spec['item_path']))
            record = next((r for r in saved if r.get('group_selector') == group_selector and r.get('entry_selector') == selector), None)
            if record:
                saved_seen.add((group_selector, selector))
                if record.get('completion') is not None and record['completion'] != completion:
                    _hold('The inline completion proof changed or disappeared.')
                if (record.get('profile_path') != path or record.get('item_index') != index or record.get('profile_digest') != _digest(items[index]) or
                        record.get('values') != {s: f.get('value') for s, f in native.items()} or changes):
                    _hold('A previously saved entry changed source identity, facts or visible readback.')
            control = entry.get('save_control')
            if control is not None:
                _control(control)
            elif not record and not inline:
                _hold('An entry without a proven visible Save has unknown completion.')
            common = dict(group_name=group['name'], group_selector=group_selector, profile_path=path, item_index=index,
                          entry_selector=selector, profile_digest=_digest(items))
            if changes:
                change = next((change for change in changes if change['field']['selector'] in transitions.values()), changes[0])
                candidates.append(dict(common, action='fill', **change))
            elif control and control['enabled']:
                candidates.append(dict(common, action='save'))
            elif inline and not record:
                saved.append(dict(group_selector=group_selector, entry_selector=selector, profile_path=path,
                    item_index=index, profile_digest=_digest(items[index]),
                    values={s: f.get('value') for s, f in native.items()}, completion=deepcopy(completion)))
                saved_seen.add((group_selector, selector))
        if len(indices) < len(items):
            _control(group.get('add_control'))
            candidates.append(dict(action='add', group_name=group['name'], group_selector=group_selector,
                                   profile_path=path, item_index=next(i for i in range(len(items)) if i not in indices), profile_digest=_digest(items)))
    if saved_seen != {(r.get('group_selector'), r.get('entry_selector')) for r in saved}:
        _hold('A previously saved entry is no longer fully observed.')
    action = candidates[0] if candidates else None
    if action:
        if action['action'] == 'add':
            _control(groups[action['group_selector']]['add_control'], enabled=True)
        action['before'] = _snapshot(page)
        action['identities'] = [dict(group_selector=group['selector'], entry_selector=entry['selector'],
                                   profile_path=group['profile_path'], item_index=entry['item_index'])
                                for group in bindings['groups'] for entry in group['entries']]
    return dict(version=1, status='ready' if action else 'complete', next=action, progress=dict(version=1, saved=saved))
