"""Core conditional fill against component boundaries; no browser/native proof."""
import environment
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from integrations import OpenCLIBrowser
import root_actions
from root_actions import write_root_field
from runtime import Refused

FIXTURE=Path(__file__).parent/'fixtures/conditional-text-fill/root-component.mjs'
TYPES=('text','textarea','email','tel','url','search')


def field(kind='text',value='',selector='#field',**extra):
    return dict(name='Given name',type=kind,value=value,selector=selector,required=False,
        write={'command':'fill'},compare={'mode':'exact'},options=[],**extra)


def action(request,dom):
    result=subprocess.run(['node',str(FIXTURE)],input=json.dumps(dict(action=root_actions._ACTION,request=request,dom=dom)),
        text=True,capture_output=True,timeout=10)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)


class ComponentBrowser(OpenCLIBrowser):
    def __init__(self,tmp_path,observed,*,dom=None,ack=None,lost=False):
        super().__init__({},root=tmp_path)
        self.observed=deepcopy(observed);self.dom={'value':observed.get('value'),**(dom or {})}
        self.trace=[];self.evals=[];self.stock=[];self.results=[];self.ack=ack;self.lost=lost
        self.state=dict(handle='component-handle',tab='component-tab',account='fixture-person',site='fixture-site',
            context='fixture-context',origin='https://fixture.example/form')
        self.runner=self._run_command
    def _adapter(self,operation,execute,*,context=None):
        self.trace.append(operation);assert operation=='formfill'
        return execute(None,context=context)
    def authorize_write(self,**kwargs):self.trace.append('authorize')
    def _field(self,name):
        self.trace.append('field');assert name==self.observed['name'];return deepcopy(self.observed)
    def _command(self,verb,*args):
        return self.runner((verb,*args))
    def _run_command(self,argv):
        verb,*args=argv
        self.trace.append(verb)
        if verb!='eval':
            assert verb=='fill';self.stock.append((verb,*args));self.observed['value']=args[1];return {'verified':True}
        expression,=args
        marker=root_actions._ACTION+')(dom,'
        assert expression.count(root_actions._ACTION)==1 and root_actions.root_source() in expression
        payload,_=json.JSONDecoder().raw_decode(expression.split(marker,1)[1])
        self.evals.append(dict(payload=payload,action_sha256=hashlib.sha256(root_actions._ACTION.encode()).hexdigest()))
        if self.ack is not None:return deepcopy(self.ack)
        result=action(payload,self.dom);self.results.append(result)
        self.observed['value']=result['value'];self.dom['value']=result['value']
        if self.lost:raise OSError('Synthetic lost reply after dispatch')
        return result['receipt']


@pytest.mark.parametrize('kind',TYPES)
@pytest.mark.parametrize('selector',['#field',{'roots':['#host'],'selector':'#field'}])
def test_conditional_fill_uses_existing_action_and_exact_raw_observation(tmp_path,kind,selector):
    browser=ComponentBrowser(tmp_path,field(kind,' \t\u0085',selector))
    receipt=browser.fill('Given name','Chosen value',kind,only_if_empty=True)
    assert browser.trace[:3]==['formfill','authorize','field']
    assert not browser.stock and len(browser.evals)==1
    assert browser.evals[0]['payload']==dict(locator=selector,type=kind,value='Chosen value',expected_value=' \t\u0085')
    assert receipt==dict(verified=True,locator=selector,type=kind,value='Chosen value')
    assert browser.results[0]['setters']==1 and browser.results[0]['events']==['input','change','blur']


@pytest.mark.parametrize('value',['occupied','\ufeff','\u200b',' \ufeff '])
def test_python_nonblank_values_refuse_before_dispatch(tmp_path,value):
    browser=ComponentBrowser(tmp_path,field(value=value))
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True)
    assert error.value.code=='FIELD_NOT_EMPTY' and not browser.evals and not browser.stock
    assert browser.trace==['formfill','authorize','field']


@pytest.mark.parametrize('late',['occupied','\ufeff','\u200b','\u0085',' '])
def test_native_value_cas_refuses_late_changes_with_zero_setter(tmp_path,late):
    browser=ComponentBrowser(tmp_path,field(),dom={'value':late})
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True)
    assert error.value.code=='FIELD_NOT_EMPTY'
    assert len(browser.evals)==1 and not browser.stock
    assert browser.results[0]==dict(receipt={'verified':False,'code':'FIELD_NOT_EMPTY'},setters=0,events=[],value=late)


@pytest.mark.parametrize('change',['kind','action','value','desired','saved','option','flag'])
def test_conditional_requires_typed_native_text_fill_contract(tmp_path,change):
    current=field();value='Next';flag=True;kind='text'
    if change=='kind':kind='number';current.update(type='number',write={'command':'type'})
    elif change=='action':current['write']={'command':'inspect-choice'}
    elif change=='value':current['value']=None
    elif change=='desired':value=12
    elif change=='saved':current['saved_file']={'observed':'stored upload'}
    elif change=='option':current['write']['option']=True
    else:flag=1
    browser=ComponentBrowser(tmp_path,current)
    with pytest.raises(Refused) as error:browser.fill('Given name',value,kind,only_if_empty=flag)
    assert error.value.code=='FIELD_CONTRACT' and not browser.evals and not browser.stock


@pytest.mark.parametrize('dom,code',[
    ({'type':'password','value':'occupied'},'SENSITIVE_FIELD'),
    ({'label':'Email verification code','value':'occupied'},'SENSITIVE_FIELD'),
    ({'type':'email','value':'occupied'},'FIELD_CONTRACT'),
    ({'disabled':True,'value':'occupied'},'FIELD_UNAVAILABLE'),
    ({'role':'combobox','value':'occupied'},'ROOT_ACTION_UNSUPPORTED')])
def test_dom_safety_and_type_precede_cas_even_when_reader_lies(tmp_path,dom,code):
    browser=ComponentBrowser(tmp_path,field(),dom=dom)
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True)
    assert error.value.code==code
    assert browser.results[0]['setters']==0 and not browser.results[0]['events']


@pytest.mark.parametrize('dom,lost,code',[
    ({'after_event_value':'Changed after write'},False,'READBACK_MISMATCH'),
    ({'detach_after_event':True},False,'READBACK_MISMATCH'),
    ({'setter_error':'FIELD_NOT_EMPTY'},False,'ROOT_ACTION_FAILED'),
    ({},True,'ROOT_ACTION_FAILED')])
def test_postsetter_or_lost_reply_is_never_a_known_zero_effect_refusal(tmp_path,dom,lost,code):
    browser=ComponentBrowser(tmp_path,field(),dom=dom,lost=lost)
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True)
    assert error.value.code==code and error.value.code!='FIELD_NOT_EMPTY'
    assert browser.results[0]['setters']==1 and len(browser.evals)==1 and not browser.stock


def test_negative_precondition_ack_is_accepted_only_with_expected_value(tmp_path):
    current=field();browser=ComponentBrowser(tmp_path,current,ack={'verified':False,'code':'FIELD_NOT_EMPTY'})
    with pytest.raises(Refused) as error:write_root_field(browser,current,'Next',expected_value='')
    assert error.value.code=='FIELD_NOT_EMPTY'
    with pytest.raises(Refused) as error:write_root_field(browser,current,'Next')
    assert error.value.code=='ROOT_ACTION_FAILED'
    assert 'expected_value' in browser.evals[0]['payload'] and 'expected_value' not in browser.evals[1]['payload']


@pytest.mark.parametrize('conditional,code',[(True,'ROOT_ACTION_FAILED'),(False,'FIELD_NOT_EMPTY')])
def test_structured_transport_exception_after_setter_is_not_a_conditional_ack(tmp_path,conditional,code):
    browser=ComponentBrowser(tmp_path,field(selector={'roots':['#host'],'selector':'#field'}))
    actual=browser.runner
    def lost_ack(argv):
        receipt=actual(argv)
        assert receipt['verified'] is True and browser.results[-1]['setters']==1
        raise Refused('FIELD_NOT_EMPTY','Synthetic transport failure after the actual setter')
    browser.runner=lost_ack
    with pytest.raises(Refused) as error:
        browser.fill('Given name','Next','text',only_if_empty=conditional)
    assert error.value.code==code
    assert browser.results[0]['value']=='Next' and browser.results[0]['setters']==1
    assert browser.results[0]['events']==['input','change','blur']
    assert len(browser.evals)==1 and not browser.stock


def test_omitted_and_false_defaults_keep_stock_css_and_unconditional_root_paths(tmp_path):
    for explicit in (False,True):
        browser=ComponentBrowser(tmp_path,field(value='existing'))
        args={'only_if_empty':False} if explicit else {}
        assert browser.fill('Given name','Replacement','text',**args) is None
        assert browser.stock==[('fill','#field','Replacement')] and not browser.evals
    current=field(value='existing',selector={'roots':['#host'],'selector':'#field'})
    browser=ComponentBrowser(tmp_path,current)
    assert browser.fill('Given name','Replacement','text')['verified']
    assert 'expected_value' not in browser.evals[0]['payload'] and browser.results[0]['setters']==1


@pytest.mark.parametrize('expected',[None,0,False,{},[]])
def test_private_cas_data_requires_an_exact_string(tmp_path,expected):
    browser=ComponentBrowser(tmp_path,field())
    with pytest.raises(Refused) as error:write_root_field(browser,field(),'Next',expected_value=expected)
    assert error.value.code=='FIELD_CONTRACT' and not browser.evals and not browser.stock


@pytest.mark.parametrize('kind',['select','checkbox','radio','number','file'])
def test_action_itself_rejects_forged_nontext_cas_before_any_setter(kind):
    outcome=action(dict(locator='#field',type=kind,value='Next',expected_value=''),{'type':kind,'value':''})
    assert outcome['receipt']==dict(verified=False,code='FIELD_CONTRACT')
    assert outcome['setters']==0 and outcome['events']==[]


def test_authorization_failure_and_personal_fields_precede_any_dispatch(tmp_path):
    browser=ComponentBrowser(tmp_path,field())
    def refuse(**kwargs):
        browser.trace.append('authorize');raise Refused('DISPLAY_REQUIRED','Fixture native grant unavailable')
    browser.authorize_write=refuse
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True)
    assert error.value.code=='DISPLAY_REQUIRED' and browser.trace==['formfill','authorize']
    assert not browser.evals and not browser.stock
    current=field(human_only=True);browser=ComponentBrowser(tmp_path,current)
    with pytest.raises(Refused) as error:browser.fill('Given name','Next','text',only_if_empty=True)
    assert error.value.code=='SENSITIVE_FIELD' and not browser.evals and not browser.stock
