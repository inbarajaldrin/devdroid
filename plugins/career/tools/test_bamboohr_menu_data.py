"""Recorded source-read/answer protocol only; no native menu actions or Chrome."""
import environment
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, write_json
from site_adapter_import import Source
from site_answer_bindings import render_answer_bindings
from site_adapters import SiteAdapters
from test_site_companies import public_runtime


HERE=Path(__file__).parent
FIXTURE=HERE/'fixtures/bamboohr-menu'
ANSWER_SOURCE=HERE/'fixtures/site-answer-bindings'


def inventory():
    # Supplied component contracts, not a claim that current core reads this widget.
    menu=dict(name='Highest Education Obtained',id='education-button',selector='#education-button',
        type='select',required=True,value='',options=[],write={'command':'inspect-choice'},compare={'mode':'exact'},
        choice=dict(kind='button-menu',open_selector='#education-button',requires_search=False))
    other=[dict(name=name,id=key,selector='#'+key,type='text',required=False,value='',
        write={'command':'fill'},compare={'mode':'exact'}) for name,key in [('Email','email'),('Additional answer','extra')]]
    return dict(native_fields=[menu,*other],source_fields=[dict(label=f['name'],widget='text',required=False,
        refs={'input':{'sel':f['selector'],'nth':None}}) for f in other],
        native_controls=[dict(name='Submit Application',selector='#submit',type='submit'),
            dict(name='–Select–',selector='#education-button',type='button')],
        unknown=[dict(selector='#unrelated-unknown',reason='Unread required custom control')])


def observe(**values):
    supplied=inventory();supplied.update(values)
    reply=subprocess.run(['node',str(FIXTURE/'read-observation.mjs')],input=json.dumps(supplied),
        text=True,capture_output=True,timeout=10)
    assert reply.returncode==0,reply.stderr
    return supplied,json.loads(reply.stdout)


@pytest.fixture(scope='module')
def program(tmp_path_factory):
    rendered=render_answer_bindings(Source(ANSWER_SOURCE),'bamboohr')
    directory=tmp_path_factory.mktemp('bamboohr-menu-data')
    for name,text in rendered['files'].items():(directory/name).write_text(text)
    return directory,rendered


def context(observed):
    fields=deepcopy(observed['supplied_native_fields'])
    # Proposed component projection, not a native reader run. Its options come
    # only from the current MENU read; the hidden select contributes none.
    fields[0]['options']=[item['text'] for item in observed['menus'][0]['popup']['items']]
    fields[0]['value']=observed['state']['menus'][0]['value']
    return dict(profile={'education':[{'degree':'BSc','in_progress':False},
        {'degree':'Master of Science','in_progress':False},{'degree':'PhD','in_progress':True}]},
        fields=fields,step_fields=observed['fields'],state=observed['state'],
        step_labels=[f['label'] for f in observed['fields']],answers={},reuse_answers=[],rules=[],
        posting_text='',company='Synthetic company',found_on=None)


def call(program,observed,operation,field=None):
    snapshot=context(observed)
    field=deepcopy(field or snapshot['fields'][0])
    reply=subprocess.run([sys.executable,'-I',str(program[0]/'bound-answers.py')],
        input=json.dumps(dict(operation=operation,context=snapshot,arguments={'field':field})),
        text=True,capture_output=True,timeout=15)
    return reply,json.loads(reply.stdout)


def test_recorded_constants_and_source_menu_field_shape_have_exact_ast_provenance():
    frozen=json.loads((FIXTURE/'source.json').read_text())
    for module in ('apply_bamboohr.py',):
        tree=ast.parse((ANSWER_SOURCE/module).read_text())
        for node in tree.body:
            names=[node.name] if isinstance(node,ast.FunctionDef) else [t.id for t in node.targets if isinstance(t,ast.Name)] if isinstance(node,ast.Assign) else []
            for name in set(names)&frozen['modules'][module]['symbols'].keys():
                pin=frozen['modules'][module]['symbols'][name]
                assert hashlib.sha256(ast.unparse(node).encode()).hexdigest()==pin['ast_unparse_sha256']
                if name in frozen['scripts']:
                    assert hashlib.sha256(frozen['scripts'][name].encode()).hexdigest()==pin['literal_sha256']
    for module in ('bamboohr_page.py','form_page.py'):
        for name,pin in frozen['modules'][module]['symbols'].items():
            script=frozen['scripts'][name]
            assert hashlib.sha256(script.encode()).hexdigest()==pin['literal_sha256']
            node=ast.parse(name+'='+repr(script)).body[0]
            assert hashlib.sha256(ast.unparse(node).encode()).hexdigest()==pin['ast_unparse_sha256']
    tree=ast.parse((ANSWER_SOURCE/'apply_bamboohr.py').read_text())
    menu=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='menu_rows')
    field=next(n for n in ast.walk(menu) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='f' for t in n.targets))
    assert ast.unparse(field.value)==frozen['source_field_expression']


@pytest.mark.parametrize('opened',[False,True])
def test_full_source_state_retains_menu_button_ref_and_every_supplied_inventory(opened):
    supplied,observed=observe(open=opened,captcha=True)
    state=observed['state']
    assert set(state)=={'url','title','visibility','on_form','job_title','submit','submit_text','captcha_visible',
        'recaptcha_box','resume','menus','errors','closed','confirmation','neutral'}
    assert state['recaptcha_box'] is True and state['captcha_visible'] is False
    assert state['resume']==dict(input=None,shown='',stored=False)
    menu=state['menus'][0];row=observed['fields'][-1]
    assert row['fid']=='menu:'+menu['menu']=='menu:degree-menu'
    assert row['refs']=={'button':menu['button']}
    assert menu['button']['sel']=='#education-button' and menu['button']['nth'] is None
    assert row['label']==menu['label']=='Highest Education Obtained' and row['required'] is True
    assert observed['fields'][:-1]==supplied['source_fields']
    for key in ('native_fields','native_controls','unknown'):assert observed['supplied_'+key]==supplied[key]
    assert observed['native_shape']==dict(button_tag='BUTTON',button_type='button',hidden_select_tag='SELECT',
        hidden_select_options=[],hidden_select_aria_hidden='true')
    assert observed['menus'][0]['popup']['open'] is opened
    assert len(row['options'])==(4 if opened else 0)
    assert observed['menus'][0]['display']['v']==menu['value']==''


@pytest.mark.parametrize('root_selector',[False,True])
def test_existing_native_fid_claims_exact_original_button_ref_with_full_inventories(program,root_selector):
    _,observed=observe(open=True)
    if root_selector:
        observed['supplied_native_fields'][0].update(id='education-field',selector='#education-field')
    before=deepcopy(observed)
    reply,payload=call(program,observed,'claims-field')
    assert reply.returncode==0 and payload['data']==dict(version=1,claimed=True)
    reply,payload=call(program,observed,'resolve-field')
    assert reply.returncode==0 and payload['data']['value']=='College - Master of Science',payload
    assert payload['data']['value'] in [o['text'] for o in observed['fields'][-1]['options']]
    assert observed==before


def test_closed_menu_has_no_invented_degree_options_or_quiet_answer(program):
    _,observed=observe()
    reply,payload=call(program,observed,'resolve-field')
    assert reply.returncode==0 and payload['data']['matched'] is True
    assert payload['data']['missing'] and 'value' not in payload['data']
    assert observed['fields'][-1]['options']==[]


@pytest.mark.parametrize('change',['nth','duplicate-native','duplicate-source','unresolved-ref'])
def test_existing_ownership_validator_holds_ambiguous_reference_without_repair(program,change):
    _,observed=observe(open=True)
    if change=='nth':observed['fields'][-1]['refs']['button']['nth']=0
    elif change=='duplicate-native':observed['supplied_native_fields'].append(deepcopy(observed['supplied_native_fields'][0]))
    elif change=='duplicate-source':observed['fields'].append(deepcopy(observed['fields'][-1]))
    else:observed['fields'][-1]['refs']['other']={'sel':'#unresolved','nth':None}
    before=deepcopy(observed)
    reply,payload=call(program,observed,'claims-field')
    assert reply.returncode!=0 and payload['code']=='ADAPTER_CONTEXT_REQUIRED',payload
    assert observed==before


def test_equal_label_or_id_does_not_replace_actual_button_ref(program):
    _,observed=observe(open=True)
    observed['supplied_native_fields'][0].update(selector='#different',choice={})
    reply,payload=call(program,observed,'claims-field')
    assert reply.returncode==0 and payload['data']['claimed'] is False


@pytest.mark.parametrize('stop',['unknown','credential'])
def test_source_claim_remains_data_and_cannot_clear_existing_native_safety_stop(program,stop):
    _,observed=observe(open=True)
    reply,payload=call(program,observed,'claims-field')
    assert reply.returncode==0 and payload['data']['claimed'] is True
    page=dict(fields=context(observed)['fields'],safety_fields=deepcopy(observed['supplied_native_fields']))
    if stop=='unknown':page['unreadable']=[r['reason'] for r in observed['supplied_unknown']]
    else:page['safety_fields'].append(dict(name='Password',selector='#password',type='password'))
    with pytest.raises(Refused) as held:OpenCLIBrowser._safe(page)
    assert held.value.code==('FORM_UNREADABLE' if stop=='unknown' else 'SENSITIVE_FIELD')


def test_observed_highest_finished_answer_through_actual_pinned_public_opencli(program,tmp_path,public_runtime):
    _,observed=observe(open=True)
    directory=tmp_path/'clis/bamboohr';directory.mkdir(parents=True)
    for name,text in program[1]['files'].items():(directory/name).write_text(text)
    rendered=program[1]
    descriptor={**rendered['field_resolver'],
        'files':{name:hashlib.sha256(text.encode()).hexdigest() for name,text in rendered['files'].items()}}
    write_json(directory/'career.json',dict(version=1,site='bamboohr',platform=dict(version=1,commands={},field_resolver=descriptor),
        companies={'answer-bindings':dict(version=1,commands={'detail':rendered['command']})}))
    def run(argv,**kwargs):
        reply=subprocess.run(argv,text=True,capture_output=True,timeout=30)
        assert reply.returncode==0,reply.stderr
        return reply.stdout
    snapshot=context(observed)
    result=SiteAdapters(directory.parent,runner=run).invoke('bamboohr','detail',[
        '--helper','resolve-field','--context',json.dumps(snapshot),'--input',json.dumps({'field':snapshot['fields'][0]})],
        company='answer-bindings')
    assert result['result']['data']['value']=='College - Master of Science'
    assert result['knowledge']['registration_needs']==[]
    assert result['knowledge']['field_resolver']['files']==descriptor['files']
    # Every generated executable is pinned by the actual installed descriptor.
    for name in ('bound-answers.py','bound-answers.js'):
        path=directory/name;before=path.read_bytes();path.write_bytes(before+b'\n')
        with pytest.raises(Refused) as held:SiteAdapters(directory.parent).describe('bamboohr')
        assert held.value.code=='ADAPTER_RESOLVER_CHANGED'
        path.write_bytes(before)
