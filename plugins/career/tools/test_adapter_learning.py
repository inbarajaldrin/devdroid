"""Learning publication uses real static validation and pinned public discovery."""
import environment
import copy
import hashlib
import json
from pathlib import Path

import pytest

import adapter_learning as learning
from integrations import run as dependency_run
from runtime import Refused
from site_adapters import SiteAdapters
from test_site_companies import public_runtime


def cli(name, value, *, browser=False, access='read', domain=None, tail=''):
    metadata=dict(site='example', name=name, browser=browser, access=access, description='Help '+name)
    if domain is not None:
        metadata['domain']=domain
    signature='page,args' if browser else 'args'
    return ("import {cli} from '@jackwener/opencli/registry';\ncli({..."+json.dumps(metadata)+
            ',func:async('+signature+')=>('+json.dumps(value)+')});\n'+tail)


@pytest.fixture
def installed(tmp_path):
    root=tmp_path/'clis';site=root/'example';site.mkdir(parents=True)
    (site/'package.json').write_text('{"type":"module"}\n')
    (site/'old.js').write_text(cli('old-detail',{'old':True}))
    (site/'NOTES.md').write_text('Existing user guidance.\n')
    manifest=dict(version=1, site='example', platform=dict(version=4, notes=['NOTES.md'],commands={
        'detail':dict(name='old-detail',site='example',browser=False,transport='public',access='read',help='Help old-detail')}),
        companies={'other':dict(version=2,notes=['NOTES.md'],commands={})},applications={})
    (site/'career.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return root


def edit(name='learned-detail'):
    return dict(files={'command.js':cli(name,{'learned':True}), 'NOTES.md':'Use the learned detail command.\n'},
        layer=dict(commands={'detail':dict(name=name,site='example',browser=False,transport='public',access='read',help='Help '+name)},
                   notes=['NOTES.md']))


def prepare(root, patch=None, layer='platform'):
    return learning.preview(root,'example',layer,patch or edit(),expected_revision=learning.revision(root,'example'))


def owned(context, commit):
    assert context is ENGINE_CONTEXT
    return commit()


ENGINE_CONTEXT=object()


def test_preview_and_publish_never_execute_candidate_initializers(installed,public_runtime):
    patch=edit();patch['files']['command.js']+='throw Error("CANDIDATE_MUST_NOT_EXECUTE_DURING_PUBLICATION");\n'
    before={p.relative_to(installed):p.read_bytes() for p in installed.rglob('*') if p.is_file()}
    plan=prepare(installed,patch)
    assert {p.relative_to(installed):p.read_bytes() for p in installed.rglob('*') if p.is_file()}==before
    receipt=learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    assert receipt['revision_after']==learning.revision(installed,'example')
    assert learning.inspect(installed,plan)['selected'] is True
    assert (installed/'example/old.js').read_bytes()==before[Path('example/old.js')]
    assert (installed/'example/NOTES.md').read_bytes()==before[Path('example/NOTES.md')]
    manifest=json.loads((installed/'example/career.json').read_text())
    assert manifest['platform']['version']==5 and manifest['companies']['other']['version']==2
    assert not receipt.get('proof') and not receipt.get('current_request_id')


@pytest.mark.parametrize('layer',['platform','companies/fixture-company','applications/fixture-application'])
def test_actual_pinned_discovery_selects_complete_generation_and_rollback_is_new_version(installed,public_runtime,layer):
    before=learning.revision(installed,'example')
    plan=prepare(installed,layer=layer)
    receipt=learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    api=SiteAdapters(installed,runner=dependency_run)
    kwargs={'company':layer.split('/')[1]} if layer.startswith('companies/') else {'application':layer.split('/')[1]} if layer.startswith('applications/') else {}
    assert api.invoke('example','detail',**kwargs)['result']==dict(ok=True,data={'learned':True})
    notes=api.describe('example',**kwargs)['notes']
    assert any(row['text']=='Use the learned detail command.\n' for row in notes)
    assert any(row['text']=='Existing user guidance.\n' for row in notes)
    rollback=learning.rollback(installed,receipt,expected_revision=receipt['revision_after'])
    restored=learning.publish(installed,rollback,context=ENGINE_CONTEXT,execute=owned)
    assert restored['revision_after']!=before
    manifest=json.loads((installed/'example/career.json').read_text())
    target=manifest['platform'] if layer=='platform' else manifest[layer.split('/')[0]][layer.split('/')[1]]
    assert target['version']==(6 if layer=='platform' else 2)
    assert api.invoke('example','detail',**kwargs)['result']==dict(ok=True,data={'old':True})
    assert api.describe('example',**kwargs)['enabled'] is True
    assert all((installed/'example'/name).is_file() for name in plan['files'])
    assert (installed/'example/old.js').is_file()


def test_notes_only_learning_uses_no_browser_context_or_registration(installed,public_runtime):
    patch=dict(files={'notes.md':'Learned an optional question explanation.\n'},layer={'notes':['notes.md']})
    plan=prepare(installed,patch)
    assert plan['registration_needs']==[]
    calls=[]
    def execute(context,commit):
        assert context is None
        calls.append('disk-publication');return commit()
    receipt=learning.publish(installed,plan,context=None,execute=execute)
    assert calls==['disk-publication'] and receipt['help']['detail']=='Help old-detail'
    assert SiteAdapters(installed).describe('example')['commands']['detail']['name']=='old-detail'


@pytest.mark.parametrize('execute',[True,{'grant':True},lambda context,commit:True])
def test_bool_and_raw_grant_do_not_commit(installed,public_runtime,execute):
    plan=prepare(installed);before=(installed/'example/career.json').read_bytes()
    with pytest.raises(Refused) as error:
        learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=execute)
    assert error.value.code=='ADAPTER_LEARNING_CONTEXT'
    assert (installed/'example/career.json').read_bytes()==before
    assert not (installed/'example/revisions').exists()


def test_denied_scope_late_commit_and_double_commit_cannot_publish_twice(installed,public_runtime):
    plan=prepare(installed);later=[]
    def defer(context,commit):later.append(commit)
    with pytest.raises(Refused):learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=defer)
    with pytest.raises(Refused) as error:later[0]()
    assert error.value.code=='ADAPTER_LEARNING_REPLAY'
    assert not (installed/'example/revisions').exists()
    def twice(context,commit):
        result=commit()
        with pytest.raises(Refused) as error:commit()
        assert error.value.code=='ADAPTER_LEARNING_REPLAY'
        return result
    with pytest.raises(Refused) as error:
        learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=twice)
    assert error.value.code=='ADAPTER_LEARNING_REPLAY'
    assert learning.inspect(installed,plan)['selected']


@pytest.mark.parametrize('change',['notes','dependency','manifest','runtime'])
def test_changed_installed_source_or_runtime_refuses_before_publication(installed,public_runtime,monkeypatch,change):
    plan=prepare(installed)
    if change=='runtime':
        original=learning.SiteAdapters.describe
        def describe(self,*args,**kwargs):return {**original(self,*args,**kwargs),'opencli':'999.1.0'}
        monkeypatch.setattr(learning.SiteAdapters,'describe',describe)
    else:
        path=installed/'example'/dict(notes='NOTES.md',dependency='old.js',manifest='career.json')[change]
        path.write_text(path.read_text()+'\n')
    with pytest.raises(Refused) as error:learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    assert error.value.code=='ADAPTER_LEARNING_STALE'
    assert not (installed/'example/revisions').exists()


@pytest.mark.parametrize('change',['wrong-domain','wrong-access','wrong-name','missing-runtime','dynamic-import','duplicate-name','missing-help','authority','outside','python-syntax'])
def test_malformed_generation_is_refused_atomically(installed,public_runtime,change):
    patch=edit()
    if change=='wrong-domain':patch['layer']['commands']['detail']['domain']='wrong.invalid'
    elif change=='wrong-access':patch['layer']['commands']['detail']['access']='write'
    elif change=='wrong-name':patch['layer']['commands']['detail']['name']='missing-command'
    elif change=='missing-runtime':patch['files']['command.js']="import './missing.mjs';\n"+patch['files']['command.js']
    elif change=='dynamic-import':patch['files']['command.js']+="\nconst load=()=>import('./missing.mjs');\n"
    elif change=='duplicate-name':patch=edit('old-detail')
    elif change=='missing-help':patch['layer']['commands']['detail']['help']=''
    elif change=='authority':patch['layer']['current_request_id']='a'*32
    elif change=='outside':patch['files']['../outside.js']='export default true;'
    else:patch['files']['bad.py']='def broken(:pass'
    before=learning.revision(installed,'example')
    with pytest.raises(Refused):prepare(installed,patch)
    assert learning.revision(installed,'example')==before
    assert not (installed/'example/revisions').exists()


def test_rehashed_plan_cannot_bypass_layer_or_artifact_validation(installed,public_runtime):
    plan=prepare(installed)
    plan['manifest']['platform']['current_request_id']='a'*32
    plan=learning._signed({key:value for key,value in plan.items() if key!='digest'})
    before=learning.revision(installed,'example')
    with pytest.raises(Refused) as error:learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    assert error.value.code=='ADAPTER_LEARNING_PLAN'
    assert learning.revision(installed,'example')==before


def test_browser_registration_is_only_a_proposal_and_requires_exact_emitted_metadata(installed,public_runtime):
    patch=dict(files={'action.js':cli('new-fill',{'ok':True},browser=True,access='write',domain='jobs.example.invalid'),
                      'notes.md':'Fill only with the existing owned native grant.\n'},
        layer=dict(commands={'formfill':dict(name='new-fill',site='example',browser=True,access='write',
            transport='sign-in',domain='jobs.example.invalid',help='Help new-fill')},notes=['notes.md']))
    plan=prepare(installed,patch)
    assert plan['registration_needs']==[dict(account='jobs',site='example',domains=['jobs.example.invalid'],required_for=['formfill'])]
    before=learning.revision(installed,'example')
    def refuse(context,commit):raise Refused('ORIGIN_NOT_REGISTERED','The engine refuses the proposed origin.')
    with pytest.raises(Refused,match='proposed origin'):
        learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=refuse)
    assert learning.revision(installed,'example')==before


def test_lost_reply_is_readonly_reconcilable_and_stale_receipt_cannot_rollback(installed,public_runtime):
    plan=prepare(installed)
    def lost(context,commit):commit();raise OSError('Lost engine reply')
    with pytest.raises(OSError):learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=lost)
    before=learning.revision(installed,'example')
    report=learning.inspect(installed,plan)
    assert report['selected'] and report['receipt']['plan_digest']==plan['digest']
    assert learning.revision(installed,'example')==before
    receipts=list((installed/'.career-learning/example').glob('*.json'))
    assert len(receipts)==1
    receipt=json.loads(receipts[0].read_text())
    second=prepare(installed,edit('second-detail'))
    learning.publish(installed,second,context=ENGINE_CONTEXT,execute=owned)
    with pytest.raises(Refused) as error:
        learning.rollback(installed,receipt,expected_revision=learning.revision(installed,'example'))
    assert error.value.code=='ADAPTER_LEARNING_STALE'


def test_interrupted_preparation_keeps_old_head_and_retries_only_exact_artifacts(installed,public_runtime,monkeypatch):
    plan=prepare(installed);old=(installed/'example/career.json').read_bytes()
    atomic=learning._atomic
    def stop(path,data):
        if path.name=='career.json':raise OSError('Manifest switch interrupted')
        return atomic(path,data)
    monkeypatch.setattr(learning,'_atomic',stop)
    with pytest.raises(OSError):learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    assert (installed/'example/career.json').read_bytes()==old
    assert not learning.inspect(installed,plan)['selected']
    monkeypatch.setattr(learning,'_atomic',atomic)
    learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    assert learning.inspect(installed,plan)['selected']


def test_static_local_module_closure_and_python_helper_compile_do_not_execute(installed,public_runtime):
    patch=edit()
    patch['files']['command.js']="import {cli} from '@jackwener/opencli/registry';\nimport {value} from './helper.mjs';\ncli({site:'example',name:'learned-detail',browser:false,access:'read',description:'Help learned-detail',func:async()=>value});\n"
    patch['files']['helper.mjs']='export const value={fromLocalClosure:true};\n'
    patch['files']['helper.py']='raise AssertionError("PYTHON_MUST_ONLY_COMPILE")\n'
    plan=prepare(installed,patch)
    learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    assert SiteAdapters(installed,runner=dependency_run).invoke('example','detail')['result']==dict(ok=True,data={'fromLocalClosure':True})


def test_installed_symlink_or_changed_generation_cannot_enter_learning(installed,public_runtime):
    plan=prepare(installed)
    target=installed/'example/linked.js';target.symlink_to(installed/'example/old.js')
    with pytest.raises(Refused) as error:learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    assert error.value.code=='ADAPTER_LEARNING_PATH'
    target.unlink()
    name=next(iter(plan['files']))
    target=installed/'example'/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('changed')
    with pytest.raises(Refused) as error:learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    assert error.value.code=='ADAPTER_LEARNING_STALE'


def test_callback_cannot_retarget_or_mutate_the_captured_publication_plan(installed,public_runtime):
    plan=prepare(installed)
    expected=copy.deepcopy(plan)
    def execute(context,commit):
        plan['manifest']['companies'].clear()
        plan['manifest']['platform']['commands']['detail']['name']='different'
        plan['files'].clear()
        return commit()
    receipt=learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=execute)
    manifest=json.loads((installed/'example/career.json').read_text())
    assert manifest==expected['manifest']
    assert receipt['plan_digest']==expected['digest']
    assert 'other' in manifest['companies']


def test_digest_bound_reader_and_resolver_closure_survives_generation_relocation(installed,public_runtime):
    patch=edit()
    patch['files']['reader.js']='(async (hashes,answers,core)=>({...core,learned:true}))\n'
    digest=lambda text:hashlib.sha256(text.encode()).hexdigest()
    patch['layer']['reader']={'path':'reader.js','sha256':digest(patch['files']['reader.js'])}
    patch['layer']['field_resolver']={'version':1,'enabled':True,'company':'learned-resolver',
        'arguments':['--helper','resolve-field'],'files':{name:digest(text) for name,text in patch['files'].items()}}
    plan=prepare(installed,patch)
    receipt=learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=owned)
    knowledge=SiteAdapters(installed).describe('example')
    assert knowledge['reader']['source']==patch['files']['reader.js']
    resolver=knowledge['field_resolver']
    assert resolver['company']=='learned-resolver'
    for relative,expected in resolver['files'].items():
        assert relative.startswith('revisions/')
        assert hashlib.sha256((installed/'example'/relative).read_bytes()).hexdigest()==expected
    dependency=installed/'example'/next(iter(resolver['files']))
    dependency.write_text(dependency.read_text()+'\n')
    with pytest.raises(Refused) as error:SiteAdapters(installed).describe('example')
    assert error.value.code=='ADAPTER_RESOLVER_CHANGED'
    with pytest.raises(Refused):learning.rollback(installed,receipt,expected_revision=receipt['revision_after'])


def test_concurrent_preview_loses_cas_without_touching_the_winning_generation(installed,public_runtime):
    first=prepare(installed,edit('first-learned'))
    second=prepare(installed,edit('second-learned'))
    learning.publish(installed,first,context=ENGINE_CONTEXT,execute=owned)
    before=learning.revision(installed,'example')
    with pytest.raises(Refused) as error:learning.publish(installed,second,context=ENGINE_CONTEXT,execute=owned)
    assert error.value.code=='ADAPTER_LEARNING_STALE'
    assert learning.revision(installed,'example')==before
    assert learning.inspect(installed,first)['selected']


def test_callback_swallowing_commit_failure_cannot_receive_a_success_receipt(installed,public_runtime,monkeypatch):
    plan=prepare(installed);before=(installed/'example/career.json').read_bytes()
    def refuse(*args):raise OSError('Disk publication failed')
    monkeypatch.setattr(learning,'_atomic',refuse)
    def swallow(context,commit):
        try:commit()
        except OSError:pass
        return True
    with pytest.raises(OSError,match='Disk publication failed'):
        learning.publish(installed,plan,context=ENGINE_CONTEXT,execute=swallow)
    assert (installed/'example/career.json').read_bytes()==before
    assert not learning.inspect(installed,plan)['selected']
