"""Explicit yes/no Questions write entry facts as typed YAML booleans."""
import environment

import pytest
import yaml

import questions as Q
from runtime import write_json


PID = 'entry-application'
PROFILE = '''# Keep the workspace header.
answers: {}  # Unrelated empty mapping must not rewrite the profile.
work_history:
  - title: Example role  # Keep title comment.
    employer: Example company
CURRENT
  - title: Earlier role
    current: false  # Keep the other entry.
education:
  - school: Example University  # Keep unrelated data and layout.
'''
TARGET = dict(profile_key='work_history.0.current', profile_value_type='boolean', entry_fact=True)


@pytest.fixture
def paths(tmp_path):
    paths = Q.Paths.for_workspace(tmp_path)
    paths.profile.write_text(PROFILE.replace('CURRENT\n', ''))
    write_json(paths.postings / (PID + '.json'), dict(id=PID, status='approved', url='https://fixture.invalid/application'))
    return paths


def ask(paths, **changes):
    arguments = dict(topic='application', title='Current employment', question='Do you currently work here?',
                     kind='yesno', posting_id=PID, applies_to=TARGET.copy())
    arguments.update(changes)
    return Q.add(paths, **arguments)


def leaf(paths):
    value = yaml.safe_load(paths.profile.read_text())['work_history'][0]['current']
    return value['value'] if isinstance(value, dict) else value


@pytest.mark.parametrize('reply,expected', [('Yes', True), ('No', False)])
def test_missing_list_fact_add_answer_round_trip_is_boolean_and_keeps_all_lines(paths, reply, expected):
    before = paths.profile.read_text()
    posting = (paths.postings / (PID + '.json')).read_bytes()
    q = ask(paths)
    files = set(paths.profile.parent.rglob('*'))
    answered = Q.answer(paths, q['id'], reply, by='phone')
    assert answered['answer'] == reply and answered['applied'] and not answered.get('apply_error')
    assert type(leaf(paths)) is bool and leaf(paths) is expected
    assert set(before.splitlines()) <= set(paths.profile.read_text().splitlines())
    assert (paths.postings / (PID + '.json')).read_bytes() == posting
    assert set(paths.profile.parent.rglob('*')) == files, 'Fact answers create no grants or request records'
    assert Q.apply_one(paths, q['id']) == answered


@pytest.mark.parametrize('current', [
    '    current: false  # Keep current comment.',
    '    current: {value: null, confirm: true, note: "Keep note, exactly"}  # Keep current comment.',
    '    current:\n      value: "No"  # Keep value comment.\n      confirm: true\n      note: "Keep note, exactly"',
])
@pytest.mark.parametrize('reply,expected', [('Yes', True), ('No', False)])
def test_existing_list_fact_preserves_metadata_comments_and_other_entries(paths, current, reply, expected):
    original = PROFILE.replace('CURRENT', current)
    paths.profile.write_text(original)
    before = yaml.safe_load(paths.profile.read_text())
    q = ask(paths)
    answered = Q.answer(paths, q['id'], reply, by='phone')
    assert answered['applied'] and not answered.get('apply_error'), answered.get('apply_error')
    assert type(leaf(paths)) is bool and leaf(paths) is expected
    text = paths.profile.read_text()
    after = yaml.safe_load(text)
    assert after['work_history'][1] == before['work_history'][1]
    assert after['education'] == before['education'] and after['answers'] == {}
    for line in original.splitlines():
        if '#' in line:
            assert line.split('#', 1)[1] in text
    assert '# Keep the workspace header.' in text and '# Keep title comment.' in text
    assert '# Keep unrelated data and layout.' in text and '# Keep the other entry.' in text
    node = after['work_history'][0]['current']
    if isinstance(node, dict):
        assert node['note'] == 'Keep note, exactly' and 'confirm' not in node


def test_reanswer_updates_real_boolean_without_changing_question_text_answer_type(paths):
    q = ask(paths)
    for reply, expected in [('Yes', True), ('No', False), ('Yes', True)]:
        answered = Q.answer(paths, q['id'], reply, by='phone')
        assert answered['answer'] == reply and answered['applied']
        assert type(leaf(paths)) is bool and leaf(paths) is expected


@pytest.mark.parametrize('nested', [False, True])
def test_boolean_missing_leaf_expands_empty_mapping_without_reserializing_comments(paths, nested):
    text = ('# Keep header\nwork_history:\n  - title: Example\n    flags: {}  # Keep flags\n'
            if nested else '# Keep header\nwork_history:\n  - {}  # Keep item\n')
    text += 'other: "Keep quotes"  # Keep unrelated\n'
    paths.profile.write_text(text)
    target = dict(TARGET, profile_key='work_history.0.flags.current' if nested else 'work_history.0.current')
    q = ask(paths, applies_to=target)
    answered = Q.answer(paths, q['id'], 'No', by='phone')
    assert answered['applied'] and not answered.get('apply_error'), answered.get('apply_error')
    data = yaml.safe_load(paths.profile.read_text())['work_history'][0]
    value = data['flags']['current'] if nested else data['current']
    assert type(value) is bool and value is False
    assert 'other: "Keep quotes"  # Keep unrelated' in paths.profile.read_text()
    assert all(line.split('#', 1)[1] in paths.profile.read_text() for line in text.splitlines() if '#' in line)


@pytest.mark.parametrize('reply,expected', [('Yes', True), ('No', False)])
def test_empty_indentless_list_item_accepts_typed_fact_without_changing_neighbors(paths, reply, expected):
    text = '# Keep header\nwork_history:\n- {}  # Keep selected item\n- {}  # Keep next item\nother: "Keep quotes"  # Keep unrelated\n'
    paths.profile.write_text(text)
    answered = Q.answer(paths, ask(paths)['id'], reply, by='phone')
    assert answered['applied'] and not answered.get('apply_error'), answered.get('apply_error')
    data = yaml.safe_load(paths.profile.read_text())
    assert data['work_history'] == [{'current':expected}, {}]
    assert type(data['work_history'][0]['current']) is bool
    assert '- {}  # Keep next item\nother: "Keep quotes"  # Keep unrelated\n' in paths.profile.read_text()
    assert '# Keep selected item' in paths.profile.read_text() and paths.profile.read_text().startswith('# Keep header\n')


@pytest.mark.parametrize('reply', ['maybe', 'y', 'n', 'true', 'false', 'YES', '1', True, False, None, {'value': 'Yes'}])
@pytest.mark.parametrize('apply_now', [True, False])
def test_typed_boolean_rejects_noncanonical_or_vague_replies_before_any_write(paths, reply, apply_now):
    q = ask(paths)
    profile = paths.profile.read_bytes()
    question = Q.q_path(paths, q['id']).read_bytes()
    with pytest.raises(Q.AskError):
        Q.answer(paths, q['id'], reply, by='phone', apply_now=apply_now)
    assert paths.profile.read_bytes() == profile
    assert Q.q_path(paths, q['id']).read_bytes() == question


@pytest.mark.parametrize('changes', [
    dict(kind='text'), dict(kind='confirm'), dict(kind='choice', options=['Yes', 'No']),
    dict(applies_to=dict(TARGET, profile_key=None)), dict(applies_to=dict(TARGET, profile_key='work_history..current')),
    dict(applies_to=dict(TARGET, profile_value_type=True)), dict(applies_to=dict(TARGET, profile_value_type='bool')),
])
def test_typed_target_requires_yesno_and_explicit_well_formed_metadata_before_store_write(paths, changes):
    profile = paths.profile.read_bytes()
    with pytest.raises(Q.AskError):ask(paths, **changes)
    assert paths.profile.read_bytes() == profile
    assert not paths.questions.exists()


def test_answer_validates_existing_typed_question_kind_before_mutating_it(paths):
    q = ask(paths)
    q['kind'] = 'text'
    Q.write_q(paths, q)
    question = Q.q_path(paths, q['id']).read_bytes()
    profile = paths.profile.read_bytes()
    with pytest.raises(Q.AskError):Q.answer(paths, q['id'], 'Yes', by='phone')
    assert Q.q_path(paths, q['id']).read_bytes() == question and paths.profile.read_bytes() == profile


@pytest.mark.parametrize('reply,stored', [('Yes', 'Yes'), ('No', 'No'), ('true', 'Yes'), ('n', 'No')])
def test_ordinary_untagged_profile_yesno_behavior_remains_strings(paths, reply, stored):
    q = ask(paths, applies_to=dict(profile_key='work_history.0.current'))
    answered = Q.answer(paths, q['id'], reply, by='phone')
    assert answered['applied'] and leaf(paths) == stored and type(leaf(paths)) is str


@pytest.mark.parametrize('literal', ['"False"', '0', 'null'])
def test_typed_yaml_readback_requires_actual_boolean_not_string_or_number(literal):
    with pytest.raises(Q.AskError):Q._check_yaml('current: ' + literal + '\n', 'current', False)
    Q._check_yaml('current: false\n', 'current', False)
