"""Public owned conditional fill on disposable native DOM; allocation required.

The sign-in grant/display replies are fixtures. Reads, command parsing, native
setters and events use the existing stock OpenCLI/loopback Chrome harness.
Collection never starts its browser fixture. No account or final send is used.
"""
import environment
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
import root_actions
from runtime import Refused,write_json
from test_form_reader import reader


pytestmark=pytest.mark.skipif(not os.environ.get('CAREER_CONDITIONAL_NATIVE_PROOF'),
    reason='Requires an explicitly allocated native batch and retained proof directory.')


def html(mode):
    body=('<label for="note">Example note</label><input id="note" type="text">' if mode=='css' else
        '<demo-field id="host"></demo-field>')
    return '''<h1>Application</h1><form id="application" action="/submit" method="post">'''+body+'''
<button type="submit">Submit application</button></form><script>
const host=document.querySelector('#host');
if(host)host.attachShadow({mode:'open'}).innerHTML='<label for="note">Example note</label><textarea id="note"></textarea>';
const target=host ? host.shadowRoot.querySelector('#note') : document.querySelector('#note');
const proto=host ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
const original=Object.getOwnPropertyDescriptor(proto,'value');
window.fixtureEffects={setters:0,events:[],submits:0};
Object.defineProperty(proto,'value',{...original,set(value){
  if(this===target)window.fixtureEffects.setters++;
  original.set.call(this,value);
}});
for(const name of ['input','change','blur'])target.addEventListener(name,()=>window.fixtureEffects.events.push(name));
document.querySelector('form').addEventListener('submit',event=>{event.preventDefault();window.fixtureEffects.submits++;});
// Fixture stimulus uses the retained original setter so it is distinct from the action under test.
window.fixtureSet=value=>original.set.call(target,value);
window.fixtureAuth=()=>{target.type='password';target.autocomplete='current-password';};
window.fixtureSnapshot=()=>({value:target.value,type:target.type||'textarea',effects:structuredClone(window.fixtureEffects)});
</script>'''


@pytest.fixture
def native(reader,tmp_path,monkeypatch,request):
    mode=getattr(request,'param','css')
    assert mode in ('css','root')
    proof=Path(os.environ['CAREER_CONDITIONAL_NATIVE_PROOF'])/hashlib.sha256(request.node.nodeid.encode()).hexdigest()[:16]
    proof.mkdir(parents=True,exist_ok=False)
    content=html(mode);(proof/'application.html').write_text(content)
    initial=reader(content)
    assert not initial.get('unreadable'),initial
    entry=tmp_path/'sign-in.mjs';entry.write_text('// synthetic grant/display boundary only')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    settings=dict(account='synthetic',live_browser_writes='Enabled')
    write_json(tmp_path/'settings.json',settings)
    io=[];actions=[];mutations=[];hooks={};foreign=[];outcome={}
    owner=OpenCLIBrowser(settings,root=tmp_path)
    external=reader.runner

    def snapshot():return reader.command('eval','window.fixtureSnapshot()')
    def mutate(name,fn):
        item=dict(name=name,before=snapshot());mutations.append(item)
        write_json(proof/'mutations.json',mutations)
        fn();item['after']=snapshot();write_json(proof/'mutations.json',mutations)
    def runner(argv):
        row=dict(argv=deepcopy(argv));io.append(row);write_json(proof/'native-io.json',io)
        command=argv[6] if argv and argv[0]=='/fixture/pinned/opencli' else None
        if command is not None and '--tab' in argv and argv[argv.index('--tab')+1]!=reader.env['CAREER_FIXTURE_TARGET']:
            foreign.append(deepcopy(argv));write_json(proof/'foreign-argv.json',foreign)
            raise Refused('FIXTURE_FOREIGN_TAB','Fixture refuses a foreign dispatch before executing it.')
        is_action=command=='eval' and any(root_actions._ACTION in str(arg) for arg in argv)
        if is_action:
            expression=next(arg for arg in argv if root_actions._ACTION in str(arg))
            payload,_=json.JSONDecoder().raw_decode(expression.split(root_actions._ACTION+')(dom,',1)[1])
            actions.append(payload);write_json(proof/'action-payloads.json',actions)
            if 'before_action' in hooks:hooks.pop('before_action')()
        try:
            reply=external(argv);row['reply']=reply;write_json(proof/'native-io.json',io)
            if is_action and 'after_action' in hooks:hooks.pop('after_action')()
            elif (command=='eval' and any('querySelectorAll' in str(arg) for arg in argv) and 'after_read' in hooks):
                hooks.pop('after_read')()
            return reply
        except Exception as error:
            row['error']=dict(type=type(error).__name__,code=getattr(error,'code',None))
            write_json(proof/'native-io.json',io);raise
    owner.runner=runner
    owner.open(reader.url,'synthetic','example','owned-conditional')
    observed=owner.read();field,=observed['fields']
    assert field['type']==('text' if mode=='css' else 'textarea') and field['write']['command']=='fill'
    assert isinstance(field['selector'],str if mode=='css' else dict)
    assert owner.state['tab']==reader.env['CAREER_FIXTURE_TARGET']
    write_json(proof/'before.json',dict(page=observed,state=owner.state,snapshot=snapshot()))
    def fill():
        try:
            receipt=owner.fill(field['name'],'Next',field['type'],only_if_empty=True)
            outcome['receipt']=receipt;return receipt
        except Refused as error:
            outcome['code']=error.code;raise
    try:
        yield dict(owner=owner,field=field,reader=reader,hooks=hooks,actions=actions,foreign=foreign,
            fill=fill,snapshot=snapshot,mutate=mutate)
    finally:
        final=snapshot()
        write_json(proof/'result.json',dict(nodeid=request.node.nodeid,mode=mode,outcome=outcome,
            snapshot=final,actions=actions,foreign_argv=foreign,state=owner.state,
            action_sha256=hashlib.sha256(root_actions._ACTION.encode()).hexdigest(),posts=reader.posts,
            fixture_authentication='fake grant/display only; no real account proof'))
        assert final['effects']['submits']==0 and not reader.posts


@pytest.mark.parametrize('native',['css','root'],indirect=True)
def test_public_conditional_fill_native_blank(native):
    receipt=native['fill']()
    assert receipt==dict(verified=True,locator=native['field']['selector'],type=native['field']['type'],value='Next')
    assert native['snapshot']()==dict(value='Next',type=native['field']['type'],effects=dict(setters=1,events=['input','change','blur'],submits=0))
    assert len(native['actions'])==1 and native['actions'][0]['expected_value']=='' and not native['foreign']


@pytest.mark.parametrize('value',['occupied','\ufeff'],ids=['populated','bom'])
def test_public_conditional_fill_native_nonblank_no_action(native,value):
    native['mutate']('initial value',lambda:native['reader'].command('eval','window.fixtureSet('+json.dumps(value)+');true'))
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='FIELD_NOT_EMPTY' and not native['actions']
    assert native['snapshot']()['value']==value
    assert native['snapshot']()['effects']==dict(setters=0,events=[],submits=0)


@pytest.mark.parametrize('native,late',[('css','occupied'),('root','\ufeff')],indirect=['native'],ids=['css-populated','root-bom'])
def test_public_conditional_fill_native_exact_cas_rejects_late_value(native,late):
    native['hooks']['before_action']=lambda:native['mutate']('late native value',
        lambda:native['reader'].command('eval','window.fixtureSet('+json.dumps(late)+');true'))
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='FIELD_NOT_EMPTY' and len(native['actions'])==1
    assert native['actions'][0]['expected_value']==''
    assert native['snapshot']()['value']==late
    assert native['snapshot']()['effects']==dict(setters=0,events=[],submits=0)


@pytest.mark.parametrize('native',['root'],indirect=True)
def test_public_conditional_fill_native_python_blank_unicode(native):
    raw='\u0085\u00a0'
    assert not raw.strip()
    native['mutate']('Python blank raw string',lambda:native['reader'].command('eval','window.fixtureSet('+json.dumps(raw)+');true'))
    assert native['snapshot']()['value']==raw
    assert native['fill']()['verified'] is True
    assert len(native['actions'])==1 and native['actions'][0]['expected_value']==raw
    assert native['snapshot']()['effects']==dict(setters=1,events=['input','change','blur'],submits=0)


def test_public_conditional_fill_native_structured_lost_ack(native):
    def lose():
        assert native['snapshot']()['value']=='Next'
        raise Refused('FIELD_NOT_EMPTY','Synthetic structured transport failure after actual DOM effects')
    native['hooks']['after_action']=lose
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='ROOT_ACTION_FAILED' and len(native['actions'])==1
    assert native['snapshot']()['effects']==dict(setters=1,events=['input','change','blur'],submits=0)


def test_public_conditional_fill_native_auth_change(native):
    native['hooks']['after_read']=lambda:native['mutate']('late actual authentication control',
        lambda:native['reader'].command('eval','window.fixtureAuth();true'))
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='SENSITIVE_FIELD' and len(native['actions'])==1
    assert native['snapshot']()['type']=='password' and not native['foreign']
    assert native['snapshot']()['effects']==dict(setters=0,events=[],submits=0)


def test_public_conditional_fill_native_lease_change(native):
    def change():native['owner'].state['tab']='foreign-tab'
    native['hooks']['after_read']=change
    with pytest.raises(Refused) as error:native['fill']()
    assert error.value.code=='SURFACE_PARENT_CHANGED' and not native['actions'] and not native['foreign']
    assert native['snapshot']()['effects']==dict(setters=0,events=[],submits=0)
