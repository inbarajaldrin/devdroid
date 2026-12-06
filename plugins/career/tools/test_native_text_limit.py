"""Production conditional fill/action/shared helper at synthetic DOM boundaries."""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
from types import MethodType

import pytest

import root_actions
from root_actions import write_root_field
from runtime import Refused
from test_conditional_text_fill import ComponentBrowser,field,TYPES
from test_browser import browser as process_browser
from test_workflow import system
from integrations import OpenCLIBrowser


FIXTURE=Path(__file__).parent/'fixtures/native-text-limit/component.mjs'
BASE=dict(version=1,maxlength=dict(present=True,raw='20',property=20))
OMITTED=object()


def invoke(request=None,dom=None,*,mode='action'):
    reply=subprocess.run(['node',str(FIXTURE)],input=json.dumps(dict(request=request,dom=dom or {},mode=mode,
        action=root_actions._ACTION,roots=root_actions.root_source())),text=True,capture_output=True,timeout=10)
    assert reply.returncode==0,reply.stderr
    return json.loads(reply.stdout)


class LimitBrowser(ComponentBrowser):
    def __init__(self,tmp_path,*,packet=None,dom=None,kind='text',selector='#field',value='',lost_code=None,ack=None):
        super().__init__(tmp_path,field(kind,value,selector,text_limit=deepcopy(BASE if packet is None else packet)),dom=dom,ack=ack)
        self.lost_code=lost_code
    def _run_command(self,argv):
        verb,*args=argv
        if verb!='eval':return super()._run_command(argv)
        self.trace.append(verb)
        expression,=args;marker=root_actions._ACTION+')(dom,'
        assert expression.count(root_actions._ACTION)==1 and root_actions.root_source() in expression
        payload,_=json.JSONDecoder().raw_decode(expression.split(marker,1)[1])
        self.evals.append(dict(payload=payload,action_sha256=hashlib.sha256(root_actions._ACTION.encode()).hexdigest()))
        if self.ack is not None:return deepcopy(self.ack)
        outcome=invoke(payload,self.dom);self.results.append(outcome)
        self.observed['value']=self.dom['value']=outcome['value']
        self.observed['text_limit']=outcome.get('text_limit')
        if self.lost_code:raise Refused(self.lost_code,'Synthetic structured transport failure after actual component effects')
        return outcome['receipt']


@pytest.mark.parametrize('present,raw,property',[
    (False,None,-1),(True,'',-1),(True,'0',0),(True,'20',20),(True,'020',20),
    (True,'bad',-1),(True,'-7',-1),(True,'999999999999999999999',-1),
    (True,'20',21),(False,None,30)])
@pytest.mark.parametrize('kind',['text','textarea'])
def test_shared_reader_observes_literal_and_property_independently(present,raw,property,kind):
    limit=dict(present=present,raw=raw,property=property)
    outcome=invoke(dom=dict(type=kind,limit=limit),mode='observe')
    assert outcome['receipt']==dict(observed=dict(version=1,maxlength=limit))
    assert outcome['setters']==0 and outcome['events']==[] and outcome['limit_reads']==1


@pytest.mark.parametrize('kind',TYPES)
@pytest.mark.parametrize('selector',['#field',{'roots':['#host'],'selector':'#field'}])
def test_conditional_packet_uses_same_root_action_shared_helper_and_setter(tmp_path,kind,selector):
    browser=LimitBrowser(tmp_path,kind=kind,selector=selector)
    receipt=browser.fill('Given name','Next',kind,only_if_empty=True,expected_text_limit=deepcopy(BASE))
    assert receipt==dict(verified=True,locator=selector,type=kind,value='Next')
    assert browser.evals[0]['payload']==dict(locator=selector,type=kind,value='Next',expected_value='',expected_text_limit=BASE)
    assert len(browser.evals)==1 and not browser.stock
    assert browser.results[0]['setters']==1 and browser.results[0]['events']==['input','change','blur']
    assert browser.results[0]['limit_reads']==1


@pytest.mark.parametrize('packet',[None,False,True,{},[],0,
    {'version':True,'maxlength':BASE['maxlength']},
    {'version':1.0,'maxlength':BASE['maxlength']},
    {**BASE,'extra':True}, {'version':1},
    dict(version=1,maxlength=None),dict(version=1,maxlength={}),
    dict(version=1,maxlength=dict(present=1,raw='20',property=20)),
    dict(version=1,maxlength=dict(present=True,raw=None,property=20)),
    dict(version=1,maxlength=dict(present=False,raw='',property=-1)),
    dict(version=1,maxlength=dict(present=True,raw='20',property=True)),
    dict(version=1,maxlength=dict(present=True,raw='20',property=20.0)),
    dict(version=1,maxlength=dict(present=True,raw='20',property=2**60)),
    dict(version=1,maxlength=dict(present=True,raw='20',property=20,other=1)),
])
def test_bad_expected_packet_is_not_omission_and_never_dispatches(tmp_path,packet):
    browser=LimitBrowser(tmp_path)
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=packet)
    assert error.value.code=='FIELD_CONTRACT' and not browser.evals and not browser.stock


@pytest.mark.parametrize('flag',[False,None,0,1,'True'])
def test_expected_limit_requires_strict_conditional_flag_before_delegation(tmp_path,flag):
    browser=LimitBrowser(tmp_path)
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=flag,expected_text_limit=BASE)
    assert error.value.code=='FIELD_CONTRACT' and browser.trace==[]
    with pytest.raises(Refused) as error:browser._fill('Given name','Next','text',only_if_empty=flag,expected_text_limit=BASE)
    assert error.value.code=='FIELD_CONTRACT' and browser.trace==[]


@pytest.mark.parametrize('actual',[
    dict(present=False,raw=None,property=20),
    dict(present=True,raw='020',property=20),
    dict(present=True,raw='20',property=21),
    dict(present=True,raw='bad',property=-1)])
def test_dom_only_late_limit_drift_is_zero_setter_typed_ack(tmp_path,actual):
    browser=LimitBrowser(tmp_path,dom={'limit':actual})
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=BASE)
    assert error.value.code=='TEXT_LIMIT_CHANGED' and len(browser.evals)==1
    outcome=browser.results[0]
    assert outcome['receipt']==dict(verified=False,code='TEXT_LIMIT_CHANGED')
    assert outcome['setters']==0 and not outcome['events'] and outcome['limit_reads']==1


def test_fresh_observation_cannot_replace_expected_frame_and_packet_is_frozen_before_io(tmp_path):
    browser=LimitBrowser(tmp_path);expected=deepcopy(BASE)
    def grant(**kwargs):
        browser.trace.append('authorize')
        expected['maxlength']['property']=21
        browser.observed['text_limit']['maxlength']['property']=21
        browser.dom['limit']=dict(present=True,raw='20',property=21)
    browser.authorize_write=grant
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=expected)
    assert error.value.code=='TEXT_LIMIT_CHANGED' and not browser.evals and not browser.stock
    assert expected['maxlength']['property']==21


def test_no_current_observation_is_not_native_length_proof(tmp_path):
    browser=LimitBrowser(tmp_path);browser.observed.pop('text_limit')
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=BASE)
    assert error.value.code=='FIELD_CONTRACT' and not browser.evals


@pytest.mark.parametrize('dom,code',[
    ({'type':'password'},'SENSITIVE_FIELD'),({'label':'Email verification code'},'SENSITIVE_FIELD'),
    ({'type':'email'},'FIELD_CONTRACT'),({'disabled':True},'FIELD_UNAVAILABLE'),
    ({'role':'combobox'},'ROOT_ACTION_UNSUPPORTED')])
def test_native_safety_type_and_availability_precede_limit_check(tmp_path,dom,code):
    browser=LimitBrowser(tmp_path,dom=dom)
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=BASE)
    assert error.value.code==code
    assert browser.results[0]['setters']==0 and browser.results[0]['limit_reads']==0


@pytest.mark.parametrize('value',['occupied','\ufeff','\u200b'])
def test_value_cas_still_refuses_late_value_with_unchanged_limit(tmp_path,value):
    browser=LimitBrowser(tmp_path,dom={'value':value})
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=BASE)
    assert error.value.code=='FIELD_NOT_EMPTY' and browser.results[0]['setters']==0


def test_precondition_never_truncates_or_reimplements_unicode_fit(tmp_path):
    browser=LimitBrowser(tmp_path,value='\u0085\u00a0');value='\U0001d11e'*30
    assert browser.fill('Given name',value,'text',only_if_empty=True,expected_text_limit=BASE)['value']==value
    assert browser.evals[0]['payload']['expected_value']=='\u0085\u00a0'
    assert browser.results[0]['setters']==1 and browser.results[0]['value']==value


@pytest.mark.parametrize('code',['TEXT_LIMIT_CHANGED','FIELD_NOT_EMPTY'])
def test_raised_transport_precondition_code_after_effect_is_unknown(tmp_path,code):
    browser=LimitBrowser(tmp_path,lost_code=code)
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=BASE)
    assert error.value.code=='ROOT_ACTION_FAILED'
    assert browser.results[0]['receipt']['verified'] is True and browser.results[0]['setters']==1
    assert len(browser.evals)==1 and not browser.stock


def test_setter_exception_cannot_spoof_limit_zero_effect_ack(tmp_path):
    browser=LimitBrowser(tmp_path,dom={'setter_error':'TEXT_LIMIT_CHANGED'})
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=BASE)
    assert error.value.code=='ROOT_ACTION_FAILED' and browser.results[0]['setters']==1 and len(browser.evals)==1


def test_postwrite_attribute_drift_is_readback_failure_not_precondition_refusal(tmp_path):
    browser=LimitBrowser(tmp_path,dom={'after_event_limit':{'raw':'21','property':21}})
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=BASE)
    assert error.value.code=='FIELD_CONTRACT' and browser.results[0]['setters']==1 and len(browser.evals)==1


def test_negative_limit_ack_is_authoritative_only_when_requested(tmp_path):
    browser=LimitBrowser(tmp_path,ack=dict(verified=False,code='TEXT_LIMIT_CHANGED'))
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True,expected_text_limit=BASE)
    assert error.value.code=='TEXT_LIMIT_CHANGED'
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True)
    assert error.value.code=='ROOT_ACTION_FAILED'


def test_no_expected_defaults_keep_unconditional_css_root_and_transport_semantics(tmp_path):
    css=LimitBrowser(tmp_path,value='existing')
    assert css.fill('Given name','Next','text') is None and len(css.stock)==1 and not css.evals
    root=LimitBrowser(tmp_path,selector={'roots':['#host'],'selector':'#field'},value='existing',lost_code='TEXT_LIMIT_CHANGED')
    with pytest.raises(Refused) as error:root.fill('Given name','Next','text',only_if_empty=False)
    assert error.value.code=='TEXT_LIMIT_CHANGED' and root.results[0]['setters']==1
    assert 'expected_text_limit' not in root.evals[0]['payload']
    conditional=LimitBrowser(tmp_path)
    assert conditional.fill('Given name','Next','text',only_if_empty=True)['verified'] is True
    assert conditional.results[0]['limit_reads']==0 and 'expected_text_limit' not in conditional.evals[0]['payload']


def test_private_root_limit_requires_conditional_data(tmp_path):
    browser=LimitBrowser(tmp_path)
    with pytest.raises(Refused) as error:write_root_field(browser,browser.observed,'Next',expected_text_limit=BASE)
    assert error.value.code=='FIELD_CONTRACT' and not browser.evals


@pytest.mark.parametrize('stage',['control','grant','read','action','readback','handoff'])
def test_expected_limit_retains_whole_operation_lease_and_checked_handoff(system,tmp_path,monkeypatch,stage):
    fake=process_browser(system,tmp_path,monkeypatch)
    fake.fields=[dict(name='Email',type='email',required=True,value='',selector='#email',text_limit=deepcopy(BASE))]
    owner=system.browser
    owner.open('https://careers.example.org/job/job-one','demo','example-company','career-job-one')
    owner.pending_human='parent-marker'
    actions=[];foreign=[];receivers=[];field_calls=[];changed=[]
    def change():
        assert not changed
        changed.append(stage);owner.state['tab']='foreign-tab'
    def runner(argv):
        command=argv[6] if argv and argv[0]=='/fixture/pinned/opencli' else None
        if command is not None and '--tab' in argv and argv[argv.index('--tab')+1]!='fixture-tab':
            foreign.append(deepcopy(argv));raise Refused('FOREIGN_BOUNDARY','Fixture refuses foreign dispatch.')
        if command=='eval' and any(root_actions._ACTION in str(arg) for arg in argv):
            expression=next(arg for arg in argv if root_actions._ACTION in str(arg))
            payload,_=json.JSONDecoder().raw_decode(expression.split(root_actions._ACTION+')(dom,',1)[1])
            outcome=invoke(payload,dict(value=fake.fields[0]['value']));actions.append(outcome)
            fake.fields[0]['value']=outcome['value'];fake.fields[0]['text_limit']=outcome['text_limit']
            if stage=='action':change()
            return json.dumps(dict(ok=True,data=outcome['receipt']))
        reply=fake(argv)
        if stage=='grant' and '--action' in argv and argv[argv.index('--action')+1]=='fill':change()
        if command=='eval' and any('querySelectorAll' in str(arg) for arg in argv):
            if stage=='read' and not actions or stage=='readback' and actions:change()
        return reply
    owner.runner=runner
    command=OpenCLIBrowser._command
    def bound_command(self,*args,**kwargs):
        receivers.append(self);return command(self,*args,**kwargs)
    owner._command=MethodType(bound_command,owner)
    actual_field=OpenCLIBrowser._field
    def observed_field(self,name):
        result=actual_field(self,name);field_calls.append(name)
        if stage=='handoff' and len(field_calls)==2:change()
        return result
    monkeypatch.setattr(OpenCLIBrowser,'_field',observed_field)
    if stage=='control':
        assert owner.fill('Email','Next','email',only_if_empty=True,expected_text_limit=BASE)['verified'] is True
        assert owner.pending_human is None
    else:
        with pytest.raises(Refused) as error:owner.fill('Email','Next','email',only_if_empty=True,expected_text_limit=BASE)
        assert error.value.code==('BROWSER_CONTEXT' if stage=='grant' else 'SURFACE_PARENT_CHANGED')
        assert owner.state['tab']=='foreign-tab' and owner.pending_human=='parent-marker'
    assert not foreign and all(view is not owner for view in receivers)
    wrote=stage in ('control','action','readback','handoff')
    assert len(actions)==int(wrote)
    if wrote:assert actions[0]['setters']==1 and actions[0]['events']==['input','change','blur']
