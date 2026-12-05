"""Static alias closure expansion, exercised only with synthetic generated programs."""
if __package__:
    from . import environment
else:
    import environment

import ast
import copy
from datetime import date
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from runtime import Refused
from site_adapter_import import Source
from site_helper_extensions import helper_tree
from site_helper_port import port_helpers

FIXTURES = Path(__file__).with_name('fixtures') / 'site-helper-extensions'
PROFILE = {'name': {'first_name': 'Fixture'},
    'location': {'address_line1': '42 Sample Road', 'postal_code': '00000', 'city': 'Riverton', 'state_code': 'ZZ'},
    'answers': {'start_availability': 'January 2999'},
    'contact': {'phone': '+1 5550100000', 'phone_national': '5550100000'},
    'education': [{'school': 'Fixture University', 'degree': 'Master', 'field': 'Controls', 'in_progress': True, 'start': '2025-01'}],
    'work_history': [{'start': '2024-02'}]}
CTX = {'profile': PROFILE, 'answers': {}, 'state': {'phone_country': 'United States'},
       'step_fields': [{'label': 'School', 'value': 'Fixture University'}]}
EXPECTED = {
    'apply_bamboohr': {'highest_finished'},
    'apply_jobtoolz': {'_line1', 'street', 'house_number'},
    'apply_realhand': {'program'}, 'apply_workable': {'phone_us'}, 'apply_meta': {'spec_res'},
    'apply_amazon': {'spec_for'},
    'apply_linkedin': {'spec_for', 'block_of', 'home_in', 'present_end', 'month_date', 'block_value', 'days_to_start',
                       '_editor_title', 'education_entry', 'education_value', 'entry_description'},
    'apply_workday': {'parse_month_year', 'pval', 'education_entries', 'my_information_specs', 'resolve', 'canon_review'},
}


@pytest.fixture
def source(tmp_path):
    root = tmp_path / 'originals'
    shutil.copytree(FIXTURES, root)
    return Source(root)


def generate(source, module):
    tree = helper_tree(source, module)
    result = port_helpers(tree)
    original = {node.name for node in source.module(module)['tree'].body if isinstance(node, ast.FunctionDef)}
    assert original & set(result['helpers']) == EXPECTED[module]
    assert 'ORIGINAL_FIXTURE_MUST_NOT_EXECUTE' not in result['source']
    return tree, result


def run_generated(tmp_path, result, helper, arguments):
    execution = tmp_path / 'execution'
    execution.mkdir(exist_ok=True)
    program = execution / 'helpers.py'
    program.write_text(result['source'])
    reply = subprocess.run([sys.executable, str(program)], input=json.dumps({'helper': helper, 'arguments': arguments}),
                           cwd=execution, text=True, capture_output=True, timeout=5)
    assert reply.returncode == 0, reply.stderr
    return json.loads(reply.stdout)


@pytest.mark.parametrize('module', EXPECTED)
def test_only_pure_original_helpers_survive_with_their_internal_closure(source, module):
    tree, result = generate(source, module)
    assert isinstance(tree, ast.Module)
    assert all(node.name in result['helpers'] or node.name in result['pending'] for node in tree.body if isinstance(node, ast.FunctionDef))
    imports = [node for node in ast.parse(result['source']).body if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert not any(isinstance(node, ast.Import) and any(item.name.startswith(('apply', 'custom_apply', 'answers_index')) for item in node.names) for node in imports)


@pytest.mark.parametrize('module,helper,arguments,expected', [
    ('apply_bamboohr', 'highest_finished', {'profile': {'education': [{'degree': 'Master'}, {'degree': 'Doctor', 'in_progress': True}]}, 'items': ['Bachelor', 'Master', 'Doctor']}, 'Master'),
    ('apply_jobtoolz', '_line1', {'profile': PROFILE}, ['42', 'Sample Road']),
    ('apply_amazon', 'spec_for', {'label': ' Completed education '}, ['@completed', 'degree only']),
    ('apply_linkedin', 'spec_for', {'label': 'Completed education'}, '@completed'),
    ('apply_linkedin', 'home_in', {'profile': PROFILE, 'value': 'Sample Road'}, True),
    ('apply_linkedin', 'present_end', {'entry': {'start': '2024-01'}, 'field': {'options': ['Present']}, 'label': 'end date', 'current': True}, {'value': 'Present'}),
    ('apply_linkedin', 'month_date', {'value': 'March 2028'}, '03/01/2028'),
    ('apply_linkedin', 'block_value', {'ctx': CTX, 'field': {}, 'block': 'job'}, {'value': '02/01/2024'}),
    ('apply_linkedin', '_editor_title', {'ctx': CTX}, 'Fixture University'),
    ('apply_linkedin', 'education_entry', {'ctx': CTX}, PROFILE['education'][0]),
    ('apply_linkedin', 'education_value', {'ctx': CTX, 'field': {}, 'kind': 'field'}, {'value': 'Controls'}),
    ('apply_linkedin', 'entry_description', {'ctx': {'answers': {'Description (Fixture role)': 'Built fixture tooling.'}}, 'title': 'Fixture role'}, {'value': 'Built fixture tooling.'}),
    ('apply_workday', 'parse_month_year', {'value': 'February 2028'}, '2028-02'),
    ('apply_workday', 'pval', {'profile': PROFILE, 'key': 'location.city'}, ['Riverton', {}]),
    ('apply_workday', 'education_entries', {'profile': PROFILE}, [{'school': 'Fixture University', 'degree': 'Master'}]),
    ('apply_workday', 'my_information_specs', {'profile': PROFILE, 'company': 'Fixture employer', 'rules': []}, [{'key': 'name.first_name', 'value': 'Fixture', 'confirm': False}, {'key': 'location.city', 'value': 'Riverton', 'confirm': False}]),
    ('apply_workday', 'resolve', {'label': 'City', 'widget': 'text', 'options': [], 'ctx': CTX}, {'value': 'Riverton'}),
    ('apply_workday', 'canon_review', {'text': 'Skills\nExpanded preview\nMORE (2)\n3 minutes ago\nResume.pdf\nResume.pdf successfully uploaded', 'rows': []}, ['Skills', 'MORE (2)', 'Resume.pdf']),
])
def test_generated_helpers_run_real_fixture_algorithms(source, tmp_path, module, helper, arguments, expected):
    _, result = generate(source, module)
    assert run_generated(tmp_path, result, helper, arguments) == expected


@pytest.mark.parametrize('module,helper,arguments,value', [
    ('apply_jobtoolz', 'street', {'ctx': CTX, 'field': {'label': 'Street'}}, 'Sample Road'),
    ('apply_jobtoolz', 'house_number', {'ctx': CTX, 'field': {'label': 'House number'}}, '42'),
    ('apply_realhand', 'program', {'ctx': CTX, 'field': {'label': 'Program'}}, 'Fixture University, Master in Controls'),
    ('apply_workable', 'phone_us', {'ctx': CTX, 'field': {'label': 'Phone'}}, '5550100000'),
    ('apply_meta', 'spec_res', {'ctx': CTX, 'field': {'label': 'Location'}, 'spec': {'key': '@location'}}, 'Riverton, ZZ'),
])
def test_alias_profile_answers_preserve_value_and_provenance(source, tmp_path, module, helper, arguments, value):
    _, result = generate(source, module)
    answer = run_generated(tmp_path, result, helper, arguments)
    assert answer['value'] == value and answer['confirm'] is False
    arguments = copy.deepcopy(arguments)
    arguments['ctx']['answers'] = {arguments['field']['label']: 'User override'}
    assert run_generated(tmp_path, result, helper, arguments) == {'value': 'User override', 'source': 'answers file', 'confirm': False}


def test_regex_dictionary_and_literal_month_enumerate_tables(source, tmp_path):
    _, result = generate(source, 'apply_linkedin')
    arguments = {'ctx': {'step_fields': [{'fid': 'one', 'label': 'Company'}, {'fid': 'two', 'label': 'City'}, {'fid': 'three', 'label': 'Other'}]}, 'field': {'fid': 'two'}}
    assert run_generated(tmp_path, result, 'block_of', arguments) == 'job'
    arguments['field']['fid'] = 'three'
    assert run_generated(tmp_path, result, 'block_of', arguments) is None
    before = (date(2999, 1, 1) - date.today()).days
    actual = run_generated(tmp_path, result, 'days_to_start', {'profile': PROFILE})
    assert actual in {before, (date(2999, 1, 1) - date.today()).days}


def test_every_node_is_detached_and_source_evidence_remains_stable(source):
    first = helper_tree(source, 'apply_linkedin')
    snapshots = {name: ast.dump(data['tree'], include_attributes=True) for name, data in source.modules.items()}
    original_ids = {id(node) for data in source.modules.values() for node in ast.walk(data['tree'])}
    assert not original_ids & {id(node) for node in ast.walk(first)}
    second = helper_tree(source, 'apply_linkedin')
    assert ast.dump(first, include_attributes=True) == ast.dump(second, include_attributes=True)
    next(node for node in first.body if isinstance(node, ast.FunctionDef)).name = 'mutated_detached_tree'
    assert snapshots == {name: ast.dump(data['tree'], include_attributes=True) for name, data in source.modules.items()}


def custom_source(tmp_path, text, dependencies=None):
    root = tmp_path / 'custom-originals'
    root.mkdir()
    (root / 'subject.py').write_text(text)
    for name, content in (dependencies or {}).items():
        (root / (name + '.py')).write_text(content)
    return Source(root)


def test_function_lambda_and_comprehension_alias_shadowing(tmp_path):
    source = custom_source(tmp_path, '''import shared as A
from datetime import date

def parameter(A): return A.get('value')
def comprehension(records): return [A.get('value') for A in records]
def nested(profile):
    def read(): return A.get_value(profile)
    return read()
def functional():
    lookup = lambda A: A.get('value')
    return lookup({'value':7})
def shadow_date(date): return date.today()
''', {'shared': 'def get_value(profile): return profile.get("value")'})
    result = port_helpers(helper_tree(source, 'subject'))
    assert {'parameter', 'comprehension', 'nested', 'functional'} <= set(result['helpers'])
    assert 'shadow_date' in result['pending']
    assert run_generated(tmp_path, result, 'parameter', {'A': {'value': 9}}) == 9
    assert run_generated(tmp_path, result, 'comprehension', {'records': [{'value': 3}]}) == [3]
    assert run_generated(tmp_path, result, 'nested', {'profile': {'value': 4}}) == 4
    assert run_generated(tmp_path, result, 'functional', {}) == 7


def test_local_importfrom_and_dotted_stdlib_imports(tmp_path):
    source = custom_source(tmp_path, '''import urllib.parse
from bridge import A as ROOT

def query(url): return urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
def pick(data):
    from shared import get_value as chosen
    return chosen(data)
def exported(data): return ROOT.get_value(data)
''', {'shared': 'def get_value(data): return data.get("value")', 'bridge': 'import shared as A'})
    result = port_helpers(helper_tree(source, 'subject'))
    assert {'query', 'pick', 'exported'} <= set(result['helpers'])
    assert run_generated(tmp_path, result, 'query', {'url': 'https://fixture.invalid/?id=7'}) == {'id': ['7']}
    assert run_generated(tmp_path, result, 'pick', {'data': {'value': 'fixture'}}) == 'fixture'
    assert run_generated(tmp_path, result, 'exported', {'data': {'value': 'aliased'}}) == 'aliased'


@pytest.mark.parametrize('body', [
    'return secret.read_text()', 'return browser.read()',
    'return pure() if data else impure()',
    'return TABLE.pop("a")', 'TABLE["a"] = 3\n    return 3',
    'return TABLE',
])
def test_io_browser_and_mutable_regex_container_escape_stay_pending(tmp_path, body):
    source = custom_source(tmp_path, 'import re\nfrom pathlib import Path\nTABLE={"a":re.compile("a")}\n'
        'def pure(): return 3\ndef impure(): return Path("must-not-read").read_text()\n'
        'def subject(data=None, secret=None, browser=None):\n    ' + body + '\n')
    result = port_helpers(helper_tree(source, 'subject'))
    assert 'subject' not in result['helpers'] and 'subject' in result['pending']
    assert 'impure' in result['pending']


@pytest.mark.parametrize('definition', [
    'MONTHS = {month:index for index,month in enumerate(load_months(),1)}',
    'MONTHS = {month:index for index,month in enumerate(["january"],1) if guard()}',
    'MONTHS = {month:index for index,month in enumerate(["january"],1)}\nMONTHS.update({"changed":2})',
    'MONTHS = OTHER\nOTHER = MONTHS',
])
def test_dynamic_mutated_and_cyclic_tables_never_fake_a_static_success(tmp_path, definition):
    source = custom_source(tmp_path, definition + '\ndef lookup(month): return MONTHS[month]\n')
    result = port_helpers(helper_tree(source, 'subject'))
    assert 'lookup' in result['pending']


def test_late_local_import_is_not_hoisted_before_its_original_use(tmp_path):
    source = custom_source(tmp_path, 'def lookup(data):\n    result=A.get_value(data)\n    import shared as A\n    return result\n',
                           {'shared': 'def get_value(data): return data.get("value")'})
    assert 'lookup' in port_helpers(helper_tree(source, 'subject'))['pending']


def test_changed_dependency_digest_is_a_refusal_not_an_optional_fallback(tmp_path):
    source = custom_source(tmp_path, 'import shared as A\ndef lookup(data): return A.get_value(data)\n',
                           {'shared': 'def get_value(data): return data.get("value")'})
    source.expected['shared.py'] = hashlib.sha256((source.root / 'shared.py').read_bytes()).hexdigest()
    (source.root / 'shared.py').write_text('raise RuntimeError("changed original")')
    with pytest.raises(Refused) as error:
        helper_tree(source, 'subject')
    assert error.value.code == 'ADAPTER_SOURCE_CHANGED'


def test_generated_names_avoid_all_original_local_bindings(tmp_path):
    name = '_career_' + hashlib.sha256(b'shared').hexdigest()[:10] + '_get_value'
    source = custom_source(tmp_path, 'import shared as A\ndef lookup(data, ' + name + '=None):\n    return A.get_value(data)\n',
                           {'shared': 'def get_value(data): return data.get("value")'})
    result = port_helpers(helper_tree(source, 'subject'))
    assert run_generated(tmp_path, result, 'lookup', {'data': {'value': 8}}) == 8


def test_imported_function_defaults_keep_dependency_definition_order(tmp_path):
    source = custom_source(tmp_path, 'import shared as A\ndef lookup(value=A.default_value()): return value\n',
                           {'shared': 'def default_value(): return "fixture default"'})
    result = port_helpers(helper_tree(source, 'subject'))
    assert run_generated(tmp_path, result, 'lookup', {}) == 'fixture default'


def test_module_attribute_function_aliases_follow_detached_pure_closure(tmp_path):
    source=custom_source(tmp_path,'''import shared as C
review=C.digest
other=review
def public(text):return other(text)
def parameter(C):return C.get('value')
''',{'shared':'''import hashlib
import core as AW
digest=AW.digest
raise RuntimeError('ORIGINAL_INITIALIZER')
''','core':'''import hashlib
def digest(text):return hashlib.sha256(text.strip().encode()).hexdigest()
raise RuntimeError('ORIGINAL_INITIALIZER')
'''})
    before={name:ast.dump(data['tree'],include_attributes=True) for name,data in source.modules.items()}
    result=port_helpers(helper_tree(source,'subject'),selected=['public','parameter'])
    assert set(result['helpers'])=={'public','parameter'}
    assert 'ORIGINAL_INITIALIZER' not in result['source']
    assert run_generated(tmp_path,result,'public',{'text':' fixture '})==hashlib.sha256(b'fixture').hexdigest()
    assert run_generated(tmp_path,result,'parameter',{'C':{'value':'local'}})=='local'
    assert all(before[name]==ast.dump(source.modules[name]['tree'],include_attributes=True) for name in before)


@pytest.mark.parametrize('subject,dependencies',[
    ('import shared as C\nalias=C.value\nalias=C.other\ndef public():return alias()\n',
     {'shared':'def value():return 1\ndef other():return 2\n'}),
    ('import shared as C\nalias=C.value\ndef public():return alias()\n',
     {'shared':'def value():return 1\nvalue=load_replacement()\n'}),
    ('import bridge as C\ndef public():return C.alias()\n',
     {'bridge':'import second as AW\nalias=AW.alias\n','second':'import bridge as C\nalias=C.alias\n'}),
    ('import shared as C\nalias=C.value\ndef public():return alias()\n',
     {'shared':'from pathlib import Path\ndef value():return Path("must-not-read").read_text()\n'}),
    ('import shared as C\nalias=C.value\ndef public(C):return C.value()\n',
     {'shared':'def value():return 1\n'}),
])
def test_mutated_cyclic_shadowed_or_io_function_alias_cannot_pass_purity_gate(tmp_path,subject,dependencies):
    source=custom_source(tmp_path,subject,dependencies)
    result=port_helpers(helper_tree(source,'subject'),selected=['public'])
    assert 'public' not in result['helpers']
