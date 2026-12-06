"""Production menu code on recorded DOM inputs; click/grant transports are fakes.

No Chrome, native-action, final-authority or whole-source retirement claim.
"""
import environment
from copy import deepcopy
import json
import shutil
import subprocess

import pytest

from integrations import OpenCLIBrowser
from reader_source import submit_source
from runtime import Refused
from site_adapter_import import Source, _menu_observation, _page_parts, _page_program, convert
from site_adapters import normalizer_source, SiteAdapters
from test_bamboohr_menu_data import ANSWER_SOURCE, FIXTURE, inventory, program as answer_program
from test_site_companies import public_runtime

LABEL='Highest Education Obtained'
WANTED='College - Master of Science'


@pytest.fixture
def reader_program(tmp_path):
    source=tmp_path/'source';shutil.copytree(ANSWER_SOURCE,source)
    frozen=json.loads((FIXTURE/'source.json').read_text())['scripts']
    frozen['BASE']=frozen['BASE_COMPLETE']
    for module,names in [('form_page',['BASE','FIELDS']),('bamboohr_page',['BAMBOO_JS','STATE','MENU','MENU_VALUE'])]:
        (source/(module+'.py')).write_text('raise RuntimeError("Original module must never execute")\n'+
            '\n'.join(name+'='+repr(frozen[name]) for name in names)+'\n')
    model=Source(source);transform=_menu_observation(model,'bamboohr_page')
    assert transform is not None
    return source,_page_program(model,'bamboohr_page',_observation_transform=transform)


def core(opened=False,value='–Select–',unknown=False):
    fields=inventory()['native_fields'][1:];fields[0]['type']='email'
    controls=[dict(name=value,selector='#education-button',tag='button',type='button',enabled=True),
        dict(name='Submit Application',selector='#submit',tag='button',type='submit',enabled=True)]
    if opened:
        controls.extend(dict(name=label,selector='#degree-'+str(i),tag='button',type='button',enabled=True)
            for i,label in enumerate(['College - Bachelor of Science','College - Master of Arts',WANTED,'College - Doctorate']))
    unknowns=inventory()['unknown'] if unknown else []
    return dict(url='https://fixture.example.invalid/careers/17',heading='Application',step={'id':'one','label':'Application'},
        fields=fields,controls=controls,safety_fields=deepcopy(fields),safety_controls=deepcopy(controls),
        unknown=unknowns,unreadable=[r['reason'] for r in unknowns],errors=[],ready=True,busy=False,
        submission_terms='',submit_control=controls[1],identity_verified=True)


def projected(program,*,opened=False,value='–Select–',catalog=None,change=None,unknown=False,check=None,alter_binding=None,guard=None,guard_page=None,action_error=False):
    args=dict(program=program,normalizer=normalizer_source(),open=opened,value=value,catalog=catalog or {},
        core=core(opened,value,unknown),change=change,check=check,alter_binding=alter_binding,guard=guard,guard_page=guard_page,action_error=action_error)
    result=subprocess.run(['node',str(FIXTURE/'read-observation.mjs')],input=json.dumps(args),
        text=True,capture_output=True,timeout=15)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)


def test_optional_transform_leaves_default_program_bytes_unchanged(reader_program):
    source,_=reader_program;model=Source(source)
    prelude,state,_=_page_parts(model,'bamboohr_page');fields=model.constant('form_page','FIELDS')
    expected='(() => {'+prelude+'\nconst state = ('+state+')();\nreturn {platform:"bamboohr",state,fields:('+fields+')(),rules:[]};})'
    assert _page_program(model,'bamboohr_page')==expected
    assert _page_program(model,'bamboohr_page',_observation_transform=None)==expected


@pytest.mark.parametrize('name',['BASE','FIELDS','BAMBOO_JS','STATE','MENU','MENU_VALUE'])
def test_unknown_source_read_closure_never_gets_menu_transform(reader_program,name):
    source,_=reader_program;module='form_page' if name in ('BASE','FIELDS') else 'bamboohr_page'
    path=source/(module+'.py');path.write_text(path.read_text()+'\n'+name+' += " "\n')
    assert _menu_observation(Source(source),'bamboohr_page') is None


@pytest.mark.parametrize('declaration',['EXTRA_JS="const ROOT=()=>null;"','PRELUDE="const ROOT=()=>null;"'])
def test_other_lexical_reader_declarations_cannot_shadow_the_admitted_closure(reader_program,declaration):
    source,_=reader_program;path=source/'bamboohr_page.py'
    path.write_text(path.read_text()+'\n'+declaration+'\n')
    assert _menu_observation(Source(source),'bamboohr_page') is None


def test_complete_base_addition_remains_part_of_the_frozen_field_read_closure(reader_program):
    frozen=json.loads((FIXTURE/'source.json').read_text())
    assert frozen['scripts']['BASE_COMPLETE']==frozen['scripts']['BASE']+frozen['scripts']['BASE_ADD']
    import ast,hashlib
    assert hashlib.sha256(frozen['scripts']['BASE_COMPLETE'].encode()).hexdigest()==frozen['constant_closures']['BASE']['literal_sha256']
    node=ast.parse('BASE += '+repr(frozen['scripts']['BASE_ADD'])).body[0]
    assert hashlib.sha256(ast.unparse(node).encode()).hexdigest()==frozen['constant_closures']['BASE']['addition_ast_sha256']


def test_actual_frozen_fields_and_menus_keep_hidden_select_and_full_inventory_distinct(reader_program):
    _,program=reader_program;result=projected(program,opened=True,unknown=True)
    observation,page=result['observation'],result['page']
    assert [f['label'] for f in observation['fields']]==['Email','Additional answer',LABEL]
    assert len(observation['state']['menus'])==1 and observation['state']['resume']['stored'] is False
    menu=page['fields'][-1]
    assert menu['selector']=='#education-button' and menu['type']=='select'
    assert menu['choice']['kind']=='button-menu' and menu['write']=={'command':'inspect-choice'}
    assert 'search_selector' not in menu['choice'] and WANTED in menu['options']
    assert page['fields'][:-1]==core(True,unknown=True)['fields']
    for key in ('controls','safety_controls','safety_fields','unknown','unreadable'):
        assert page[key]==core(True,unknown=True)[key]
    assert page['site_state']==observation['state'] and page['site_fields']==observation['fields']
    assert all(f['selector']!='#degree-native' for f in page['fields'])


def test_actual_normalizer_inventory_reaches_existing_source_ownership_and_degree_resolver(reader_program,answer_program):
    import sys
    _,program=reader_program;page=projected(program,opened=True)['page']
    context=dict(fields=page['fields'],step_fields=page['site_fields'],state=page['site_state'],
        profile={'education':[{'degree':'Master of Science','in_progress':False},{'degree':'PhD','in_progress':True}]},
        answers={},rules=[],reuse_answers=[],posting_text='',company='Fixture',found_on=None)
    for operation in ('claims-field','resolve-field'):
        result=subprocess.run([sys.executable,'-I',str(answer_program[0]/'bound-answers.py')],
            input=json.dumps(dict(operation=operation,context=context,arguments={'field':page['fields'][-1]})),
            text=True,capture_output=True,timeout=15)
        assert result.returncode==0,result.stdout+result.stderr
        data=json.loads(result.stdout)['data']
        if operation=='claims-field':assert data==dict(version=1,claimed=True)
        else:assert data['value']==WANTED


def test_converter_installs_hashed_source_transform_without_retiring_menu_wrappers(reader_program,tmp_path,public_runtime):
    import hashlib
    source,_=reader_program;clis=tmp_path/'clis'
    receipt=convert(source,clis,domains={'bamboohr':'fixture.example.invalid'})
    knowledge=SiteAdapters(clis).describe('bamboohr')
    reader=knowledge['reader']
    assert 'menu_bindings:bindings' in reader['source']
    assert 'MAXLEN' in reader['source']
    raw=(clis/'bamboohr/page-reader.js').read_bytes()
    assert reader['sha256']==receipt['files']['bamboohr/page-reader.js']==hashlib.sha256(raw).hexdigest()
    pending={symbol for row in receipt['pending'] for symbol in row.get('definitions',[])}
    assert {'menu_rows','extra'} <= pending and not receipt['complete']
    path=clis/'bamboohr/page-reader.js';path.write_bytes(raw+b'\n')
    with pytest.raises(Refused) as held:SiteAdapters(clis).describe('bamboohr')
    assert held.value.code=='ADAPTER_READER_CHANGED'


@pytest.mark.parametrize('change',['submit-button','missing-button-type','duplicate-owner','duplicate-popup','duplicate-label',
    'foreign-item','custom-item','extra-root-field','extra-root-button','native-select-options','extra-popup-button'])
def test_normalizer_requires_native_action_facts_and_exact_menu_ownership(reader_program,change):
    _,program=reader_program
    page=projected(program,opened=True,change=change,alter_binding='metadata-submit')['page']
    with pytest.raises(Refused) as held:OpenCLIBrowser._safe(page)
    assert held.value.code=='FORM_UNREADABLE'


def test_credential_menu_item_remains_a_personal_stop(reader_program):
    _,program=reader_program;page=projected(program,opened=True,change='credential-item')['page']
    with pytest.raises(Refused) as held:OpenCLIBrowser._safe(page)
    assert held.value.code=='SENSITIVE_FIELD'


class Component(OpenCLIBrowser):
    def __init__(self,root,program):
        super().__init__({'live_browser_writes':'Enabled'},root=root)
        # Borrowed browser views observe one external page world. Its state
        # belongs to this transport fixture, not a copied browser lease.
        self.world=dict(opened=False,value='–Select–',grants=0,change=None,unknown=False,after_click=None,dom_actions=[])
        self.program=program;self.calls=[]
        self.state=dict(handle='owned',tab='tab',account='synthetic',site='fixture',context='context',
            origin=core()['url'],choice_url=core()['url'],purpose='application',posting_id='fixture',choice_catalog={})
    opened=property(lambda self:self.world['opened'],lambda self,value:self.world.__setitem__('opened',value))
    value=property(lambda self:self.world['value'],lambda self,value:self.world.__setitem__('value',value))
    grants=property(lambda self:self.world['grants'],lambda self,value:self.world.__setitem__('grants',value))
    change=property(lambda self:self.world['change'],lambda self,value:self.world.__setitem__('change',value))
    unknown=property(lambda self:self.world['unknown'],lambda self,value:self.world.__setitem__('unknown',value))
    after_click=property(lambda self:self.world['after_click'],lambda self,value:self.world.__setitem__('after_click',value))
    def timing(self,name):
        return dict(choice_seconds=2,choice_stable_seconds=0,settle_seconds=2,settle_stable_seconds=0,poll_seconds=.001)[name]
    def authorize_write(self,**kwargs):self.grants+=1
    def _adapter(self,operation,execute,context=None):return execute(None,context=context)
    def _raw_read(self):
        return projected(self.program,opened=self.opened,value=self.value,catalog=self.state['choice_catalog'],
            change=self.change,unknown=self.unknown)['page']
    def _command(self,verb,*args,**kwargs):
        self.calls.append((verb,args))
        if verb=='eval':
            result=self.evaluate(args[0])
            if result['check_error']:raise Refused('OPENCLI_REFUSED','Recorded failure after native invocation')
            return result['checked']
        assert verb=='click','No typing, End, Escape or private writer is a button-menu action'
        self._dom_click(args[0])  # Legacy transport recording; atomic mode cannot dispatch this command.
    def _dom_click(self,target):
        self.world['dom_actions'].append(target)
        if target=='#education-button':self.opened=not self.opened
        else:
            assert self.opened and target in ['#degree-'+str(i) for i in range(4)]
            self.value=['College - Bachelor of Science','College - Master of Arts',WANTED,'College - Doctorate'][int(target[-1])]
            self.opened=False
        if self.after_click:self.after_click(self,target)
    def evaluate(self,expression,*,action_error=False):
        result=projected(self.program,opened=self.opened,value=self.value,catalog=self.state['choice_catalog'],
            change=self.change,unknown=self.unknown,check=expression,action_error=action_error)
        # Apply only actual recorded JS invocations, before its process reply;
        # an ACK alone never manufactures a UI effect.
        for action in result['component_actions']:
            assert action['count']==1 and action['tag']=='button' and action['type']=='button'
            self._dom_click(action['target'])
        return result
    def clicks(self):return list(self.world['dom_actions'])


def test_common_inspector_discovery_toggle_and_exact_selection_readback(reader_program,tmp_path):
    _,program=reader_program;browser=Component(tmp_path/'component',program)
    first=browser.read()
    assert browser.clicks()==['#education-button','#education-button']
    assert first['fields'][-1]['options']==['College - Bachelor of Science','College - Master of Arts',WANTED,'College - Doctorate']
    assert first['fields'][-1]['value']==''
    browser.fill(LABEL,WANTED,'select')
    assert browser.clicks()==['#education-button','#education-button','#education-button','#degree-2']
    assert browser.read()['fields'][-1]['value']==WANTED and not browser.opened
    before=browser.clicks();browser.fill(LABEL,WANTED,'select')
    assert browser.clicks()==before


def test_no_match_closes_same_owned_menu_without_selecting(reader_program,tmp_path):
    _,program=reader_program;browser=Component(tmp_path/'component',program)
    browser.read();before=len(browser.clicks())
    with pytest.raises(Refused) as held:browser.fill(LABEL,'No such degree','select')
    assert held.value.code=='OPTION_MISMATCH'
    assert browser.clicks()[before:]==['#education-button','#education-button']
    assert not browser.opened and browser.value=='–Select–'


def test_unmounted_closed_popup_is_an_explicit_readback_hold(reader_program,tmp_path):
    _,program=reader_program;browser=Component(tmp_path/'component',program)
    def unmount(owner,target):
        if target=='#education-button' and not owner.opened:owner.change='missing-popup'
    browser.after_click=unmount
    with pytest.raises(Refused) as held:browser.read()
    assert held.value.code=='BUTTON_MENU_UNCERTAIN'
    assert browser.clicks()==['#education-button','#education-button']
    assert browser.value=='–Select–'


def test_unknown_inspection_mode_refuses_before_any_effect(reader_program,tmp_path):
    _,program=reader_program;browser=Component(tmp_path/'component',program)
    field=browser._raw_read()['fields'][-1];field['choice']['kind']='future-menu'
    with pytest.raises(Refused) as held:browser._inspect_choice(field,choose=WANTED)
    assert held.value.code=='FIELD_CONTRACT' and browser.calls==[]


def test_known_menu_identity_cannot_fall_back_to_input_inspection_when_mode_is_removed(reader_program,tmp_path):
    _,program=reader_program;browser=Component(tmp_path/'component',program)
    field=browser._raw_read()['fields'][-1];field['choice'].pop('kind')
    with pytest.raises(Refused) as held:browser._inspect_choice(field,choose=WANTED)
    assert held.value.code=='FIELD_CONTRACT' and browser.calls==[]


@pytest.mark.parametrize('change',['owner-change','duplicate-owner','duplicate-label','credential-item','unknown'])
def test_changed_menu_or_unrelated_stop_never_selects_or_clicks_a_new_cleanup_owner(reader_program,tmp_path,change):
    _,program=reader_program;browser=Component(tmp_path/'component',program)
    browser.read();before=len(browser.clicks())
    def mutate(owner,target):
        if target=='#education-button' and owner.opened:
            if change=='unknown':owner.unknown=True
            else:owner.change=change
    browser.after_click=mutate
    with pytest.raises(Refused):browser.fill(LABEL,WANTED,'select')
    assert browser.clicks()[before:]==['#education-button']
    assert browser.value=='–Select–'


def cached_menu(program):
    result=projected(program,opened=True)
    field=result['page']['fields'][-1];choice=field['choice']
    cache={field['selector']:dict(kind='button-menu',label=field['name'],menu=choice['menu'],options=choice['live'])}
    return cache,projected(program,value=WANTED,catalog=cache)['page']


def dry_guard(page):
    rows=[dict(field,options=field.get('options',[]),human_completed=False,missing=False) for field in page['fields']]
    return submit_source('(async()=>structuredClone(__componentPage))',dict(rows=rows,url=page['url'],
        contract={key:page.get(key) for key in ('heading','submit_control','submission_terms')},
        handle='component',nonce='component-only',dry_run=True))


def test_existing_guard_validates_button_value_and_owner_in_pure_dry_run(reader_program):
    _,program=reader_program;cache,page=cached_menu(program)
    assert page['fields'][-1]['choice']['inspected']
    result=projected(program,value=WANTED,catalog=cache,guard=dry_guard(page))
    assert result['guarded']=={'career_preflight':True,'nonce':'component-only'}
    assert result['component_submit_clicks']==0


@pytest.mark.parametrize('change,opened,value',[
    ('owner-change',False,WANTED),('duplicate-owner',False,WANTED),('duplicate-popup',False,WANTED),
    ('submit-button',False,WANTED),('duplicate-label',False,WANTED),('missing-popup',False,WANTED),
    ('extra-root-field',False,WANTED),('extra-root-button',False,WANTED),('native-select-options',False,WANTED),('extra-popup-button',False,WANTED),
    (None,True,WANTED),(None,False,'College - Doctorate')])
def test_same_guard_rejects_stale_reader_claims_against_actual_recorded_dom(reader_program,change,opened,value):
    _,program=reader_program;cache,page=cached_menu(program)
    result=projected(program,value=value,opened=opened,catalog=cache,change=change,
        guard=dry_guard(page),guard_page=page)
    assert result['guarded']['career_submit'] is False
    assert result['guarded']['code'] in ('FORM_CHANGED','BUTTON_MENU_UNPROVEN')
    assert result['component_submit_clicks']==0


def test_unknown_menu_mode_has_explicit_unproven_dry_run_boundary(reader_program):
    _,program=reader_program;cache,page=cached_menu(program)
    page['fields'][-1]['choice']['kind']='unimplemented-menu'
    result=projected(program,value=WANTED,catalog=cache,guard=dry_guard(page),guard_page=page)
    assert result['guarded']=={'career_submit':False,'code':'BUTTON_MENU_UNPROVEN'}
    assert result['component_submit_clicks']==0


def test_approved_menu_identity_prevents_removed_mode_from_bypassing_native_guard(reader_program):
    _,program=reader_program;cache,page=cached_menu(program)
    guard=dry_guard(page);page['fields'][-1]['choice'].pop('kind')
    result=projected(program,value='College - Doctorate',catalog=cache,guard=guard,guard_page=page)
    assert result['guarded']=={'career_submit':False,'code':'BUTTON_MENU_UNPROVEN'}
    assert result['component_submit_clicks']==0
