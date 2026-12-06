"""Atomic menu protocol: actual production argv/JS, recorded DOM, no Chrome.

Stock-command counts and modeled DOM effects are separate. The immutable cbfd
boolean/stock-click probe remains the red baseline for the replaced protocol.
"""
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
from test_button_menu_component import Component, WANTED, reader_program


def exercise(program,root,fault):
    browser=Component(root,program);lease=deepcopy(browser.state)
    browser.settings['account']=lease['account'];browser._runtime=lambda:'/fixture/opencli'
    browser._command=MethodType(OpenCLIBrowser._command,browser)
    events=[];changed=[];actions=[]
    def runner(argv):
        event=dict(argv=deepcopy(argv),verb=argv[6]);events.append(event)
        if argv[6]=='eval':
            ordinal=sum(row['verb']=='eval' for row in events)
            if not changed and (fault=='before-type' and ordinal==1 or fault in ('before-options','before-owner') and ordinal==2):
                browser.change={'before-type':'submit-button','before-options':'duplicate-label','before-owner':'owner-change'}[fault]
                changed.append(True)
            result=browser.evaluate(argv[7],action_error=fault=='action-error' and not actions)
            event.update(result=deepcopy(result['checked']),dom_actions=deepcopy(result['component_actions']),error=result.get('check_error'))
            actions.extend(result['component_actions'])
            if result.get('check_error'):raise Refused('OPENCLI_REFUSED','Recorded native invocation threw after its effect')
            reply=result['checked']
            if fault=='postreply-type' and not changed and (reply is True or isinstance(reply,dict) and reply.get('invoked') is True):
                browser.change='submit-button';changed.append(True)
            if actions and fault in ('lost-ack','wrong-target','wrong-version','bool-ack','transport-error'):
                if fault=='transport-error':raise Refused('OPENCLI_REFUSED','Recorded reply transport loss')
                reply={'lost-ack':None,'wrong-target':dict(reply,target='#foreign'),
                    'wrong-version':dict(reply,version=True),'bool-ack':True}[fault]
            return json.dumps(dict(ok=True,data=reply))
        assert argv[6]=='click'  # Legacy baseline recording only; atomic execution must never dispatch it.
        if browser.change:raise Refused('FIXTURE_UNSAFE_CLICK_DISPATCH_RECORDED','No invalid click effect simulated')
        Component._command(browser,'click',argv[7])
        return json.dumps(dict(ok=True,data=True))
    browser.runner=runner
    error=None
    try:browser._inspect_choice(browser._raw_read()['fields'][-1])
    except Refused as refused:error=refused.code
    return browser,dict(fault=fault,error=error,events=events,dom_actions=actions,
        dom_effects=browser.clicks(),stock_clicks=[row['argv'] for row in events if row['verb']=='click'],
        original_lease=lease,final_lease=deepcopy(browser.state),opened=browser.opened,value=browser.value)


@pytest.mark.parametrize('fault',['none','before-type','before-options','before-owner','postreply-type',
    'lost-ack','wrong-target','wrong-version','bool-ack','transport-error','action-error'])
def test_atomic_menu_protocol_has_no_postreply_stock_click_or_uncertain_replay(reader_program,tmp_path,fault):
    _,program=reader_program;browser,report=exercise(program,tmp_path/'component',fault)
    out=Path(os.environ.get('CAREER_MENU_POSTREPLY_OUT',str(tmp_path/'proof')))
    write_json(out/('protocol-'+fault+'.json'),report)
    assert report['stock_clicks']==[]
    assert all(row['argv'][row['argv'].index('--tab')+1]==report['original_lease']['tab'] for row in report['events'])
    lease_keys=('handle','tab','account','site','context','origin','purpose','posting_id')
    assert all(report['original_lease'].get(k)==report['final_lease'].get(k) for k in lease_keys)
    if fault=='none':
        assert report['error'] is None
        assert report['dom_effects']==['#education-button','#education-button']
        replies=[row['result'] for row in report['events']]
        assert replies==[dict(version=1,kind='button-menu',invoked=True,target='#education-button')]*2
        assert not browser.opened and browser.value=='–Select–'
    elif fault in ('before-type','before-options','before-owner'):
        assert report['error']=='FIELD_CONTRACT'
        assert len(report['dom_effects'])==(0 if fault=='before-type' else 1)
        refusal=report['events'][-1]['result']
        assert refusal==dict(version=1,kind='button-menu',invoked=False,target='#education-button',code='FIELD_CONTRACT')
    else:
        assert report['error']=='BUTTON_MENU_UNCERTAIN'
        assert report['dom_effects']==['#education-button']
        assert len(report['events'])==1 and browser.opened
    if fault!='none':assert browser.state['choice_catalog']=={}


def test_already_set_readonly_validation_invokes_nothing(reader_program,tmp_path):
    _,program=reader_program;browser,report=exercise(program,tmp_path/'component','none')
    browser.value=WANTED
    before=browser.clicks();grants=browser.grants
    browser._inspect_choice(browser._raw_read()['fields'][-1],choose=WANTED)
    assert browser.clicks()==before and browser.grants==grants


def test_guard_has_no_yield_between_its_last_check_and_single_native_invocation(reader_program,tmp_path,browser_dependencies):
    _,program=reader_program;_,report=exercise(program,tmp_path/'component','none')
    expression=report['events'][0]['argv'][7]
    script="""import fs from 'node:fs';import path from 'node:path';import {createRequire} from 'node:module';
const {parse}=createRequire(path.join(process.argv[1],'package.json'))('acorn');
const text=fs.readFileSync(0,'utf8'),tree=parse(text,{ecmaVersion:'latest'});
const nodes=[];const visit=n=>{if(!n||typeof n!=='object')return;nodes.push(n);for(const x of Object.values(n)){if(Array.isArray(x))x.forEach(visit);else if(x&&typeof x==='object')visit(x);}};visit(tree);
const slice=n=>text.slice(n.start,n.end);
const calls=nodes.filter(n=>n.type==='CallExpression' && slice(n.callee)==='HTMLElement.prototype.click.call');
const body=tree.body[0].expression.callee.body.body;
const guard=body.findIndex(n=>n.type==='IfStatement' && slice(n.test)==='!valid()');
const invoke=body.findIndex(n=>n.type==='ExpressionStatement' && n.expression===calls[0]);
const between=body.slice(guard+1,invoke);
console.log(JSON.stringify({invocations:calls.length,has_yield:nodes.some(n=>['AwaitExpression','YieldExpression'].includes(n.type)||n.async===true),
ordered:guard>=0 && invoke>guard,only_readonly_return_between:between.length===1 && slice(between[0].test)==='!p.execute' && between[0].consequent.type==='ReturnStatement'}));"""
    result=subprocess.run(['node','--input-type=module','-e',script,browser_dependencies['opencli']],
        input=expression,text=True,capture_output=True,timeout=15)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)==dict(invocations=1,has_yield=False,ordered=True,only_readonly_return_between=True)


def test_lost_final_observation_after_verified_close_cannot_publish_cache(reader_program,tmp_path,monkeypatch):
    # Supplement the predeclared invocation cases with the final observation
    # boundary, after both owned effects and their immediate settle/readback.
    read=Component._raw_read;settle=Component.wait_settled;observed=[]
    def settled(view,**kwargs):
        result=settle(view,**kwargs)
        if len(view.clicks())==2:view.world['closed_settled']=True
        return result
    def reading(view):
        if view.world.get('closed_settled'):
            observed.append(True)
            if len(observed)==3:raise Refused('FORM_UNREADABLE','Recorded loss of final observation')
        return read(view)
    monkeypatch.setattr(Component,'wait_settled',settled);monkeypatch.setattr(Component,'_raw_read',reading)
    _,program=reader_program;browser,report=exercise(program,tmp_path/'component','late-read')
    assert len(observed)==3 and report['dom_effects']==['#education-button','#education-button']
    assert report['error']=='BUTTON_MENU_UNCERTAIN'
    assert browser.state['choice_catalog']=={} and not browser._path('owned').exists()
