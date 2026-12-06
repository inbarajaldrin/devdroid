"""Owned production commands with fake process/grants; no native browser proof."""
import environment
from copy import deepcopy
import json
from types import MethodType

import pytest

from integrations import OpenCLIBrowser
import root_actions
from runtime import Refused
from test_browser import browser
from test_conditional_text_fill import action
from test_workflow import system


@pytest.mark.parametrize('boundary',[
    'control','adapter','grant_reply','pre_read','read_reply','action_reply',
    'pre_readback','readback_reply','cache_handoff'])
def test_conditional_fill_uses_one_owned_lease_through_readback(system,tmp_path,monkeypatch,boundary):
    fake=browser(system,tmp_path,monkeypatch)
    fake.fields=[dict(name='Email',type='email',required=True,value='',selector='#email')]
    owner=system.browser
    owner.open('https://careers.example.org/job/job-one','demo','example-company','career-job-one')
    owner.state.pop('choice_url',None)
    owner.state.pop('choice_catalog',None)
    owner.pending_human='parent-marker'
    parent=deepcopy(owner.state)
    external=fake
    actions=[];foreign=[];receivers=[];read_calls=[];drift=[];phase={'field':0}

    def change():
        assert not drift
        drift.append(boundary);owner.state['tab']='foreign-tab'

    def runner(argv):
        command=argv[6] if argv and argv[0]=='/fixture/pinned/opencli' else None
        if command is not None and '--tab' in argv and argv[argv.index('--tab')+1]!='fixture-tab':
            foreign.append(deepcopy(argv))
            raise Refused('FOREIGN_BOUNDARY','Fixture refuses any foreign command.')
        if command=='eval' and any(root_actions._ACTION in str(arg) for arg in argv):
            expression=next(arg for arg in argv if root_actions._ACTION in str(arg))
            payload,_=json.JSONDecoder().raw_decode(expression.split(root_actions._ACTION+')(dom,',1)[1])
            result=action(payload,{'value':fake.fields[0]['value']})
            actions.append(result);fake.fields[0]['value']=result['value']
            if boundary=='action_reply':change()
            return json.dumps({'ok':True,'data':result['receipt']})
        result=external(argv)
        if '--action' in argv and argv[argv.index('--action')+1]=='fill' and boundary=='grant_reply':change()
        if command=='eval' and any('querySelectorAll' in str(arg) for arg in argv):
            read_calls.append(phase['field'])
            if boundary=='read_reply' and phase['field']==1 or boundary=='readback_reply' and phase['field']==2:
                change()
        return result

    owner.runner=runner
    native_command=OpenCLIBrowser._command
    def instance_command(self,verb,*args,**kwargs):
        receivers.append(self)
        return native_command(self,verb,*args,**kwargs)
    owner._command=MethodType(instance_command,owner)
    actual_adapter=OpenCLIBrowser._adapter
    def adapter(self,operation,execute,*,context=None):
        if operation=='formfill' and boundary=='adapter':change()
        return actual_adapter(self,operation,execute,context=context)
    monkeypatch.setattr(OpenCLIBrowser,'_adapter',adapter)
    actual_field=OpenCLIBrowser._field
    def observed_field(self,name):
        phase['field']+=1
        if boundary=='pre_read' and phase['field']==1 or boundary=='pre_readback' and phase['field']==2:change()
        result=actual_field(self,name)
        if boundary=='cache_handoff' and phase['field']==2:change()
        assert 'choice_url' not in owner.state and owner.pending_human=='parent-marker'
        return result
    monkeypatch.setattr(OpenCLIBrowser,'_field',observed_field)

    if boundary=='control':
        receipt=owner.fill('Email','next@example.org','email',only_if_empty=True)
        assert receipt['verified'] is True
        assert owner.state==dict(parent,choice_url=fake.url,choice_catalog={})
        assert owner.pending_human is None and read_calls
    else:
        with pytest.raises(Refused) as error:
            owner.fill('Email','next@example.org','email',only_if_empty=True)
        # The existing sign-in proof wraps runner refusals in its grant error.
        assert error.value.code==('BROWSER_CONTEXT' if boundary=='grant_reply' else 'SURFACE_PARENT_CHANGED')
        assert drift==[boundary] and owner.state==dict(parent,tab='foreign-tab')
        assert owner.pending_human=='parent-marker'
    assert not foreign
    assert all(receiver is not owner and receiver.state['tab']=='fixture-tab' for receiver in receivers)
    wrote=boundary in ('control','action_reply','pre_readback','readback_reply','cache_handoff')
    assert len(actions)==int(wrote)
    if wrote:
        assert actions[0]['setters']==1 and actions[0]['events']==['input','change','blur']
        assert fake.fields[0]['value']=='next@example.org'
    else:
        assert fake.fields[0]['value']==''
