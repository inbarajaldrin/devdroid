"""Full source VM -> same preparer/publisher -> native scratch file effects."""
import environment
import copy
import json
import os
from pathlib import Path
import shutil
import stat

import pytest

import application_materials as M
from integrations import run as dependency_run
from runtime import Refused,read_json,write_json
from site_adapter_import import Source
from site_material_policy import render_material_policy
from site_port_protocol import prepare_port
from test_source_materials import world
from test_workflow import make_system
from test_site_companies import public_runtime

PDF=b'%PDF-1.4\nNative stage input\n%%EOF\n'
NEW=b'%PDF-1.4\nNew source bytes\n%%EOF\n'
ADIR='/career/applications/job-one'


@pytest.fixture
def native(world,monkeypatch):
    source=world['root'].parent/'source'
    shutil.copyfile(Path(__file__).parent/'fixtures/site-material-policy/stage/apply.py',source/'apply.py')
    model=Source(source);rendered=render_material_policy(model);prepared=prepare_port(model,'application-routing','material-policy',rendered)
    for name,text in prepared['files'].items():(world['site']/name).write_text(text)
    world['policy'].update(rendered['material_resolver'],files=prepared['file_hashes'],
        notes=[dict(path=n,sha256=prepared['file_hashes'][n]) for n in prepared['notes']],
        source_files=prepared['source_files'],proof=prepared['proof'],readset=prepared['material_readset'])
    origin,path=world['admit']('base/cv/file.pdf',PDF);os.chmod(path,0o640)
    os.utime(path,ns=(1700000000000000001,1700001000000000002))
    world['binding']['mounts'].append(dict(id='applications',virtual_prefix='/career/applications',source_prefix='applications',
        logical_prefix='data/applications',lookup=True,glob_patterns=[]))
    world['index']['directories']+=['applications','applications/job-one']
    (world['root']/'.private/backups/import/raw/applications/job-one').mkdir(parents=True)
    world['owner']()
    system=make_system(world['root'])
    choice=dict(mode='source-stage',plan=prepared['material_stage_plan'],operation='pick_submission_resume',
        inputs=dict(adir=ADIR,resume_arg='/career/base/cv/file.pdf',generic=False))
    config=dict(source_policy=copy.deepcopy(world['policy']),resume=choice)
    settings=read_json(system.root/'settings.json');settings['application_materials']=config
    write_json(system.root/'settings.json',settings);system.settings=settings
    monkeypatch.setattr(M,'_source_owner',lambda workflow,config:world['owner']())
    return dict(world=world,system=system,source=path,config=config,origin=origin)


def prepare(native):
    system=native['system'];return M.prepare(system,system.record('job-one'),roles=['resume'])


def test_native_full_vm_to_existing_preparer_publishes_exact_bytes_mode_times_flags(native):
    result=prepare(native)
    assert result['state']=='ready',result['holds']
    entry=M.choose(result,'resume');path=Path(entry['path']);node=path.stat()
    assert path.read_bytes()==PDF and entry['name']=='Fixture_Person_CV_Example_Company.pdf'
    assert (stat.S_IMODE(node.st_mode),node.st_mtime_ns,node.st_flags)==(0o640,1700001000000000002,0)
    ctx=entry['stage_context'];assert [e['op'] for e in ctx['evidence']['plan']['effects']]==['mkdir','copy2']
    assert ctx['projection_after']['revision']==1 and ctx['projection_after']['virtual_destination']==ADIR+'/'+entry['name']
    assert entry['object_policy_digest']==entry['policy_digest']==entry['stage_policy_digest']
    assert native['source'].read_bytes()==PDF
    assert not native['system'].browser.opened and not native['system'].browser.writes


def test_unmapped_virtual_directory_is_not_write_or_absence_authority(native):
    native['config']['resume']['inputs']['adir']='/unmapped/application'
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']=native['config']
    write_json(native['system'].root/'settings.json',settings)
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_STAGE_PROJECTION'
    assert not list(native['system'].root.glob('data/applications/job-one/materials/prepared/**/*.pdf'))


def test_raw_projection_json_cannot_authorize_capture(native):
    owner=native['world']['owner']()
    with pytest.raises(Refused) as error:owner.capture_stage({'id':'job-one'},'stage_for_submission',{'adir':ADIR},projection={})
    assert error.value.code=='SOURCE_STAGE_PROJECTION'


def dispatched(native):
    result=native['system'].dispatch('prepare-materials','job-one',roles=['resume'])
    assert result['state']=='ready',result['holds']
    return result


def test_equal_bytes_reuses_owned_object_without_copystat_and_fingerprint_is_readonly(native,monkeypatch):
    first=dispatched(native);old=first['files']['resume'];path=Path(old['path'])
    before=path.stat();os.chmod(native['source'],0o600);os.utime(native['source'],ns=(1600000000000000001,1600000001000000002))
    second=dispatched(native);entry=second['files']['resume']
    assert entry['path']==old['path'] and entry['policy_digest']==old['policy_digest']
    assert [r['op'] for r in entry['stage_context']['evidence']['plan']['effects']]==['mkdir']
    now=path.stat();assert (stat.S_IMODE(now.st_mode),now.st_mtime_ns,now.st_flags)==(stat.S_IMODE(before.st_mode),before.st_mtime_ns,before.st_flags)
    monkeypatch.setattr(M,'_publish',lambda *a,**k:pytest.fail('Read-only verification must not publish'))
    record=native['system'].record('job-one')
    assert M.verify(native['system'],record,second,roles=['resume'])['resume']['path']==old['path']
    assert M.stage_fingerprint(native['system'],record,'resume')['projection']['revision']==2


def test_same_canonical_owned_destination_has_no_stage_effects(native):
    first=dispatched(native);old=first['files']['resume'];virtual=ADIR+'/'+old['name']
    settings=read_json(native['system'].root/'settings.json')
    settings['application_materials']['resume']['inputs']['resume_arg']=virtual
    write_json(native['system'].root/'settings.json',settings)
    result=dispatched(native);entry=result['files']['resume']
    assert entry['path']==old['path'] and entry['stage_context']['evidence']['plan']['effects']==[]
    assert entry['stage_context']['evidence']['plan']['result']['source']=='applications/job-one/'+old['name']


def test_staged_virtual_alias_refreshes_from_explicit_original_and_retains_old_object(native):
    first=dispatched(native);old=first['files']['resume'];native['source'].write_bytes(NEW)
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']['resume']['inputs'].pop('resume_arg')
    write_json(native['system'].root/'settings.json',settings)
    record=native['system'].record('job-one');record['materials']['resume_source']='/career/base/cv/file.pdf';native['system'].save(record)
    result=dispatched(native);entry=result['files']['resume']
    assert Path(entry['path']).read_bytes()==NEW and Path(old['path']).read_bytes()==PDF and entry['path']!=old['path']
    assert 'refreshed from materials.resume_source' in entry['stage_context']['evidence']['plan']['result']['how']
    assert entry['stage_context']['evidence']['plan']['result']['source']=='base/cv/file.pdf'
    assert M.verify(native['system'],native['system'].record('job-one'),result,roles=['resume'])


def test_same_path_imported_unprepared_file_holds_without_faking_zero_effect_copy(native):
    # This admitted directory is not the application mapping, so it cannot be
    # used to grant a write namespace through a raw adir string.
    native['config']['resume']['inputs']['adir']='/career/base/cv'
    native['config']['resume']['inputs']['resume_arg']='/career/base/cv/file.pdf'
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']=native['config'];write_json(native['system'].root/'settings.json',settings)
    result=prepare(native);assert result['state']=='held' and not result['files']


def test_unsupported_source_flags_hold_before_immutable_publish(native):
    import stat
    os.chflags(native['source'],stat.UF_NODUMP)
    try:
        result=prepare(native)
        assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_STAGE_METADATA_UNSUPPORTED'
        assert not list(native['system'].root.glob('data/applications/job-one/materials/prepared/**/*.pdf'))
    finally:os.chflags(native['source'],0)


@pytest.mark.parametrize('change',['bytes','metadata','named-path','projection'])
def test_late_source_or_projection_drift_cannot_create_ready_receipt(native,monkeypatch,change):
    original=M._publish;calls=[]
    def drift(*args,**kwargs):
        calls.append(1)
        if change=='bytes':native['source'].write_bytes(NEW)
        elif change=='metadata':os.chmod(native['source'],0o600)
        elif change=='named-path':
            native['source'].rename(native['source'].with_name('retained.pdf'));native['source'].write_bytes(PDF)
        else:
            ledger=native['system'].adir('job-one')/'materials/stage-projections.json'
            write_json(ledger,dict(version=1,application_id='job-one',entries={'unexpected':{}}))
        return original(*args,**kwargs)
    monkeypatch.setattr(M,'_publish',drift)
    result=prepare(native)
    assert calls and result['state']=='held' and not result['files']
    assert not list(native['system'].root.glob('data/applications/job-one/materials/prepared/**/*.pdf'))


@pytest.mark.parametrize('change',['source-bytes','source-metadata','config','semantic-record','owned-object','receipt','projection'])
def test_public_fingerprint_is_stable_readonly_and_invalidates_changed_proof(native,monkeypatch,change):
    receipt=dispatched(native);entry=receipt['files']['resume'];record=native['system'].record('job-one')
    before=M.stage_fingerprint(native['system'],record,'resume')
    record['status']='queued';record['history']=['new ledger entry']
    assert M.stage_fingerprint(native['system'],record,'resume')==before
    monkeypatch.setattr(M,'_publish',lambda *a,**k:pytest.fail('Fingerprint never publishes'))
    if change=='source-bytes':native['source'].write_bytes(NEW)
    elif change=='source-metadata':os.chmod(native['source'],0o600)
    elif change=='config':
        settings=read_json(native['system'].root/'settings.json');settings['application_materials']['resume']['inputs']['generic']=True;write_json(native['system'].root/'settings.json',settings)
    elif change=='semantic-record':record['company']='Different company'
    elif change=='owned-object':Path(entry['path']).write_bytes(NEW)
    elif change=='receipt':
        path=Path(receipt['directory'])/'stage-object.json';path.write_bytes(path.read_bytes()+b'\n')
    else:
        ledger=native['system'].adir('job-one')/'materials/stage-projections.json';state=read_json(ledger)
        next(iter(state['entries'].values()))['revision']+=1;write_json(ledger,state)
    with pytest.raises(Refused):M.stage_fingerprint(native['system'],record,'resume')


def test_current_source_policy_mode_remains_distinct_from_stage_mode(native):
    record=native['system'].record('job-one')
    intent=M.stage_fingerprint(native['system'],record,'resume')
    assert intent['state']=='unprepared' and 'projection' not in intent and 'sources' not in intent


@pytest.mark.parametrize('role',['portfolio','cover_letter'])
def test_direct_source_stage_roles_use_same_publisher_without_site_inference(native,role):
    config=native['config'];config[role]=dict(mode='source-stage',plan=config['resume']['plan'],
        operation='stage_for_submission',inputs=dict(adir=ADIR,src='/career/base/cv/file.pdf',kind=role,generic=False))
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']=config;write_json(native['system'].root/'settings.json',settings)
    result=M.prepare(native['system'],native['system'].record('job-one'),roles=[role])
    assert result['state']=='ready',result['holds']
    entry=M.choose(result,role);assert Path(entry['path']).read_bytes()==PDF
    assert role=='portfolio' and '_Portfolio_' in entry['name'] or role=='cover_letter' and '_Cover_Letter_' in entry['name']


@pytest.mark.parametrize('change',['active-selection','strategy','policy'])
def test_saved_fingerprint_binds_active_selection_and_current_material_policy(native,change):
    result=dispatched(native);record=native['system'].record('job-one')
    if change=='active-selection':record['materials']['resume_pdf']=str(native['source'])
    else:
        settings=read_json(native['system'].root/'settings.json')
        if change=='strategy':settings['resume_strategy']={'strategy':'as-is','instructions':'New constraints','update_resume':True}
        else:settings['application_materials']['policies']={'resume':{'enabled':False}}
        write_json(native['system'].root/'settings.json',settings)
    with pytest.raises(Refused):M.stage_fingerprint(native['system'],record,'resume')


def test_eexist_collision_never_decorates_existing_object(native,monkeypatch):
    original=M._publish;seen=[]
    def collide(parent,attempt,role,policy_digest,name,data,**kwargs):
        target=parent/'prepared'/role/policy_digest/M._sha(data)/name;target.parent.mkdir(parents=True)
        target.write_bytes(data);os.chmod(target,0o600);seen.append(target)
        return original(parent,attempt,role,policy_digest,name,data,**kwargs)
    monkeypatch.setattr(M,'_publish',collide)
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_COLLISION'
    assert stat.S_IMODE(seen[0].stat().st_mode)==0o600 and seen[0].read_bytes()==PDF
    assert not (native['system'].adir('job-one')/'materials/stage-projections.json').exists()


def test_raw_directory_return_is_held_before_publication(native,monkeypatch):
    target=native['system'].adir('job-one')/'Fixture_Person_CV_Example_Company.pdf';target.mkdir(parents=True)
    monkeypatch.setattr(M,'_publish',lambda *a,**k:pytest.fail('A directory return must not publish'))
    result=prepare(native)
    assert result['state']=='held' and not result['files']
    assert not list((target).iterdir())


def test_default_directory_profile_is_explicitly_deferred(native):
    settings=read_json(native['system'].root/'settings.json');settings['application_materials']['resume']['inputs']['adir']=None
    write_json(native['system'].root/'settings.json',settings)
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='MATERIAL_CONFIG'


def test_nonregular_or_malformed_projection_state_is_a_typed_hold(native):
    dispatched(native)
    ledger=native['system'].adir('job-one')/'materials/stage-projections.json';ledger.write_text('not json')
    result=prepare(native)
    assert result['state']=='held' and result['holds'][0]['code']=='SOURCE_STAGE_PROJECTION'
