"""Public repeater protocol on actual production JS and a recorded DOM, no Chrome."""
import environment
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from types import MethodType

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, write_json

DOM=Path(__file__).parent/'fixtures/repeater-atomic/dom.mjs'


class Component(OpenCLIBrowser):
    def __init__(self,root,action,fault):
        settings=dict(account='synthetic',live_browser_writes='Enabled');write_json(root/'settings.json',settings)
        super().__init__(settings,root=root)
        self.owner=self;self.action=action
        self.world=dict(entries=2,effects=0,saved=False,contact='unchanged',fault=fault)
        self.state=dict(handle='owned',tab='owned-tab',account='synthetic',site='fixture',context='context',
            origin='https://fixture.example.invalid/application',purpose='application',posting_id='fixture',choice_catalog={})
        self.events=[];self.reads=[];self.grants=[];self.settles=[];self.receivers=[]
        self.runner=self.transport
        self._command=MethodType(OpenCLIBrowser._command,self)
    def _runtime(self):return '/fixture/opencli'
    def authorize_write(self,**kwargs):
        self.grants.append(self)
        if self.world['fault']=='grant-denied':raise Refused('DENIED_SITE_GRANT','Fixture grant denied')
        if self.world['fault']=='grant-lease':self.owner.state['tab']='foreign'
    def read(self):
        self.reads.append(self)
        def control(selector,name,enabled=True):
            return dict(name=name,visible_name=name,accessible_name=name,selector=selector,form='#application',
                tag='button',type='button',enabled=enabled,non_submitting=True,evidence='Reviewed fixture-local entry handler only.')
        entries=[dict(name='Entry '+str(i),selector='#entry-'+str(i),field_selectors=['#school-'+str(i)],
            save_control=control('#save-'+str(i),'Save',not (i==1 and self.world['saved']))) for i in range(1,self.world['entries']+1)]
        fields=[dict(name='School '+str(i),selector='#school-'+str(i),form='#application',type='text',value='School '+str(i),
            write={'command':'fill'},compare={'mode':'exact'},options=[],required=False) for i in range(1,self.world['entries']+1)]
        fields.append(dict(name='Contact',selector='#contact',type='text',value=self.world['contact'],
            write={'command':'fill'},compare={'mode':'exact'},options=[],required=False))
        controls=[control('#add','Add Another'),*[entry['save_control'] for entry in entries],
            dict(name='Submit application',selector='#submit',tag='button',type='submit',enabled=True)]
        page=dict(url=self.state['origin'],step={'id':'entries','label':'Entries'},fields=fields,safety_fields=deepcopy(fields),
            controls=controls,safety_controls=deepcopy(controls),repeaters=[dict(name='Education',selector='#entries',entries=entries,
            add_control=controls[0])],unknown=[],unreadable=[],confirmation=None)
        if self.world['fault']=='read-lease':self.owner.state['tab']='foreign'
        return page
    def wait_settled(self):
        self.settles.append(self)
        if self.world['fault']=='settle-error':raise Refused('FORM_UNREADABLE','Fixture settle loss')
        return self.read()
    def transport(self,argv):
        self.events.append(deepcopy(argv))
        assert argv[6]=='eval','New protocol cannot dispatch a following stock click'
        assert argv[argv.index('--tab')+1]=='owned-tab'
        result=subprocess.run(['node',str(DOM)],input=json.dumps(dict(expression=argv[7],world=self.world,action=self.action)),
            text=True,capture_output=True,timeout=10)
        assert result.returncode==0,result.stderr
        result=json.loads(result.stdout);self.world.update(result['world'])
        receipt=result['receipt']
        if result['error']:raise Refused('OPENCLI_REFUSED','Fixture native method threw after its effect')
        if self.world['effects']:
            if self.world['fault']=='lost-ack':receipt=None
            elif self.world['fault']=='boolean-ack':receipt=True
            elif self.world['fault'] in ('wrong-action','wrong-scope','wrong-entry','wrong-control','wrong-version'):
                receipt=dict(receipt);receipt[self.world['fault'].removeprefix('wrong-')]=True if self.world['fault']=='wrong-version' else 'foreign'
            elif self.world['fault']=='action-lease':self.owner.state['tab']='foreign'
        return json.dumps(dict(ok=True,data=receipt))


@pytest.mark.parametrize('action',['add','save'])
@pytest.mark.parametrize('fault',['none','before-type','before-owner','before-form','before-disabled','before-inert',
    'before-formaction','lost-ack','boolean-ack','wrong-action','wrong-scope','wrong-entry','wrong-control','wrong-version',
    'partial-error','grant-denied','read-lease','grant-lease','action-lease','settle-error'])
def test_atomic_repeater_invocation_and_uncertainty(tmp_path,action,fault):
    browser=Component(tmp_path,action,fault);before=deepcopy(browser.state)
    kwargs={'entry':'#entry-1'} if action=='save' else {}
    if fault=='none':
        page=browser.repeater('Education',action,**kwargs)
        assert browser.world['effects']==1 and len(browser.events)==1
        assert len(page['repeaters'][0]['entries'])==(3 if action=='add' else 2)
        if action=='save':assert not page['repeaters'][0]['entries'][0]['save_control']['enabled']
        assert browser.state==before and browser.grants and browser.settles
    else:
        with pytest.raises(Refused) as caught:browser.repeater('Education',action,**kwargs)
        expected='REPEATER_CONTRACT' if fault.startswith('before-') else 'DENIED_SITE_GRANT' if fault=='grant-denied' else 'REPEATER_UNCERTAIN'
        assert caught.value.code==expected
        assert browser.world['effects']==(0 if fault.startswith('before-') or fault in ('grant-denied','read-lease','grant-lease') else 1)
        assert len(browser.events)<=1
    assert all(view is not browser for view in browser.reads+browser.grants+browser.settles)
    assert browser.state['choice_catalog']=={}


def test_save_requires_exact_native_field_containment(tmp_path):
    browser=Component(tmp_path,'save','before-field')
    with pytest.raises(Refused) as caught:browser.repeater('Education','save',entry='#entry-1')
    assert caught.value.code=='REPEATER_CONTRACT' and browser.world['effects']==0


def test_add_readback_still_requires_exactly_one_new_entry(tmp_path):
    browser=Component(tmp_path,'add','bad-readback')
    with pytest.raises(Refused) as caught:browser.repeater('Education','add')
    assert caught.value.code=='REPEATER_UNCERTAIN' and browser.world['effects']==1 and len(browser.events)==1


@pytest.mark.parametrize('action,kwargs',[('read',{}),('future',{}),('add',{'entry':'#entry-1'}),('save',{})])
def test_invalid_action_has_no_io_or_grant(tmp_path,action,kwargs):
    browser=Component(tmp_path,'add','none')
    with pytest.raises(Refused) as caught:browser.repeater('Education',action,**kwargs)
    assert caught.value.code=='REPEATER_CONTRACT'
    assert not browser.events and not browser.grants and not browser.reads


def test_final_parent_handoff_cannot_publish_after_lease_drift(tmp_path,monkeypatch):
    import structured_fields
    browser=Component(tmp_path,'add','none');actual=structured_fields.act_repeater
    def final_drift(view,*args,**kwargs):
        result=actual(view,*args,**kwargs);browser.state['tab']='foreign';view.state['choice_catalog']={'unpublished':{}}
        return result
    monkeypatch.setattr(structured_fields,'act_repeater',final_drift)
    with pytest.raises(Refused) as caught:browser.repeater('Education','add')
    assert caught.value.code=='REPEATER_UNCERTAIN' and browser.world['effects']==1
    assert browser.state['tab']=='foreign' and browser.state['choice_catalog']=={}


def test_success_hands_back_only_checked_reader_state(tmp_path,monkeypatch):
    browser=Component(tmp_path,'add','none');browser.pending_human='parent'
    read=Component.read
    def observed(view):
        result=read(view)
        assert view is not browser and browser.pending_human=='parent'
        view.pending_human=None;view.state['choice_catalog']={'observed':{}}
        view.state['choice_url']=view.state['origin']
        return result
    monkeypatch.setattr(Component,'read',observed)
    browser.repeater('Education','add')
    assert browser.pending_human is None and browser.state['choice_catalog']=={'observed':{}}
    assert browser.state['choice_url']==browser.state['origin']


def test_production_guard_and_invocation_have_no_yield(tmp_path):
    selected=os.environ.get('CAREER_TEST_OPENCLI')
    assert selected,'Select the existing pinned parser; this test installs nothing.'
    browser=Component(tmp_path,'add','none');browser.repeater('Education','add')
    expression=browser.events[0][7]
    script="""import fs from 'node:fs';import path from 'node:path';import {createRequire} from 'node:module';
const {parse}=createRequire(path.join(process.argv[1],'package.json'))('acorn');
const text=fs.readFileSync(0,'utf8'),tree=parse(text,{ecmaVersion:'latest'}),nodes=[];
const visit=n=>{if(!n||typeof n!=='object')return;nodes.push(n);for(const v of Object.values(n)){if(Array.isArray(v))v.forEach(visit);else if(v&&typeof v==='object')visit(v);}};visit(tree);
const calls=nodes.filter(n=>n.type==='CallExpression'&&text.slice(n.callee.start,n.callee.end)==='HTMLElement.prototype.click.call');
console.log(JSON.stringify({calls:calls.length,yielding:nodes.some(n=>['AwaitExpression','YieldExpression'].includes(n.type)||n.async===true)}));"""
    result=subprocess.run(['node','--input-type=module','-e',script,selected],input=expression,
        text=True,capture_output=True,timeout=10)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)==dict(calls=1,yielding=False)


@pytest.mark.parametrize('change',['save-incomplete','outside-field','left-step'])
def test_after_invocation_completion_failure_is_uncertain(tmp_path,monkeypatch,change):
    browser=Component(tmp_path,'save','none');settle=Component.wait_settled
    def changed(view):
        result=settle(view)
        if change=='save-incomplete':result['repeaters'][0]['entries'][0]['save_control']['enabled']=True
        elif change=='outside-field':result['fields'][-1]['value']='unexpected collateral value'
        else:result['step']['id']='foreign-step'
        return result
    monkeypatch.setattr(Component,'wait_settled',changed)
    with pytest.raises(Refused) as caught:browser.repeater('Education','save',entry='#entry-1')
    assert caught.value.code=='REPEATER_UNCERTAIN'
    assert browser.world['effects']==1 and len(browser.events)==1 and browser.state['choice_catalog']=={}


def test_known_native_refusal_does_not_create_permission_or_cache(tmp_path):
    browser=Component(tmp_path,'add','before-type')
    with pytest.raises(Refused) as caught:browser.repeater('Education','add')
    assert caught.value.code=='REPEATER_CONTRACT' and browser.world['effects']==0
    assert len(browser.events)==1 and not browser.settles and browser.state['choice_catalog']=={}
