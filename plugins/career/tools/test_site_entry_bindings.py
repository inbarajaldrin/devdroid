"""Source evidence and public data adapter proofs using isolated observed-page fixtures."""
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

from site_adapter_import import Source
from site_entry_bindings import _inline_completion,render_entry_bindings
from test_form_reader import reader
from test_site_companies import public_runtime


FIXTURE = Path(__file__).parent / 'fixtures/site-entry-bindings'


@pytest.fixture(scope='module')
def program(tmp_path_factory):
    rendered = render_entry_bindings(Source(FIXTURE), 'workday')
    assert rendered['pending'] == []
    root = tmp_path_factory.mktemp('entry-bindings')
    for name,text in rendered['files'].items():
        (root/name).write_text(text)
    return root,rendered


@pytest.fixture
def observed():
    return json.loads((FIXTURE/'current-page.json').read_text())


def call(program, observed):
    root,_ = program
    process = subprocess.run([sys.executable,'-I',str(root/'entry-bindings.py')],
        input=json.dumps(dict(operation='resolve-entries',context=observed['context'],arguments={'page':observed['page']})),
        text=True,capture_output=True,timeout=15)
    return process,json.loads(process.stdout)


def result(program, observed):
    process,payload = call(program,observed)
    assert process.returncode == 0 and payload['ok'] is True,payload
    return payload['data']


def test_source_is_only_ast_and_proof_is_a_subset(program):
    _,rendered = program
    assert rendered['command'] == dict(name='entry-bindings',site='workday',browser=False,transport='public',
        help='Bind current observed Workday entry fields to the chosen profile snapshot.')
    assert rendered['entry_resolver'] == dict(company='entry-bindings',arguments=['--helper','resolve-entries'],
        context_schema=rendered['context_schema'],version=1,enabled=True,expected_steps=rendered['entry_resolver']['expected_steps'])
    expected=rendered['entry_resolver']['expected_steps']
    assert expected['field']=='step.label' and expected['kinds']==['my_experience']
    assert expected['ordered']==[dict(pattern=rx,flags='i',kind=kind) for rx,kind in Source(FIXTURE).constant('apply_workday','STEP_KINDS')]
    assert rendered['replacements'] == {} and rendered['pending'] == []
    function = next(n for n in ast.parse((FIXTURE/'apply_workday.py').read_text()).body if isinstance(n,ast.FunctionDef))
    receipt, = rendered['proof']
    assert receipt['source_sha256'] == hashlib.sha256(ast.unparse(function).encode()).hexdigest()
    assert receipt['subset'] == 'current observed entry field bindings'
    rules = {r['aid']:r for r in rendered['entry_rules']}
    assert len(rules) == 13
    assert rules['formField-companyName']['item_path'] == 'employer'
    assert rules['formField-endDate']['when'] == dict(path='current',equals=False)
    emitted = rendered['files']['entry-bindings.py']
    assert 'ensure_blocks' not in emitted and 'must never execute' not in emitted
    assert 'import workday_page' not in emitted and 'import session' not in emitted


def test_inline_recognition_is_structural_and_evidence_uses_current_unparser():
    function=next(n for n in ast.parse((FIXTURE/'apply_workday.py').read_text()).body if isinstance(n,ast.FunctionDef))
    completion=_inline_completion(function)
    assert completion['mode']=='inline'
    assert hashlib.sha256(ast.unparse(function).encode()).hexdigest() in completion['evidence']
    assert _inline_completion(ast.parse(ast.unparse(function)).body[0])==completion


def test_current_entries_use_exact_observed_fields_and_profile_paths(program, observed):
    before = deepcopy(observed)
    data = result(program,observed)
    assert observed == before
    assert data['holds'] == []
    assert [(g['selector'],g['profile_path']) for g in data['groups']] == [('#work','work_history'),('#education','education')]
    work,edu = data['groups']
    assert work['observed_complete'] is True and edu['observed_complete'] is True
    assert [e['selector'] for e in work['entries']] == ['#job-new','#job-old']
    assert not any(f['item_path']=='end' for f in work['entries'][0]['fields'])
    old_end, = [f for f in work['entries'][1]['fields'] if f['item_path']=='end']
    assert old_end['selector'] == '#old-end' and old_end['when'] == dict(path='current',equals=False)
    assert edu['entries'][0]['save'] == observed['page']['repeaters'][1]['entries'][0]['save_control']
    assert 'completion' not in edu['entries'][0]
    assert all(e['completion']['mode']=='inline' and 'sha256:' in e['completion']['evidence'] for e in work['entries'])
    assert all('save' not in e for e in work['entries'])
    assert {f['item_path'] for f in edu['entries'][0]['fields']} == {'school','degree','field','gpa','start','end'}


@pytest.mark.parametrize('damage',[
    'nth-only','missing-date-part','missing-site-row','extra-native-control','missing-entry','extra-entry',
    'shared-owner','duplicate-native','duplicate-entry','duplicate-aid-row','no-anchor','unowned-control',
    'mixed-types','conflicting-employer','year-projection','gpa-scale','saved-field-override','unknown-current'])
def test_ambiguous_or_incomplete_observations_hold(program, observed, damage):
    page,profile = observed['page'],observed['context']['profile']
    if damage == 'nth-only':
        page['site_fields'][0]['refs']['input'] = {'sel':'[data-automation-id="text"]','nth':0}
    if damage == 'missing-date-part':
        next(f for f in page['site_fields'] if f['aid']=='formField-endDate')['refs']['year'] = None
    if damage == 'missing-site-row':page['site_fields'].pop(0)
    if damage == 'extra-native-control':page['repeaters'][0]['entries'][0]['field_selectors'].append('#new-question')
    if damage == 'missing-entry':page['repeaters'][0]['entries'].pop()
    if damage == 'extra-entry':page['repeaters'][0]['entries'].append(dict(selector='#future',field_selectors=['#future-title']))
    if damage == 'shared-owner':page['repeaters'][0]['entries'][1]['field_selectors'].append('#new-title')
    if damage == 'duplicate-native':page['fields'].append(deepcopy(page['fields'][0]))
    if damage == 'duplicate-entry':page['repeaters'][0]['entries'][1]['selector']='#job-new'
    if damage == 'duplicate-aid-row':page['site_fields'].append(deepcopy(page['site_fields'][0]))
    if damage == 'no-anchor':
        page['site_fields'][0]['aid']='unknown-title'
    if damage == 'unowned-control':page['repeaters'][0]['entries'][0]['field_selectors'].remove('#new-title')
    if damage == 'mixed-types':page['site_fields'][0]['aid']='formField-school'
    if damage == 'conflicting-employer':profile['work_history'][0]['company']='Different Corp'
    if damage == 'year-projection':profile['education'][0]['start']='2017-09'
    if damage == 'gpa-scale':profile['education'][0]['gpa_scale']='5'
    if damage == 'saved-field-override':observed['context']['answers']['Field of Study']='Different source wording'
    if damage == 'unknown-current':profile['work_history'][1].pop('current')
    data = result(program,observed)
    assert data['holds'] and data['groups'] == [],data


def test_compressed_end_date_refs_bind_actual_owner_not_global_nth(program,observed):
    rows = observed['page']['site_fields']
    for row in rows:row['aidNth']=999
    data = result(program,observed)
    assert data['holds']==[]
    work = data['groups'][0]
    assert [f['selector'] for e in work['entries'] for f in e['fields'] if f['item_path']=='end'] == ['#old-end']


@pytest.mark.parametrize('certification',[None,False,'true',1])
def test_equal_profile_count_does_not_certify_current_group_completeness(program,observed,certification):
    group=observed['page']['repeaters'][0]
    if certification is None:
        group.pop('observed_complete')
    else:
        group['observed_complete']=certification
    data=result(program,observed)
    assert data['groups']==[] and any('observed_complete' in h['reason'] for h in data['holds'])


@pytest.mark.parametrize('ref',[
    {'id':'new-title'}, {'facts':{'id':'new-title'}},
    {'sel':'#new-title','root':'#shadow-host'},
    {'sel':'#new-title','facts':{'root':'#shadow-host'}},
    {'sel':'#new-title','roots':[{'selector':'#shadow-host'}]},
    {'selector':'#new-title','roots':[],'nth':0},
])
def test_unsupported_legacy_identity_never_invents_cross_root_selector(program,observed,ref):
    observed['page']['site_fields'][0]['refs']['input']=ref
    data=result(program,observed)
    assert data['groups']==[]
    assert any(h['code']=='ADAPTER_ENTRY_REFERENCE_UNSUPPORTED' for h in data['holds'])


def test_material_conflict_requires_explicit_profile_choice(program,observed):
    observed['context']['material']={'jobs':[{'title':'CV role','company':'Other Corp'}]}
    assert result(program,observed)['holds']
    observed['context']['entry_sources']={'work_history':'profile'}
    assert result(program,observed)['holds']==[]


def test_missing_save_observation_does_not_establish_inline_completion(program,observed):
    observed['page']['repeaters'][0]['entries'][0].pop('save_control')
    data=result(program,observed)
    assert data['groups']==[]
    assert any(h['code']=='ADAPTER_ENTRY_COMPLETION_UNPROVEN' for h in data['holds'])


@pytest.mark.parametrize('statement',["if False:\n    p.save_entry()", "unrelated = True"])
def test_unknown_or_save_branch_source_cannot_gain_inline_completion(tmp_path,observed,statement):
    source=tmp_path/'source';shutil.copytree(FIXTURE,source)
    file=source/'apply_workday.py'
    tree=ast.parse(file.read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='fill_my_experience')
    function.body[-1:-1]=ast.parse(statement).body
    file.write_text(ast.unparse(tree)+'\n')
    rendered=render_entry_bindings(Source(source),'workday')
    assert rendered['pending']==[] and rendered['replacements']=={}
    program=tmp_path/'program';program.mkdir()
    for name,text in rendered['files'].items():(program/name).write_text(text)
    data=result((program,rendered),observed)
    assert data['groups']==[]
    assert any(h['code']=='ADAPTER_ENTRY_COMPLETION_UNPROVEN' for h in data['holds'])
    # An actual observed Save keeps its own completion path for changed source.
    save=observed['page']['repeaters'][1]['entries'][0]['save_control']
    for group in observed['page']['repeaters']:
        for entry in group['entries']:
            entry['save_control']=dict(save,selector=entry['selector']+'-save')
    data=result((program,rendered),observed)
    assert data['holds']==[] and all('completion' not in e and 'save' in e for g in data['groups'] for e in g['entries'])


def test_prompt_field_uses_exact_native_search_ownership(program,observed):
    page=observed['page']
    field=next(f for f in page['fields'] if f['selector']=='#edu-school')
    field.update(selector='#school-prompt',type='combobox',write={'command':'inspect-prompt'},
        choice={'search_selector':'#edu-school','prompt':{'root_selector':'#school-prompt'}})
    row=next(r for r in page['site_fields'] if r['aid']=='formField-school')
    row.update(widget='multiselect',refs={'search':row['refs']['input']})
    data=result(program,observed)
    assert data['holds']==[]
    school=next(f for f in data['groups'][1]['entries'][0]['fields'] if f['item_path']=='school')
    assert school['selector']=='#school-prompt'


def test_rooted_references_preserve_exact_observed_locator(program,observed):
    page=observed['page']
    value={'roots':[{'selector':'#shadow-host'}],'selector':'#new-title'}
    page['fields'][0]['selector']=value
    page['site_fields'][0]['refs']['input']=deepcopy(value)
    page['repeaters'][0]['entries'][0]['field_selectors'][0]=deepcopy(value)
    data=result(program,observed)
    assert data['holds']==[] and data['groups'][0]['entries'][0]['fields'][0]['selector']==value
    page['site_fields'][0]['refs']['input']={'sel':'#new-title','nth':None}
    assert result(program,observed)['holds']


@pytest.mark.parametrize('current,observed_value,holds',[
    (True,False,False),(False,False,True),(False,True,True),
    (True,'No',False),(True,'Yes',False),(False,'No',False),(False,'Yes',True)])
def test_current_checkbox_preserves_source_tick_only_branch(program,observed,current,observed_value,holds):
    page=observed['page']
    observed['context']['profile']['work_history'][0]['current']=current
    page['fields'].append(dict(selector='#is-current',type='checkbox',write={'command':'check'},value=observed_value))
    page['site_fields'].append(dict(aid='formField-currentlyWorkHere',refs={'box':{'sel':'#is-current','nth':None}}))
    page['repeaters'][0]['entries'][0]['field_selectors'].append('#is-current')
    data=result(program,observed)
    assert bool(data['holds'])==holds
    if not holds:
        bindings=[f for f in data['groups'][0]['entries'][0]['fields'] if f['item_path']=='current']
        assert len(bindings)==1 and bindings[0]['when']==dict(path='current',equals=True)
    else:
        assert any(h['code']=='ADAPTER_ENTRY_BRANCH_MISMATCH' for h in data['holds'])
        mismatch=next(h for h in data['holds'] if h['code']=='ADAPTER_ENTRY_BRANCH_MISMATCH')
        assert mismatch['profile_path']=='work_history' and mismatch['item_index']==0
        assert mismatch['group_selector']=='#work' and mismatch['entry_selector']=='#job-new'


@pytest.mark.parametrize('missing',['title','current','unconfirmed-title','unconfirmed-current'])
def test_missing_facts_retain_exact_bindings_and_question_metadata(program,observed,missing):
    item=observed['context']['profile']['work_history'][1]
    name=missing.removeprefix('unconfirmed-')
    if missing.startswith('unconfirmed-'):item[name]={'value':item[name],'confirm':True}
    else:item.pop(name)
    data=result(program,observed)
    holds=[h for h in data['holds'] if h['code']=='ADAPTER_ENTRY_FACT_REQUIRED']
    assert holds and data['groups']==[]
    assert all(h['profile_key']=='work_history.1.'+name for h in holds)
    assert all(h['type']==('checkbox' if name=='current' else 'text') for h in holds)
    assert all(h['binding']['selector']==h['field']['selector'] and h['entry_selector']=='#job-old' for h in holds)
    if name=='current':assert holds[0]['binding']['when']==dict(path='current',equals=False)


def only_first_work_entry(observed):
    page=observed['page']
    page['repeaters'][0]['entries'].pop()
    page['fields']=[f for f in page['fields'] if not f['selector'].startswith('#old-')]
    page['site_fields']=[f for f in page['site_fields'] if not any((r or {}).get('sel','').startswith('#old-') for r in f['refs'].values())]


def test_required_later_current_is_asked_without_future_selector_before_add(program,observed):
    only_first_work_entry(observed)
    observed['context']['profile']['work_history'][1].pop('current')
    data=result(program,observed)
    missing,=[h for h in data['holds'] if h['code']=='ADAPTER_ENTRY_FACT_REQUIRED']
    assert data['groups']==[] and missing['profile_key']=='work_history.1.current'
    assert missing['type']=='checkbox' and missing['group_selector']=='#work'
    assert missing['profile_fact'] is True and missing['source']['source_expression']=="j['current']"
    assert 'selector' not in missing and 'entry_selector' not in missing and 'field' not in missing


def test_known_later_items_do_not_create_unobserved_entry_bindings(program,observed):
    only_first_work_entry(observed)
    data=result(program,observed)
    assert data['holds']==[]
    work=data['groups'][0]
    assert len(work['entries'])==1 and work['entries'][0]['selector']=='#job-new'


def test_required_fact_receipt_prefers_current_controller_over_earlier_end(program,observed):
    page=observed['page']
    observed['context']['profile']['work_history'][1].pop('current')
    page['fields'].append(dict(name='I currently work here',selector='#old-current',type='checkbox',write={'command':'check'},value='No'))
    page['site_fields'].append(dict(aid='formField-currentlyWorkHere',refs={'box':{'sel':'#old-current','nth':None}}))
    page['repeaters'][0]['entries'][1]['field_selectors'].append('#old-current')
    data=result(program,observed)
    missing,=[h for h in data['holds'] if h['code']=='ADAPTER_ENTRY_FACT_REQUIRED']
    assert missing['profile_key']=='work_history.1.current' and missing['binding']['item_path']=='current'
    assert missing['selector']=='#old-current' and missing['binding']['when']==dict(path='current',equals=True)


@pytest.mark.parametrize('label,expected',[
    ('My Experience',True),('Experience',True),('My Information',False),
    ('My Information and Experience',False),('Sign in Experience',False)])
def test_expected_step_without_groups_uses_source_ordered_classifier(program,observed,label,expected):
    observed['page'].update(step={'label':label},repeaters=[],fields=[],site_fields=[])
    data=result(program,observed)
    assert data['groups']==[] and bool(data['holds'])==expected
    if expected:assert data['holds'][0]['code']=='ADAPTER_ENTRY_EXPECTED_GROUPS'


def test_observed_source_entry_aids_expect_groups_without_inventing_heading(program,observed):
    observed['page']['repeaters']=[]
    data=result(program,observed)
    assert any(h['code']=='ADAPTER_ENTRY_EXPECTED_GROUPS' for h in data['holds'])


@pytest.mark.parametrize('condition',['collapsed','unreadable'])
def test_certified_but_collapsed_or_unreadable_group_holds(program,observed,condition):
    observed['page']['repeaters'][0][condition]=True
    assert result(program,observed)['holds']


@pytest.mark.parametrize('contract',['required-checkbox','text-type','wrong-write'])
def test_false_no_readback_tolerance_requires_exact_native_controller(program,observed,contract):
    page=observed['page']
    field=dict(selector='#is-current',type='checkbox',write={'command':'check'},value='No',required=True)
    if contract=='text-type':field['type']='text'
    if contract=='wrong-write':field['write']['command']='fill'
    observed['context']['profile']['work_history'][1]['current']=False
    page['fields'].append(field)
    page['site_fields'].append(dict(aid='formField-currentlyWorkHere',refs={'box':{'sel':'#is-current','nth':None}}))
    page['repeaters'][0]['entries'][1]['field_selectors'].append('#is-current')
    data=result(program,observed)
    assert bool(data['holds'])==(contract!='required-checkbox')


@pytest.mark.parametrize('key',['profile','answers'])
def test_missing_context_is_typed(program,observed,key):
    observed['context'].pop(key)
    process,payload=call(program,observed)
    assert process.returncode==2 and payload['code']=='ADAPTER_CONTEXT_REQUIRED'


def test_source_branch_change_is_pending_without_replacements(tmp_path):
    shutil.copytree(FIXTURE,tmp_path/'source')
    path=tmp_path/'source/apply_workday.py'
    path.write_text(path.read_text().replace("None if j['current'] else j['end']", "j['end']"))
    rendered=render_entry_bindings(Source(tmp_path/'source'),'workday')
    assert rendered['pending'] and rendered['files']=={} and rendered['replacements']=={}


def test_other_sites_are_not_claimed():
    assert render_entry_bindings(Source(FIXTURE),'lever')['files']=={}


@pytest.fixture
def generated_journey(tmp_path,monkeypatch,reader,public_runtime,request):
    """Real generated public command, original FIELDS reader and owned loopback Chrome."""
    import integrations
    from integrations import OpenCLIBrowser
    from runtime import read_json,write_json
    from site_adapters import OPENCLI_VERSION
    from test_workflow import Agents,Text,make_system
    from workflow import Workflow
    import yaml
    later_unknown=request.param=='later-unknown'
    current=False if later_unknown else request.param
    two_known=request.param=='two-known'
    if two_known:current=False
    rendered=render_entry_bindings(Source(FIXTURE),'workday')
    home=tmp_path/'adapter-home';monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    site=home/'.opencli/clis/workday';site.mkdir(parents=True)
    for name,text in rendered['files'].items():(site/name).write_text(text)
    legacy=json.loads((FIXTURE.parent/'site-state/workday.json').read_text())
    read_source='async(hashes,catalog,core)=>{'+legacy['PRELUDE']+'\ncore.site_fields=('+legacy['FIELDS']+')();'+'''
    for(const group of core.repeaters){
      const scope=document.querySelector(group.selector);
      const entries=scope?[...scope.children].filter(el=>el.matches('fieldset')):[];
      group.observed_complete=scope?.id==='work' && entries.length===group.entries.length &&
        entries.every(el=>VIS(el) && !el.hidden && group.entries.some(e=>document.querySelector(e.selector)===el));
      const add=group.add_control,button=add&&document.querySelector(add.selector);
      if(scope?.id==='work' && button?.type==='button' && button.getAttribute('onclick')==='addJob()'){
        add.non_submitting=true;add.evidence='Recorded loopback addJob only appends a blank entry clone inside this group; no submission.';
      }
    }return core;}'''
    (site/'reader.js').write_text(read_source)
    write_json(site/'package.json',{'type':'module'})
    resolver=deepcopy(rendered['entry_resolver'])
    resolver['files']={name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}
    write_json(site/'career.json',dict(version=1,opencli=OPENCLI_VERSION,site='workday',
        platform=dict(version=1,commands={},reader=dict(path='reader.js',sha256=hashlib.sha256(read_source.encode()).hexdigest()),entry_resolver=resolver),
        companies={'entry-bindings':dict(version=1,commands={'detail':rendered['command']})}))
    base=make_system(tmp_path)
    profile=base.profile();profile['work_history']=[dict(title='Engineer',employer='Example Co',end=None if current else '2021-12')]
    if current is not None:profile['work_history'][0]['current']=current
    if later_unknown:profile['work_history'].append(dict(title='Earlier role',employer='Earlier Co',end='2020-12'))
    if two_known:profile['work_history'].append(dict(title='Earlier role',employer='Earlier Co',end='2020-12',current=False))
    (tmp_path/'profile.yml').write_text(yaml.safe_dump(profile))
    settings=read_json(tmp_path/'settings.json');settings.update(live_browser_writes='Enabled',notifications='Disabled')
    write_json(tmp_path/'settings.json',settings)
    first=reader((FIXTURE/'native-work.html').read_text())
    checkbox,=[f for f in first['fields'] if f['type']=='checkbox']
    assert checkbox['value']=='No' and checkbox['write']=={'command':'check'}
    end,=[f for f in first['fields'] if f['type']=='date-parts']
    assert first['fields'].index(end)<first['fields'].index(checkbox)
    record=base.record('job-one');record.update(url=reader.url,adapter='workday');base.save(record)
    def data_run(argv,**kwargs):
        assert 'site-adapter-public.mjs' in argv[1]
        process=subprocess.run(argv,text=True,capture_output=True)
        assert process.returncode==0,process.stderr
        return process.stdout
    monkeypatch.setattr(integrations,'run',data_run)
    browser=OpenCLIBrowser(settings,root=tmp_path,runner=reader.runner)
    workflow=Workflow(tmp_path,browser=browser,agents=Agents(),text=Text())
    workflow.dispatch('pick','job-one',decision='approved')
    return workflow,reader,current


@pytest.mark.parametrize('generated_journey',[False,True],indirect=True)
def test_generated_entry_bindings_drive_actual_core_journey(generated_journey):
    workflow,reader,current=generated_journey
    workflow.dispatch('fill','job-one')
    assert_generated_fill(workflow,reader,current)


def assert_generated_fill(workflow,reader,current):
    fill=workflow.fill('job-one')
    assert fill['complete'] and all(row['verified'] for row in fill['rows'])
    assert reader.command('eval',"[document.getElementById('job-title').value,document.getElementById('job-employer').value,document.getElementById('job-current').checked,window.checks,window.adds,window.finalClicks]")==['Engineer','Example Co',current,int(current),0,0]
    if current:
        assert reader.command('eval',"document.getElementById('job-end')===null")
    else:
        assert reader.command('eval',"[document.getElementById('end-month').value,document.getElementById('end-year').value]")==['12','2021']
    assert not reader.posts and not (workflow.root/'.private/current-requests').exists()


@pytest.mark.parametrize('generated_journey',[None],indirect=True)
@pytest.mark.parametrize('phone_answer,current',[('No',False),('Yes',True)])
def test_generated_entry_unknown_current_requires_boolean_question_and_explicit_resume(generated_journey,phone_answer,current):
    import questions
    from runtime import Refused
    workflow,reader,_=generated_journey
    def untouched():
        assert reader.command('eval',"[document.getElementById('job-title').value,document.getElementById('job-employer').value,document.getElementById('job-current').checked,document.getElementById('end-month').value,document.getElementById('end-year').value,window.checks,window.adds,window.finalClicks]")==['','',False,'','',0,0,0]
        assert not (workflow.root/'.private/current-requests').exists()
    with pytest.raises(Refused) as error:workflow.dispatch('fill','job-one')
    assert error.value.code=='ENTRY_PLAN_HOLD'
    assert 'current' not in workflow.profile()['work_history'][0]
    untouched()
    questions_for_fact=[q for q in questions.list_q(workflow.question_paths())
                        if (q.get('applies_to')or{}).get('profile_key')=='work_history.0.current']
    question,=questions_for_fact
    assert question['kind']=='yesno' and question['applies_to']['profile_value_type']=='boolean'
    assert question['applies_to']['entry_fact'] is True
    answered=questions.answer(workflow.question_paths(),question['id'],phone_answer,by='phone')
    assert answered.get('applied') and not answered.get('apply_error')
    assert answered['answer_source']=='phone' and answered['answer']==phone_answer
    assert workflow.profile()['work_history'][0]['current'] is current
    untouched()  # Answering a data question does not resume the browser journey.
    workflow.dispatch('fill','job-one')
    assert_generated_fill(workflow,reader,current)


@pytest.mark.parametrize('generated_journey',['later-unknown'],indirect=True)
def test_generated_entry_later_unknown_fact_is_asked_before_any_add_or_fill(generated_journey):
    import questions
    from runtime import Refused,read_json
    workflow,reader,_=generated_journey
    with pytest.raises(Refused) as error:workflow.dispatch('fill','job-one')
    assert error.value.code=='ENTRY_PLAN_HOLD'
    question,=[q for q in questions.list_q(workflow.question_paths())
               if (q.get('applies_to')or{}).get('profile_key')=='work_history.1.current']
    assert question['kind']=='yesno' and question['applies_to']['profile_value_type']=='boolean'
    assert reader.command('eval',"[document.getElementById('job-title').value,document.getElementById('job-employer').value,window.checks,window.adds,window.finalClicks]")==['','',0,0,0]
    journal=read_json(workflow.adir('job-one')/'entry-progress.json',{})
    assert not any(step.get('after') for step in journal.get('steps',{}).values())
    assert not reader.posts and not (workflow.root/'.private/current-requests').exists()


@pytest.mark.parametrize('generated_journey',[False],indirect=True)
def test_generated_entry_checkbox_ask_projects_phone_choice_without_changing_profile(generated_journey):
    import questions
    from runtime import Refused,write_json
    workflow,reader,_=generated_journey
    original=deepcopy(workflow.profile())
    name='I currently work here'
    write_json(workflow.answer_path('labels.json',write=True),{name:dict(disposition='ask',scope='application',meaning='My current-employment choice for this application')})
    with pytest.raises(Refused) as error:workflow.dispatch('fill','job-one')
    assert error.value.code=='ENTRY_PLAN_HOLD'
    assert reader.command('eval',"[document.getElementById('job-title').value,document.getElementById('job-employer').value,window.checks,window.adds,window.finalClicks]")==['','',0,0,0]
    question,=[q for q in questions.list_q(workflow.question_paths()) if (q.get('applies_to')or{}).get('entry_field')==name]
    assert question['kind']=='yesno' and 'profile_value_type' not in question['applies_to']
    answered=questions.answer(workflow.question_paths(),question['id'],'Yes',by='phone')
    assert answered.get('applied') and not answered.get('apply_error')
    assert workflow.profile()==original
    assert reader.command('eval',"[document.getElementById('job-current').checked,window.checks]")==[False,0]
    workflow.dispatch('fill','job-one')
    assert_generated_fill(workflow,reader,True)
    assert workflow.profile()==original and workflow.profile()['work_history'][0]['current'] is False


@pytest.mark.parametrize('generated_journey',[None],indirect=True)
def test_generated_missing_current_honors_person_controller_mapping_before_dependent_field(generated_journey):
    import questions
    from runtime import write_json
    import yaml
    workflow,reader,_=generated_journey
    original=workflow.profile();original['preferred_current']=True
    (workflow.root/'profile.yml').write_text(yaml.safe_dump(original))
    write_json(workflow.answer_path('labels.json',write=True),{'I currently work here':dict(disposition='profile',scope='application',profile_key='preferred_current',meaning='My chosen current-employment fact')})
    workflow.dispatch('fill','job-one')
    assert_generated_fill(workflow,reader,True)
    assert workflow.profile()==original and 'current' not in workflow.profile()['work_history'][0]
    assert not [q for q in questions.list_q(workflow.question_paths()) if (q.get('applies_to')or{}).get('entry_fact')]


@pytest.mark.parametrize('generated_journey',['two-known'],indirect=True)
def test_generated_entry_journey_adds_and_rebinds_second_source_item(generated_journey):
    from runtime import read_json
    workflow,reader,_=generated_journey
    workflow.dispatch('fill','job-one')
    fill=workflow.fill('job-one')
    assert fill['complete'] and all(row['verified'] for row in fill['rows'])
    assert reader.command('eval',"[...document.querySelectorAll('#work > fieldset')].map(e=>[...e.querySelectorAll('input')].map(f=>f.type==='checkbox'?f.checked:f.value))")==[
        ['Engineer','Example Co','12','2021',False],['Earlier role','Earlier Co','12','2020',False]]
    assert reader.command('eval','[window.adds,window.checks,window.finalClicks]')==[1,0,0]
    progress=read_json(workflow.adir('job-one')/'entry-progress.json')
    assert len(next(iter(progress['steps'].values()))['saved'])==2
    assert not reader.posts and not (workflow.root/'.private/current-requests').exists()


@pytest.mark.parametrize('scenario',['complete','uncertified','legacy-id','unknown-current'])
def test_entry_bindings_through_public_opencli(program,observed,tmp_path,browser_dependencies,scenario):
    root,_=program
    clis=tmp_path/'clis';shutil.copytree(root,clis/'workday')
    runner=Path(__file__).parent/'testing/opencli_site_adapters.mjs'
    if scenario=='uncertified':observed['page']['repeaters'][0].pop('observed_complete')
    if scenario=='legacy-id':observed['page']['site_fields'][0]['refs']['input']={'id':'new-title'}
    if scenario=='unknown-current':observed['context']['profile']['work_history'][1].pop('current')
    arguments=dict(helper='resolve-entries',context=json.dumps(observed['context']),input=json.dumps({'page':observed['page']}))
    process=subprocess.run(['node',str(runner),browser_dependencies['opencli'],str(clis),'workday','entry-bindings',json.dumps(arguments)],
        text=True,capture_output=True,timeout=30)
    assert process.returncode==0,process.stderr
    actual=json.loads(process.stdout)['result']
    assert actual==result(program,observed)
    assert bool(actual['holds'])==(scenario!='complete')
    if scenario=='complete':
        assert all(g['observed_complete'] is True for g in actual['groups'])
        assert all(e['completion']['mode']=='inline' for e in actual['groups'][0]['entries'])
        assert 'completion' not in actual['groups'][1]['entries'][0]
    if scenario=='unknown-current':
        missing,=[h for h in actual['holds'] if h['code']=='ADAPTER_ENTRY_FACT_REQUIRED']
        assert missing['profile_key']=='work_history.1.current' and missing['type']=='checkbox'
        assert missing['binding']['item_path']=='end' and missing['selector']=='#old-end'

@pytest.mark.parametrize('generated_journey',[False],indirect=True)
@pytest.mark.parametrize('label,expected',[('My Experience',True),('My Information',False)])
def test_actual_journey_delegates_absent_group_expectation_to_generated_source(generated_journey,label,expected):
    from runtime import Refused
    workflow,reader,_=generated_journey
    assert workflow.material(workflow.record('job-one'))['site_knowledge']['entry_resolver']['expected_steps']
    reader('<h1>'+label+'</h1><form><label for="email">Email</label><input id="email" type="email" required>'
           '<button type="submit" onclick="window.finalClicks++;event.preventDefault()">Submit application</button></form>'
           '<script>window.finalClicks=0;</script>')
    rec=workflow.record('job-one');rec['url']=reader.url;workflow.save(rec)
    if expected:
        with pytest.raises(Refused) as error:workflow.dispatch('fill','job-one')
        assert error.value.code=='ENTRY_PLAN_HOLD'
        assert reader.command('eval','document.getElementById("email").value')==''
    else:
        workflow.dispatch('fill','job-one')
        assert workflow.fill('job-one')['complete']
        assert reader.command('eval','document.getElementById("email").value')
    assert reader.command('eval','window.finalClicks')==0 and not reader.posts
    assert not (workflow.root/'.private/current-requests').exists()
