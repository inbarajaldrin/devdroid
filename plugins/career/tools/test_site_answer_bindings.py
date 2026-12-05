"""Original answer branches rendered as public OpenCLI data adapters; isolated snapshots only."""
import environment
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from runtime import Refused
from site_adapter_import import Source
from site_answer_bindings import render_answer_bindings
from test_form_reader import reader

FIXTURE = Path(__file__).parent / 'fixtures/site-answer-bindings'


@pytest.fixture(scope='module')
def programs(tmp_path_factory):
    directory = tmp_path_factory.mktemp('bound-answer-programs')
    source = Source(FIXTURE)
    result = {}
    for site in ('bamboohr', 'smartrecruiters', 'workday', 'linkedin'):
        rendered = render_answer_bindings(source, site)
        root = directory / site; root.mkdir()
        for name, text in rendered['files'].items():
            (root / name).write_text(text)
        result[site] = root, rendered
    return result


@pytest.fixture
def snapshot():
    return dict(profile={
        'name': {'first_name': 'Casey', 'last_name': 'Example'},
        'contact': {'email': 'fixture@example.invalid', 'phone': '+1 555 123 4567', 'phone_national': '5551234567'},
        'location': {'country': 'US', 'city': 'Riverton'},
        'answers': {'start_availability': 'May 2032 (flexible)', 'gpa': '3.8', 'degree_level': 'PhD (in progress)',
                    'expected_graduation': 'December 2033', 'years_experience': '5'},
        'education': [{'school': 'Example University', 'degree': 'Master of Science', 'in_progress': False, 'gpa': '3.8', 'gpa_scale': '4'},
                      {'school': 'Current University', 'degree': 'PhD', 'field': 'Robotics', 'in_progress': True}],
        'work_history': [{'title': 'Research Engineer', 'employer': 'Example Labs, Inc.'}],
        'tool_years': {'Python': '4'}},
        answers={}, reuse_answers=[], fields=[], state={}, company='Fixture Corp', rules=[], posting_text='', found_on=None,
        step_fields=[],step_labels=[],channel='linkedin')


def call(programs, site, operation, context, arguments=None):
    root, _ = programs[site]
    reply = subprocess.run([sys.executable, '-I', str(root / 'bound-answers.py')],
        input=json.dumps(dict(operation=operation, context=context, arguments=arguments or {})),
        text=True, capture_output=True, timeout=15)
    payload = json.loads(reply.stdout)
    return reply, payload


def data(programs, site, operation, context, arguments=None):
    reply, payload = call(programs, site, operation, context, arguments)
    assert reply.returncode == 0 and payload['ok'] is True, payload
    return payload['data']


def observe_native(snapshot,field):
    """Declare an isolated current native/source observation for scalar decision cases."""
    field.setdefault('selector','#fixture-native')
    snapshot['fields']=[deepcopy(field)]
    snapshot['step_fields']=[dict(fid='fixture-source',label=field.get('name')or field.get('label'),
        widget=field.get('type','text'),required=bool(field.get('required')),refs={'input':{'sel':field['selector'],'nth':None}})]
    return field


def test_source_is_ast_only_and_receipts_hash_exact_original_symbols(programs):
    for site, (_, rendered) in programs.items():
        assert rendered['pending'] == []
        assert rendered['command']['name'] == 'bound-answers' and 'public_core' not in rendered['command']
        assert rendered['command']['browser'] is False and rendered['command']['transport'] == 'public'
        assert rendered['field_resolver']['arguments'] == ['--helper', 'resolve-field']
        for proof in rendered['proof']:
            tree = ast.parse((FIXTURE / proof['source']).read_text())
            original = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == proof['symbol'])
            assert proof['source_sha256'] == hashlib.sha256(ast.unparse(original).encode()).hexdigest()
            assert proof['status'] == 'verified' and proof['proof']
        code = rendered['files']['bound-answers.py']
        assert 'Original source fixture must never execute' not in code
        assert '.read_text(' not in code and '.short_answers(' not in code and 'import apply ' not in code
        assert 'import custom_apply' not in code and 'import answers_index' not in code


def test_all_original_decision_and_fallback_branches_are_retained(programs):
    controls = (ast.If, ast.IfExp, ast.For, ast.While, ast.Try, ast.ExceptHandler, ast.Return)
    for _, (_, rendered) in programs.items():
        compiled = ast.parse(rendered['files']['bound-answers.py'])
        for module, names in rendered['replacements'].items():
            original = ast.parse((FIXTURE / module).read_text())
            for name in names:
                before = next(n for n in original.body if isinstance(n, ast.FunctionDef) and n.name == name)
                after = next(n for n in compiled.body if isinstance(n, ast.FunctionDef) and n.name == name)
                assert [type(n) for n in ast.walk(before) if isinstance(n, controls)] == [type(n) for n in ast.walk(after) if isinstance(n, controls)]


def test_bamboo_date_and_nondate_fallback_are_both_ported(programs, snapshot):
    answer = data(programs, 'bamboohr', 'date_available', snapshot,
                  {'f': {'label': 'Date Available', 'widget': 'text', 'options': []}})
    assert answer['value'] == '05/01/2032' and answer['profile_key'] == 'answers.start_availability'
    snapshot['answers']['Preferred editor'] = 'Vim'
    fallback = data(programs, 'bamboohr', 'date_available', snapshot,
                    {'f': {'label': 'Preferred editor', 'widget': 'text', 'options': []}})
    assert fallback['value'] == 'Vim' and fallback['source'] == 'answers file'
    snapshot['profile']['answers']['start_availability'] = 'Flexible'
    missing = data(programs, 'bamboohr', 'date_available', snapshot,
                   {'f': {'label': 'Date Available', 'widget': 'text'}})
    assert missing == {'needs': 'answers.start_availability names no month and year'}


@pytest.mark.parametrize('question,options,expected', [
    ('What is your GPA?', ['3.0 - 3.4', '3.5 - 4.0'], '3.5 - 4.0'),
    ('Class standing', ['Freshman', 'Sophomore', 'Junior', 'Senior', 'Other'], 'Other'),
    ('Current degree', ['Graduate Student', 'Bachelor'], 'PhD (in progress)'),
    ('Have you completed a doctoral degree?', ['Yes', 'No'], 'No'),
    ('Are you currently enrolled in a Bachelor degree in Biomedical Engineering?', ['Yes', 'No'], 'No'),
])
def test_smart_special_branches(programs, snapshot, question, options, expected):
    answer = data(programs, 'smartrecruiters', 'answer', snapshot, dict(q=question, widget='radio', options=options))
    assert answer['value'] == expected


def test_fallbacks_preserve_rules_reuse_and_sensitive_branches(programs, snapshot):
    snapshot['rules'] = [dict(match=['curious'], answer='Yes', confirm=False, note='Explicit fixture rule')]
    result = data(programs, 'smartrecruiters', 'answer', snapshot, dict(q='Are you curious?', widget='radio', options=['Yes', 'No']))
    assert result['value'] == 'Yes' and result['source'].startswith('screening_rules.yaml:')
    question = 'Which editor do you prefer?'
    snapshot['reuse_answers'] = [dict(question=question, key=question.lower(), answer='Vim', company='Earlier Corp',
        at='2031-01-02', folder='applications/earlier', how='approved by the person')]
    result = data(programs, 'smartrecruiters', 'answer', snapshot, dict(q=question, widget='text', options=[]))
    assert result['value'] == 'Vim' and result['reused']['company'] == 'Earlier Corp'
    result = data(programs, 'smartrecruiters', 'answer', snapshot, dict(q='Are you a U.S. citizen?', widget='radio', options=['Yes', 'No']))
    assert 'needs' in result and not result.get('reused')
    result = data(programs, 'smartrecruiters', 'answer', snapshot,
        dict(q='Application verification please select Option C', widget='radio', options=['A', 'B', 'C']))
    assert result['needs'].startswith('never auto-filled')


def test_mm_yy_season_salary_and_tool_years_fallbacks(programs, snapshot):
    snapshot['answers']['Expected graduation date (MM/YY)'] = 'December 2033'
    args = dict(q='Expected graduation date (MM/YY)', widget='text', options=[])
    assert data(programs, 'smartrecruiters', 'answer', snapshot, args)['value'] == '12/33'
    args = dict(q='Expected graduation date', widget='radio', options=['Fall/Winter 2033', 'Spring/Summer 2033'])
    assert data(programs, 'smartrecruiters', 'answer', snapshot, args)['value'] == 'Fall/Winter 2033'
    args = dict(q='Desired salary', widget='select', options=['$10 - $20/hour', '$40 - $60/hour'])
    assert data(programs, 'smartrecruiters', 'answer', snapshot, args)['value'] == '$40 - $60/hour'
    args = dict(q='How many years of work experience do you have with Python?', widget='text', options=[])
    assert data(programs, 'smartrecruiters', 'answer', snapshot, args)['value'] == '4'


def test_confirmation_and_profile_empty_rule_fallbacks(programs, snapshot):
    answer = data(programs, 'smartrecruiters', 'answer', snapshot,
        dict(q='Privacy notice', widget='select', options=['I have read and acknowledge the privacy notice']))
    assert answer['confirm'] is True
    snapshot['rules'] = [dict(match=['internship', 'duration'], answer='12 weeks', confirm=False, note='Explicit fixture rule')]
    answer = data(programs, 'smartrecruiters', 'answer', snapshot,
        dict(q='What is the internship duration?', widget='text', options=[]))
    assert answer['value'] == '12 weeks' and answer['source'].startswith('screening_rules.yaml:')


@pytest.mark.parametrize('label,value,expected', [
    ('Phone number', '(555) 123-4567', 'contact.phone_national'),
    ('Alternate phone number', '(555) 123-4567', None),
    ('Job title', 'Research Engineer', 'work_history.0.title'),
    ('Company Name', 'Example Labs', 'work_history.0.employer'),
    ('School', 'Example University', 'education.0.school'),
    ('End date', 'Present', 'work_history'),
    ('A new unsourced field', 'An unknown value', None),
])
def test_workday_prefill_source_complete_matching_branches(programs, snapshot, label, value, expected):
    result = data(programs, 'workday', 'prefill_source', snapshot, dict(label=label, value=value))
    assert result is None if expected is None else result[0] == expected


def test_workday_material_derived_education_and_information_remain_pure(programs, snapshot):
    result = data(programs, 'workday', 'education_entries', snapshot)
    assert result[0]['school'] == 'Example University' and result[0]['degree'] == 'Master of Science'
    specs = data(programs, 'workday', 'my_information_specs', snapshot)
    assert next(item for item in specs if item['key'] == 'first_name')['value'] == 'Casey'
    assert next(item for item in specs if item['key'] == 'phone_type')['confirm'] is True


@pytest.mark.parametrize('site,operation,arguments,missing', [
    ('bamboohr', 'date_available', {'f':{'label':'Date Available','widget':'text'}}, 'profile'),
    ('smartrecruiters', 'answer', {'q':'Which editor do you prefer?','widget':'text','options':[]}, 'reuse_answers'),
    ('smartrecruiters', 'answer', {'q':'Which editor do you prefer?','widget':'text','options':[]}, 'answers'),
    ('workday', 'prefill_source', {'label':'Phone','value':'5551234567'}, 'profile'),
])
def test_missing_required_snapshot_never_falls_back_to_original_disk(programs, snapshot, site, operation, arguments, missing):
    snapshot.pop(missing)
    reply, result = call(programs, site, operation, snapshot, arguments)
    assert reply.returncode == 2 and result['code'] == 'ADAPTER_CONTEXT_REQUIRED', result


def test_resolve_field_preserves_fixed_specs_computed_dates_and_exact_site_options(programs, snapshot):
    def resolve(site, field): return data(programs, site, 'resolve-field', snapshot, {'field': observe_native(snapshot,field)})
    result = resolve('bamboohr', dict(name='First name', id='firstName', type='text'))
    assert result == dict(matched=True, value='Casey', meaning='name.first_name', source='profile: name.first_name')
    result = resolve('bamboohr', dict(name='Date Available', id='FabricTextField-42', type='text'))
    assert result['matched'] and result['value'] == '05/01/2032' and result['meaning'] == 'answers.start_availability'
    result = resolve('bamboohr', dict(name='Highest Education Obtained', type='select', options=['PhD', 'Master of Science', 'Bachelor']))
    assert result['value'] == 'Master of Science'
    result = resolve('smartrecruiters', dict(name='Current degree', type='select', options=['Graduate Student', 'Bachelor']))
    assert result['value'] == 'Graduate Student'
    result = resolve('bamboohr', dict(name='Country', type='select', options=['United States (US)', 'US Virgin Islands']))
    assert result['matched'] and result['missing'] and 'value' not in result
    result = resolve('workday', dict(name='Email Address', aid='formField-emailAddress', type='email'))
    assert result['value'] == 'fixture@example.invalid'
    result = resolve('workday', dict(name='Job title', type='text', value='Research Engineer'))
    assert result['value'] == 'Research Engineer' and result['meaning'] == 'work_history.0.title'


def test_unknown_and_missing_fields_do_not_invent_values(programs, snapshot):
    result = data(programs, 'smartrecruiters', 'resolve-field', snapshot,
                  {'field':observe_native(snapshot,dict(name='A unique unexplained question', type='text'))})
    assert result['matched'] is False and result['missing'] and 'value' not in result
    snapshot['profile']['answers']['start_availability'] = None
    result = data(programs, 'bamboohr', 'resolve-field', snapshot,
                  {'field':observe_native(snapshot,dict(name='Date Available', id='FabricTextField-1', type='text'))})
    assert result['matched'] is True and result['missing'] and 'value' not in result


def test_new_source_branch_is_preserved_and_unsafe_late_branch_is_refused(tmp_path):
    source = tmp_path / 'source'; shutil.copytree(FIXTURE, source)
    file = source / 'apply_bamboohr.py'; tree = ast.parse(file.read_text())
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'date_available')
    function.body.insert(1, ast.parse("if f['label'] == 'new branch': return {'value':'retained'}").body[0])
    file.write_text(ast.unparse(ast.fix_missing_locations(tree)))
    rendered = render_answer_bindings(Source(source), 'bamboohr')
    program = tmp_path / 'new.py'; program.write_text(rendered['files']['bound-answers.py'])
    reply = subprocess.run([sys.executable, '-I', str(program)], input=json.dumps(dict(context={'profile':{}},
        operation='date_available', arguments={'f':{'label':'new branch'}})), capture_output=True, text=True, check=True)
    assert json.loads(reply.stdout)['data']['value'] == 'retained'
    function.body.append(ast.parse("if f['label'] == 'unsafe branch': return open('/tmp/never-touch').read()").body[0])
    file.write_text(ast.unparse(ast.fix_missing_locations(tree)))
    with pytest.raises(Refused) as error: render_answer_bindings(Source(source), 'bamboohr')
    assert error.value.code == 'ADAPTER_ANSWER_UNSAFE'


@pytest.mark.parametrize('site,operation,input_,expected', [
    ('bamboohr', 'date_available', {'f':{'label':'Date Available','widget':'text'}}, '05/01/2032'),
    ('smartrecruiters', 'answer', {'q':'What is your GPA?','widget':'radio','options':['3.5 - 4.0']}, '3.5 - 4.0'),
    ('workday', 'prefill_source', {'label':'Job title','value':'Research Engineer'}, 'work_history.0.title'),
    ('bamboohr', 'resolve-field', {'field':{'name':'Date Available','id':'FabricTextField-9','type':'text'}}, '05/01/2032'),
    ('bamboohr', 'resolve-field', {'field':{'name':'Highest Education Obtained','type':'select',
        'options':[{'label':'PhD','selector':'#degree-phd','nth':0},
                   {'label':'Master of Science','selector':'#degree-ms','nth':0},
                   {'label':'Bachelor','selector':'#degree-bs','nth':0}]}}, 'Master of Science'),
    ('smartrecruiters', 'resolve-field', {'field':{'name':'Current degree','type':'select',
        'options':[{'label':'Graduate Student','selector':'#graduate','nth':0},
                   {'label':'Bachelor','selector':'#bachelor','nth':0}]}}, 'Graduate Student'),
])
def test_bound_answers_through_public_opencli(programs, snapshot, tmp_path, browser_dependencies, site, operation, input_, expected):
    root, rendered = programs[site]
    clis = tmp_path / 'clis'; shutil.copytree(root, clis / site)
    runner = Path(__file__).parent / 'testing/opencli_site_adapters.mjs'
    if operation=='resolve-field':observe_native(snapshot,input_['field'])
    args = dict(context=json.dumps(snapshot), input=json.dumps(input_))
    args['helper' if operation == 'resolve-field' else 'operation'] = operation
    reply = subprocess.run(['node', str(runner), browser_dependencies['opencli'], str(clis), site, 'bound-answers', json.dumps(args)],
        text=True, capture_output=True, timeout=30)
    assert reply.returncode == 0, reply.stderr
    result = json.loads(reply.stdout)['result']
    assert result['value'] == expected if isinstance(result, dict) else result[0] == expected


def test_canonical_reuse_entries_use_exact_company_mask_without_fabricating_provenance(programs, snapshot):
    question = 'Which editor does Fixture Corp prefer?'
    snapshot['company'] = 'Another Corp'
    snapshot['reuse_answers'] = [dict(question=question, answer='Vim', company='Fixture Corp',
                                      role='Example role', type='other', status='approved')]
    original = deepcopy(snapshot)
    result = data(programs, 'smartrecruiters', 'answer', snapshot,
                  dict(q='Which editor does Another Corp prefer?', widget='text', options=[]))
    assert result['value'] == 'Vim'
    assert result['reused']['question'] == question
    assert result['reused']['at'] == '' and result['reused']['folder'] is None
    assert 'core snapshot reuse_answers (status: approved)' in result['source']
    assert 'approved by' not in result['source']
    assert snapshot == original
    snapshot['reuse_answers'][0]['date'] = '2031-02-03'
    result = data(programs, 'bamboohr', 'date_available', snapshot,
                  dict(f={'label':'Which editor does Another Corp prefer?','widget':'text','options':[]}))
    assert result['value'] == 'Vim' and result['reused']['at'] == '2031-02-03'


def test_rich_legacy_reuse_provenance_is_preserved(programs, snapshot):
    question = 'Which editor do you prefer?'
    entry = dict(question=question, key=question.lower(), answer='Vim', company='Older Corp',
                 how='supplied legacy provenance', at='2030-03-04', folder='applications/older')
    snapshot['reuse_answers'] = [entry]
    result = data(programs, 'smartrecruiters', 'answer', snapshot, dict(q=question,widget='text',options=[]))
    assert result['reused'] == {key:entry[key] for key in ('question','company','at','folder')}
    assert 'supplied legacy provenance' in result['source']


def test_public_wrapper_accepts_actual_workflow_earlier_answers(programs, snapshot, tmp_path, browser_dependencies):
    from test_workflow import make_system
    workflow = make_system(tmp_path)
    question = 'Which editor do you prefer?'
    answer = 'I prefer Vim for editing Python and documentation because its keyboard workflow is familiar and lets me make precise changes while keeping my attention on the current task.'
    workflow.add_earlier_answer('job-one', question, answer, 'web')
    entries = workflow.earlier_answers()
    assert entries and set(entries[0]) == {'question','answer','company','role','type','status'}
    assert not {'key','how','at','folder'} & set(entries[0])
    snapshot.update(profile=workflow.profile(), reuse_answers=entries)
    native=observe_native(snapshot,{'name':question,'type':'text'})
    root, _ = programs['smartrecruiters']
    clis = tmp_path / 'public-clis'; shutil.copytree(root, clis / 'smartrecruiters')
    args = dict(helper='resolve-field', context=json.dumps(snapshot),
                input=json.dumps({'field':native}))
    runner = Path(__file__).parent / 'testing/opencli_site_adapters.mjs'
    reply = subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),'smartrecruiters','bound-answers',json.dumps(args)],
                           text=True,capture_output=True,timeout=30)
    assert reply.returncode == 0, reply.stderr
    result = json.loads(reply.stdout)['result']
    assert result['matched'] is True and result['value'] == answer
    assert 'core snapshot reuse_answers (status: approved)' in result['source']
    assert not workflow.browser.opened and not workflow.browser.clicks


def linkedin_observation(snapshot,label,widget='text',options=(),value='',required=True):
    field=dict(fid=widget+'|'+label+'#0',label=label,widget=widget,value=value,required=required,
               refs={'input':{'sel':'#observed-target','nth':None}},options=[{'text':text} for text in options])
    snapshot['step_fields']=[field];snapshot['step_labels']=[label]
    snapshot['fields']=[dict(name=label,selector='#observed-target',id='observed-target',type=widget,required=required)]
    return field


def test_linkedin_dates_preserve_all_raw_metadata(programs,snapshot):
    from datetime import date
    field=linkedin_observation(snapshot,'Current date')
    today=date.today()
    raw=data(programs,'linkedin','decide',snapshot,{'f':field})
    assert raw==dict(value=today.strftime('%m/%d/%Y'),alternatives=[today.isoformat()],source="today's date",confirm=False)
    field=linkedin_observation(snapshot,'How many weeks until you can start?')
    raw=data(programs,'linkedin','decide',snapshot,{'f':field})
    days=max(0,(date(2032,5,1)-today).days)
    assert raw['value']==str(max(0,round(days/7))) and raw['profile_key']=='answers.start_availability'
    field=linkedin_observation(snapshot,'Available start date')
    raw=data(programs,'linkedin','decide',snapshot,{'f':field})
    assert raw['value']=='05/01/2032' and str(days) in raw['alternatives']
    assert raw['note'] and raw['profile_value']=='May 2032 (flexible)' and raw['confirm'] is False


def test_linkedin_block_context_prevents_home_address_fallback(programs,snapshot):
    snapshot['profile']['work_history'][0].update(location=dict(city='Employer City',state='Employer State'))
    field=linkedin_observation(snapshot,'City')
    snapshot['step_fields'].insert(0,dict(fid='company-anchor',label='Company Name',value='Example Labs, Inc.',pos=0))
    field['pos']=1;snapshot['step_labels']=['Company Name','City']
    raw=data(programs,'linkedin','decide',snapshot,{'f':field})
    assert raw['value']=='Employer City' and "employer's" in raw['source']
    snapshot['answers']['City (Employment History)']='Chosen employer city'
    assert data(programs,'linkedin','decide',snapshot,{'f':field})['value']=='Chosen employer city'
    snapshot['answers']={}
    field=linkedin_observation(snapshot,'City');snapshot['step_labels']=['City','Postal code']
    assert data(programs,'linkedin','decide',snapshot,{'f':field})['value']=='Riverton'


def test_linkedin_editor_scopes_education_and_descriptions(programs,snapshot):
    snapshot['profile']['education']=[dict(school='Example University',degree='Bachelor',field='Computing',start='2015'),
        dict(school='Example University',degree={'value':'Master of Science','alternatives':['MS']},field='Robotics (Honors)',start='2019')]
    field=linkedin_observation(snapshot,'Degree')
    snapshot['step_fields'].extend([dict(fid='school-editor',label='School',value='Example University'),dict(fid='start-year',label='Start year',value='2019')])
    raw=data(programs,'linkedin','decide',snapshot,{'f':field})
    assert raw['value']=='Master of Science' and raw['alternatives']==['MS']
    field=linkedin_observation(snapshot,'Description','textarea')
    snapshot['step_fields'].append(dict(fid='title-editor',label='Your title',value='Research Assistant, Example Labs'))
    snapshot['answers']={'Description':'Wrong entry wording','Description (Example Labs)':'Exact scoped wording'}
    assert data(programs,'linkedin','decide',snapshot,{'f':field})['value']=='Exact scoped wording'
    snapshot['answers']={};snapshot['profile']['work_history'][0]['description']='Profile role wording'
    assert data(programs,'linkedin','decide',snapshot,{'f':field})['value']=='Profile role wording'


def test_linkedin_channel_phone_and_typeahead_keep_query_strict(programs,snapshot):
    snapshot['profile']['location'].update(state='Example State',state_code='ES',country='United States')
    field=linkedin_observation(snapshot,'Mobile phone number')
    raw=data(programs,'linkedin','decide',snapshot,{'f':field})
    assert raw['value']=='5551234567' and raw['source']=='profile: contact.phone_national'
    field=linkedin_observation(snapshot,'Phone country code','select')
    assert data(programs,'linkedin','decide',snapshot,{'f':field})['value']=='United States (+1)'
    snapshot['profile']['contact']['phone']='+44 1234'
    assert 'needs' in data(programs,'linkedin','decide',snapshot,{'f':field})
    field=linkedin_observation(snapshot,'Location (city)','typeahead')
    raw=data(programs,'linkedin','decide',snapshot,{'f':field})
    assert raw['value']=='Riverton, Example State, United States' and raw['query']=='Riverton' and raw['strict'] is True
    assert raw['required'] is True and 'Riverton, ES' in raw['alternatives']


def test_linkedin_full_reuse_fallback_and_missing_context_are_bound(programs,snapshot):
    field=linkedin_observation(snapshot,'Which editor do you prefer?')
    snapshot['reuse_answers']=[dict(question=field['label'],answer='Vim',company='Earlier Corp',role='Engineer',type='other',status='approved')]
    raw=data(programs,'linkedin','decide',snapshot,{'f':field})
    assert raw['value']=='Vim' and raw['reused']['company']=='Earlier Corp'
    snapshot.pop('reuse_answers')
    reply,payload=call(programs,'linkedin','decide',snapshot,{'f':field})
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('missing,label',[('step_fields','Current date'),('step_labels','City'),('channel','Phone number')])
def test_linkedin_missing_ui_snapshot_is_typed(programs,snapshot,missing,label):
    field=linkedin_observation(snapshot,label)
    snapshot.pop(missing)
    reply,payload=call(programs,'linkedin','decide',snapshot,{'f':field})
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'


def test_linkedin_native_resolver_requires_exact_observed_identity(programs,snapshot):
    linkedin_observation(snapshot,'First name')
    field=dict(name='First name',selector='#observed-target',id='observed-target',type='text')
    raw=data(programs,'linkedin','resolve-field',snapshot,{'field':field})
    assert raw['value']=='Casey' and raw['meaning']=='name.first_name'
    field['selector']='#unobserved'
    reply,payload=call(programs,'linkedin','resolve-field',snapshot,{'field':field})
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'
    field['selector']='#observed-target';snapshot['step_fields'][0]['refs']['input']['nth']=0
    assert call(programs,'linkedin','resolve-field',snapshot,{'field':field})[1]['code']=='ADAPTER_CONTEXT_REQUIRED'


def test_linkedin_helper_rejects_source_fid_without_native_selector_but_raw_decide_accepts_source_field(programs,snapshot):
    observed=linkedin_observation(snapshot,'First name')
    native=dict(name='First name',type='text',fid=observed['fid'])
    reply,payload=call(programs,'linkedin','resolve-field',snapshot,{'field':native})
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'
    assert data(programs,'linkedin','decide',snapshot,{'f':observed})['value']=='Casey'


def test_linkedin_channel_default_requires_exact_source_builder_evidence(programs,tmp_path):
    _,rendered=programs['linkedin'];resolver=rendered['field_resolver']
    assert resolver['context_defaults']=={'channel':'linkedin'}
    function=next(n for n in ast.parse((FIXTURE/'apply_linkedin.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='run')
    assert resolver['context_defaults_evidence']['source_sha256']==hashlib.sha256(ast.unparse(function).encode()).hexdigest()
    assert resolver['context_defaults_evidence']['subset']=='UI channel literal only'
    source=tmp_path/'source';shutil.copytree(FIXTURE,source)
    file=source/'apply_linkedin.py';tree=ast.parse(file.read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='run')
    for node in ast.walk(function):
        if isinstance(node,ast.keyword) and node.arg=='channel' and isinstance(node.value,ast.Constant) and node.value.value=='linkedin':
            node.value.value='unrecognized'
    file.write_text(ast.unparse(tree))
    changed=render_answer_bindings(Source(source),'linkedin')
    assert changed['replacements']=={'apply_linkedin.py':['decide']} and 'context_defaults' not in changed['field_resolver']


def test_linkedin_full_fallback_closure_and_exact_module_receipts(programs):
    _,rendered=programs['linkedin']
    assert rendered['source_modules']==['answers_index.py','apply.py','apply_linkedin.py','apply_workday.py','custom_apply.py']
    assert rendered['replacements']=={'apply_linkedin.py':['decide']}
    original=ast.parse((FIXTURE/'custom_apply.py').read_text())
    compiled=ast.parse(rendered['files']['bound-answers.py'])
    before=next(n for n in original.body if isinstance(n,ast.FunctionDef) and n.name=='resolve_reuse')
    after=next(n for n in compiled.body if isinstance(n,ast.FunctionDef) and n.name.endswith('resolve_reuse'))
    controls=(ast.If,ast.IfExp,ast.For,ast.Try,ast.ExceptHandler,ast.Return)
    assert [type(n) for n in ast.walk(before) if isinstance(n,controls)]==[type(n) for n in ast.walk(after) if isinstance(n,controls)]
    assert any(r.get('computed_key')=='@today' for r in rendered['field_rules'])
    assert any(r.get('computed_key')=='@days_to_start' for r in rendered['field_rules'])
    assert any(r.get('computed_key')=='@start_date' for r in rendered['field_rules'])


def test_linkedin_unknown_root_is_pending_and_unsafe_fallback_is_never_trimmed(tmp_path):
    source=tmp_path/'source';shutil.copytree(FIXTURE,source)
    file=source/'apply_linkedin.py';tree=ast.parse(file.read_text())
    root=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='decide')
    root.body.append(ast.parse("return {'value':'unrecognized branch'}").body[0])
    file.write_text(ast.unparse(tree))
    rendered=render_answer_bindings(Source(source),'linkedin')
    assert rendered['pending'] and rendered['files']=={} and rendered['replacements']=={}
    shutil.copy2(FIXTURE/'apply_linkedin.py',file)
    file=source/'custom_apply.py';tree=ast.parse(file.read_text())
    root=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='resolve_reuse')
    root.body.append(ast.parse("if label == 'late branch': return open('/tmp/never-read').read()").body[0])
    file.write_text(ast.unparse(tree))
    with pytest.raises(Refused) as error:render_answer_bindings(Source(source),'linkedin')
    assert error.value.code=='ADAPTER_ANSWER_UNSAFE'


def test_linkedin_public_command_uses_actual_workflow_and_observed_source_fid(programs,tmp_path,reader,browser_dependencies):
    from test_workflow import make_system
    workflow=make_system(tmp_path)
    question='Which editor do you prefer?'
    answer='I prefer Vim for editing Python and documentation because its keyboard workflow is familiar and lets me make precise changes while keeping my attention on the current task.'
    workflow.add_earlier_answer('job-one',question,answer,'web')
    schema=json.loads((FIXTURE.parent/'site-state/form.json').read_text())
    source='async(hashes,catalog,core)=>{'+schema['BASE']+schema['DEFAULT_SITE_JS']+'\ncore.site_fields=('+schema['FIELDS']+')();return core;}'
    page=reader('<h1>Application</h1><form><label for="editor">'+question+'</label><input id="editor"></form>',extension=source)
    native,=page['fields'];observed,=page['site_fields']
    assert observed['refs']['input']['sel']==native['selector'] and observed['fid']
    context=dict(profile=workflow.profile(),answers={},reuse_answers=workflow.earlier_answers(),fields=page['fields'],state={},
                 company=workflow.record('job-one')['company'],rules=[],posting_text='',found_on=None,
                 step_fields=page['site_fields'],step_labels=[f['label'] for f in page['site_fields']],channel='linkedin')
    root,_=programs['linkedin'];clis=tmp_path/'clis';shutil.copytree(root,clis/'linkedin')
    runner=Path(__file__).parent/'testing/opencli_site_adapters.mjs'
    coverage_args=dict(helper='claims-field',context=json.dumps({'fields':page['fields'],'step_fields':page['site_fields']}),input=json.dumps({'field':native}))
    claimed=subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),'linkedin','bound-answers',json.dumps(coverage_args)],text=True,capture_output=True,timeout=30)
    assert claimed.returncode==0,claimed.stderr
    assert json.loads(claimed.stdout)['result']=={'version':1,'claimed':True}
    args=dict(helper='resolve-field',context=json.dumps(context),input=json.dumps({'field':native}))
    reply=subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),'linkedin','bound-answers',json.dumps(args)],text=True,capture_output=True,timeout=30)
    assert reply.returncode==0,reply.stderr
    result=json.loads(reply.stdout)['result']
    assert result['matched'] is True and result['value']==answer
    assert 'core snapshot reuse_answers' in result['source']
    raw_args=dict(context=json.dumps(context),input=json.dumps({'f':observed}))  # The public operation defaults to decide.
    reply=subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),'linkedin','bound-answers',json.dumps(raw_args)],text=True,capture_output=True,timeout=30)
    assert reply.returncode==0,reply.stderr
    raw=json.loads(reply.stdout)['result']
    assert raw['value']==answer and raw['confirm'] is False and raw['alternatives']==[]
    assert raw['reused']['question']==question and raw['source'].startswith('answers index:')
    assert reader.command('eval','document.getElementById("editor").value')=='' and not reader.posts
    assert not workflow.browser.opened and not workflow.browser.clicks


def coverage_observation():
    field=dict(name='First name',id='native',selector='#native',type='text')
    context=dict(fields=[deepcopy(field)],step_fields=[dict(fid='source-fid',label='First name',widget='text',required=True,
        refs={'input':{'sel':'#native','nth':None}})])
    return field,context


@pytest.mark.parametrize('site',['bamboohr','smartrecruiters','workday','linkedin'])
def test_all_resolvers_claim_exact_owned_fields_before_requiring_facts(programs,site):
    field,context=coverage_observation()
    rendered=programs[site][1]
    coverage=rendered['field_resolver']['coverage']
    assert coverage['version']==1 and coverage['arguments']==['--helper','claims-field']
    assert set(coverage['context_schema']['required'])=={'fields','step_fields'}
    assert data(programs,site,'claims-field',context,{'field':field})==dict(version=1,claimed=True)
    reply,payload=call(programs,site,'resolve-field',context,{'field':field})
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'
    unclaimed=dict(name='Unclaimed',id='outside',selector='#outside',type='text')
    context['fields'].append(unclaimed)
    assert data(programs,site,'claims-field',context,{'field':unclaimed})==dict(version=1,claimed=False)
    context['step_fields']=[]
    assert data(programs,site,'claims-field',context,{'field':field})['claimed'] is False
    context.pop('step_fields')
    assert call(programs,site,'claims-field',context,{'field':field})[1]['code']=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('site',['bamboohr','smartrecruiters','workday','linkedin'])
def test_claims_never_execute_original_answer_functions_or_read_other_snapshot_data(programs,site,tmp_path):
    _,rendered=programs[site]
    program=tmp_path/'claim-only.py'
    guard='''
def forbidden_source_call(*args,**kwargs):
    raise AssertionError('Coverage called source computation')
OPERATIONS={name:forbidden_source_call for name in OPERATIONS}
BINDINGS={name:forbidden_source_call if callable(value) else value for name,value in BINDINGS.items()}
'''
    program.write_text(rendered['files']['bound-answers.py'].replace("if __name__ == '__main__':",guard+"\nif __name__ == '__main__':"))
    field,context=coverage_observation();context.update(profile=None,reuse_answers='not an answer inventory')
    reply=subprocess.run([sys.executable,'-I',str(program)],input=json.dumps(dict(operation='claims-field',context=context,arguments={'field':field})),text=True,capture_output=True,timeout=15)
    assert reply.returncode==0,reply.stdout
    assert json.loads(reply.stdout)['data']==dict(version=1,claimed=True)


@pytest.mark.parametrize('damage',['missing-native','missing-selector','stale-target','duplicate-native','duplicate-source','nth-reference','bad-reference','split-ownership'])
def test_coverage_ambiguous_or_malformed_ownership_is_typed(programs,damage):
    field,context=coverage_observation()
    if damage=='missing-native':context.pop('fields')
    if damage=='missing-selector':field.pop('selector');field['fid']='source-fid'
    if damage=='stale-target':field['selector']='#stale'
    if damage=='duplicate-native':context['fields'].append(deepcopy(field))
    if damage=='duplicate-source':context['step_fields'].append(deepcopy(context['step_fields'][0]))
    if damage=='nth-reference':context['step_fields'][0]['refs']['input']['nth']=0
    if damage=='bad-reference':context['step_fields'][0]['refs']['input']={'facts':{'id':'native'}}
    if damage=='split-ownership':
        context['fields'].append(dict(selector='#different',id='different',type='text'))
        context['step_fields'][0]['refs']['other']={'sel':'#different','nth':None}
    reply,payload=call(programs,'linkedin','claims-field',context,{'field':field})
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('slot',['write','choice','parts','native-options','source-options','source-refs','ref-facts'])
@pytest.mark.parametrize('invalid',[False,0,''])
def test_coverage_rejects_explicit_malformed_optional_observations(programs,slot,invalid):
    field,context=coverage_observation()
    native=context['fields'][0];source=context['step_fields'][0]
    if slot in ('write','choice'):native[slot]=invalid
    if slot=='parts':native['write']={'parts':invalid}
    if slot=='native-options':native['options']=invalid
    if slot=='source-options':source['options']=invalid
    if slot=='source-refs':source['refs']=invalid
    if slot=='ref-facts':source['refs']['input']['facts']=invalid
    reply,payload=call(programs,'linkedin','claims-field',context,{'field':field})
    assert reply.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'


def test_coverage_accepts_null_optional_containers_as_observed_absence(programs):
    field,context=coverage_observation()
    context['fields'][0].update(write=None,choice=None,options=None)
    context['step_fields'][0]['options']=None
    context['step_fields'][0]['refs']['input']['facts']=None
    assert data(programs,'linkedin','claims-field',context,{'field':field})['claimed'] is True


def test_smart_id_ownership_preserves_observed_root_and_never_builds_a_locator(programs):
    field,context=coverage_observation()
    context['step_fields']=[dict(id='native',label='First name',visible=True)]
    assert data(programs,'smartrecruiters','claims-field',context,{'field':field})['claimed'] is True
    roots=['#host']
    field['selector']={'selector':'#native','roots':roots}
    context['fields']=[deepcopy(field)]
    assert call(programs,'smartrecruiters','claims-field',context,{'field':field})[1]['code']=='ADAPTER_CONTEXT_REQUIRED'
    context['step_fields'][0]['roots']=deepcopy(roots)
    assert data(programs,'smartrecruiters','claims-field',context,{'field':field})['claimed'] is True
    context['fields'].append(dict(name='Other root',id='native',selector={'selector':'#native','roots':['#other']},type='text'))
    assert data(programs,'smartrecruiters','claims-field',context,{'field':field})['claimed'] is True


def test_coverage_root_references_use_actual_native_locator_shape(programs):
    field,context=coverage_observation()
    field['selector']={'selector':'input#native','roots':['section#host']}
    context['fields']=[deepcopy(field)]
    context['step_fields'][0]['refs']['input']={'selector':'input#native','roots':['section#host']}
    assert data(programs,'linkedin','claims-field',context,{'field':field})['claimed'] is True
    context['step_fields'][0]['refs']['input']['roots']=['section#other']
    assert data(programs,'linkedin','claims-field',context,{'field':field})['claimed'] is False
    context['step_fields'][0]['refs']['input']['roots']=[{'selector':'#host','kind':'shadow'}]
    assert call(programs,'linkedin','claims-field',context,{'field':field})[1]['code']=='ADAPTER_CONTEXT_REQUIRED'
    context['step_fields']=[dict(selector='input#native',roots=['section#host'])]
    assert data(programs,'linkedin','claims-field',context,{'field':field})['claimed'] is True
    context['step_fields'][0]['selector']={'selector':'input#native','roots':['section#wrong']}
    assert call(programs,'linkedin','claims-field',context,{'field':field})[1]['code']=='ADAPTER_CONTEXT_REQUIRED'


@pytest.mark.parametrize('site',['bamboohr','smartrecruiters','workday','linkedin'])
def test_coverage_helper_through_actual_public_opencli_without_profile(programs,site,tmp_path,browser_dependencies):
    root,_=programs[site];clis=tmp_path/'clis';shutil.copytree(root,clis/site)
    field,context=coverage_observation()
    runner=Path(__file__).parent/'testing/opencli_site_adapters.mjs'
    args=dict(helper='claims-field',context=json.dumps(context),input=json.dumps({'field':field}))
    reply=subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),site,'bound-answers',json.dumps(args)],text=True,capture_output=True,timeout=30)
    assert reply.returncode==0,reply.stderr
    assert json.loads(reply.stdout)['result']==dict(version=1,claimed=True)
