"""One-action planning on explicit current observations, without any browser."""
import environment

import ast
from copy import deepcopy
import json
from pathlib import Path

import pytest

import entry_plans
from entry_plans import plan_entries
from runtime import Refused


FIXTURE = Path(__file__).with_name('fixtures') / 'entry-plans' / 'two-groups.json'


@pytest.fixture
def observed():
    data = json.loads(FIXTURE.read_text())
    return data['page'], data['profile'], data['bindings']


def advance(page, bindings, result, *, remove_save=False):
    """Fixture transition only; no substitute executor is part of the planner."""
    action = result['next']
    group = next(g for g in page['repeaters'] if g['selector'] == action['group_selector'])
    entry = next(e for e in group['entries'] if e['selector'] == action['entry_selector'])
    if action['action'] == 'fill':
        next(f for f in page['fields'] if f['selector'] == action['field']['selector'])['value'] = action['value']
    else:
        assert action['action'] == 'save'
        entry['save_control'] = None if remove_save else dict(entry['save_control'], enabled=False)
        match = next(e for g in bindings['groups'] for e in g['entries'] if e['selector'] == action['entry_selector'])
        if remove_save:
            match.pop('save', None)
        else:
            match['save'] = deepcopy(entry['save_control'])
    return dict(result['progress'], after=deepcopy(action))


def complete(page, profile, bindings, *, remove_save=False):
    progress, actions = None, []
    for _ in range(30):
        result = plan_entries(page, profile, bindings, progress=progress)
        if result['status'] == 'complete':
            return result, actions
        actions.append(result['next'])
        progress = advance(page, bindings, result, remove_save=remove_save)
    pytest.fail('Fixture did not finish its finite entries')


def hold(page, profile, bindings, *, progress=None):
    with pytest.raises(Refused) as error:
        plan_entries(page, profile, bindings, progress=progress)
    assert error.value.code == 'ENTRY_PLAN_HOLD'
    return str(error.value)


@pytest.mark.parametrize('remove_save', [False, True])
def test_two_groups_complete_by_current_fields_and_explicit_out_of_order_item_identity(observed, remove_save):
    page, profile, bindings = observed
    before = deepcopy(observed)
    result = plan_entries(page, profile, bindings)
    assert observed == before
    action = result['next']
    assert action['action'] == 'fill' and action['item_index'] == 1
    assert action['profile_key'] == 'work_history.1.title' and action['value'] == 'Earlier Role'
    assert action['field']['selector'] == '#work-item-1-title'
    final, actions = complete(page, profile, bindings, remove_save=remove_save)
    assert final['next'] is None and len(final['progress']['saved']) == 3
    assert [a['group_name'] for a in actions if a['action'] == 'save'] == ['work_history', 'work_history', 'education']
    end = next(a for a in actions if a.get('field', {}).get('selector') == '#compressed-end-0')
    assert end['item_index'] == 1 and end['value'] == '2023-12'
    assert next(a for a in actions if a.get('profile_key') == 'education.0.start')['value'] == '2015'


def test_planning_never_modifies_inputs_or_calls_a_dependency(observed, monkeypatch):
    page, profile, bindings = observed
    def forbidden(*args, **kwargs):
        pytest.fail('A pure planner attempted IO')
    monkeypatch.setattr('builtins.open', forbidden)
    monkeypatch.setattr('subprocess.run', forbidden)
    before = deepcopy(observed)
    result = plan_entries(page, profile, bindings)
    result['next']['field']['value'] = 'Caller-owned copy'
    assert observed == before


@pytest.mark.parametrize('change', ['no-groups', 'missing-group', 'zero-entries', 'collapsed', 'coverage', 'unsettled', 'unknown', 'holds',
    'required-unknown', 'unmapped', 'partial-date', 'overlap', 'missing-index', 'duplicate-index', 'missing-fact', 'unconfirmed',
    'nonblank-mismatch', 'unproven-save', 'different-save', 'human-only', 'unsupported-write', 'unknown-predicate', 'predicate-expression', 'projection-evidence',
    'missing-path', 'duplicate-name', 'not-finite', 'unreadable-value', 'partial-date-value'])
def test_incomplete_or_unproven_current_observation_holds_without_an_action(observed, change):
    page, profile, bindings = observed
    group, match = page['repeaters'][0], bindings['groups'][0]
    first = match['entries'][0]
    if change == 'no-groups':page['repeaters'] = []
    elif change == 'missing-group':bindings['groups'].pop()
    elif change == 'zero-entries':group['entries'] = [];match['entries'] = []
    elif change == 'collapsed':group['collapsed'] = True
    elif change == 'coverage':match.pop('observed_complete')
    elif change == 'unsettled':page['ready'] = False
    elif change == 'unknown':page['unknown'] = ['unreadable control']
    elif change == 'holds':bindings['holds'] = ['Source mapping needs evidence']
    elif change == 'required-unknown':
        page['fields'].append(dict(page['fields'][0], name='Unknown required', selector='#unknown'))
        group['entries'][0]['field_selectors'].append('#unknown')
    elif change == 'unmapped':first['fields'].pop(0)
    elif change == 'partial-date':group['entries'][0]['field_selectors'].remove('#compressed-end-0-month')
    elif change == 'overlap':group['entries'][1]['field_selectors'].append(group['entries'][0]['field_selectors'][0])
    elif change == 'missing-index':first.pop('item_index')
    elif change == 'duplicate-index':match['entries'][1]['item_index'] = first['item_index']
    elif change == 'missing-fact':profile['work_history'][1].pop('title')
    elif change == 'unconfirmed':profile['work_history'][1]['title'] = dict(value='Earlier Role', confirm=True)
    elif change == 'nonblank-mismatch':page['fields'][0]['value'] = 'Different role'
    elif change == 'unproven-save':group['entries'][0]['save_control']['non_submitting'] = False;first['save'] = deepcopy(group['entries'][0]['save_control'])
    elif change == 'different-save':first['save']['selector'] = '#outside-save'
    elif change == 'human-only':page['fields'][0]['human_only'] = True
    elif change == 'unsupported-write':page['fields'][0]['write'] = dict(command='eval')
    elif change == 'unknown-predicate':first['fields'][0]['when'] = dict(path='not_known', equals=False)
    elif change == 'predicate-expression':first['fields'][0]['when'] = 'not current'
    elif change == 'missing-path':first['fields'][0].pop('item_path')
    elif change == 'duplicate-name':page['fields'][1]['name'] = page['fields'][0]['name']
    elif change == 'not-finite':profile['work_history'][1]['title'] = float('nan')
    elif change == 'unreadable-value':page['fields'][0]['value'] = None
    elif change == 'partial-date-value':next(field for field in page['fields'] if field['type'] == 'date-parts')['date_parts_valid'] = False
    else:bindings['groups'][1]['entries'][0]['fields'][1].pop('evidence')
    assert hold(page, profile, bindings)


def test_false_predicate_only_skips_explicit_blank_optional_current_field(observed):
    page, profile, bindings = observed
    field = page['fields'][0]
    field['required'] = False
    bindings['groups'][0]['entries'][0]['fields'][0]['when'] = dict(path='current', equals=True)
    result = plan_entries(page, profile, bindings)
    assert result['next']['field']['selector'] != field['selector']
    field['required'] = True
    hold(page, profile, bindings)


def test_numeric_zero_is_a_known_entry_fact(observed):
    page, profile, bindings = observed
    profile['work_history'][1]['title'] = 0
    assert plan_entries(page, profile, bindings)['next']['value'] == '0'


def test_pending_fill_requires_fresh_exact_readback_and_unchanged_outside_entry(observed):
    page, profile, bindings = observed
    result = plan_entries(page, profile, bindings)
    progress = dict(result['progress'], after=result['next'])
    assert 'repeat' in hold(page, profile, bindings, progress=progress)
    progress = advance(page, bindings, result)
    page['fields'][-1]['value'] = 'Outside change'
    assert 'outside' in hold(page, profile, bindings, progress=progress)


def test_pending_fill_holds_step_source_array_and_binding_identity_races(observed):
    page, profile, bindings = observed
    result = plan_entries(page, profile, bindings)
    progress = advance(page, bindings, result)
    for key in ('step', 'source', 'identity'):
        p, facts, mapped = deepcopy((page, profile, bindings))
        if key == 'step':p['step']['id'] = 'other-step'
        elif key == 'source':facts['work_history'][0]['description'] = 'Changed during uncertain write'
        else:
            mapped['groups'][0]['entries'][0]['item_index'] = 0
            mapped['groups'][0]['entries'][1]['item_index'] = 1
        hold(p, facts, mapped, progress=progress)


def test_pending_action_ignores_unrelated_profile_answers(observed):
    page, profile, bindings = observed
    result = plan_entries(page, profile, bindings)
    progress = advance(page, bindings, result)
    profile['answers'] = dict(work_authorization='Updated separate answer')
    profile['education'][0]['note'] = 'Unrelated group fact'
    assert plan_entries(page, profile, bindings, progress=progress)['status'] == 'ready'


def test_saved_items_ignore_unrelated_profile_changes_but_hold_changed_entry_facts(observed):
    page, profile, bindings = observed
    result, _ = complete(page, profile, bindings, remove_save=True)
    progress = result['progress']
    profile['answers'] = dict(work_authorization='A later answer')
    assert plan_entries(page, profile, bindings, progress=progress)['status'] == 'complete'
    profile['work_history'][0]['description'] = 'Changed source entry'
    assert 'saved' in hold(page, profile, bindings, progress=progress)


@pytest.mark.parametrize('failure', ['same', 'enabled', 'collapsed'])
def test_save_uncertainty_and_collapsed_saved_values_hold_without_replay(observed, failure):
    page, profile, bindings = observed
    progress = None
    while True:
        result = plan_entries(page, profile, bindings, progress=progress)
        if result['next']['action'] == 'save':break
        progress = advance(page, bindings, result)
    pending = dict(result['progress'], after=result['next'])
    if failure == 'enabled':page['fields'][0]['context'] = 'New read, Save still enabled'
    elif failure == 'collapsed':
        selector = result['next']['entry_selector']
        next(e for e in page['repeaters'][0]['entries'] if e['selector'] == selector)['field_selectors'] = []
    hold(page, profile, bindings, progress=pending)


def test_add_uses_only_a_new_observed_entry_and_never_predicts_selectors(observed):
    page, profile, bindings = observed
    done, _ = complete(page, profile, bindings)
    profile['work_history'].append(dict(title='Third explicit role'))
    result = plan_entries(page, profile, bindings, progress=done['progress'])
    action = result['next']
    assert action['action'] == 'add' and action['item_index'] == 2 and 'entry_selector' not in action
    pending = dict(result['progress'], after=action)
    assert 'repeat' in hold(page, profile, bindings, progress=pending)
    current = page['repeaters'][0]
    entry = deepcopy(current['entries'][0])
    entry.update(selector='#new-observed', name='New observed entry', field_selectors=['#new-observed-title'])
    entry['save_control'] = dict(entry['save_control'], selector='#new-observed-save', enabled=True)
    current['entries'].append(entry)
    page['fields'].append(dict(page['fields'][0], selector='#new-observed-title', name='New observed title', value=''))
    bindings['groups'][0]['entries'].append(dict(selector='#new-observed', item_index=2,
        fields=[dict(selector='#new-observed-title', item_path='title')], save=deepcopy(entry['save_control'])))
    new = plan_entries(page, profile, bindings, progress=pending)
    assert new['next']['field']['selector'] == '#new-observed-title' and new['next']['value'] == 'Third explicit role'
    bindings['groups'][0]['entries'][-1]['item_index'] = 0
    hold(page, profile, bindings, progress=pending)


def test_new_fields_outside_pending_fill_entry_are_a_race(observed):
    page, profile, bindings = observed
    result = plan_entries(page, profile, bindings)
    progress = advance(page, bindings, result)
    page['fields'].append(dict(page['fields'][0], selector='#outside-new', name='Outside new input'))
    assert 'outside' in hold(page, profile, bindings, progress=progress)


def test_add_requires_proven_enabled_control_and_does_not_accept_two_new_entries(observed):
    page, profile, bindings = observed
    final, _ = complete(page, profile, bindings)
    profile['work_history'].append(dict(title='Third'))
    control = page['repeaters'][0]['add_control']
    control['non_submitting'] = False
    hold(page, profile, bindings, progress=final['progress'])
    control['non_submitting'] = True
    control['enabled'] = False
    hold(page, profile, bindings, progress=final['progress'])
    control['enabled'] = True
    result = plan_entries(page, profile, bindings, progress=final['progress'])
    progress = dict(result['progress'], after=result['next'])
    for index in (2, 3):
        page['repeaters'][0]['entries'].append(dict(page['repeaters'][0]['entries'][0], selector='#new-' + str(index)))
    assert 'exactly one' in hold(page, profile, bindings, progress=progress)


def test_module_contains_no_site_registration_or_browser_execution_code():
    tree = ast.parse(Path(entry_plans.__file__).read_text())
    imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert not any(name in imports for name in ('integrations', 'workflow', 'pathlib'))
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert not names & {'open', 'eval', 'exec', 'browser', 'subprocess'}
    constants = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    assert not any('workday' in value.lower() or 'data-automation-id' in value for value in constants)


def inline_entries(page, bindings):
    for group, bound in zip(page['repeaters'], bindings['groups']):
        for entry, match in zip(group['entries'], bound['entries']):
            entry['save_control'] = None
            match.pop('save', None)
            match['completion'] = dict(mode='inline', evidence='Fixture source AST/hash proves inline editable entries.')


def test_explicit_inline_entries_fill_complete_and_add_without_any_save_action(observed):
    page, profile, bindings = observed
    inline_entries(page, bindings)
    first = plan_entries(page, profile, bindings)
    assert first['next']['action'] == 'fill' and first['progress']['saved'] == []
    result, actions = complete(page, profile, bindings)
    assert all(action['action'] == 'fill' for action in actions)
    assert len(result['progress']['saved']) == 3
    assert all(record['completion']['mode'] == 'inline' for record in result['progress']['saved'])
    profile['work_history'].append(dict(title='Third inline role'))
    result = plan_entries(page, profile, bindings, progress=result['progress'])
    assert result['next']['action'] == 'add' and result['next']['item_index'] == 2
    pending = dict(result['progress'], after=result['next'])
    group = page['repeaters'][0]
    group['entries'].append(dict(name='New inline entry', selector='#inline-new', field_selectors=['#inline-new-title'], save_control=None))
    page['fields'].append(dict(page['fields'][0], name='New inline title', selector='#inline-new-title', value=''))
    match = dict(selector='#inline-new', item_index=2, fields=[dict(selector='#inline-new-title', item_path='title')],
                 completion=dict(mode='inline', evidence='Fixture source AST/hash proves inline editable entries.'))
    bindings['groups'][0]['entries'].append(match)
    result = plan_entries(page, profile, bindings, progress=pending)
    assert result['next']['action'] == 'fill' and result['next']['value'] == 'Third inline role'
    progress = advance(page, bindings, result)
    result = plan_entries(page, profile, bindings, progress=progress)
    assert result['status'] == 'complete' and result['next'] is None
    assert len(result['progress']['saved']) == 4
    profile['answers'] = {'later': 'Unrelated fact'}
    assert plan_entries(page, profile, bindings, progress=result['progress'])['status'] == 'complete'


@pytest.mark.parametrize('problem', ['omitted', 'empty-evidence', 'object-evidence', 'unknown-mode', 'save-present', 'save-key-absent'])
def test_inline_completion_is_never_inferred_from_an_absent_save(observed, problem):
    page, profile, bindings = observed
    actual_save = deepcopy(page['repeaters'][0]['entries'][0]['save_control'])
    inline_entries(page, bindings)
    entry, match = page['repeaters'][0]['entries'][0], bindings['groups'][0]['entries'][0]
    if problem == 'omitted':match.pop('completion')
    elif problem == 'empty-evidence':match['completion']['evidence'] = ' '
    elif problem == 'object-evidence':match['completion']['evidence'] = {'source': 'untyped'}
    elif problem == 'unknown-mode':match['completion']['mode'] = 'auto-save'
    elif problem == 'save-present':entry['save_control'] = actual_save
    else:entry.pop('save_control')
    hold(page, profile, bindings)


@pytest.mark.parametrize('race', ['proof-removed', 'proof-changed', 'save-appears', 'readback', 'item', 'collapsed'])
def test_virtual_saved_inline_entries_require_the_same_source_proof_and_complete_readback(observed, race):
    page, profile, bindings = observed
    inline_entries(page, bindings)
    result, _ = complete(page, profile, bindings)
    match = bindings['groups'][0]['entries'][0]
    if race == 'proof-removed':match.pop('completion')
    elif race == 'proof-changed':match['completion']['evidence'] = 'A different source hash'
    elif race == 'save-appears':page['repeaters'][0]['entries'][0]['save_control'] = {'enabled': False}
    elif race == 'readback':page['fields'][0]['value'] = ''
    elif race == 'item':profile['work_history'][1]['description'] = 'Changed actual item'
    else:page['repeaters'][0]['entries'][0]['field_selectors'] = []
    hold(page, profile, bindings, progress=result['progress'])


def test_inline_pending_fill_preserves_no_replay_and_outside_entry_race_checks(observed):
    page, profile, bindings = observed
    inline_entries(page, bindings)
    result = plan_entries(page, profile, bindings)
    pending = dict(result['progress'], after=result['next'])
    assert 'repeat' in hold(page, profile, bindings, progress=pending)
    progress = advance(page, bindings, result)
    page['fields'][-1]['value'] = 'Unrelated entry changed'
    assert 'outside' in hold(page, profile, bindings, progress=progress)


@pytest.fixture
def conditional():
    data = json.loads(FIXTURE.with_name('conditional-controller.json').read_text())
    return data['page'], data['profile'], data['bindings']


@pytest.mark.parametrize('required', [False, True])
def test_self_controller_false_native_no_is_known_readback_and_never_unchecked(conditional, required):
    page, profile, bindings = conditional
    page['fields'][1]['required'] = required
    result = plan_entries(page, profile, bindings)
    assert result['next']['field']['selector'] == '#end'
    assert result['next']['value'] == '2023-12'
    progress = advance(page, bindings, result)
    result = plan_entries(page, profile, bindings, progress=progress)
    assert result['status'] == 'complete'
    assert result['progress']['saved'][0]['values']['#current'] == 'No'


def controller_transition(conditional):
    page, profile, bindings = conditional
    profile['work_history'][0] = dict(current=True)
    result = plan_entries(page, profile, bindings)
    assert result['next']['action'] == 'fill'
    assert result['next']['field']['selector'] == '#current' and result['next']['value'] == 'Yes'
    assert result['progress']['saved'] == []
    return result


def test_observed_controller_transition_precedes_blank_required_dependents_then_rebinds(conditional):
    page, profile, bindings = conditional
    result = controller_transition(conditional)
    progress = advance(page, bindings, result)
    page['fields'] = [field for field in page['fields'] if field['selector'] != '#end']
    page['repeaters'][0]['entries'][0]['field_selectors'] = ['#current']
    bindings['groups'][0]['entries'][0]['fields'] = [spec for spec in bindings['groups'][0]['entries'][0]['fields'] if spec['selector'] != '#end']
    result = plan_entries(page, profile, bindings, progress=progress)
    assert result['status'] == 'complete' and result['next'] is None
    assert result['progress']['saved'][0]['values'] == {'#current': 'Yes'}


def test_controller_transition_without_dependent_dom_change_holds_without_replay(conditional):
    page, profile, bindings = conditional
    result = controller_transition(conditional)
    progress = dict(result['progress'], after=result['next'])
    assert 'repeat' in hold(page, profile, bindings, progress=progress)
    progress = advance(page, bindings, result)
    assert hold(page, profile, bindings, progress=progress)


@pytest.mark.parametrize('problem', ['native-yes', 'not-checkbox', 'not-self', 'bool-not-native-no', 'unknown', 'populated-dependent', 'unproven-completion', 'not-boolean'])
def test_controller_exception_does_not_relax_other_false_predicates_or_unproven_actions(conditional, problem):
    page, profile, bindings = conditional
    controller = page['fields'][1]
    specs = bindings['groups'][0]['entries'][0]['fields']
    if problem == 'native-yes':controller['value'] = 'Yes'
    elif problem == 'not-checkbox':controller['type'] = 'text';controller['write']['command'] = 'fill'
    elif problem == 'not-self':profile['work_history'][0]['other'] = False;specs[1]['when']['path'] = 'other'
    elif problem == 'bool-not-native-no':controller['value'] = False
    elif problem == 'unknown':profile['work_history'][0].pop('current')
    elif problem == 'not-boolean':profile['work_history'][0]['current'] = 'No'
    elif problem == 'unproven-completion':bindings['groups'][0]['entries'][0].pop('completion')
    else:
        profile['work_history'][0]['current'] = True
        page['fields'][0]['value'] = '2023-12'
    hold(page, profile, bindings)


def qualification_after_add(observed):
    page, profile, bindings = observed
    old = page['fields'][0]
    old.update(name='Job title', visible_name='Job title', section='Previous role', context='Unchanged native context')
    complete_result, _ = complete(page, profile, bindings)
    profile['work_history'].append(dict(title='Added role'))
    result = plan_entries(page, profile, bindings, progress=complete_result['progress'])
    assert result['next']['action'] == 'add'
    progress = dict(result['progress'], after=result['next'])
    old['name'] = 'Previous role / Job title'
    field = dict(old, selector='#added-title', name='Added entry / Job title', section='Added entry', value='')
    page['fields'].append(field)
    save = dict(page['repeaters'][0]['entries'][0]['save_control'], selector='#added-save', enabled=True)
    page['repeaters'][0]['entries'].append(dict(selector='#added', name='Added entry', field_selectors=['#added-title'], save_control=save))
    bindings['groups'][0]['entries'].append(dict(selector='#added', item_index=2,
        fields=[dict(selector='#added-title', item_path='title')], save=deepcopy(save)))
    return progress


def test_add_duplicate_name_qualification_preserves_every_other_native_fact(observed):
    page, profile, bindings = observed
    progress = qualification_after_add(observed)
    result = plan_entries(page, profile, bindings, progress=progress)
    assert result['next']['action'] == 'fill'
    assert result['next']['field']['selector'] == '#added-title' and result['next']['value'] == 'Added role'


@pytest.mark.parametrize('change', ['visible_name', 'context', 'write', 'type', 'required', 'options', 'section', 'selector',
    'compare', 'human_only', 'id', 'aid', 'form', 'other', 'name', 'no-new-label-evidence', 'no-section-evidence', 'no-owned-evidence'])
def test_add_qualification_never_tolerates_a_changed_contract_or_unproven_rename(observed, change):
    page, profile, bindings = observed
    progress = qualification_after_add(observed)
    old = page['fields'][0]
    if change == 'name':old['name'] = 'Unrelated renamed field'
    elif change == 'no-new-label-evidence':page['fields'][-1]['visible_name'] = 'Different label'
    elif change == 'no-section-evidence':old.pop('section')
    elif change == 'no-owned-evidence':page['repeaters'][0]['entries'][-1]['field_selectors'] = None
    else:old[change] = {'write': {'command': 'type'}, 'required': False, 'options': ['Changed'],
                       'compare': {'mode': 'digits'}, 'human_only': True}.get(change, 'Changed native fact')
    hold(page, profile, bindings, progress=progress)


def test_native_journey_repeated_labels_qualify_existing_names_after_one_add(request, monkeypatch):
    import test_entry_journey as fixture
    html = fixture.HTML.replace('Entry 1 title', 'Job title').replace('Entry 1 employer', 'Company')
    html = html.replace("Entry '+i+' title", 'Job title').replace("Entry '+i+' employer", 'Company')
    monkeypatch.setattr(fixture, 'HTML', html)
    workflow, native = request.getfixturevalue('journey')
    workflow.dispatch('fill', 'job-one')
    assert workflow.fill('job-one')['complete']
    assert native.command('eval', '[window.adds,window.saves,window.finalClicks]') == [1, 2, 0]
    names = {field['name'] for field in workflow.browser.read()['fields']}
    assert {'Entry 1 / Job title', 'Entry 2 / Job title', 'Entry 1 / Company', 'Entry 2 / Company'} <= names
    assert not native.posts


# Shared native fixture entrances; the pure tests above never request them.
from test_entry_journey import journey
from test_form_reader import reader
from test_site_companies import public_runtime
